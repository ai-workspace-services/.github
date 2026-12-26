#!/usr/bin/env python3
"""Offline validator for the Voyage Dock (All-in-One Vhost) template bundle.

Uses only Python stdlib + PyYAML (zero network I/O).
Checks:
  1. Required template files exist.
  2. docker-compose.yml is valid YAML, defines all 4 services, sets mem_limit on
     every service, avoids `:latest` image tags, defines healthchecks, and keeps
     the shared Unix Domain Socket path consistent.
  3. Fluxgatefile.example includes Stage G1 directives (`surface_guard`,
     `preset core_v1`, `oidc_jwks`), `/mcp` UDS routing, and keeps G2/G3 optional
     directives commented out so Stage G1 offline validation succeeds.
  4. systemd/*.service units configure `RuntimeDirectory=shipyard-edge`,
     `MemoryMax=`, and `NoNewPrivileges=yes`, matching the shared UDS path.
  5. Zero plaintext secrets, internal hostnames, or RFC1918 private IPs appear
     anywhere in templates/dock-all-in-one-vhost/.
"""

from __future__ import annotations

import ipaddress
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "PyYAML is required to run validate_dock_template.py (install python3-yaml or PyYAML)."
    ) from exc


TEMPLATE_DIR = Path(__file__).resolve().parent
EXPECTED_SERVICES = ("postgresql", "accounts", "mcp-facade", "fluxgate")
EXPECTED_UDS_DIR = "/run/shipyard-edge"
EXPECTED_UDS_SOCK = "/run/shipyard-edge/mcp-facade.sock"

REQUIRED_FILES = (
    "docker-compose.yml",
    "Fluxgatefile.example",
    ".env.example",
    "README.md",
    "systemd/shipyard-mcp-facade.service",
    "systemd/fluxgate.service",
)

