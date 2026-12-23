#!/usr/bin/env python3
"""Unit tests for render_surface_audit.py, surface-audit.yaml, and reusable-surface-audit.yml."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "static-analysis" / "scripts"
RENDER_SCRIPT = SCRIPTS_DIR / "render_surface_audit.py"
UPSERT_SCRIPT = SCRIPTS_DIR / "upsert_weekly_issue.sh"
CONFIG_FILE = REPO_ROOT / "static-analysis" / "templates" / "configs" / "surface-audit.yaml"
REUSABLE_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "reusable-surface-audit.yml"
CALLER_TEMPLATE = REPO_ROOT / "static-analysis" / "templates" / "workflows" / "weekly-surface-audit.yml"

sys.path.insert(0, str(SCRIPTS_DIR))
import render_surface_audit as rsa  # noqa: E402


def _make_schema_1_0_inventory() -> dict:
    return {
        "schemaVersion": "1.0.0",
        "generatedFromRefs": {
            "portal": {"ref": "origin/main", "commit": "e6b61a33e0a463e5793e", "sourceType": "git_ref"},
            "accounts": {"ref": "origin/main", "commit": "247736c8692306b469d9", "sourceType": "git_ref"},
            "billing-service": {"ref": "origin/main", "commit": "33c98e540e120babee9a", "sourceType": "git_ref"},
            "gitops": {"ref": "origin/main", "commit": "7807583457c3282c2447", "sourceType": "git_ref"},
        },
        "summary": {
            "total": 10,
            "missingSources": [],
            "nonMainSources": [],
            "boundaryDrifts": [
                {
                    "type": "portal_bff_missing_in_frontend_router",
                    "boundary": "auth",
                    "prefix": "/api/auth/password/forgot",
                    "expectedIn": "frontend-router:src/routes.ts",
                    "declaredIn": "portal:src/app/api/auth/password/forgot/route.ts",
                },
                {
                    "type": "ssr_prefix_missing_in_gitops_topology",
                    "boundary": "console",
                    "prefix": "/referrals*",
                    "environment": "prod",
                    "mode": "hybrid",
                    "expectedIn": "gitops:topology/prod/hybrid/runtime-topology.yaml",
                    "declaredIn": "portal:config/cloudflare-boundaries.json",
                },
            ],
        },
        "entries": [
            {
                "id": "portal:PAGE:/",
                "repo": "portal",
                "kind": "frontend_page",
                "method": "PAGE",
                "path": "/",
                "sourceFile": "src/app/page.tsx",
                "surfaceLayer": "Frontend SSR",
                "ssrBoundary": "public",
                "authMode": "public",
                "coreV1Group": "Out-of-Scope/Static",
                "disposition": "keep_edge_or_static",
                "coreV1Target": None,
                "notes": "",
            },
            {
                "id": "portal:PAGE:/panel",
                "repo": "portal",
                "kind": "frontend_page",
                "method": "PAGE",
                "path": "/panel",
                "sourceFile": "src/app/panel/page.tsx",
                "surfaceLayer": "Frontend SSR",
                "ssrBoundary": "console",
                "authMode": "cookie_csrf_bff",
                "coreV1Group": "Out-of-Scope/Static",
                "disposition": "keep_edge_or_static",
                "coreV1Target": None,
                "notes": "",
            },
            {
                "id": "portal:GET:/api/account/me",
                "repo": "portal",
                "kind": "bff_api",
                "method": "GET",
                "path": "/api/account/me",
                "sourceFile": "src/app/api/account/me/route.ts",
                "surfaceLayer": "Browser/BFF /api/*",
                "ssrBoundary": "console",
                "authMode": "cookie_csrf_bff",
                "coreV1Group": "Identity & Tenant",
                "disposition": "keep_bff_facade",
                "coreV1Target": "GET /v1/principal",
                "notes": "",
            },
            {
                "id": "portal:POST:/api/account/me",
                "repo": "portal",
                "kind": "bff_api",
                "method": "POST",
                "path": "/api/account/me",
                "sourceFile": "src/app/api/account/me/route.ts",
                "surfaceLayer": "Browser/BFF /api/*",
                "ssrBoundary": "console",
                "authMode": "cookie_csrf_bff",
                "coreV1Group": "Identity & Tenant",
                "disposition": "keep_bff_facade",
                "coreV1Target": "GET /v1/principal",
                "notes": "",
            },
            {
                "id": "accounts:GET:/.well-known/jwks.json",
                "repo": "accounts",
                "kind": "backend_api",
                "method": "GET",
                "path": "/.well-known/jwks.json",
                "sourceFile": "api/api.go:397",
                "surfaceLayer": "Client/Product /v1/*",
                "ssrBoundary": "none",
                "authMode": "public",
                "coreV1Group": "Identity & Tenant",
                "disposition": "converge_to_core_v1",
                "coreV1Target": "GET /.well-known/jwks.json",
                "notes": "",
            },
            {
                "id": "accounts:GET:/v1/catalog/capabilities",
                "repo": "accounts",
                "kind": "backend_api",
                "method": "GET",
                "path": "/v1/catalog/capabilities",
                "sourceFile": "api/catalog.go:22",
                "surfaceLayer": "Client/Product /v1/*",
                "ssrBoundary": "none",
                "authMode": "oidc_jwt",
                "coreV1Group": "Catalog",
                "disposition": "converge_to_core_v1",
                "coreV1Target": "GET /v1/catalog/capabilities",
                "notes": "",
            },
            {
                "id": "billing-service:POST:/v1/internal/usage/events",
                "repo": "billing-service",
                "kind": "backend_api",
                "method": "POST",
                "path": "/v1/internal/usage/events",
                "sourceFile": "internal/http/usage.go:40",
                "surfaceLayer": "Internal S2S /v1/internal/*",
                "ssrBoundary": "none",
                "authMode": "service_token",
                "coreV1Group": "Usage & Audit",
                "disposition": "converge_to_core_v1",
                "coreV1Target": "POST /v1/internal/usage/events",
                "notes": "",
            },
            {
                "id": "billing-service:GET:/v1/tenants/:tid/entitlements",
                "repo": "billing-service",
                "kind": "backend_api",
                "method": "GET",
                "path": "/v1/tenants/:tid/entitlements",
                "sourceFile": "internal/http/entitlements.go:18",
                "surfaceLayer": "Client/Product /v1/*",
                "ssrBoundary": "none",
                "authMode": "oidc_jwt",
                "coreV1Group": "Provisioning & Entitlements",
                "disposition": "converge_to_core_v1",
                "coreV1Target": "GET /v1/tenants/{tid}/entitlements",
                "notes": "",
            },
            {
                "id": "accounts:POST:/api/billing/stripe/webhook",
                "repo": "accounts",
                "kind": "backend_api",
                "method": "POST",
                "path": "/api/billing/stripe/webhook",
                "sourceFile": "api/api.go:697",
                "surfaceLayer": "Client/Product /v1/*",
                "ssrBoundary": "none",
                "authMode": "scoped_token",
                "coreV1Group": "Legacy Cutover",
                "disposition": "legacy_cutover_retire",
                "coreV1Target": None,
                "notes": "handler:h.stripeWebhook",
            },
            {
                "id": "portal:GET:/.well-known/mcp/server-card.json",
                "repo": "portal",
                "kind": "protocol_route",
                "method": "GET",
                "path": "/.well-known/mcp/server-card.json",
                "sourceFile": "src/app/.well-known/mcp/server-card.json/route.ts",
                "surfaceLayer": "Edge/Router",
                "ssrBoundary": "public",
                "authMode": "public",
                "coreV1Group": "Out-of-Scope/Static",
                "disposition": "keep_edge_or_static",
                "coreV1Target": None,
                "notes": "",
            },
        ],
    }


def _make_schema_1_1_extended_inventory() -> dict:
    inv = _make_schema_1_0_inventory()
    inv["schemaVersion"] = "1.1.0"
    inv["generatedFromRefs"]["fluxgate"] = {
        "ref": "origin/main",
        "commit": "99887766554433221100",
        "sourceType": "git_ref",
    }
    inv["generatedFromRefs"]["xconnect-controller"] = {
        "ref": "feat/temp-branch",
        "commit": "abcdef0123456789abcd",
        "sourceType": "working_tree",
    }
    inv["summary"]["missingSources"] = [{"repo": "observability", "reason": "directory_not_found"}]
    inv["summary"]["missingExtendedSources"] = ["marketing-email-service", "xconnect-app"]
    inv["summary"]["nonMainSources"] = [
        {"repo": "xconnect-controller", "ref": "feat/temp-branch", "reason": "not on main"}
    ]
    inv["entries"].extend(
        [
            {
                "id": "accounts:POST:/api/billing/apple/notifications",
                "repo": "accounts",
                "kind": "webhook_callback",
                "extendedCategory": "webhook_async_event",
                "method": "POST",
                "path": "/api/billing/apple/notifications",
                "sourceFile": "api/iap.go:42",
                "surfaceLayer": "Client/Product /v1/*",
                "ssrBoundary": "none",
                "authMode": "scoped_token",
                "coreV1Group": "Product-Owned",
                "disposition": "keep_product_owned",
                "coreV1Target": None,
                "notes": "apple_iap_jws_signature; idempotent_replay",
            },
            {
                "id": "gitops:EVENT:/workflows/content-sync.yml#repository_dispatch:content-updated",
                "repo": "gitops",
                "kind": "workflow_dispatch",
                "extendedCategory": "webhook_async_event",
                "method": "EVENT",
                "path": "/workflows/content-sync.yml#repository_dispatch:content-updated",
                "sourceFile": ".github/workflows/content-sync.yml",
                "surfaceLayer": "Edge/Router",
                "ssrBoundary": "none",
                "authMode": "service_token",
                "coreV1Group": "Out-of-Scope/Static",
                "disposition": "keep_edge_or_static",
                "coreV1Target": None,
                "notes": "repository_dispatch:content-updated",
            },
            {
                "id": "fluxgate:ROUTE:/api/*",
                "repo": "fluxgate",
                "kind": "edge_route",
                "extendedCategory": "independent_service_api",
                "method": "ROUTE",
                "path": "/api/*",
                "sourceFile": "src/router.rs:88",
                "surfaceLayer": "Edge/Router",
                "ssrBoundary": "none",
                "authMode": "public",
                "coreV1Group": "Out-of-Scope/Static",
                "disposition": "keep_edge_or_static",
                "coreV1Target": None,
                "notes": "pingora_upstream:portal_bff",
            },
            {
                "id": "xconnect-controller:POST:/v1/nodes/heartbeat",
                "repo": "xconnect-controller",
                "kind": "backend_api",
                "extendedCategory": "independent_service_api",
                "method": "POST",
                "path": "/v1/nodes/heartbeat",
                "sourceFile": "internal/api/heartbeat.go:31",
                "surfaceLayer": "Client/Product /v1/*",
                "ssrBoundary": "none",
                "authMode": "service_token",
                "coreV1Group": "Product-Owned",
                "disposition": "keep_product_owned",
                "coreV1Target": None,
                "notes": "overlay_heartbeat",
            },
            {
                "id": "portal:MCP:tools/call:get_account_summary",
                "repo": "portal",
                "kind": "mcp_tool",
                "extendedCategory": "non_http_surface",
                "method": "MCP",
                "path": "tools/call:get_account_summary",
                "sourceFile": "mcp/tools/account.ts:15",
                "surfaceLayer": "Non-HTTP/MCP",
                "ssrBoundary": "none",
                "authMode": "oidc_jwt",
                "coreV1Group": "Product-Owned",
                "disposition": "keep_product_owned",
                "coreV1Target": None,
                "notes": "mcp_tool_schema",
            },
            {
                "id": "xconnect-one:DEEPLINK:xconnect://connect",
                "repo": "xconnect-one",
                "kind": "client_protocol",
                "extendedCategory": "non_http_surface",
                "method": "DEEPLINK",
                "path": "xconnect://connect",
                "sourceFile": "macos/Info.plist",
                "surfaceLayer": "Non-HTTP/Client",
                "ssrBoundary": "none",
                "authMode": "public",
                "coreV1Group": "Product-Owned",
                "disposition": "keep_product_owned",
                "coreV1Target": None,
                "notes": "url_scheme_deeplink",
            },
            {
                "id": ".github:AUDIT_QUERY:pg-unused-objects.sql",
                "repo": ".github",
                "kind": "db_contract",
                "extendedCategory": "non_http_surface",
                "method": "AUDIT_QUERY",
                "path": "static-analysis/templates/sql/pg-unused-objects.sql",
                "sourceFile": "static-analysis/templates/sql/pg-unused-objects.sql",
                "surfaceLayer": "Non-HTTP/DB",
                "ssrBoundary": "none",
                "authMode": "service_token",
                "coreV1Group": "Out-of-Scope/Static",
                "disposition": "observability_probe",
                "coreV1Target": None,
                "notes": "readonly_pg_stat_audit; dsn=postgres://user:secret@replica:5432/db",
            },
        ]
    )
    return inv


class TestRenderSurfaceAudit(unittest.TestCase):
    def test_schema_1_0_core_tables_and_baseline_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            inv_path = td / "inv.json"
            out_md = td / "report.md"
            out_base = td / "baseline.json"
            inv_path.write_text(json.dumps(_make_schema_1_0_inventory()), encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(RENDER_SCRIPT),
                    "--inventory-json", str(inv_path),
                    "--config", str(CONFIG_FILE),
                    "--week", "2026-W52",
                    "--run-url", "https://github.com/shipyard-kit/.github/actions/runs/77",
                    "--output", str(out_md),
                    "--output-baseline-json", str(out_base),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            report = out_md.read_text(encoding="utf-8")
            baseline = json.loads(out_base.read_text(encoding="utf-8"))

            # Verify all 8 top-level headings covering 5 core tables + extended 3 categories + provenance
            for heading in (
                "## 1. 周度趋势与基线对比（Week-over-Week Diff）",
                "## 2. 全量盘点总览（表 1：Kind × Repo）",
                "## 3. 前端页面与 BFF API 的 SSR 边界分布（表 2）",
                "## 4. 后端 API 仓库 × 处置结论矩阵（表 3）",
                "## 5. `converge_to_core_v1` 按 Core API v1 四大契约域拆解（表 4）",
                "## 6. 全局维度分布与跨仓库边界漂移（表 5 + Boundary Drifts）",
                "## 7. 三类扩展接口表面盘点（Extended Interface Surfaces）",
                "## 8. 源仓库完整性与扫描告警（Source Provenance）",
            ):
                self.assertIn(heading, report)

            # Table 1 unique paths check: portal bff_api has 2 entries sharing 1 path (/api/account/me)
            self.assertIn("| `bff_api` | `portal` | 2 | 1 |", report)
            # Table 2 SSR boundaries
            for b in ("console", "public", "auth", "workspace", "content", "none"):
                self.assertIn(f"| `{b}` |", report)
            # Table 4 all 4 Core API v1 contract groups
            for g in ("Identity & Tenant", "Provisioning & Entitlements", "Usage & Audit", "Catalog"):
                self.assertIn(f"| {g} |", report)
            # Boundary drifts
            self.assertIn("portal_bff_missing_in_frontend_router", report)
            self.assertIn("ssr_prefix_missing_in_gitops_topology", report)
            # Schema 1.0.0 graceful heuristic fallback for Stripe webhook & MCP
            self.assertIn("/api/billing/stripe/webhook", report)
            self.assertIn("schema 1.0.0 heuristic", report)
            # Baseline metrics check
            self.assertEqual(baseline["metrics"]["total_entries"], 10)
            self.assertEqual(baseline["metrics"]["unique_paths"], 9)
            self.assertEqual(baseline["metrics"]["converge_to_core_v1"], 4)
            self.assertEqual(baseline["metrics"]["boundary_drifts"], 2)
            self.assertEqual(len(baseline["boundary_drift_fingerprints"]), 2)
            self.assertEqual(len(baseline["legacy_endpoint_fingerprints"]), 1)

    def test_schema_1_1_extended_categories_wow_diff_and_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            inv_path = td / "inv-ext.json"
            prev_path = td / "prev-baseline.json"
            out_md = td / "report.md"
            out_base = td / "baseline.json"

            inv_path.write_text(json.dumps(_make_schema_1_1_extended_inventory()), encoding="utf-8")
            prev_baseline = {
                "schema_version": "surface-audit-v1",
                "week": "2026-W51",
                "metrics": {
                    "total_entries": 12,
                    "unique_paths": 11,
                    "converge_to_core_v1": 3,
                    "legacy_cutover_retire": 2,
                    "boundary_drifts": 2,
                    "ext_webhook_async": 1,
                    "ext_independent_services": 0,
                    "ext_non_http": 1,
                },
                "boundary_drift_fingerprints": [
                    "portal_bff_missing_in_frontend_router|auth|/api/auth/password/forgot|global|all",
                    "ssr_prefix_missing_in_gitops_topology|workspace|/old-fixed*|prod|hybrid",
                ],
                "legacy_endpoint_fingerprints": [
                    "accounts:POST:/api/billing/stripe/webhook",
                    "accounts:GET:/api/legacy/removed-endpoint",
                ],
            }
            prev_path.write_text(json.dumps(prev_baseline), encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(RENDER_SCRIPT),
                    "--inventory-json", str(inv_path),
                    "--prev-baseline-json", str(prev_path),
                    "--config", str(CONFIG_FILE),
                    "--week", "2026-W52",
                    "--output", str(out_md),
                    "--output-baseline-json", str(out_base),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            report = out_md.read_text(encoding="utf-8")
            baseline = json.loads(out_base.read_text(encoding="utf-8"))

            # WoW diff assertions
            self.assertIn("对比上周基线: `2026-W51`", report)
            self.assertIn("新增边界漂移 (+1)", report)
            self.assertIn("消除边界漂移 (-1)", report)
            self.assertIn("ssr_prefix_missing_in_gitops_topology|workspace|/old-fixed*|prod|hybrid", report)
            self.assertIn("消除 Legacy Cutover 接口 (-1)", report)
            self.assertIn("accounts:GET:/api/legacy/removed-endpoint", report)

            # Extended 3 categories explicit discovery assertions
            self.assertIn("显式扫描发现 **2** 项", report)
            self.assertIn("/api/billing/apple/notifications", report)
            self.assertIn("repository_dispatch:content-updated", report)
            self.assertIn("| `fluxgate` | `cloud-neutral-infra/fluxgate` | Rust + Pingora | `scanned` | 1 | 1 |", report)
            self.assertIn("| `xconnect-controller` | `shipyard-kit/xconnect-controller` | Go | `scanned` | 1 | 1 |", report)
            self.assertIn("| `marketing-email-service` | `shipyard-kit/marketing-email-service` | Go | `not_scanned (missingExtendedSources)` |", report)
            self.assertIn("`explicit (mcp_tool)`", report)
            self.assertIn("`explicit (client_protocol)`", report)
            self.assertIn("`explicit (db_contract)`", report)
            self.assertIn("tools/call:get_account_summary", report)
            self.assertIn("xconnect://connect", report)
            self.assertIn("pg-unused-objects.sql", report)

            # Redaction of accidental DSN in notes
            self.assertNotIn("user:secret@replica", report)
            self.assertIn("<redacted", report)

            # Provenance warnings
            self.assertIn("缺失源仓 (1): `observability`", report)
            self.assertIn("非主干分支源仓 (1): `xconnect-controller` (feat/temp-branch)", report)
            self.assertIn("`missingExtendedSources` (2 可选扩展仓未检出)", report)

            self.assertEqual(baseline["metrics"]["ext_webhook_async"], 2)
            self.assertEqual(baseline["metrics"]["ext_independent_services"], 2)
            self.assertEqual(baseline["metrics"]["ext_non_http"], 3)
            self.assertEqual(baseline["metrics"]["missing_sources"], 1)
            self.assertEqual(baseline["metrics"]["missing_extended_sources"], 2)
            self.assertEqual(baseline["metrics"]["non_main_sources"], 1)

    def test_upsert_issue_compatibility_with_surface_audit_label(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            inv_path = td / "inv.json"
            out_md = td / "report.md"
            out_base = td / "baseline.json"
            inv_path.write_text(json.dumps(_make_schema_1_0_inventory()), encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(RENDER_SCRIPT),
                    "--inventory-json", str(inv_path),
                    "--week", "2026-W52",
                    "--output", str(out_md),
                    "--output-baseline-json", str(out_base),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)

            dry = subprocess.run(
                [
                    "bash",
                    str(UPSERT_SCRIPT),
                    "--repo", "shipyard-kit/.github",
                    "--week", "2026-W52",
                    "--label", "surface-audit",
                    "--title-prefix", "周度全量接口表面盘点与收敛审计",
                    "--mode", "rolling",
                    "--baseline-json", str(out_base),
                    "--body-file", str(out_md),
                    "--dry-run",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(dry.returncode, 0, msg=dry.stderr)
            self.assertIn("label: surface-audit", dry.stdout)
            self.assertIn("[shipyard-kit/.github] [rolling-audit]", dry.stdout)

    def test_reusable_surface_workflow_guardrails_and_sha_pins(self) -> None:
        import yaml

        raw = REUSABLE_WORKFLOW.read_text(encoding="utf-8")
        doc = yaml.safe_load(raw)
        self.assertIsInstance(doc, dict)
        on_section = doc.get("on") or doc.get(True)
        self.assertIn("workflow_call", on_section)

        wc = on_section["workflow_call"]
        inputs = wc["inputs"]
        for req in (
            "repo_label",
            "tooling_ref",
            "portal_ref",
            "target_ref",
            "include_extended_repos",
            "upsert_issue",
            "issue_label",
            "report_week",
        ):
            self.assertIn(req, inputs)
        self.assertIs(inputs["upsert_issue"]["default"], False)
        self.assertEqual(inputs["issue_label"]["default"], "surface-audit")
        self.assertIn("cross_repo_read_token", wc["secrets"])

        # Strict analyze-only / read-only permissions (no top-level permissions, audit pinned to contents: read)
        self.assertIsNone(doc.get("permissions"))
        self.assertEqual(doc["jobs"]["audit"]["permissions"], {"contents": "read"})
        self.assertNotIn("git push", raw)
        self.assertNotIn("git commit", raw)
        self.assertNotIn("--fix", raw)
        self.assertNotIn("--write", raw)
        self.assertNotIn("--auto-fix", raw)

        # Every `uses:` action must be 40-hex commit-SHA pinned
        uses_refs = re.findall(r"^\s*uses:\s*(\S+)", raw, flags=re.MULTILINE)
        self.assertGreaterEqual(len(uses_refs), 10)
        for ref in uses_refs:
            self.assertRegex(ref, r"@[0-9a-f]{40}$", f"Unpinned action ref: {ref}")

        # Caller template check
        caller_raw = CALLER_TEMPLATE.read_text(encoding="utf-8")
        caller_doc = yaml.safe_load(caller_raw)
        self.assertEqual(caller_doc["permissions"], {"contents": "read"})
        self.assertEqual(
            caller_doc["jobs"]["audit"]["uses"],
            "shipyard-kit/.github/.github/workflows/reusable-surface-audit.yml@main",
        )
        self.assertIs(caller_doc["jobs"]["audit"]["with"]["upsert_issue"], False)
        self.assertEqual(caller_doc["jobs"]["audit"]["with"]["issue_label"], "surface-audit")


if __name__ == "__main__":
    unittest.main()
