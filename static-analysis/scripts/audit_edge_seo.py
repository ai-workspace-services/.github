#!/usr/bin/env python3
"""Read-only Edge, SEO/GEO, and AI-Bot governance auditor.

Pure standard-library Python 3.9+ CLI (analyze-only, zero third-party deps).
Loads `static-analysis/templates/configs/edge-seo-policy.yaml` (using a strict
zero-dependency YAML subset parser that rejects duplicate keys, or JSON),
probes declared URLs read-only (with `--offline-fixture` support for tests),
evaluates RFC 9309 `robots.txt` rules, Anthropic 4-UA explicit disallows,
protected search/AI citation UAs, `Content-Signal`, `sitemap.xml` integrity,
and forbidden HTTP status codes (e.g. 308/404/500), and renders a Markdown
report.

Never mutates Cloudflare Dashboard, DNS records, WAF rules, or Workers.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import os
import re
import socket
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

MAX_RESPONSE_BYTES = 512 * 1024  # 512 KiB safety cap per read-only probe
DEFAULT_POLICY_PATH = (
    Path(__file__).resolve().parent.parent
    / "templates"
    / "configs"
    / "edge-seo-policy.yaml"
)

SEVERITY_PASS = "PASS"
SEVERITY_WARN = "WARN"
SEVERITY_FAIL = "FAIL"

REDIRECT_STATUSES: Set[int] = {301, 302, 303, 307, 308}


# ---------------------------------------------------------------------------
# Strict Zero-Dependency YAML Subset Parser (rejects duplicate mapping keys)
# ---------------------------------------------------------------------------


def _strip_yaml_comment(line: str) -> str:
    """Strip inline `#` comment outside single- or double-quoted strings."""
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if in_double and ch == "\\":
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def _parse_yaml_scalar(raw: str, lineno: int) -> Any:
    """Parse a YAML scalar or inline JSON-style sequence/mapping."""
    value = raw.strip()
    if value == "":
        return None
    if value.startswith("[") and value.endswith("]"):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            # Support bare inline lists like [a, b, c] if simple.
            inner = value[1:-1].strip()
            if not inner:
                return []
            parts = [p.strip() for p in inner.split(",")]
            return [_parse_yaml_scalar(p, lineno) for p in parts if p]
        return parsed
    if value.startswith("{") and value.endswith("}"):
        try:
            return json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid inline mapping at line {lineno}: {exc}") from exc
    if value.startswith('"') and value.endswith('"') and len(value) >= 2:
        try:
            return json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid double-quoted string at line {lineno}: {exc}") from exc
    if value.startswith("'") and value.endswith("'") and len(value) >= 2:
        return value[1:-1].replace("''", "'")
    lower = value.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower in ("null", "~"):
        return None
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)
    return value


def _split_yaml_key_value(content: str, lineno: int) -> Tuple[str, str]:
    """Split `key: value` outside quotes."""
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(content):
        if escaped:
            escaped = False
            continue
        if in_double and ch == "\\":
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == ":" and not in_single and not in_double:
            nxt = content[idx + 1] if idx + 1 < len(content) else ""
            if nxt == "" or nxt.isspace():
                key_raw = content[:idx].strip()
                val_raw = content[idx + 1 :].strip()
                key = str(_parse_yaml_scalar(key_raw, lineno))
                if not key:
                    raise ValueError(f"Empty YAML key at line {lineno}")
                return key, val_raw
    raise ValueError(f"Expected 'key: value' mapping entry at line {lineno}: {content!r}")


def parse_simple_yaml(text: str) -> Any:
    """Parse a clean YAML subset (block mappings/lists, scalars, inline lists).

    JSON documents are accepted directly. Duplicate mapping keys raise ValueError.
    """
    stripped_doc = text.lstrip()
    if not stripped_doc:
        raise ValueError("Policy document is empty")
    if stripped_doc[0] in "{[":
        def _reject_dup_pairs(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
            result: Dict[str, Any] = {}
            for k, v in pairs:
                if k in result:
                    raise ValueError(f"Duplicate JSON key: {k!r}")
                result[k] = v
            return result

        return json.loads(stripped_doc, object_pairs_hook=_reject_dup_pairs)

    tokens: List[Tuple[int, int, str]] = []
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        if "\t" in raw_line[: len(raw_line) - len(raw_line.lstrip())]:
            raise ValueError(f"Tabs are not allowed for YAML indentation at line {lineno}")
        cleaned = _strip_yaml_comment(raw_line)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        tokens.append((lineno, indent, cleaned.lstrip(" ")))

    if not tokens:
        raise ValueError("Policy document contains only comments/whitespace")

    pos = 0

    def _parse_node(expected_indent: int) -> Any:
        nonlocal pos
        if pos >= len(tokens):
            return None
        lineno, indent, content = tokens[pos]
        if indent < expected_indent:
            return None
        if content == "-" or content.startswith("- "):
            return _parse_list(indent)
        return _parse_map(indent)

    def _parse_list(list_indent: int) -> List[Any]:
        nonlocal pos
        items: List[Any] = []
        while pos < len(tokens):
            lineno, indent, content = tokens[pos]
            if indent < list_indent:
                break
            if indent > list_indent:
                raise ValueError(f"Unexpected indentation at line {lineno}")
            if not (content == "-" or content.startswith("- ")):
                break

            rest = content[2:].strip() if content.startswith("- ") else ""
            pos += 1
            if not rest:
                if pos < len(tokens) and tokens[pos][1] > list_indent:
                    items.append(_parse_node(tokens[pos][1]))
                else:
                    items.append(None)
                continue

            # Inline mapping item under `- key: value`
            if re.match(r"""^(['"]?[A-Za-z0-9_.-]+['"]?)\s*:(\s|$)""", rest):
                key, val_raw = _split_yaml_key_value(rest, lineno)
                item_map: Dict[str, Any] = {}
                if val_raw == "":
                    if pos < len(tokens) and tokens[pos][1] > list_indent:
                        item_map[key] = _parse_node(tokens[pos][1])
                    else:
                        item_map[key] = None
                else:
                    item_map[key] = _parse_yaml_scalar(val_raw, lineno)

                # Consume sibling keys indented deeper than the `-` marker.
                if pos < len(tokens) and tokens[pos][1] > list_indent:
                    child_indent = tokens[pos][1]
                    while pos < len(tokens):
                        c_lineno, c_indent, c_content = tokens[pos]
                        if c_indent < child_indent:
                            break
                        if c_indent > child_indent:
                            raise ValueError(f"Unexpected indentation at line {c_lineno}")
                        if c_content == "-" or c_content.startswith("- "):
                            raise ValueError(
                                f"Unexpected list item inside mapping at line {c_lineno}"
                            )
                        c_key, c_val_raw = _split_yaml_key_value(c_content, c_lineno)
                        if c_key in item_map:
                            raise ValueError(
                                f"Duplicate YAML key {c_key!r} at line {c_lineno}"
                            )
                        pos += 1
                        if c_val_raw == "":
                            if pos < len(tokens) and tokens[pos][1] > child_indent:
                                item_map[c_key] = _parse_node(tokens[pos][1])
                            else:
                                item_map[c_key] = None
                        else:
                            item_map[c_key] = _parse_yaml_scalar(c_val_raw, c_lineno)
                items.append(item_map)
            else:
                items.append(_parse_yaml_scalar(rest, lineno))
        return items

    def _parse_map(map_indent: int) -> Dict[str, Any]:
        nonlocal pos
        mapping: Dict[str, Any] = {}
        while pos < len(tokens):
            lineno, indent, content = tokens[pos]
            if indent < map_indent:
                break
            if indent > map_indent:
                raise ValueError(f"Unexpected indentation at line {lineno}")
            if content == "-" or content.startswith("- "):
                break
            key, val_raw = _split_yaml_key_value(content, lineno)
            if key in mapping:
                raise ValueError(f"Duplicate YAML key {key!r} at line {lineno}")
            pos += 1
            if val_raw == "":
                if pos < len(tokens) and tokens[pos][1] > map_indent:
                    mapping[key] = _parse_node(tokens[pos][1])
                else:
                    mapping[key] = None
            else:
                mapping[key] = _parse_yaml_scalar(val_raw, lineno)
        return mapping

    result = _parse_node(tokens[0][1])
    if pos < len(tokens):
        lineno = tokens[pos][0]
        raise ValueError(f"Unexpected trailing content at line {lineno}")
    return result


# ---------------------------------------------------------------------------
# Policy Model & Validation
# ---------------------------------------------------------------------------


def _require_str_list(raw: Any, field_name: str) -> List[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise ValueError(f"Policy field {field_name!r} must be a list of strings")
    return list(raw)


def _require_int_list(raw: Any, field_name: str) -> List[int]:
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(
        isinstance(x, int) and not isinstance(x, bool) for x in raw
    ):
        raise ValueError(f"Policy field {field_name!r} must be a list of integers")
    return list(raw)


def _validate_https_url(url: str, field_name: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Policy field {field_name!r} must be a valid URL, got {url!r}")
    return url


def load_policy(path: Path) -> Dict[str, Any]:
    """Load and validate the edge SEO policy YAML/JSON file."""
    data = parse_simple_yaml(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Policy root must be a mapping")

    defaults = data.get("defaults")
    if not isinstance(defaults, dict):
        raise ValueError("Policy must contain a 'defaults' mapping")

    required_uas = _require_str_list(
        defaults.get("required_anthropic_disallow_uas"),
        "defaults.required_anthropic_disallow_uas",
    )
    if not required_uas:
        raise ValueError("defaults.required_anthropic_disallow_uas must be non-empty")

    _require_str_list(
        defaults.get("protected_search_and_ai_uas"),
        "defaults.protected_search_and_ai_uas",
    )
    _require_int_list(
        defaults.get("forbidden_statuses"), "defaults.forbidden_statuses"
    )
    _require_str_list(
        defaults.get("cloudflare_managed_robots_markers"),
        "defaults.cloudflare_managed_robots_markers",
    )

    domains = data.get("domains")
    if not isinstance(domains, list) or not domains:
        raise ValueError("Policy must contain a non-empty 'domains' list")

    seen_domains: Set[str] = set()
    for idx, entry in enumerate(domains):
        if not isinstance(entry, dict):
            raise ValueError(f"domains[{idx}] must be a mapping")
        domain = entry.get("domain")
        if not isinstance(domain, str) or not domain.strip():
            raise ValueError(f"domains[{idx}].domain must be a non-empty string")
        norm_domain = domain.strip().lower()
        if norm_domain in seen_domains:
            raise ValueError(f"Duplicate domain entry in policy: {norm_domain!r}")
        seen_domains.add(norm_domain)

        if entry.get("home_url"):
            _validate_https_url(str(entry["home_url"]), f"domains[{idx}].home_url")
        if entry.get("robots_url"):
            _validate_https_url(str(entry["robots_url"]), f"domains[{idx}].robots_url")
        for s_url in _require_str_list(
            entry.get("sitemap_urls"), f"domains[{idx}].sitemap_urls"
        ):
            _validate_https_url(s_url, f"domains[{idx}].sitemap_urls")
        _require_int_list(
            entry.get("expected_home_statuses"),
            f"domains[{idx}].expected_home_statuses",
        )
        _require_int_list(
            entry.get("expected_robots_statuses"),
            f"domains[{idx}].expected_robots_statuses",
        )
        _require_int_list(
            entry.get("forbidden_statuses"), f"domains[{idx}].forbidden_statuses"
        )
        _require_str_list(
            entry.get("expected_sitemap_directives"),
            f"domains[{idx}].expected_sitemap_directives",
        )

    return data


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class ProbeResponse:
    url: str
    status: Optional[int]
    headers: Dict[str, str]
    body: str
    error: Optional[str] = None
    redirect_hop: Optional[str] = None

    def get_header(self, name: str) -> Optional[str]:
        target = name.lower()
        for key, value in self.headers.items():
            if key.lower() == target:
                return value
        return None


@dataclasses.dataclass
class Finding:
    domain: str
    severity: str
    code: str
    url: str
    message: str
    remediation: str = ""


@dataclasses.dataclass
class ParsedRobots:
    groups: Dict[str, List[Tuple[str, str]]]
    explicit_agents: Set[str]
    sitemaps: List[str]
    content_signals: List[str]
    cloudflare_managed_markers: List[str]


@dataclasses.dataclass
class DomainAuditResult:
    domain: str
    profile: str
    role: str
    home_status: Optional[int]
    robots_status: Optional[int]
    anthropic_status: str
    content_signal_status: str
    sitemap_status: str
    status: str
    findings: List[Finding]
    missing_explicit_anthropic_uas: List[str]
    wildcard_only_anthropic_uas: List[str]
    blocked_protected_uas: List[str]
    observed_content_signal: Optional[str]
    sitemap_results: List[Dict[str, Any]]


# ---------------------------------------------------------------------------
# HTTP Probing (Strictly Read-Only, No Auto-Redirect)
# ---------------------------------------------------------------------------


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Return 3xx responses verbatim so 308/301/302/307 are observed explicitly."""

    def redirect_request(  # type: ignore[override]
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


def _decode_body(raw_bytes: bytes, content_type: Optional[str]) -> str:
    charset = "utf-8"
    if content_type:
        match = re.search(r"charset=([A-Za-z0-9._-]+)", content_type, re.IGNORECASE)
        if match:
            charset = match.group(1)
    try:
        return raw_bytes.decode(charset, errors="replace")
    except LookupError:
        return raw_bytes.decode("utf-8", errors="replace")


def probe_url_live(
    url: str,
    timeout_seconds: float,
    user_agent: str,
) -> ProbeResponse:
    """Perform a single strictly read-only GET request without following redirects."""
    opener = urllib.request.build_opener(_NoRedirectHandler())
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "text/plain, application/xml, text/xml, text/html;q=0.9, */*;q=0.8",
        },
        method="GET",
    )
    try:
        with opener.open(request, timeout=timeout_seconds) as resp:
            headers = {k: v for k, v in resp.headers.items()}
            raw = resp.read(MAX_RESPONSE_BYTES)
            body = _decode_body(raw, headers.get("Content-Type"))
            return ProbeResponse(url=url, status=resp.getcode(), headers=headers, body=body)
    except urllib.error.HTTPError as exc:
        headers = {k: v for k, v in exc.headers.items()} if exc.headers else {}
        try:
            raw = exc.read(MAX_RESPONSE_BYTES)
        except Exception:
            raw = b""
        body = _decode_body(raw, headers.get("Content-Type"))
        return ProbeResponse(url=url, status=exc.code, headers=headers, body=body)
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
        return ProbeResponse(
            url=url,
            status=None,
            headers={},
            body="",
            error=f"{type(exc).__name__}: {exc}",
        )


def load_offline_fixture(path: Path) -> Tuple[Dict[str, ProbeResponse], Dict[str, Any]]:
    """Load an offline JSON fixture mapping URLs to simulated ProbeResponse entries."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Offline fixture must be a JSON object")

    if "responses" in payload and isinstance(payload["responses"], dict):
        raw_map = payload["responses"]
        meta = {k: v for k, v in payload.items() if k != "responses"}
    else:
        raw_map = payload
        meta = {}

    responses: Dict[str, ProbeResponse] = {}
    for url, entry in raw_map.items():
        if not isinstance(entry, dict):
            raise ValueError(f"Offline fixture entry for {url!r} must be an object")
        headers_raw = entry.get("headers") or {}
        if not isinstance(headers_raw, dict):
            raise ValueError(f"Offline fixture headers for {url!r} must be an object")
        responses[url] = ProbeResponse(
            url=url,
            status=entry.get("status"),
            headers={str(k): str(v) for k, v in headers_raw.items()},
            body=str(entry.get("body") or ""),
            error=entry.get("error"),
        )
    return responses, meta


# ---------------------------------------------------------------------------
# RFC 9309 robots.txt Parser & Evaluators
# ---------------------------------------------------------------------------


def parse_robots_txt(
    body: str,
    cloudflare_markers: Sequence[str],
) -> ParsedRobots:
    """Parse RFC 9309 robots.txt directives into per-agent rule groups."""
    groups: Dict[str, List[Tuple[str, str]]] = {}
    explicit_agents: Set[str] = set()
    sitemaps: List[str] = []
    content_signals: List[str] = []

    current_agents: List[str] = []
    saw_rule_since_agent = False

    for raw_line in body.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field_raw, value_raw = line.split(":", 1)
        field = field_raw.strip().lower()
        value = value_raw.strip()

        if field == "user-agent":
            agent = value.lower()
            if not agent:
                continue
            if saw_rule_since_agent:
                current_agents = []
                saw_rule_since_agent = False
            current_agents.append(agent)
            groups.setdefault(agent, [])
            if agent != "*":
                explicit_agents.add(agent)
        elif field in ("allow", "disallow"):
            if not current_agents:
                continue
            saw_rule_since_agent = True
            for agent in current_agents:
                groups.setdefault(agent, []).append((field, value))
        elif field == "sitemap":
            if value:
                sitemaps.append(value)
        elif field == "content-signal":
            if value:
                content_signals.append(value)

    body_lower = body.lower()
    matched_markers = [
        marker for marker in cloudflare_markers if marker.lower() in body_lower
    ]

    return ParsedRobots(
        groups=groups,
        explicit_agents=explicit_agents,
        sitemaps=sitemaps,
        content_signals=content_signals,
        cloudflare_managed_markers=matched_markers,
    )


def _rules_disallow_root(rules: Sequence[Tuple[str, str]]) -> bool:
    """Return True if rules block root path `/` per RFC 9309 longest-match tie-break."""
    longest_len = 0
    has_allow = False
    has_disallow = False

    for directive, path in rules:
        if path not in ("/", "/*", "/$"):
            continue
        length = len(path)
        if length > longest_len:
            longest_len = length
            has_allow = directive == "allow"
            has_disallow = directive == "disallow"
        elif length == longest_len:
            if directive == "allow":
                has_allow = True
            else:
                has_disallow = True

    if longest_len == 0:
        return False
    return has_disallow and not has_allow


def is_agent_explicitly_disallowed(agent: str, parsed: ParsedRobots) -> bool:
    """Return True only when `agent` has an explicit non-wildcard root disallow."""
    target = agent.lower()
    if target not in parsed.groups:
        return False
    return _rules_disallow_root(parsed.groups[target])


def is_agent_effectively_disallowed(agent: str, parsed: ParsedRobots) -> bool:
    """Return True if `agent` is disallowed at root via explicit or wildcard group."""
    target = agent.lower()
    best_len = 0
    best_rules: List[Tuple[str, str]] = []
    for group_agent, rules in parsed.groups.items():
        if group_agent == "*":
            continue
        if target == group_agent or target.startswith(group_agent):
            if len(group_agent) > best_len:
                best_len = len(group_agent)
                best_rules = list(rules)
            elif len(group_agent) == best_len:
                best_rules.extend(rules)
    active = best_rules if best_len > 0 else parsed.groups.get("*", [])
    return _rules_disallow_root(active)


def _normalize_signal(value: str) -> str:
    parts = [part.strip().lower() for part in value.split(",") if part.strip()]
    return ", ".join(sorted(parts))


def _looks_like_sitemap_xml(body: str, content_type: Optional[str]) -> bool:
    snippet = body.lstrip()[:2000].lower()
    has_xml_root = "<urlset" in snippet or "<sitemapindex" in snippet
    if not has_xml_root:
        return False
    if content_type:
        ct = content_type.lower()
        if "html" in ct and "xml" not in ct:
            return False
    return True


def _format_status(status: Optional[int], error: Optional[str]) -> str:
    if status is not None:
        return str(status)
    return "ERR" if error else "N/A"


def _worst_severity(findings: Sequence[Finding]) -> str:
    severities = {f.severity for f in findings}
    if SEVERITY_FAIL in severities:
        return SEVERITY_FAIL
    if SEVERITY_WARN in severities:
        return SEVERITY_WARN
    return SEVERITY_PASS


# ---------------------------------------------------------------------------
# Audit Engine
# ---------------------------------------------------------------------------


def audit_domain(
    spec: Dict[str, Any],
    defaults: Dict[str, Any],
    fetch: Any,
) -> DomainAuditResult:
    domain = str(spec["domain"])
    profile = str(spec.get("profile") or "unknown")
    role = str(spec.get("role") or "")
    forbidden: Set[int] = set(
        spec.get("forbidden_statuses")
        if spec.get("forbidden_statuses") is not None
        else defaults.get("forbidden_statuses", [308, 404, 500])
    )
    required_anthropic: List[str] = list(
        defaults.get("required_anthropic_disallow_uas", [])
    )
    protected_uas: List[str] = list(defaults.get("protected_search_and_ai_uas", []))
    cf_markers: List[str] = list(defaults.get("cloudflare_managed_robots_markers", []))
    expected_signal = spec.get("expected_content_signal") or defaults.get(
        "expected_content_signal"
    )

    findings: List[Finding] = []
    home_status: Optional[int] = None
    robots_status: Optional[int] = None
    missing_explicit: List[str] = []
    wildcard_only: List[str] = []
    blocked_protected: List[str] = []
    observed_signal: Optional[str] = None
    sitemap_results: List[Dict[str, Any]] = []

    anthropic_status = "N/A"
    content_signal_status = "N/A"
    sitemap_status = "N/A"

    # 1. Home URL probe
    home_url = spec.get("home_url")
    if home_url:
        home_resp: ProbeResponse = fetch(str(home_url))
        home_status = home_resp.status
        expected_home = set(spec.get("expected_home_statuses") or [200])
        if home_resp.error or home_resp.status is None:
            findings.append(
                Finding(
                    domain=domain,
                    severity=SEVERITY_FAIL,
                    code="PROBE_ERROR",
                    url=str(home_url),
                    message=f"Home probe failed: {home_resp.error or 'no status'}",
                    remediation="Verify DNS, TLS, and edge reachability for the domain.",
                )
            )
        elif home_resp.status in forbidden or home_resp.status >= 500:
            findings.append(
                Finding(
                    domain=domain,
                    severity=SEVERITY_FAIL,
                    code="FORBIDDEN_STATUS",
                    url=str(home_url),
                    message=f"Home returned forbidden HTTP status {home_resp.status}.",
                    remediation="Fix edge Worker/Ingress route so public homepage never returns 308/404/5xx.",
                )
            )
        elif home_resp.status not in expected_home:
            findings.append(
                Finding(
                    domain=domain,
                    severity=SEVERITY_WARN,
                    code="HOME_UNEXPECTED_STATUS",
                    url=str(home_url),
                    message=(
                        f"Home returned HTTP {home_resp.status}, expected one of "
                        f"{sorted(expected_home)}."
                    ),
                )
            )
        else:
            expected_loc_prefix = spec.get("expected_redirect_location_prefix")
            if expected_loc_prefix and home_resp.status in REDIRECT_STATUSES:
                location = home_resp.get_header("Location") or ""
                if not location.startswith(str(expected_loc_prefix)):
                    findings.append(
                        Finding(
                            domain=domain,
                            severity=SEVERITY_WARN,
                            code="HOME_UNEXPECTED_REDIRECT",
                            url=str(home_url),
                            message=(
                                f"Home redirect Location {location!r} does not start with "
                                f"{expected_loc_prefix!r}."
                            ),
                        )
                    )

        if spec.get("require_x_robots_noindex") and home_resp.status is not None:
            x_robots = (home_resp.get_header("X-Robots-Tag") or "").lower()
            if "noindex" not in x_robots:
                findings.append(
                    Finding(
                        domain=domain,
                        severity=SEVERITY_WARN,
                        code="INTERNAL_NOINDEX_HEADER_MISSING",
                        url=str(home_url),
                        message="Internal host missing X-Robots-Tag: noindex response header.",
                        remediation="Emit X-Robots-Tag: noindex, nofollow at edge/origin for internal hosts.",
                    )
                )

    # 2. robots.txt probe & evaluation
    robots_url = spec.get("robots_url")
    if robots_url and spec.get("robots_required", True):
        robots_resp: ProbeResponse = fetch(str(robots_url))
        robots_status = robots_resp.status
        expected_robots = set(spec.get("expected_robots_statuses") or [200])
        allow_redir_host = spec.get("allow_robots_redirect_to_host")

        effective_resp = robots_resp
        if robots_resp.error or robots_resp.status is None:
            findings.append(
                Finding(
                    domain=domain,
                    severity=SEVERITY_FAIL,
                    code="ROBOTS_FETCH_FAILED",
                    url=str(robots_url),
                    message=f"robots.txt probe failed: {robots_resp.error or 'no status'}",
                    remediation="Ensure /robots.txt returns HTTP 200 with RFC 9309 policy text.",
                )
            )
            anthropic_status = "FAIL"
            content_signal_status = "FAIL" if spec.get("require_content_signal") else "N/A"
        elif robots_resp.status in forbidden or robots_resp.status >= 500:
            findings.append(
                Finding(
                    domain=domain,
                    severity=SEVERITY_FAIL,
                    code="FORBIDDEN_STATUS",
                    url=str(robots_url),
                    message=f"robots.txt returned forbidden HTTP status {robots_resp.status}.",
                    remediation="Serve /robots.txt directly with HTTP 200 (or 301 on apex -> www).",
                )
            )
            anthropic_status = "FAIL"
            content_signal_status = "FAIL" if spec.get("require_content_signal") else "N/A"
        elif robots_resp.status in REDIRECT_STATUSES:
            location = robots_resp.get_header("Location") or ""
            resolved = urllib.parse.urljoin(str(robots_url), location)
            target_host = urllib.parse.urlparse(resolved).hostname or ""
            if (
                robots_resp.status in expected_robots
                and allow_redir_host
                and target_host.lower() == str(allow_redir_host).lower()
            ):
                hop_resp: ProbeResponse = fetch(resolved)
                hop_resp.redirect_hop = f"{robots_resp.status} -> {resolved}"
                effective_resp = hop_resp
                if hop_resp.error or hop_resp.status != 200:
                    findings.append(
                        Finding(
                            domain=domain,
                            severity=SEVERITY_FAIL,
                            code="ROBOTS_REDIRECT_TARGET_FAILED",
                            url=resolved,
                            message=(
                                f"Apex robots.txt redirect target returned "
                                f"{_format_status(hop_resp.status, hop_resp.error)}."
                            ),
                        )
                    )
            else:
                findings.append(
                    Finding(
                        domain=domain,
                        severity=SEVERITY_FAIL,
                        code="ROBOTS_UNEXPECTED_REDIRECT",
                        url=str(robots_url),
                        message=(
                            f"robots.txt returned unexpected redirect {robots_resp.status} "
                            f"to {resolved!r}."
                        ),
                        remediation="Serve /robots.txt directly with HTTP 200 without redirect chains.",
                    )
                )
                effective_resp = ProbeResponse(
                    url=robots_resp.url, status=None, headers={}, body=""
                )
                anthropic_status = "FAIL"
                content_signal_status = "FAIL" if spec.get("require_content_signal") else "N/A"
        elif robots_resp.status not in expected_robots:
            findings.append(
                Finding(
                    domain=domain,
                    severity=SEVERITY_FAIL,
                    code="ROBOTS_UNEXPECTED_STATUS",
                    url=str(robots_url),
                    message=(
                        f"robots.txt returned HTTP {robots_resp.status}, expected one of "
                        f"{sorted(expected_robots)}."
                    ),
                )
            )
            effective_resp = ProbeResponse(
                url=robots_resp.url, status=None, headers={}, body=""
            )
            anthropic_status = "FAIL"
            content_signal_status = "FAIL" if spec.get("require_content_signal") else "N/A"

        if effective_resp.status == 200:
            parsed = parse_robots_txt(effective_resp.body, cf_markers)

            if parsed.cloudflare_managed_markers:
                findings.append(
                    Finding(
                        domain=domain,
                        severity=SEVERITY_FAIL,
                        code="ROBOTS_CLOUDFLARE_MANAGED",
                        url=effective_resp.url,
                        message=(
                            "Cloudflare Managed robots.txt marker(s) detected: "
                            + ", ".join(parsed.cloudflare_managed_markers)
                        ),
                        remediation=(
                            "Disable Cloudflare AI Crawl Control Managed robots.txt "
                            "so origin robots.txt is served unmodified."
                        ),
                    )
                )

            if spec.get("require_explicit_anthropic_disallow", True):
                for ua in required_anthropic:
                    if is_agent_explicitly_disallowed(ua, parsed):
                        continue
                    if is_agent_effectively_disallowed(ua, parsed):
                        wildcard_only.append(ua)
                    missing_explicit.append(ua)
                if missing_explicit:
                    detail = f"Missing explicit root disallow for Anthropic UA(s): {', '.join(missing_explicit)}."
                    if wildcard_only:
                        detail += (
                            f" (Covered only by wildcard '*' rule: {', '.join(wildcard_only)}.)"
                        )
                    findings.append(
                        Finding(
                            domain=domain,
                            severity=SEVERITY_FAIL,
                            code="ANTHROPIC_EXPLICIT_DISALLOW_MISSING",
                            url=effective_resp.url,
                            message=detail,
                            remediation=(
                                "Add explicit User-agent blocks with `Disallow: /` or "
                                "`Disallow: /*` for ClaudeBot, Claude-SearchBot, "
                                "Claude-User, and Claude-Agent."
                            ),
                        )
                    )
                    anthropic_status = f"FAIL ({len(required_anthropic) - len(missing_explicit)}/{len(required_anthropic)})"
                else:
                    anthropic_status = f"PASS ({len(required_anthropic)}/{len(required_anthropic)})"

            if spec.get("require_disallow_all"):
                if not _rules_disallow_root(parsed.groups.get("*", [])):
                    findings.append(
                        Finding(
                            domain=domain,
                            severity=SEVERITY_FAIL,
                            code="INTERNAL_DISALLOW_ALL_MISSING",
                            url=effective_resp.url,
                            message="Internal host must declare `User-agent: *` with `Disallow: /`.",
                        )
                    )
            else:
                if spec.get("check_protected_ua_root_allow", True):
                    for ua in protected_uas:
                        if is_agent_effectively_disallowed(ua, parsed):
                            blocked_protected.append(ua)
                    if blocked_protected:
                        findings.append(
                            Finding(
                                domain=domain,
                                severity=SEVERITY_FAIL,
                                code="PROTECTED_UA_DISALLOWED",
                                url=effective_resp.url,
                                message=(
                                    "Protected search/AI citation UA(s) unexpectedly disallowed at root: "
                                    + ", ".join(blocked_protected)
                                ),
                                remediation="Ensure protected search and AI citation bots remain allowed on public routes.",
                            )
                        )

            # Content-Signal check (HTTP header or robots.txt directive)
            header_signal = effective_resp.get_header("Content-Signal")
            body_signal = parsed.content_signals[0] if parsed.content_signals else None
            observed_signal = header_signal or body_signal
            if spec.get("require_content_signal"):
                if not observed_signal:
                    findings.append(
                        Finding(
                            domain=domain,
                            severity=SEVERITY_WARN,
                            code="CONTENT_SIGNAL_MISSING",
                            url=effective_resp.url,
                            message=(
                                "Expected Content-Signal header or robots.txt directive "
                                f"({expected_signal!r}) is missing."
                            ),
                            remediation=(
                                f"Emit `Content-Signal: {expected_signal}` header and "
                                "robots.txt directive."
                            ),
                        )
                    )
                    content_signal_status = "WARN (missing)"
                elif expected_signal and _normalize_signal(observed_signal) != _normalize_signal(
                    str(expected_signal)
                ):
                    findings.append(
                        Finding(
                            domain=domain,
                            severity=SEVERITY_WARN,
                            code="CONTENT_SIGNAL_MISMATCH",
                            url=effective_resp.url,
                            message=(
                                f"Content-Signal mismatch: got {observed_signal!r}, "
                                f"expected {expected_signal!r}."
                            ),
                        )
                    )
                    content_signal_status = "WARN (mismatch)"
                else:
                    content_signal_status = "PASS"
            else:
                content_signal_status = "N/A"

            # Sitemap directive check in robots.txt
            if spec.get("expected_sitemap_directives"):
                observed_sitemaps = {s.rstrip("/") for s in parsed.sitemaps}
                for expected_sm in spec["expected_sitemap_directives"]:
                    if str(expected_sm).rstrip("/") not in observed_sitemaps:
                        findings.append(
                            Finding(
                                domain=domain,
                                severity=SEVERITY_WARN,
                                code="ROBOTS_SITEMAP_DIRECTIVE_MISSING",
                                url=effective_resp.url,
                                message=(
                                    f"robots.txt missing `Sitemap: {expected_sm}` directive."
                                ),
                            )
                        )

    # 3. sitemap.xml probes
    sitemap_urls: List[str] = list(spec.get("sitemap_urls") or [])
    if spec.get("require_sitemap") and sitemap_urls:
        sm_ok = 0
        for sm_url in sitemap_urls:
            sm_resp: ProbeResponse = fetch(str(sm_url))
            entry: Dict[str, Any] = {
                "url": sm_url,
                "status": sm_resp.status,
                "ok": False,
                "error": sm_resp.error,
            }
            if sm_resp.error or sm_resp.status is None:
                findings.append(
                    Finding(
                        domain=domain,
                        severity=SEVERITY_FAIL,
                        code="SITEMAP_FETCH_FAILED",
                        url=sm_url,
                        message=f"sitemap.xml probe failed: {sm_resp.error or 'no status'}",
                    )
                )
            elif sm_resp.status in forbidden or sm_resp.status >= 500:
                findings.append(
                    Finding(
                        domain=domain,
                        severity=SEVERITY_FAIL,
                        code="FORBIDDEN_STATUS",
                        url=sm_url,
                        message=f"sitemap.xml returned forbidden HTTP status {sm_resp.status}.",
                        remediation="Serve valid XML directly at HTTP 200 without 308/404/5xx.",
                    )
                )
            elif sm_resp.status in REDIRECT_STATUSES:
                location = sm_resp.get_header("Location") or ""
                findings.append(
                    Finding(
                        domain=domain,
                        severity=SEVERITY_FAIL,
                        code="SITEMAP_REDIRECT",
                        url=sm_url,
                        message=(
                            f"sitemap.xml redirected with HTTP {sm_resp.status} "
                            f"to {location!r}."
                        ),
                        remediation="Serve sitemap.xml directly at HTTP 200 with canonical host.",
                    )
                )
            elif sm_resp.status != 200:
                findings.append(
                    Finding(
                        domain=domain,
                        severity=SEVERITY_FAIL,
                        code="SITEMAP_UNEXPECTED_STATUS",
                        url=sm_url,
                        message=f"sitemap.xml returned HTTP {sm_resp.status}, expected 200.",
                    )
                )
            elif not _looks_like_sitemap_xml(
                sm_resp.body, sm_resp.get_header("Content-Type")
            ):
                findings.append(
                    Finding(
                        domain=domain,
                        severity=SEVERITY_FAIL,
                        code="SITEMAP_INVALID_BODY",
                        url=sm_url,
                        message=(
                            "sitemap.xml returned HTTP 200 but body is not valid "
                            "XML `<urlset>` or `<sitemapindex>`."
                        ),
                    )
                )
            else:
                entry["ok"] = True
                sm_ok += 1
            sitemap_results.append(entry)

        if sm_ok == len(sitemap_urls):
            sitemap_status = f"PASS ({sm_ok}/{len(sitemap_urls)})"
        else:
            sitemap_status = f"FAIL ({sm_ok}/{len(sitemap_urls)})"

    return DomainAuditResult(
        domain=domain,
        profile=profile,
        role=role,
        home_status=home_status,
        robots_status=robots_status,
        anthropic_status=anthropic_status,
        content_signal_status=content_signal_status,
        sitemap_status=sitemap_status,
        status=_worst_severity(findings),
        findings=findings,
        missing_explicit_anthropic_uas=missing_explicit,
        wildcard_only_anthropic_uas=wildcard_only,
        blocked_protected_uas=blocked_protected,
        observed_content_signal=observed_signal,
        sitemap_results=sitemap_results,
    )


def audit_policy(
    policy: Dict[str, Any],
    *,
    timeout_seconds: Optional[float] = None,
    offline_responses: Optional[Dict[str, ProbeResponse]] = None,
    domain_filter: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    defaults: Dict[str, Any] = dict(policy.get("defaults") or {})
    timeout = (
        float(timeout_seconds)
        if timeout_seconds is not None
        else float(defaults.get("timeout_seconds", 10))
    )
    user_agent = str(defaults.get("probe_user_agent") or "Shipyard-Edge-SEO-Audit/1.0")
    filter_set = {d.strip().lower() for d in domain_filter} if domain_filter else None

    if offline_responses is not None:
        source = "offline-fixture"

        def fetch(url: str) -> ProbeResponse:
            resp = offline_responses.get(url)
            if resp is None:
                return ProbeResponse(
                    url=url,
                    status=None,
                    headers={},
                    body="",
                    error=f"URL not present in offline fixture: {url}",
                )
            return resp
    else:
        source = "live"

        def fetch(url: str) -> ProbeResponse:
            return probe_url_live(url, timeout_seconds=timeout, user_agent=user_agent)

    results: List[DomainAuditResult] = []
    for spec in policy["domains"]:
        if filter_set and str(spec["domain"]).lower() not in filter_set:
            continue
        results.append(audit_domain(spec, defaults, fetch))

    if filter_set and not results:
        raise ValueError(f"No policy domains matched --domain filter: {sorted(filter_set)}")

    all_findings = [f for r in results for f in r.findings]
    pass_count = sum(1 for r in results if r.status == SEVERITY_PASS)
    warn_count = sum(1 for r in results if r.status == SEVERITY_WARN)
    fail_count = sum(1 for r in results if r.status == SEVERITY_FAIL)

    overall = (
        SEVERITY_FAIL
        if fail_count > 0
        else (SEVERITY_WARN if warn_count > 0 else SEVERITY_PASS)
    )

    return {
        "schemaVersion": "1.0.0",
        "policySchemaVersion": str(policy.get("schemaVersion") or "unknown"),
        "mode": "analyze-only",
        "readOnly": True,
        "source": source,
        "generatedAt": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "overallStatus": overall,
        "summary": {
            "domainsAudited": len(results),
            "passed": pass_count,
            "warned": warn_count,
            "failed": fail_count,
            "forbiddenStatusHits": sum(
                1 for f in all_findings if f.code == "FORBIDDEN_STATUS"
            ),
            "anthropicUaGaps": sum(
                1 for f in all_findings if f.code == "ANTHROPIC_EXPLICIT_DISALLOW_MISSING"
            ),
            "robotsAnomalies": sum(
                1
                for f in all_findings
                if f.code.startswith("ROBOTS_")
                or f.code in ("PROTECTED_UA_DISALLOWED", "CONTENT_SIGNAL_MISSING", "CONTENT_SIGNAL_MISMATCH", "INTERNAL_DISALLOW_ALL_MISSING")
            ),
            "sitemapAnomalies": sum(
                1 for f in all_findings if f.code.startswith("SITEMAP_")
            ),
            "probeErrors": sum(
                1
                for f in all_findings
                if f.code in ("PROBE_ERROR", "ROBOTS_FETCH_FAILED", "SITEMAP_FETCH_FAILED")
            ),
        },
        "domains": [dataclasses.asdict(r) for r in results],
    }


# ---------------------------------------------------------------------------
# Markdown Renderer & Atomic Output
# ---------------------------------------------------------------------------


def _escape_md_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def render_markdown_report(report: Dict[str, Any]) -> str:
    s = report["summary"]
    lines: List[str] = [
        "# Edge / SEO / AI-Bot Governance Audit Report",
        "",
        f"- **Overall Verdict**: `{report['overallStatus']}`",
        f"- **Mode**: `{report['mode']}` (read-only: `{report['readOnly']}`)",
        f"- **Probe Source**: `{report['source']}`",
        f"- **Policy Schema**: `{report['policySchemaVersion']}`",
        f"- **Generated At**: `{report['generatedAt']}`",
        "",
        "## Summary",
        "",
        "| Metric | Value |",
        "| :--- | ---: |",
        f"| Domains Audited | {s['domainsAudited']} |",
        f"| Passed | {s['passed']} |",
        f"| Warned | {s['warned']} |",
        f"| Failed | {s['failed']} |",
        f"| Forbidden Status Hits (308/404/5xx) | {s['forbiddenStatusHits']} |",
        f"| Anthropic 4-UA Explicit Disallow Gaps | {s['anthropicUaGaps']} |",
        f"| robots.txt / Content-Signal Anomalies | {s['robotsAnomalies']} |",
        f"| sitemap.xml Anomalies | {s['sitemapAnomalies']} |",
        f"| Probe / Network Errors | {s['probeErrors']} |",
        "",
        "## Domain Matrix",
        "",
        "| Domain | Profile | Home | Robots | Anthropic 4-UA | Content-Signal | Sitemap | Verdict |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]

    for dom in report["domains"]:
        home_s = str(dom["home_status"]) if dom["home_status"] is not None else "ERR"
        rob_s = str(dom["robots_status"]) if dom["robots_status"] is not None else "ERR"
        lines.append(
            f"| `{dom['domain']}` | `{dom['profile']}` | `{home_s}` | `{rob_s}` | "
            f"`{dom['anthropic_status']}` | `{dom['content_signal_status']}` | "
            f"`{dom['sitemap_status']}` | **{dom['status']}** |"
        )

    lines.extend(["", "## Findings", ""])
    any_findings = False
    for dom in report["domains"]:
        findings = dom["findings"]
        if not findings:
            continue
        any_findings = True
        lines.append(f"### `{dom['domain']}` ({dom['status']})")
        lines.append("")
        lines.append("| Severity | Code | URL | Detail |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for finding in findings:
            detail = finding["message"]
            if finding.get("remediation"):
                detail = f"{detail} Remediation: {finding['remediation']}"
            lines.append(
                f"| **{finding['severity']}** | `{finding['code']}` | "
                f"`{_escape_md_cell(finding['url'])}` | {_escape_md_cell(detail)} |"
            )
        lines.append("")

    if not any_findings:
        lines.append("No anomalies detected across audited domains.")
        lines.append("")

    lines.extend(
        [
            "---",
            "_Strictly read-only audit. No Cloudflare Dashboard, DNS, WAF, or Worker mutations were performed._",
            "",
        ]
    )
    return "\n".join(lines)


def _write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only multi-domain Edge/SEO/GEO & AI-Bot governance auditor."
    )
    parser.add_argument(
        "--policy",
        type=Path,
        default=DEFAULT_POLICY_PATH,
        help="Path to edge-seo-policy.yaml (or JSON equivalent).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Per-request HTTP timeout in seconds (overrides policy default).",
    )
    parser.add_argument(
        "--offline-fixture",
        type=Path,
        default=None,
        help="JSON fixture mapping URLs to simulated HTTP responses (for tests).",
    )
    parser.add_argument(
        "--domain",
        action="append",
        dest="domains",
        default=None,
        help="Limit audit to specific domain(s). May be repeated.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Write Markdown report atomically to this path instead of stdout.",
    )
    parser.add_argument(
        "--json-output",
        type=Path,
        default=None,
        help="Optionally write structured JSON report atomically to this path.",
    )
    parser.add_argument(
        "--fail-on",
        choices=("fail", "warn", "never"),
        default="fail",
        help="Exit code policy: fail (default), warn, or never.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    try:
        policy = load_policy(args.policy)
        offline_responses = None
        if args.offline_fixture is not None:
            offline_responses, _ = load_offline_fixture(args.offline_fixture)
        report = audit_policy(
            policy,
            timeout_seconds=args.timeout,
            offline_responses=offline_responses,
            domain_filter=args.domains,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    markdown = render_markdown_report(report)
    if args.output is not None:
        _write_atomic(args.output, markdown)
    else:
        sys.stdout.write(markdown)

    if args.json_output is not None:
        _write_atomic(args.json_output, json.dumps(report, indent=2) + "\n")

    verdict = report["overallStatus"]
    if args.fail_on == "fail" and verdict == SEVERITY_FAIL:
        return 1
    if args.fail_on == "warn" and verdict in (SEVERITY_FAIL, SEVERITY_WARN):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