SECRET_PATTERNS = (
    ("private-key-pem", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{20,}\b")),
    ("stripe-live-key", re.compile(r"\bsk_live_[A-Za-z0-9]{16,}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("jwt-literal", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
)

INTERNAL_DOMAIN_PATTERNS = (
    ("internal-domain-svc-plus", re.compile(r"\b[a-z0-9.-]*svc\.plus\b", re.IGNORECASE)),
    ("internal-domain-xworktech", re.compile(r"\b[a-z0-9.-]*xworktech\.com\b", re.IGNORECASE)),
    ("internal-k8s-cluster-local", re.compile(r"\bcluster\.local\b", re.IGNORECASE)),
    ("internal-cloud-run-app", re.compile(r"\.a\.run\.app\b", re.IGNORECASE)),
)

IPV4_PATTERN = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
PLACEHOLDER_VALUES = {"", "replace-me", "changeme", "change-me"}
SECRET_ENV_KEYS = re.compile(r"(PASSWORD|SECRET|TOKEN|API_KEY|PRIVATE_KEY)$")


def fail(errors: list[str]) -> int:
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    return 1


def check_required_files(errors: list[str]) -> None:
    for rel in REQUIRED_FILES:
        path = TEMPLATE_DIR / rel
        if not path.is_file():
            errors.append(f"Missing required file: {rel}")


def check_compose(errors: list[str]) -> None:
    compose_path = TEMPLATE_DIR / "docker-compose.yml"
    data = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        errors.append("docker-compose.yml must parse to a YAML mapping")
        return

    services = data.get("services")
    if not isinstance(services, dict):
        errors.append("docker-compose.yml must contain a 'services' mapping")
        return

    for svc in EXPECTED_SERVICES:
        if svc not in services:
            errors.append(f"docker-compose.yml missing required service '{svc}'")

    for name, cfg in services.items():
        if not isinstance(cfg, dict):
            errors.append(f"Service '{name}' must be a mapping")
            continue

        image = str(cfg.get("image", "")).strip()
        if not image:
            errors.append(f"Service '{name}' missing 'image'")
        elif re.search(r":latest(?:[\s}]|$)", image):
            errors.append(f"Service '{name}' uses forbidden ':latest' image tag: {image}")

        mem_limit = cfg.get("mem_limit")
        if not mem_limit:
            errors.append(f"Service '{name}' missing required 'mem_limit'")

        if name in {"postgresql", "accounts", "mcp-facade"} and not cfg.get("healthcheck"):
            errors.append(f"Service '{name}' missing 'healthcheck'")

    # Shared UDS volume mount consistency across mcp-facade and fluxgate
    for svc in ("mcp-facade", "fluxgate"):
        cfg = services.get(svc) or {}
        vols = [str(v) for v in (cfg.get("volumes") or [])]
        if not any(EXPECTED_UDS_DIR in v for v in vols):
            errors.append(
                f"Service '{svc}' must mount shared UDS directory '{EXPECTED_UDS_DIR}'"
            )

    # Check mcp-facade env uses exact node.ts variable names and socket path
    mcp_env = (services.get("mcp-facade") or {}).get("environment") or {}
    if isinstance(mcp_env, dict):
        if mcp_env.get("UNIX_SOCKET") != EXPECTED_UDS_SOCK:
            errors.append(
                f"mcp-facade UNIX_SOCKET must equal '{EXPECTED_UDS_SOCK}', got {mcp_env.get('UNIX_SOCKET')!r}"
            )
        if not str(mcp_env.get("CORE_API_BASE_URL", "")).startswith("http://accounts:"):
            errors.append("mcp-facade CORE_API_BASE_URL must target http://accounts:<port>")
        if not str(mcp_env.get("JWKS_URL", "")).startswith("http://accounts:"):
            errors.append("mcp-facade JWKS_URL must target http://accounts:<port>/...")
    else:
        errors.append("mcp-facade environment must be a mapping for deterministic validation")

    # Check fluxgate command runs with --config
    fg_cmd = (services.get("fluxgate") or {}).get("command") or []
    cmd_str = " ".join(fg_cmd) if isinstance(fg_cmd, list) else str(fg_cmd)
    if "run" not in cmd_str or "--config" not in cmd_str:
        errors.append("fluxgate command must invoke `run --config /etc/fluxgate/Fluxgatefile`")


def check_fluxgatefile(errors: list[str]) -> None:
    fg_path = TEMPLATE_DIR / "Fluxgatefile.example"
    raw = fg_path.read_text(encoding="utf-8")
    active_lines = [
        line.strip()
        for line in raw.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    active = "\n".join(active_lines)

    required_tokens = (
        "surface_guard",
        "preset core_v1",
        "oidc_jwks",
        "include_prefix /v1/",
        f"unix/{EXPECTED_UDS_SOCK}",
        "reverse_proxy http://accounts:8080",
    )
    for token in required_tokens:
        if token not in active:
            errors.append(f"Fluxgatefile.example missing active token: {token}")

    # G2/G3 directives must stay commented out for Stage G1 offline validation
    for optional_directive in ("rate_limit", "error_envelope", "otel_trace"):
        if re.search(rf"^\s*{optional_directive}\b", active, re.MULTILINE):
            errors.append(
                f"Fluxgatefile.example has uncommented Stage G2/G3 directive '{optional_directive}'"
            )


def check_systemd_units(errors: list[str]) -> None:
    unit_files = (
        TEMPLATE_DIR / "systemd" / "shipyard-mcp-facade.service",
        TEMPLATE_DIR / "systemd" / "fluxgate.service",
    )
    for unit_path in unit_files:
        text = unit_path.read_text(encoding="utf-8")
        for needle in (
            "RuntimeDirectory=shipyard-edge",
            "MemoryMax=",
            "NoNewPrivileges=yes",
        ):
            if needle not in text:
                errors.append(f"{unit_path.name} missing required directive '{needle}'")

    mcp_text = unit_files[0].read_text(encoding="utf-8")
    if f"UNIX_SOCKET={EXPECTED_UDS_SOCK}" not in mcp_text:
        errors.append(
            f"shipyard-mcp-facade.service must set UNIX_SOCKET={EXPECTED_UDS_SOCK}"
        )


def check_env_example(errors: list[str]) -> None:
    env_path = TEMPLATE_DIR / ".env.example"
    for lineno, raw in enumerate(env_path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            errors.append(f".env.example:{lineno} malformed line (expected KEY=VALUE)")
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key.endswith("_IMAGE") and re.search(r":latest(?:$|[@\s])", val):
            errors.append(f".env.example:{lineno} {key} uses forbidden ':latest' tag")
        if SECRET_ENV_KEYS.search(key) and val.lower() not in PLACEHOLDER_VALUES:
            errors.append(
                f".env.example:{lineno} secret key {key} must use an empty or 'replace-me' placeholder"
            )


def check_hygiene_all_files(errors: list[str]) -> None:
    for path in sorted(TEMPLATE_DIR.rglob("*")):
        if not path.is_file():
            continue
        if path.name == "validate_dock_template.py":
            continue
        rel = path.relative_to(TEMPLATE_DIR)
        text = path.read_text(encoding="utf-8")

        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                errors.append(f"{rel}: matched forbidden secret pattern '{label}'")

        for label, pattern in INTERNAL_DOMAIN_PATTERNS:
            match = pattern.search(text)
            if match:
                errors.append(f"{rel}: matched forbidden internal hostname ({label}): {match.group(0)}")

        for match in IPV4_PATTERN.finditer(text):
            raw_ip = match.group(0)
            try:
                ip = ipaddress.IPv4Address(raw_ip)
            except ipaddress.AddressValueError:
                continue
            if ip.is_private and not ip.is_loopback and not ip.is_unspecified:
                errors.append(f"{rel}: contains private RFC1918 IP address '{raw_ip}'")


def main() -> int:
    errors: list[str] = []
    check_required_files(errors)
    if not errors:
        check_compose(errors)
        check_fluxgatefile(errors)
        check_systemd_units(errors)
        check_env_example(errors)
        check_hygiene_all_files(errors)

    if errors:
        return fail(errors)

    print(
        f"dock template validation passed: {len(REQUIRED_FILES)} files, "
        f"{len(EXPECTED_SERVICES)} services, UDS={EXPECTED_UDS_SOCK}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
