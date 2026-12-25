#!/usr/bin/env python3
"""Unit and CLI tests for audit_edge_seo.py (pure stdlib unittest)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict

SCRIPTS_DIR = Path(__file__).resolve().parent
POLICY_PATH = (
    SCRIPTS_DIR.parent / "templates" / "configs" / "edge-seo-policy.yaml"
)
SCRIPT_PATH = SCRIPTS_DIR / "audit_edge_seo.py"

sys.path.insert(0, str(SCRIPTS_DIR))
import audit_edge_seo  # noqa: E402

CONTENT_SIGNAL = "search=yes, ai-input=yes, ai-train=no"

FULL_ANTHROPIC_BLOCK = """\
User-agent: ClaudeBot
User-agent: Claude-SearchBot
User-agent: Claude-User
User-agent: Claude-Agent
Disallow: /*
"""


def _build_robots(
    sitemap_urls: list[str],
    *,
    include_signal: bool = True,
    anthropic_block: str = FULL_ANTHROPIC_BLOCK,
    wildcard_disallow: str = "/panel/",
) -> str:
    parts = [anthropic_block.strip()] if anthropic_block.strip() else []
    wildcard_lines = ["User-agent: *"]
    if wildcard_disallow != "/":
        wildcard_lines.append("Allow: /")
    wildcard_lines.append(f"Disallow: {wildcard_disallow}")
    if include_signal:
        wildcard_lines.append(f"Content-Signal: {CONTENT_SIGNAL}")
    parts.append("\n".join(wildcard_lines))
    if sitemap_urls:
        parts.append("\n".join(f"Sitemap: {u}" for u in sitemap_urls))
    return "\n\n".join(parts) + "\n"


def _make_clean_fixture() -> Dict[str, Dict[str, object]]:
    sm_xml = '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.com/</loc></url></urlset>'
    xml_headers = {"Content-Type": "application/xml; charset=utf-8"}
    txt_headers = {"Content-Type": "text/plain; charset=utf-8", "Content-Signal": CONTENT_SIGNAL}
    internal_headers = {"Content-Type": "text/plain; charset=utf-8"}

    return {
        "https://svc.plus/": {
            "status": 301,
            "headers": {"Location": "https://www.svc.plus/"},
            "body": "",
        },
        "https://svc.plus/robots.txt": {
            "status": 301,
            "headers": {"Location": "https://www.svc.plus/robots.txt"},
            "body": "",
        },
        "https://www.svc.plus/": {"status": 200, "headers": {}, "body": "<html>ok</html>"},
        "https://www.svc.plus/robots.txt": {
            "status": 200,
            "headers": txt_headers,
            "body": _build_robots(["https://www.svc.plus/sitemap.xml"]),
        },
        "https://www.svc.plus/sitemap.xml": {"status": 200, "headers": xml_headers, "body": sm_xml},
        "https://console.svc.plus/": {"status": 200, "headers": {}, "body": "<html>console</html>"},
        "https://console.svc.plus/robots.txt": {
            "status": 200,
            "headers": txt_headers,
            "body": _build_robots(
                ["https://console.svc.plus/blogs/sitemap.xml"],
                wildcard_disallow="/",
            ),
        },
        "https://console.svc.plus/blogs/sitemap.xml": {
            "status": 200,
            "headers": xml_headers,
            "body": sm_xml,
        },
        "https://xconnect.svc.plus/": {"status": 200, "headers": {}, "body": "<html>xconnect</html>"},
        "https://xconnect.svc.plus/robots.txt": {
            "status": 200,
            "headers": txt_headers,
            "body": _build_robots(["https://xconnect.svc.plus/sitemap.xml"]),
        },
        "https://xconnect.svc.plus/sitemap.xml": {
            "status": 200,
            "headers": xml_headers,
            "body": sm_xml,
        },
        "https://accounts.svc.plus/": {
            "status": 200,
            "headers": {"X-Robots-Tag": "noindex, nofollow"},
            "body": "<html>accounts</html>",
        },
        "https://accounts.svc.plus/robots.txt": {
            "status": 200,
            "headers": internal_headers,
            "body": _build_robots([], include_signal=False, wildcard_disallow="/"),
        },
        "https://xworktech.com/": {"status": 200, "headers": {}, "body": "<html>brand</html>"},
        "https://xworktech.com/robots.txt": {
            "status": 200,
            "headers": txt_headers,
            "body": _build_robots(
                [
                    "https://xworktech.com/sitemap.xml",
                    "https://xworktech.com/docs/sitemap.xml",
                ]
            ),
        },
        "https://xworktech.com/sitemap.xml": {"status": 200, "headers": xml_headers, "body": sm_xml},
        "https://xworktech.com/docs/sitemap.xml": {
            "status": 200,
            "headers": xml_headers,
            "body": sm_xml,
        },
        "https://xworkmate.com/": {"status": 200, "headers": {}, "body": "<html>xworkmate</html>"},
        "https://xworkmate.com/robots.txt": {
            "status": 200,
            "headers": txt_headers,
            "body": _build_robots(["https://xworkmate.com/sitemap.xml"]),
        },
        "https://xworkmate.com/sitemap.xml": {"status": 200, "headers": xml_headers, "body": sm_xml},
    }


def _to_probe_map(raw: Dict[str, Dict[str, object]]) -> Dict[str, audit_edge_seo.ProbeResponse]:
    return {
        url: audit_edge_seo.ProbeResponse(
            url=url,
            status=entry["status"],  # type: ignore[arg-type]
            headers={str(k): str(v) for k, v in entry["headers"].items()},  # type: ignore[union-attr]
            body=str(entry["body"]),
        )
        for url, entry in raw.items()
    }


class EdgeSeoPolicyTests(unittest.TestCase):
    def test_canonical_policy_loads_and_matches_pyyaml(self) -> None:
        policy = audit_edge_seo.load_policy(POLICY_PATH)
        self.assertEqual(policy["mode"], "analyze-only")
        self.assertIs(policy["readOnly"], True)

        domains = [d["domain"] for d in policy["domains"]]
        self.assertEqual(
            domains,
            [
                "svc.plus",
                "www.svc.plus",
                "console.svc.plus",
                "xconnect.svc.plus",
                "accounts.svc.plus",
                "xworktech.com",
                "xworkmate.com",
            ],
        )
        self.assertEqual(
            policy["defaults"]["required_anthropic_disallow_uas"],
            ["ClaudeBot", "Claude-SearchBot", "Claude-User", "Claude-Agent"],
        )
        by_domain = {d["domain"]: d for d in policy["domains"]}
        self.assertIs(by_domain["console.svc.plus"]["check_protected_ua_root_allow"], False)
        for pub in ("svc.plus", "www.svc.plus", "xconnect.svc.plus", "xworktech.com", "xworkmate.com"):
            self.assertIs(by_domain[pub]["check_protected_ua_root_allow"], True)

        try:
            import yaml  # type: ignore[import-not-found]
        except ModuleNotFoundError:
            return
        pyyaml_data = yaml.safe_load(POLICY_PATH.read_text(encoding="utf-8"))
        self.assertEqual(policy, pyyaml_data)

    def test_duplicate_yaml_key_is_rejected(self) -> None:
        bad_yaml = """\
schemaVersion: "1.0.0"
schemaVersion: "2.0.0"
"""
        with self.assertRaisesRegex(ValueError, "Duplicate YAML key"):
            audit_edge_seo.parse_simple_yaml(bad_yaml)

    def test_duplicate_nested_list_mapping_key_is_rejected(self) -> None:
        bad_yaml = """\
domains:
  - domain: "svc.plus"
    domain: "www.svc.plus"
"""
        with self.assertRaisesRegex(ValueError, "Duplicate YAML key"):
            audit_edge_seo.parse_simple_yaml(bad_yaml)

    def test_all_seven_domains_pass_clean_fixture(self) -> None:
        policy = audit_edge_seo.load_policy(POLICY_PATH)
        fixture = _to_probe_map(_make_clean_fixture())
        report = audit_edge_seo.audit_policy(policy, offline_responses=fixture)
        self.assertEqual(report["overallStatus"], "PASS")
        self.assertEqual(report["summary"]["domainsAudited"], 7)
        self.assertEqual(report["summary"]["passed"], 7)
        self.assertEqual(report["summary"]["failed"], 0)
        self.assertEqual(report["summary"]["warned"], 0)

        md = audit_edge_seo.render_markdown_report(report)
        for domain in (
            "svc.plus",
            "www.svc.plus",
            "console.svc.plus",
            "xconnect.svc.plus",
            "accounts.svc.plus",
            "xworktech.com",
            "xworkmate.com",
        ):
            self.assertIn(f"`{domain}`", md)
        self.assertIn("Strictly read-only audit", md)

    def test_flags_missing_single_anthropic_ua(self) -> None:
        policy = audit_edge_seo.load_policy(POLICY_PATH)
        raw = _make_clean_fixture()
        raw["https://www.svc.plus/robots.txt"]["body"] = _build_robots(
            ["https://www.svc.plus/sitemap.xml"],
            anthropic_block=(
                "User-agent: ClaudeBot\n"
                "User-agent: Claude-SearchBot\n"
                "User-agent: Claude-User\n"
                "Disallow: /*\n"
            ),
        )
        report = audit_edge_seo.audit_policy(
            policy, offline_responses=_to_probe_map(raw), domain_filter=["www.svc.plus"]
        )
        self.assertEqual(report["overallStatus"], "FAIL")
        self.assertEqual(report["summary"]["anthropicUaGaps"], 1)
        dom = report["domains"][0]
        self.assertEqual(dom["missing_explicit_anthropic_uas"], ["Claude-Agent"])

    def test_flags_wildcard_only_disallow_on_internal_host(self) -> None:
        policy = audit_edge_seo.load_policy(POLICY_PATH)
        raw = _make_clean_fixture()
        raw["https://accounts.svc.plus/robots.txt"]["body"] = "User-agent: *\nDisallow: /\n"
        report = audit_edge_seo.audit_policy(
            policy,
            offline_responses=_to_probe_map(raw),
            domain_filter=["accounts.svc.plus"],
        )
        self.assertEqual(report["overallStatus"], "FAIL")
        dom = report["domains"][0]
        self.assertEqual(
            dom["wildcard_only_anthropic_uas"],
            ["ClaudeBot", "Claude-SearchBot", "Claude-User", "Claude-Agent"],
        )

    def test_rfc9309_equal_length_allow_overrides_disallow(self) -> None:
        parsed = audit_edge_seo.parse_robots_txt(
            "User-agent: ClaudeBot\nDisallow: /\nAllow: /\n",
            [],
        )
        self.assertFalse(audit_edge_seo.is_agent_explicitly_disallowed("ClaudeBot", parsed))

    def test_flags_cloudflare_managed_robots_and_content_signal_and_protected_ua(self) -> None:
        policy = audit_edge_seo.load_policy(POLICY_PATH)
        raw = _make_clean_fixture()
        raw["https://xworktech.com/robots.txt"]["headers"] = {
            "Content-Type": "text/plain; charset=utf-8"
        }
        raw["https://xworktech.com/robots.txt"]["body"] = (
            "# As a condition of accessing this website...\n"
            + FULL_ANTHROPIC_BLOCK
            + "\nUser-agent: Googlebot\nDisallow: /\n"
            + "\nSitemap: https://xworktech.com/sitemap.xml\n"
            + "Sitemap: https://xworktech.com/docs/sitemap.xml\n"
        )
        report = audit_edge_seo.audit_policy(
            policy, offline_responses=_to_probe_map(raw), domain_filter=["xworktech.com"]
        )
        codes = {f["code"] for f in report["domains"][0]["findings"]}
        self.assertIn("ROBOTS_CLOUDFLARE_MANAGED", codes)
        self.assertIn("PROTECTED_UA_DISALLOWED", codes)
        self.assertIn("CONTENT_SIGNAL_MISSING", codes)

    def test_flags_sitemap_308_404_500_and_301_and_invalid_xml(self) -> None:
        policy = audit_edge_seo.load_policy(POLICY_PATH)
        raw = _make_clean_fixture()
        raw["https://svc.plus/"]["status"] = 308
        raw["https://www.svc.plus/sitemap.xml"]["status"] = 308
        raw["https://xconnect.svc.plus/sitemap.xml"]["status"] = 404
        raw["https://console.svc.plus/blogs/sitemap.xml"]["status"] = 500
        raw["https://xworkmate.com/sitemap.xml"] = {
            "status": 301,
            "headers": {"Location": "https://www.xworkmate.com/sitemap.xml"},
            "body": "",
        }
        raw["https://xworktech.com/sitemap.xml"]["body"] = "<html>not xml</html>"

        report = audit_edge_seo.audit_policy(policy, offline_responses=_to_probe_map(raw))
        self.assertEqual(report["overallStatus"], "FAIL")
        self.assertEqual(report["summary"]["forbiddenStatusHits"], 4)

        by_domain = {d["domain"]: {f["code"] for f in d["findings"]} for d in report["domains"]}
        self.assertIn("FORBIDDEN_STATUS", by_domain["svc.plus"])
        self.assertIn("FORBIDDEN_STATUS", by_domain["www.svc.plus"])
        self.assertIn("FORBIDDEN_STATUS", by_domain["xconnect.svc.plus"])
        self.assertIn("FORBIDDEN_STATUS", by_domain["console.svc.plus"])
        self.assertIn("SITEMAP_REDIRECT", by_domain["xworkmate.com"])
        self.assertIn("SITEMAP_INVALID_BODY", by_domain["xworktech.com"])

    def test_cli_end_to_end_outputs_and_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            fixture_path = tmp_dir / "fixture.json"
            md_path = tmp_dir / "report.md"
            json_path = tmp_dir / "report.json"

            raw = _make_clean_fixture()
            raw["https://xconnect.svc.plus/sitemap.xml"]["status"] = 308
            fixture_path.write_text(json.dumps({"responses": raw}), encoding="utf-8")

            proc_fail = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_PATH),
                    "--policy",
                    str(POLICY_PATH),
                    "--offline-fixture",
                    str(fixture_path),
                    "--output",
                    str(md_path),
                    "--json-output",
                    str(json_path),
                    "--fail-on",
                    "fail",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_fail.returncode, 1, proc_fail.stderr)
            self.assertTrue(md_path.is_file())
            self.assertIn("FORBIDDEN_STATUS", md_path.read_text(encoding="utf-8"))
            parsed_json = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(parsed_json["overallStatus"], "FAIL")

            proc_never = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_PATH),
                    "--policy",
                    str(POLICY_PATH),
                    "--offline-fixture",
                    str(fixture_path),
                    "--fail-on",
                    "never",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_never.returncode, 0, proc_never.stderr)
            self.assertIn("# Edge / SEO / AI-Bot Governance Audit Report", proc_never.stdout)

            bad_policy = tmp_dir / "bad.yaml"
            bad_policy.write_text("schemaVersion: 1\nschemaVersion: 2\n", encoding="utf-8")
            proc_bad = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "--policy", str(bad_policy)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_bad.returncode, 2)
            self.assertIn("Duplicate YAML key", proc_bad.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
