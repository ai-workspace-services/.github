#!/usr/bin/env python3
"""Validation suite for analyze-only static-analysis configuration templates."""

from __future__ import annotations

import configparser
import pathlib
import re
import shutil
import subprocess
import sys
import unittest

import yaml

TEMPLATES_ROOT = pathlib.Path(__file__).resolve().parent.parent
CONFIGS_DIR = TEMPLATES_ROOT / "configs"
SQL_DIR = TEMPLATES_ROOT / "sql"
WORKFLOWS_DIR = TEMPLATES_ROOT / "workflows"

FORBIDDEN_LEGACY_REF = "ai-workspace-services" + "/.github"
FORBIDDEN_SQL_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|COPY|VACUUM|REINDEX|CLUSTER|CALL|DO)\b",
    re.IGNORECASE,
)
FORBIDDEN_FIX_FLAGS = re.compile(
    r"(?:--fix\b|--write\b|\bauto-fix\b)",
    re.IGNORECASE,
)
FAKE_HEX_SHA40 = re.compile(r"@[0-9a-f]{40}\b", re.IGNORECASE)
FAKE_HEX_SHA256 = re.compile(r"\b[0-9a-f]{64}\b", re.IGNORECASE)


def strip_sql_comments_and_strings(sql_text: str) -> str:
    """Remove -- line comments, /* block comments */, and single-quoted string literals."""
    result: list[str] = []
    i = 0
    n = len(sql_text)
    while i < n:
        ch = sql_text[i]
        nxt = sql_text[i + 1] if i + 1 < n else ""
        if ch == "-" and nxt == "-":
            i += 2
            while i < n and sql_text[i] != "\n":
                i += 1
        elif ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (sql_text[i] == "*" and sql_text[i + 1] == "/"):
                i += 1
            i += 2
        elif ch == "'":
            i += 1
            while i < n:
                if sql_text[i] == "'":
                    if i + 1 < n and sql_text[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            result.append("''")
        else:
            result.append(ch)
            i += 1
    return "".join(result)


def parse_toml_basic(text: str) -> dict[str, object]:
    """Use tomllib on Python 3.11+ or validate TOML line syntax on Python 3.9/3.10."""
    try:
        import tomllib  # type: ignore[import-not-found]

        return tomllib.loads(text)
    except ModuleNotFoundError:
        parsed: dict[str, object] = {}
        key_val_re = re.compile(r"^[A-Za-z0-9_-]+\s*=\s*.+$")
        section_re = re.compile(r"^\[[A-Za-z0-9_.-]+\]$")
        for lineno, raw in enumerate(text.splitlines(), start=1):
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if section_re.match(stripped):
                continue
            if key_val_re.match(stripped):
                key, val = stripped.split("=", 1)
                parsed[key.strip()] = val.strip()
                continue
            raise ValueError(f"Invalid TOML syntax at line {lineno}: {raw!r}")
        return parsed


class TemplateValidationTests(unittest.TestCase):
    def test_yaml_configs_parse_cleanly(self) -> None:
        expected = [
            "knip.yaml",
            "jscpd.yaml",
            "golangci.yml",
            "analysis_options.yaml",
            "kube-linter.yaml",
            "surface-audit.yaml",
        ]
        for name in expected:
            path = CONFIGS_DIR / name
            self.assertTrue(path.is_file(), f"Missing config template: {path}")
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict, f"{name} must parse to a YAML mapping")

        knip = yaml.safe_load((CONFIGS_DIR / "knip.yaml").read_text(encoding="utf-8"))
        entries = knip["entry"]
        for needle in (
            "contentlayer.config.ts",
            "open-next.config.ts",
            "scripts/*.mjs",
        ):
            self.assertIn(needle, entries)
        self.assertTrue(any("static-dashboard/" in e for e in entries))

        jscpd = yaml.safe_load((CONFIGS_DIR / "jscpd.yaml").read_text(encoding="utf-8"))
        self.assertEqual(jscpd["minLines"], 10)
        self.assertEqual(jscpd["minTokens"], 50)
        for pattern in (
            "**/*.test.*",
            "**/*.generated.*",
            "**/public/**",
            "**/static-dashboard/out/**",
            "**/vendor/**",
            "**/sql/migrations/**",
        ):
            self.assertIn(pattern, jscpd["ignore"])

        golangci = yaml.safe_load((CONFIGS_DIR / "golangci.yml").read_text(encoding="utf-8"))
        enabled = set(golangci["linters"]["enable"])
        for linter in ("unused", "unparam", "ineffassign", "gocognit", "nestif", "depguard"):
            self.assertIn(linter, enabled)
        self.assertEqual(golangci["linters"]["settings"]["gocognit"]["min-complexity"], 20)
        self.assertEqual(golangci["linters"]["settings"]["nestif"]["min-complexity"], 5)
        internal_rule = golangci["linters"]["settings"]["depguard"]["rules"]["internal-must-not-import-cmd"]
        self.assertIn("internal/**/*.go", internal_rule["files"])
        self.assertNotIn("$all", internal_rule["files"])

        kubelinter = yaml.safe_load((CONFIGS_DIR / "kube-linter.yaml").read_text(encoding="utf-8"))
        self.assertIn("compose/**", kubelinter["checks"]["ignorePaths"])

        analysis_opts = yaml.safe_load((CONFIGS_DIR / "analysis_options.yaml").read_text(encoding="utf-8"))
        self.assertEqual(analysis_opts["include"], "package:flutter_lints/flutter.yaml")
        self.assertIn("**/*.g.dart", analysis_opts["analyzer"]["exclude"])
        self.assertIn("**/*.freezed.dart", analysis_opts["analyzer"]["exclude"])
        self.assertIn("**/l10n/**", analysis_opts["analyzer"]["exclude"])
        self.assertIn("dart_code_linter", analysis_opts["analyzer"]["plugins"])
        self.assertEqual(analysis_opts["dart_code_linter"]["metrics"]["cyclomatic-complexity"], 20)
        self.assertEqual(analysis_opts["dart_code_linter"]["metrics"]["maximum-nesting-level"], 5)

        surface_cfg = yaml.safe_load((CONFIGS_DIR / "surface-audit.yaml").read_text(encoding="utf-8"))
        self.assertEqual(surface_cfg["mode"], "analyze-only")
        self.assertIs(surface_cfg["readOnly"], True)
        self.assertEqual(len(surface_cfg["core_repositories"]), 7)
        for cat in ("webhook_async_event", "independent_service_api", "non_http_surface"):
            self.assertIn(cat, surface_cfg["extended_categories"])
        self.assertEqual(
            surface_cfg["db_readonly_linkage"]["sql_template"],
            "static-analysis/templates/sql/pg-unused-objects.sql",
        )

    def test_workflow_templates_parse_and_are_readonly(self) -> None:
        expected_workflows = [
            "weekly-ts-nextjs.yml",
            "weekly-go-service.yml",
            "weekly-flutter-dart.yml",
            "weekly-gitops-yaml.yml",
            "weekly-db-readonly.yml",
        ]
        for name in expected_workflows:
            path = WORKFLOWS_DIR / name
            self.assertTrue(path.is_file(), f"Missing workflow template: {path}")
            raw = path.read_text(encoding="utf-8")
            data = yaml.safe_load(raw)
            self.assertIsInstance(data, dict)

            # PyYAML parses bare `on` as boolean True in YAML 1.1.
            triggers = data.get("on", data.get(True))
            self.assertIsInstance(triggers, dict, f"{name} must define triggers")
            self.assertIn("schedule", triggers)
            self.assertIn("workflow_dispatch", triggers)

            self.assertEqual(data.get("permissions"), {"contents": "read"})
            self.assertIsNone(
                FORBIDDEN_FIX_FLAGS.search(raw),
                f"{name} must not contain auto-fix / --fix / --write flags",
            )
            self.assertIsNone(
                FAKE_HEX_SHA40.search(raw),
                f"{name} must track @main for non-core audit callers, not a hardcoded 40-hex SHA",
            )
            self.assertIsNone(
                FAKE_HEX_SHA256.search(raw),
                f"{name} must not contain hardcoded 64-hex digests",
            )

            job = data["jobs"]["audit"]
            self.assertEqual(
                job["uses"],
                "shipyard-kit/.github/.github/workflows/reusable-static-audit.yml@main",
            )
            self.assertFalse(job["with"]["upsert_issue"])

        db_wf = yaml.safe_load((WORKFLOWS_DIR / "weekly-db-readonly.yml").read_text(encoding="utf-8"))
        self.assertEqual(
            db_wf["jobs"]["audit"]["if"],
            "vars.ENABLE_DB_READONLY_AUDIT == 'true'",
        )
        self.assertTrue(db_wf["jobs"]["audit"]["with"]["enable_db_readonly"])

        gitops_wf = yaml.safe_load((WORKFLOWS_DIR / "weekly-gitops-yaml.yml").read_text(encoding="utf-8"))
        self.assertEqual(gitops_wf["jobs"]["audit"]["with"]["stack"], "gitops-yaml")
        self.assertTrue(gitops_wf["jobs"]["audit"]["with"]["enable_kubelinter"])
        self.assertTrue(gitops_wf["jobs"]["audit"]["with"]["enable_flux_local"])

        flutter_wf = yaml.safe_load((WORKFLOWS_DIR / "weekly-flutter-dart.yml").read_text(encoding="utf-8"))
        self.assertEqual(flutter_wf["jobs"]["audit"]["with"]["stack"], "flutter-dart")
        self.assertIs(flutter_wf["jobs"]["audit"]["with"]["enable_flutter_analyze"], True)
        self.assertIs(flutter_wf["jobs"]["audit"]["with"]["enable_dart_code_linter"], True)

        surface_wf_path = WORKFLOWS_DIR / "weekly-surface-audit.yml"
        self.assertTrue(surface_wf_path.is_file(), f"Missing workflow template: {surface_wf_path}")
        surface_raw = surface_wf_path.read_text(encoding="utf-8")
        surface_wf = yaml.safe_load(surface_raw)
        self.assertIsInstance(surface_wf, dict)
        surface_triggers = surface_wf.get("on", surface_wf.get(True))
        self.assertIn("schedule", surface_triggers)
        self.assertIn("workflow_dispatch", surface_triggers)
        self.assertEqual(surface_wf.get("permissions"), {"contents": "read"})
        self.assertIsNone(FORBIDDEN_FIX_FLAGS.search(surface_raw))
        self.assertIsNone(FAKE_HEX_SHA40.search(surface_raw))
        self.assertIsNone(FAKE_HEX_SHA256.search(surface_raw))
        self.assertEqual(
            surface_wf["jobs"]["audit"]["uses"],
            "shipyard-kit/.github/.github/workflows/reusable-surface-audit.yml@main",
        )
        self.assertFalse(surface_wf["jobs"]["audit"]["with"]["upsert_issue"])
        self.assertEqual(surface_wf["jobs"]["audit"]["with"]["issue_label"], "surface-audit")

    def test_sqlfluff_ini_valid(self) -> None:
        path = CONFIGS_DIR / "sqlfluff.ini"
        self.assertTrue(path.is_file())
        parser = configparser.ConfigParser()
        parser.read(path, encoding="utf-8")
        self.assertTrue(parser.has_section("sqlfluff"))
        self.assertEqual(parser.get("sqlfluff", "dialect"), "postgres")

    def test_squawk_toml_valid(self) -> None:
        path = CONFIGS_DIR / "squawk.toml"
        self.assertTrue(path.is_file())
        data = parse_toml_basic(path.read_text(encoding="utf-8"))
        self.assertIn("pg-version", data)
        self.assertIn("excluded_rules", data)

    def test_pg_unused_objects_sql_is_strictly_readonly(self) -> None:
        path = SQL_DIR / "pg-unused-objects.sql"
        self.assertTrue(path.is_file())
        raw = path.read_text(encoding="utf-8")
        stripped = strip_sql_comments_and_strings(raw)

        forbidden_match = FORBIDDEN_SQL_KEYWORDS.search(stripped)
        self.assertIsNone(
            forbidden_match,
            f"Forbidden SQL keyword found in executable SQL: {forbidden_match}",
        )

        # Ensure raw file (including comments) also passes reusable-static-audit.yml's grep guard.
        workflow_raw_forbidden = re.search(
            r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE)\b",
            raw,
            re.IGNORECASE,
        )
        self.assertIsNone(
            workflow_raw_forbidden,
            f"Forbidden SQL keyword found in raw SQL file: {workflow_raw_forbidden}",
        )

        statements = [stmt.strip() for stmt in stripped.split(";") if stmt.strip()]
        self.assertEqual(len(statements), 1)
        stmt = statements[0]
        self.assertRegex(
            stmt,
            re.compile(r"^WITH\b", re.IGNORECASE),
            f"Non-CTE read-only SQL statement found: {stmt[:60]!r}",
        )
        self.assertIn("json_build_object", stmt)

        for required_view in (
            "pg_stat_user_indexes",
            "pg_stat_user_tables",
            "pg_relation_size",
            "pg_stat_database",
            "stats_reset",
            "idx_scan = 0",
            "16 * 1024 * 1024",
            "INTERVAL ''",
            "LIMIT 50",
            "unused_indexes",
            "zombie_tables",
            "stats_reset_days",
        ):
            self.assertIn(required_view, stripped)
        self.assertIn("30 days", raw)
        self.assertIn("indisprimary", stripped)
        self.assertIn("indisunique", stripped)
        for json_key in (
            "'stats_reset_at'",
            "'stats_reset_days'",
            "'stats_status'",
            "'database'",
            "'unused_indexes'",
            "'zombie_tables'",
        ):
            self.assertIn(json_key, raw)

    def test_no_legacy_dot_github_refs_anywhere(self) -> None:
        for path in TEMPLATES_ROOT.rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            if path.resolve() == pathlib.Path(__file__).resolve():
                continue
            text = path.read_text(encoding="utf-8")
            self.assertNotIn(
                FORBIDDEN_LEGACY_REF,
                text,
                f"Forbidden legacy repo ref found in {path}",
            )

    def test_dependency_cruiser_cjs_syntax(self) -> None:
        path = CONFIGS_DIR / "dependency-cruiser.cjs"
        self.assertTrue(path.is_file())
        node_bin = shutil.which("node")
        if node_bin is None:
            self.skipTest("node binary not installed")
        proc = subprocess.run(
            [node_bin, "--check", str(path)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"node --check failed: {proc.stderr}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
