#!/usr/bin/env python3
"""Unit tests for render_weekly_report.py, upsert_weekly_issue.sh, and reusable-static-audit.yml."""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "static-analysis" / "scripts"
RENDER_SCRIPT = SCRIPTS_DIR / "render_weekly_report.py"
UPSERT_SCRIPT = SCRIPTS_DIR / "upsert_weekly_issue.sh"
WORKFLOW_FILE = REPO_ROOT / ".github" / "workflows" / "reusable-static-audit.yml"

sys.path.insert(0, str(SCRIPTS_DIR))
import render_weekly_report as rwr  # noqa: E402

EXPECTED_HEADINGS = [
    "## 1. 指标趋势（对比上周基线）",
    "## 2. 本周可立刻删除 Top 10（死代码 / 孤儿文件 / 僵尸依赖）",
    "## 3. 重构热点 Top 10（近 90 天 Churn × 复杂度 / 重复度）",
    "## 4. 历史遗留债 / 架构违规 Top 10（Opengrep / depcruise / KubeLinter）",
    "## 5. 数据库健康快照（仅含 DB 巡检仓展示，脱敏聚合）",
    "## 6. 未运行 / 失败项与排查链接",
]


class TestRenderWeeklyReport(unittest.TestCase):
    def test_hotspot_formula_exact(self) -> None:
        # score = log2(1 + commits_90d) * (1 + cognitive_complexity/20 + duplicated_lines/50)
        got = rwr.compute_hotspot_score(7, 40, 25)
        expected = math.log2(1 + 7) * (1 + 40 / 20 + 25 / 50)
        self.assertAlmostEqual(got, expected, places=9)
        self.assertAlmostEqual(got, 3.0 * 3.5, places=9)
        self.assertAlmostEqual(rwr.compute_hotspot_score(0, 100, 100), 0.0, places=9)

    def test_exact_six_headings_and_all_green_section_six(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            status = {
                "tools": {
                    t: {"status": "ok", "reason": "", "link": ""}
                    for t in rwr.ALL_TRACKED_TOOLS
                }
            }
            status_path = td / "status.json"
            status_path.write_text(json.dumps(status), encoding="utf-8")
            out_md = td / "report.md"
            out_base = td / "baseline.json"

            proc = subprocess.run(
                [
                    sys.executable,
                    str(RENDER_SCRIPT),
                    "--repo", "shipyard-kit/portal",
                    "--sha", "abcdef1234567890",
                    "--branch", "main",
                    "--week", "2026-W52",
                    "--run-url", "https://github.com/shipyard-kit/portal/actions/runs/42",
                    "--elapsed", "1m 15s",
                    "--status-json", str(status_path),
                    "--output", str(out_md),
                    "--output-baseline-json", str(out_base),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            report = out_md.read_text(encoding="utf-8")
            self.assertIn("# 周度静态分析与技术债巡检 — shipyard-kit/portal (2026-W52)", report)
            self.assertIn(
                "knip: ok | deadcode: ok | golangci-lint: ok | jscpd: ok | depcruise: ok | opengrep: ok | sqlfluff: ok | kubelinter: ok | db-readonly: ok",
                report,
            )
            self.assertIn("新增 +0 / 消除 -0 项；可直接删除候选 0 项；建议重构热点 0 个。", report)

            h2_lines = [ln for ln in report.splitlines() if ln.startswith("## ")]
            self.assertEqual(h2_lines, EXPECTED_HEADINGS)

            sec6 = report.split(EXPECTED_HEADINGS[5], 1)[1].strip()
            self.assertEqual(sec6, "无")

            baseline = json.loads(out_base.read_text(encoding="utf-8"))
            self.assertEqual(baseline["repo"], "shipyard-kit/portal")
            self.assertEqual(baseline["week"], "2026-W52")
            self.assertIn("metrics", baseline)
            self.assertIn("findings_fingerprints", baseline)

    def test_top10_capping_and_baseline_delta_and_skipped_failed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            # 12 knip orphan files + 3 unused deps -> capped at 10 rows in Section 2
            knip = {
                "files": [f"src/orphan_{i:02d}.ts" for i in range(12)],
                "issues": [
                    {
                        "file": "package.json",
                        "dependencies": [{"name": f"zombie-{i}"} for i in range(3)],
                    }
                ],
            }
            # 12 opengrep findings -> capped at 10 rows in Section 4
            opengrep = {
                "results": [
                    {
                        "check_id": f"rule-{i:02d}",
                        "path": f"src/file_{i:02d}.ts",
                        "start": {"line": i + 1},
                        "extra": {"severity": "ERROR" if i < 2 else "WARNING", "message": f"legacy hit {i}"},
                    }
                    for i in range(12)
                ]
            }
            # Previous baseline contains 1 retained + 2 eliminated findings
            prev_baseline = {
                "week": "2026-W51",
                "sha": "1111111222222",
                "metrics": {
                    "knip_orphan_files": 10,
                    "opengrep_findings": 3,
                    "deletable_candidates": 10,
                    "refactor_hotspots": 1,
                },
                "findings_fingerprints": [
                    "knip:orphan-file:src/orphan_00.ts",
                    "knip:orphan-file:src/removed_old.ts",
                    "opengrep:old-rule:src/fixed.ts:9",
                ],
            }
            status = {
                "tools": {
                    "knip": {"status": "ok", "reason": "", "link": ""},
                    "opengrep": {"status": "ok", "reason": "", "link": ""},
                    "golangci-lint": {
                        "status": "failed",
                        "reason": "timeout downloading binary",
                        "link": "https://example.com/runs/99#golangci",
                    },
                    "deadcode": {"status": "skipped (n/a)", "reason": "go.mod not found", "link": ""},
                }
            }
            knip_p = td / "knip.json"
            og_p = td / "opengrep.json"
            prev_p = td / "prev.json"
            st_p = td / "status.json"
            out_md = td / "report.md"

            knip_p.write_text(json.dumps(knip), encoding="utf-8")
            og_p.write_text(json.dumps(opengrep), encoding="utf-8")
            prev_p.write_text(json.dumps(prev_baseline), encoding="utf-8")
            st_p.write_text(json.dumps(status), encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(RENDER_SCRIPT),
                    "--repo", "shipyard-kit/portal",
                    "--sha", "2222222333333",
                    "--week", "2026-W52",
                    "--knip", str(knip_p),
                    "--opengrep", str(og_p),
                    "--prev-baseline-json", str(prev_p),
                    "--status-json", str(st_p),
                    "--output", str(out_md),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            report = out_md.read_text(encoding="utf-8")

            # Total current fingerprints = 12 orphan + 3 deps + 12 opengrep = 27
            # Retained = 1, added = 26, removed = 2
            self.assertIn("新增 +26 / 消除 -2 项；可直接删除候选 15 项", report)
            self.assertIn("对比基线: `2026-W51`", report)

            sec2 = report.split(EXPECTED_HEADINGS[1], 1)[1].split(EXPECTED_HEADINGS[2], 1)[0]
            sec2_rows = [ln for ln in sec2.splitlines() if ln.startswith("| ") and not ln.startswith("| # ") and not ln.startswith("| ---:")]
            self.assertEqual(len(sec2_rows), 10)

            sec4 = report.split(EXPECTED_HEADINGS[3], 1)[1].split(EXPECTED_HEADINGS[4], 1)[0]
            sec4_rows = [ln for ln in sec4.splitlines() if ln.startswith("| ") and not ln.startswith("| # ") and not ln.startswith("| ---:")]
            self.assertEqual(len(sec4_rows), 10)

            sec6 = report.split(EXPECTED_HEADINGS[5], 1)[1]
            self.assertIn("golangci-lint", sec6)
            self.assertIn("timeout downloading binary", sec6)
            self.assertIn("https://example.com/runs/99#golangci", sec6)
            self.assertIn("deadcode", sec6)
            self.assertIn("go.mod not found", sec6)

    def test_hotspots_with_real_git_repo_and_top10_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            repo = td / "sample-repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)

            # Create 12 files; file_00 gets 7 commits, others get 1 commit
            for i in range(12):
                p = repo / f"pkg/mod_{i:02d}.go"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(f"package pkg\nfunc F{i}() {{}}\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
            for c in range(6):
                p = repo / "pkg/mod_00.go"
                p.write_text(f"package pkg\n// rev {c}\nfunc F0() {{}}\n", encoding="utf-8")
                subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
                subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", f"rev {c}"], check=True)

            golangci = {
                "Issues": [
                    {
                        "FromLinter": "gocognit",
                        "Text": "cognitive complexity 40 of func `F0` is high (> 20)",
                        "Pos": {"Filename": "pkg/mod_00.go", "Line": 3},
                    }
                ]
            }
            jscpd = {
                "duplicates": [
                    {
                        "lines": 25,
                        "firstFile": {"name": "pkg/mod_00.go"},
                        "secondFile": {"name": "pkg/mod_01.go"},
                    }
                ]
            }
            gc_p = td / "golangci.json"
            js_p = td / "jscpd.json"
            gc_p.write_text(json.dumps(golangci), encoding="utf-8")
            js_p.write_text(json.dumps(jscpd), encoding="utf-8")

            out_md = td / "report.md"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(RENDER_SCRIPT),
                    "--repo", "shipyard-kit/accounts",
                    "--week", "2026-W52",
                    "--git-repo", str(repo),
                    "--golangci", str(gc_p),
                    "--jscpd", str(js_p),
                    "--output", str(out_md),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            report = out_md.read_text(encoding="utf-8")
            sec3 = report.split(EXPECTED_HEADINGS[2], 1)[1].split(EXPECTED_HEADINGS[3], 1)[0]
            sec3_rows = [ln for ln in sec3.splitlines() if ln.startswith("| ") and not ln.startswith("| # ") and not ln.startswith("| ---:")]
            self.assertEqual(len(sec3_rows), 10)
            # mod_00.go: 7 commits, cognitive=40, dup=25 -> score = log2(8)*(1 + 40/20 + 25/50) = 10.50
            self.assertIn("`pkg/mod_00.go` | 7 |", sec3_rows[0])
            self.assertTrue(sec3_rows[0].endswith("| 10.50 |"), msg=sec3_rows[0])

    def test_db_snapshot_filters_and_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            db_json = {
                "stats_reset_at": "2026-10-01T00:00:00Z",
                "stats_reset_days": 45,
                "note": "Check DSN postgres://user:secret@db.internal:5432/app",
                "unused_indexes": [
                    {
                        "schema": "public",
                        "table": "events",
                        "index": "idx_events_old",
                        "size_mb": 32.5,
                        "idx_scan": 0,
                        "is_primary": False,
                        "is_unique": False,
                    },
                    {
                        "schema": "public",
                        "table": "events",
                        "index": "events_pkey",
                        "size_mb": 128.0,
                        "idx_scan": 0,
                        "is_primary": True,
                        "is_unique": True,
                    },
                    {
                        "schema": "public",
                        "table": "events",
                        "index": "idx_small",
                        "size_mb": 4.0,
                        "idx_scan": 0,
                        "is_primary": False,
                        "is_unique": False,
                    },
                    {
                        "schema": "public",
                        "table": "events",
                        "index": "idx_used",
                        "size_mb": 64.0,
                        "idx_scan": 12,
                        "is_primary": False,
                        "is_unique": False,
                    },
                    {
                        "schema": "public",
                        "table": "events",
                        "index": "idx_short_window",
                        "size_mb": 64.0,
                        "idx_scan": 0,
                        "is_primary": False,
                        "is_unique": False,
                        "stats_reset_days": 10,
                    },
                ],
                "zombie_tables": [
                    {
                        "schema": "public",
                        "table": "legacy_audit_bak",
                        "seq_scan": 0,
                        "idx_scan": 0,
                        "n_live_tup": 1200,
                        "size_mb": 18.0,
                    }
                ],
            }
            db_p = td / "db.json"
            out_md = td / "report.md"
            db_p.write_text(json.dumps(db_json), encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(RENDER_SCRIPT),
                    "--repo", "shipyard-kit/postgresql",
                    "--week", "2026-W52",
                    "--db-readonly", str(db_p),
                    "--output", str(out_md),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            report = out_md.read_text(encoding="utf-8")
            sec5 = report.split(EXPECTED_HEADINGS[4], 1)[1].split(EXPECTED_HEADINGS[5], 1)[0]
            self.assertIn("idx_events_old", sec5)
            self.assertNotIn("events_pkey", sec5)
            self.assertNotIn("idx_small", sec5)
            self.assertNotIn("idx_used", sec5)
            self.assertNotIn("idx_short_window", sec5)
            self.assertIn("已过滤不符合阈值项: 4", sec5)
            self.assertIn("legacy_audit_bak", sec5)
            self.assertIn("DROP INDEX CONCURRENTLY", sec5)
            self.assertNotIn("user:secret@db.internal", sec5)
            self.assertIn("<redacted-dsn>", sec5)

    def test_upsert_script_bash_n_and_dry_run(self) -> None:
        bash_check = subprocess.run(
            ["bash", "-n", str(UPSERT_SCRIPT)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(bash_check.returncode, 0, msg=bash_check.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            body = Path(tmp) / "report.md"
            body.write_text("# Sample\n", encoding="utf-8")
            dry = subprocess.run(
                [
                    "bash",
                    str(UPSERT_SCRIPT),
                    "--repo", "shipyard-kit/portal",
                    "--week", "2026-W52",
                    "--body-file", str(body),
                    "--dry-run",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(dry.returncode, 0, msg=dry.stderr)
            self.assertIn("[dry-run]", dry.stdout)
            self.assertIn("tech-debt-audit", dry.stdout)
            self.assertIn("[shipyard-kit/portal] [rolling-audit]", dry.stdout)

            dry_weekly = subprocess.run(
                [
                    "bash",
                    str(UPSERT_SCRIPT),
                    "--repo", "shipyard-kit/portal",
                    "--week", "2026-W52",
                    "--mode", "weekly",
                    "--body-file", str(body),
                    "--dry-run",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(dry_weekly.returncode, 0, msg=dry_weekly.stderr)
            self.assertIn("[shipyard-kit/portal] 2026-W52", dry_weekly.stdout)

    def test_workflow_yaml_syntax_and_guardrails(self) -> None:
        import yaml  # PyYAML is present in /usr/bin/python3 on macOS CI host

        doc = yaml.safe_load(WORKFLOW_FILE.read_text(encoding="utf-8"))
        self.assertIsInstance(doc, dict)
        # YAML 1.1 parses bare `on` as boolean True
        on_section = doc.get("on") or doc.get(True)
        self.assertIsInstance(on_section, dict)
        self.assertIn("workflow_call", on_section)

        wc = on_section["workflow_call"]
        inputs = wc["inputs"]
        for required_input in (
            "stack",
            "repo_label",
            "opengrep_rules_ref",
            "enable_knip",
            "enable_deadcode",
            "enable_golangci",
            "enable_flutter_analyze",
            "enable_dart_code_linter",
            "enable_jscpd",
            "enable_depcruise",
            "enable_opengrep",
            "enable_sqlfluff",
            "enable_squawk",
            "enable_kubelinter",
            "enable_flux_local",
            "enable_db_readonly",
            "flutter_version",
            "flutter_working_directory",
            "fetch_days",
            "upsert_issue",
            "issue_label",
            "report_week",
        ):
            self.assertIn(required_input, inputs)
        self.assertEqual(inputs["fetch_days"]["default"], 95)
        self.assertIs(inputs["upsert_issue"]["default"], False)
        self.assertEqual(inputs["issue_label"]["default"], "tech-debt-audit")
        self.assertIn("db_readonly_dsn", wc["secrets"])
        self.assertIsNone(doc.get("permissions"))
        self.assertEqual(doc["jobs"]["audit"]["permissions"], {"contents": "read"})

        raw = WORKFLOW_FILE.read_text(encoding="utf-8")
        self.assertNotIn("git push", raw)
        self.assertNotIn("git commit", raw)
        self.assertNotIn("sqlfluff fix", raw)
        self.assertNotIn("--auto-fix", raw)
        self.assertNotIn("TODO-PIN-SHA", raw)
        self.assertNotIn("TODO-VERIFY-SHA256", raw)

        import re

        uses_refs = re.findall(r"^\s*uses:\s*(\S+)", raw, flags=re.MULTILINE)
        self.assertGreaterEqual(len(uses_refs), 7)
        for ref in uses_refs:
            self.assertRegex(
                ref,
                r"@[0-9a-f]{40}$",
                f"Expected commit SHA pin for action ref: {ref}",
            )
        self.assertGreaterEqual(raw.count("sha256sum -c -"), 4)

    def test_flutter_analyze_and_dart_code_linter_parsing_and_hotspots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            repo = td / "flutter-app"
            repo.mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            target = repo / "lib/ui/home_page.dart"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("class HomePage {}\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
            for idx in range(6):
                target.write_text(f"// rev {idx}\nclass HomePage {{}}\n", encoding="utf-8")
                subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
                subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", f"rev {idx}"], check=True)

            fa_json = {
                "version": 1,
                "diagnostics": [
                    {
                        "code": "unused_import",
                        "severity": "WARNING",
                        "location": {
                            "file": "lib/ui/home_page.dart",
                            "range": {"start": {"line": 2, "column": 1}},
                        },
                        "problemMessage": "Unused import: 'dart:async'.",
                    },
                    {
                        "code": "prefer_const_constructors",
                        "severity": "INFO",
                        "location": {
                            "file": "lib/ui/home_page.dart",
                            "range": {"start": {"line": 12, "column": 5}},
                        },
                        "problemMessage": "Use 'const' with the constructor.",
                    },
                ],
            }
            dcl_json = {
                "formatVersion": 1,
                "unusedFiles": [{"path": "lib/ui/orphan_widget.dart"}],
                "records": [
                    {
                        "path": "lib/ui/home_page.dart",
                        "issues": [
                            {
                                "ruleId": "avoid-non-null-assertion",
                                "severity": "warning",
                                "message": "Avoid using non-null assertion.",
                                "location": {"start": {"line": 20, "column": 9}},
                            }
                        ],
                        "antiPatternCases": [],
                        "functions": {
                            "build": {
                                "metrics": [
                                    {
                                        "metricsId": "cyclomatic-complexity",
                                        "value": 40,
                                        "level": "alarm",
                                    }
                                ]
                            }
                        },
                    }
                ],
            }
            fa_p = td / "flutter-analyze.json"
            dcl_p = td / "dart-code-linter.json"
            out_md = td / "report.md"
            out_base = td / "baseline.json"
            fa_p.write_text(json.dumps(fa_json), encoding="utf-8")
            dcl_p.write_text(json.dumps(dcl_json), encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(RENDER_SCRIPT),
                    "--repo", "shipyard-products/flutter-app",
                    "--week", "2026-W52",
                    "--git-repo", str(repo),
                    "--flutter-analyze", str(fa_p),
                    "--dart-code-linter", str(dcl_p),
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
            self.assertEqual(baseline["metrics"]["flutter_analyze_issues"], 2)
            self.assertEqual(baseline["metrics"]["dcl_lint_issues"], 1)
            self.assertEqual(baseline["metrics"]["dcl_complexity_findings"], 1)
            self.assertEqual(baseline["metrics"]["dcl_unused_files"], 1)
            self.assertEqual(baseline["metrics"]["deletable_candidates"], 2)

            self.assertIn("lib/ui/orphan_widget.dart", report)
            self.assertIn("unused_import", report)
            self.assertIn("avoid-non-null-assertion", report)
            self.assertIn("prefer_const_constructors", report)
            sec3 = report.split(EXPECTED_HEADINGS[2], 1)[1].split(EXPECTED_HEADINGS[3], 1)[0]
            # 7 commits, cognitive=40, dup=0 -> log2(8) * (1 + 40/20) = 9.00
            self.assertIn("`lib/ui/home_page.dart` | 7 |", sec3)
            self.assertIn("| 9.00 |", sec3)


if __name__ == "__main__":
    unittest.main()
