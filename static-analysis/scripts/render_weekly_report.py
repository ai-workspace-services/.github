#!/usr/bin/env python3
"""Render a standardized 6-section weekly static-analysis & tech-debt report.

Pure standard-library Python 3.9+ CLI (analyze-only, zero third-party deps).
Supports optional tool JSON outputs, git 90-day churn calculation, baseline
diffing, and redacted read-only DB health snapshots.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

INTEGRITY_TOOLS: Tuple[str, ...] = (
    "knip",
    "deadcode",
    "golangci-lint",
    "jscpd",
    "depcruise",
    "opengrep",
    "sqlfluff",
    "kubelinter",
    "db-readonly",
)

ALL_TRACKED_TOOLS: Tuple[str, ...] = (
    "knip",
    "deadcode",
    "deadcode-test",
    "golangci-lint",
    "jscpd",
    "depcruise",
    "opengrep",
    "sqlfluff",
    "squawk",
    "kubelinter",
    "flux-local",
    "db-readonly",
    "flutter-analyze",
    "dart-code-linter",
)

TOOL_ALIAS_MAP: Dict[str, str] = {
    "golangci": "golangci-lint",
    "golangci_lint": "golangci-lint",
    "golangci-lint": "golangci-lint",
    "deadcode_test": "deadcode-test",
    "deadcode-test": "deadcode-test",
    "flux_local": "flux-local",
    "flux-local": "flux-local",
    "db_readonly": "db-readonly",
    "db-readonly": "db-readonly",
    "dependency-cruiser": "depcruise",
    "dependency_cruiser": "depcruise",
    "kube-linter": "kubelinter",
    "kube_linter": "kubelinter",
    "flutter_analyze": "flutter-analyze",
    "flutter-analyze": "flutter-analyze",
    "dart_code_linter": "dart-code-linter",
    "dart-code-linter": "dart-code-linter",
    "dcl": "dart-code-linter",
}

METRIC_LABELS: Tuple[Tuple[str, str], ...] = (
    ("knip_orphan_files", "Knip 孤儿文件"),
    ("knip_unused_deps", "Knip 僵尸依赖"),
    ("knip_unused_exports", "Knip 未使用导出"),
    ("deadcode_funcs", "Go deadcode 不可达函数"),
    ("deadcode_test_funcs", "Go deadcode (-test) 不可达函数"),
    ("golangci_issues", "golangci-lint 问题"),
    ("gocognit_findings", "gocognit 高认知复杂度函数"),
    ("flutter_analyze_issues", "Flutter/Dart analyze 问题"),
    ("dcl_lint_issues", "dart_code_linter 规则与反模式"),
    ("dcl_complexity_findings", "dart_code_linter 高复杂度函数"),
    ("dcl_unused_files", "dart_code_linter 孤儿文件"),
    ("jscpd_clones", "jscpd 重复代码块"),
    ("jscpd_duplicated_lines", "jscpd 重复行数"),
    ("depcruise_violations", "depcruise 架构违规"),
    ("opengrep_findings", "Opengrep 规则命中"),
    ("sqlfluff_violations", "SQLFluff 债务项"),
    ("squawk_violations", "Squawk 增量 DDL 风险"),
    ("kubelinter_findings", "KubeLinter 违规"),
    ("flux_local_errors", "flux-local 错误"),
    ("db_unused_indexes", "DB 符合阈值未使用索引"),
    ("db_zombie_tables", "DB 僵尸表"),
    ("deletable_candidates", "可立刻删除候选总计"),
    ("refactor_hotspots", "重构热点数量"),
)

DSN_RE = re.compile(r"(?i)\b(?:postgres(?:ql)?|mysql|redis|mongodb)://[^\s'\"`)]+")
SECRET_KV_RE = re.compile(r"(?i)\b(password|passwd|pwd|secret|token|dsn)\s*=\s*[^\s'\"`;,)]+")
COG_RE = re.compile(r"cognitive\s+complexity\s+(\d+)", re.IGNORECASE)
GENERIC_COMPLEXITY_RE = re.compile(r"complexity\s+(\d+)", re.IGNORECASE)

BYTES_PER_MB = 1024 * 1024


def normalize_tool_name(name: str) -> str:
    key = name.strip().lower()
    return TOOL_ALIAS_MAP.get(key, key)


def normalize_path(path: str) -> str:
    cleaned = str(path or "").strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def sanitize_text(value: Any, max_len: int = 220) -> str:
    text = str(value if value is not None else "")
    text = DSN_RE.sub("<redacted-dsn>", text)
    text = SECRET_KV_RE.sub(lambda m: f"{m.group(1)}=<redacted>", text)
    text = " ".join(text.replace("|", "\\|").split())
    if len(text) > max_len:
        text = text[: max_len - 3] + "..."
    return text


def current_iso_week() -> str:
    today = dt.date.today()
    iso_year, iso_week, _ = today.isocalendar()
    return f"{iso_year}-W{iso_week:02d}"


def compute_hotspot_score(
    commits_90d: int,
    cognitive_complexity: float,
    duplicated_lines: float,
) -> float:
    """EXACT formula: log2(1 + commits_90d) * (1 + cognitive_complexity/20 + duplicated_lines/50)."""
    c = max(0.0, float(commits_90d))
    cog = max(0.0, float(cognitive_complexity))
    dup = max(0.0, float(duplicated_lines))
    return math.log2(1.0 + c) * (1.0 + cog / 20.0 + dup / 50.0)


def load_json_file(path: Optional[str]) -> Tuple[Any, Optional[str]]:
    if not path:
        return None, None
    p = Path(path)
    if not p.exists():
        return None, f"file not found: {path}"
    raw = p.read_text(encoding="utf-8").strip()
    if not raw:
        return None, None
    try:
        return json.loads(raw), None
    except json.JSONDecodeError as exc:
        # Handle NDJSON (e.g. deadcode -json stream variants).
        items: List[Any] = []
        for line in raw.splitlines():
            s = line.strip()
            if not s:
                continue
            try:
                items.append(json.loads(s))
            except json.JSONDecodeError:
                return None, f"invalid JSON in {path}: {exc}"
        return items, None


def compute_git_churn(git_repo: Optional[str], days: int = 90) -> Dict[str, Dict[str, int]]:
    """Compute per-file commits and lines changed in the last `days` days."""
    if not git_repo:
        return {}
    repo_path = Path(git_repo)
    if not repo_path.exists():
        return {}
    cmd = [
        "git",
        "-C",
        str(repo_path),
        "log",
        f"--since={days} days ago",
        "--no-merges",
        "--numstat",
        "--format=COMMIT:%H",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if proc.returncode != 0:
        return {}

    churn: Dict[str, Dict[str, int]] = {}
    seen_in_commit: set[str] = set()
    for line in proc.stdout.splitlines():
        if line.startswith("COMMIT:"):
            seen_in_commit = set()
            continue
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        added_s, deleted_s, path_raw = parts
        path = normalize_path(path_raw)
        if not path:
            continue
        entry = churn.setdefault(path, {"commits": 0, "lines_changed": 0})
        if path not in seen_in_commit:
            entry["commits"] += 1
            seen_in_commit.add(path)
        if added_s.isdigit():
            entry["lines_changed"] += int(added_s)
        if deleted_s.isdigit():
            entry["lines_changed"] += int(deleted_s)
    return churn


def parse_knip(data: Any) -> Tuple[List[Dict[str, Any]], Dict[str, int], List[str]]:
    deletable: List[Dict[str, Any]] = []
    fps: List[str] = []
    counts = {"knip_orphan_files": 0, "knip_unused_deps": 0, "knip_unused_exports": 0}
    if not isinstance(data, dict):
        return deletable, counts, fps

    for f in data.get("files") or []:
        path = normalize_path(f if isinstance(f, str) else f.get("file", ""))
        if not path:
            continue
        counts["knip_orphan_files"] += 1
        deletable.append(
            {
                "tool": "knip",
                "kind": "orphan-file",
                "target": path,
                "reason": "未被任何入口或测试引用的孤儿文件",
                "confidence": "高",
            }
        )
        fps.append(f"knip:orphan-file:{path}")

    for issue in data.get("issues") or []:
        if not isinstance(issue, dict):
            continue
        file_path = normalize_path(issue.get("file", ""))
        for dep_key in ("dependencies", "devDependencies", "optionalPeerDependencies"):
            for item in issue.get(dep_key) or []:
                name = item.get("name", "") if isinstance(item, dict) else str(item)
                if not name:
                    continue
                counts["knip_unused_deps"] += 1
                deletable.append(
                    {
                        "tool": "knip",
                        "kind": f"unused-{dep_key}",
                        "target": f"{file_path}: {name}" if file_path else name,
                        "reason": f"未使用的 {dep_key} 依赖",
                        "confidence": "高",
                    }
                )
                fps.append(f"knip:{dep_key}:{file_path}:{name}")
        for exp_key in ("exports", "types", "enumMembers", "classMembers"):
            for item in issue.get(exp_key) or []:
                name = item.get("name", "") if isinstance(item, dict) else str(item)
                line = item.get("line", "") if isinstance(item, dict) else ""
                if not name:
                    continue
                counts["knip_unused_exports"] += 1
                loc = f"{file_path}:{line}" if (file_path and line) else file_path or name
                deletable.append(
                    {
                        "tool": "knip",
                        "kind": f"unused-{exp_key}",
                        "target": f"{loc} ({name})",
                        "reason": f"未被引用的导出 ({exp_key})",
                        "confidence": "中",
                    }
                )
                fps.append(f"knip:{exp_key}:{file_path}:{name}")
    return deletable, counts, fps


def parse_deadcode(
    data: Any,
    tool_name: str = "deadcode",
    metric_key: str = "deadcode_funcs",
) -> Tuple[List[Dict[str, Any]], Dict[str, int], List[str]]:
    deletable: List[Dict[str, Any]] = []
    fps: List[str] = []
    count = 0
    if not isinstance(data, list):
        return deletable, {metric_key: 0}, fps

    for entry in data:
        if not isinstance(entry, dict):
            continue
        # Upstream `deadcode -json`: [{"Path": "...", "Funcs": [{"Name": "...", "Position": {"File": ..., "Line": ...}}]}]
        funcs = entry.get("Funcs")
        if isinstance(funcs, list):
            pkg_path = normalize_path(entry.get("Path", ""))
            for fn in funcs:
                if not isinstance(fn, dict):
                    continue
                name = str(fn.get("Name", "")).strip()
                pos = fn.get("Position") or {}
                filename = normalize_path(pos.get("File") or pos.get("Filename") or "")
                line = pos.get("Line", "")
                loc = f"{filename}:{line}" if (filename and line) else filename or pkg_path
                if not name and not loc:
                    continue
                count += 1
                deletable.append(
                    {
                        "tool": tool_name,
                        "kind": "unreachable-func",
                        "target": f"{loc} ({name})" if name else loc,
                        "reason": "从入口出发不可达函数" if tool_name == "deadcode" else "含测试入口仍不可达函数",
                        "confidence": "高" if tool_name == "deadcode-test" else "中",
                    }
                )
                fps.append(f"{tool_name}:func:{loc}:{name}")
        else:
            name = str(entry.get("Name") or entry.get("name") or entry.get("func") or "").strip()
            pos = entry.get("Position") or {}
            filename = normalize_path(
                pos.get("File") or pos.get("Filename") or entry.get("file") or entry.get("Path") or ""
            )
            line = pos.get("Line") or entry.get("line") or ""
            loc = f"{filename}:{line}" if (filename and line) else filename
            if not name and not loc:
                continue
            count += 1
            deletable.append(
                {
                    "tool": tool_name,
                    "kind": "unreachable-func",
                    "target": f"{loc} ({name})" if name else loc,
                    "reason": "不可达 Go 函数",
                    "confidence": "高" if tool_name == "deadcode-test" else "中",
                }
            )
            fps.append(f"{tool_name}:func:{loc}:{name}")

    return deletable, {metric_key: count}, fps


def parse_golangci(
    data: Any,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, float], Dict[str, int], List[str]]:
    deletable: List[Dict[str, Any]] = []
    debt: List[Dict[str, Any]] = []
    complexity_by_file: Dict[str, float] = {}
    counts = {"golangci_issues": 0, "gocognit_findings": 0}
    fps: List[str] = []

    issues = data.get("Issues") if isinstance(data, dict) else None
    if not isinstance(issues, list):
        return deletable, debt, complexity_by_file, counts, fps

    for issue in issues:
        if not isinstance(issue, dict):
            continue
        linter = str(issue.get("FromLinter", "")).strip()
        text = sanitize_text(issue.get("Text", ""))
        severity = str(issue.get("Severity", "") or "warning").lower()
        pos = issue.get("Pos") or {}
        filename = normalize_path(pos.get("Filename", ""))
        line = pos.get("Line", "")
        loc = f"{filename}:{line}" if (filename and line) else filename

        counts["golangci_issues"] += 1
        fps.append(f"golangci:{linter}:{filename}:{line}")

        if linter in ("gocognit", "gocyclo", "cyclop"):
            counts["gocognit_findings"] += 1
            val = issue.get("Complexity") or issue.get("cognitive_complexity")
            if val is None:
                m = COG_RE.search(text) or GENERIC_COMPLEXITY_RE.search(text)
                val = float(m.group(1)) if m else 20.0
            complexity_by_file[filename] = complexity_by_file.get(filename, 0.0) + float(val)
        elif linter == "nestif":
            counts["gocognit_findings"] += 1
            m = GENERIC_COMPLEXITY_RE.search(text)
            val = float(m.group(1)) if m else 5.0
            complexity_by_file[filename] = complexity_by_file.get(filename, 0.0) + val
        elif linter == "depguard":
            debt.append(
                {
                    "tool": "golangci-lint/depguard",
                    "rule": linter,
                    "severity": severity,
                    "location": loc,
                    "message": text,
                }
            )
        elif linter in ("unused", "ineffassign", "unparam"):
            deletable.append(
                {
                    "tool": f"golangci-lint/{linter}",
                    "kind": linter,
                    "target": loc,
                    "reason": text,
                    "confidence": "高" if linter == "unused" else "中",
                }
            )

    return deletable, debt, complexity_by_file, counts, fps


def parse_jscpd(data: Any) -> Tuple[Dict[str, float], Dict[str, int], List[str]]:
    dup_by_file: Dict[str, float] = {}
    counts = {"jscpd_clones": 0, "jscpd_duplicated_lines": 0}
    fps: List[str] = []
    if not isinstance(data, dict):
        return dup_by_file, counts, fps

    stats_total = ((data.get("statistics") or {}).get("total") or {}) if isinstance(data.get("statistics"), dict) else {}
    duplicates = data.get("duplicates") or []
    for idx, dup in enumerate(duplicates):
        if not isinstance(dup, dict):
            continue
        lines = int(dup.get("lines") or 0)
        f1 = normalize_path((dup.get("firstFile") or {}).get("name", ""))
        f2 = normalize_path((dup.get("secondFile") or {}).get("name", ""))
        counts["jscpd_clones"] += 1
        counts["jscpd_duplicated_lines"] += lines
        if f1:
            dup_by_file[f1] = dup_by_file.get(f1, 0.0) + lines
        if f2 and f2 != f1:
            dup_by_file[f2] = dup_by_file.get(f2, 0.0) + lines
        fps.append(f"jscpd:{f1}:{f2}:{idx}:{lines}")

    # Support optional simplified {"files": [{"path": "...", "duplicated_lines": N}]}
    for item in data.get("files") or []:
        if not isinstance(item, dict):
            continue
        p = normalize_path(item.get("path", ""))
        dl = float(item.get("duplicated_lines") or 0)
        if p and dl > 0:
            dup_by_file[p] = dup_by_file.get(p, 0.0) + dl

    if stats_total:
        if counts["jscpd_clones"] == 0 and stats_total.get("clones") is not None:
            counts["jscpd_clones"] = int(stats_total["clones"])
        if counts["jscpd_duplicated_lines"] == 0 and stats_total.get("duplicatedLines") is not None:
            counts["jscpd_duplicated_lines"] = int(stats_total["duplicatedLines"])

    return dup_by_file, counts, fps


def parse_depcruise(data: Any) -> Tuple[List[Dict[str, Any]], Dict[str, int], List[str]]:
    debt: List[Dict[str, Any]] = []
    fps: List[str] = []
    if not isinstance(data, dict):
        return debt, {"depcruise_violations": 0}, fps

    violations = ((data.get("summary") or {}).get("violations"))
    if not isinstance(violations, list):
        violations = data.get("violations") or []

    count = 0
    for v in violations:
        if not isinstance(v, dict):
            continue
        rule = v.get("rule") if isinstance(v.get("rule"), dict) else {}
        rule_name = str(rule.get("name") or v.get("rule") or "architecture-rule")
        severity = str(rule.get("severity") or v.get("severity") or "warn").lower()
        src = normalize_path(v.get("from", ""))
        dst = normalize_path(v.get("to", ""))
        cycle = v.get("cycle")
        if cycle and isinstance(cycle, list):
            detail = "循环依赖: " + " -> ".join(normalize_path(c) for c in cycle[:5])
        else:
            detail = sanitize_text(rule.get("comment") or f"{src} -> {dst}")
        count += 1
        debt.append(
            {
                "tool": "depcruise",
                "rule": rule_name,
                "severity": severity,
                "location": f"{src} -> {dst}" if dst else src,
                "message": detail,
            }
        )
        fps.append(f"depcruise:{rule_name}:{src}:{dst}")

    return debt, {"depcruise_violations": count}, fps


def parse_opengrep(data: Any) -> Tuple[List[Dict[str, Any]], Dict[str, int], List[str]]:
    debt: List[Dict[str, Any]] = []
    fps: List[str] = []
    if not isinstance(data, dict):
        return debt, {"opengrep_findings": 0}, fps

    results = data.get("results") or []
    count = 0
    for r in results:
        if not isinstance(r, dict):
            continue
        check_id = str(r.get("check_id") or "opengrep-rule")
        path = normalize_path(r.get("path", ""))
        line = (r.get("start") or {}).get("line", "")
        extra = r.get("extra") or {}
        severity = str(extra.get("severity") or "WARNING").lower()
        msg = sanitize_text(extra.get("message") or "")
        loc = f"{path}:{line}" if (path and line) else path
        count += 1
        debt.append(
            {
                "tool": "opengrep",
                "rule": check_id,
                "severity": severity,
                "location": loc,
                "message": msg,
            }
        )
        fps.append(f"opengrep:{check_id}:{path}:{line}")
    return debt, {"opengrep_findings": count}, fps


def parse_sqlfluff(data: Any) -> Tuple[Dict[str, int], List[str]]:
    count = 0
    fps: List[str] = []
    if isinstance(data, list):
        for f in data:
            if not isinstance(f, dict):
                continue
            fp = normalize_path(f.get("filepath") or f.get("file") or "")
            for v in f.get("violations") or []:
                if not isinstance(v, dict):
                    continue
                count += 1
                code = str(v.get("code") or "SQL")
                line = v.get("line_no") or v.get("line") or ""
                fps.append(f"sqlfluff:{code}:{fp}:{line}")
    return {"sqlfluff_violations": count}, fps


def parse_squawk(data: Any) -> Tuple[List[Dict[str, Any]], Dict[str, int], List[str]]:
    debt: List[Dict[str, Any]] = []
    fps: List[str] = []
    items = data if isinstance(data, list) else (data.get("violations") if isinstance(data, dict) else None)
    if not isinstance(items, list):
        return debt, {"squawk_violations": 0}, fps

    count = 0
    for v in items:
        if not isinstance(v, dict):
            continue
        fp = normalize_path(v.get("file") or v.get("filename") or "")
        line = v.get("line") or ""
        rule = str(v.get("rule") or v.get("rule_name") or "squawk-ddl")
        msg = sanitize_text(v.get("message") or "")
        loc = f"{fp}:{line}" if (fp and line) else fp
        count += 1
        debt.append(
            {
                "tool": "squawk",
                "rule": rule,
                "severity": "error",
                "location": loc,
                "message": msg,
            }
        )
        fps.append(f"squawk:{rule}:{fp}:{line}")
    return debt, {"squawk_violations": count}, fps


def parse_kubelinter(data: Any) -> Tuple[List[Dict[str, Any]], Dict[str, int], List[str]]:
    debt: List[Dict[str, Any]] = []
    fps: List[str] = []
    if not isinstance(data, dict):
        return debt, {"kubelinter_findings": 0}, fps

    reports = data.get("Reports") or []
    count = 0
    for r in reports:
        if not isinstance(r, dict):
            continue
        check = str(r.get("Check") or "kubelinter")
        diag = (r.get("Diagnostic") or {}).get("Message") or ""
        meta = ((r.get("Object") or {}).get("Metadata") or {})
        fp = normalize_path(meta.get("FilePath") or "")
        obj_name = str(meta.get("Name") or "")
        loc = f"{fp} ({obj_name})" if (fp and obj_name) else fp or obj_name
        count += 1
        debt.append(
            {
                "tool": "kubelinter",
                "rule": check,
                "severity": "warning",
                "location": loc,
                "message": sanitize_text(diag),
            }
        )
        fps.append(f"kubelinter:{check}:{fp}:{obj_name}")
    return debt, {"kubelinter_findings": count}, fps


def parse_flux_local(data: Any) -> Tuple[List[Dict[str, Any]], Dict[str, int], List[str]]:
    debt: List[Dict[str, Any]] = []
    fps: List[str] = []
    count = 0
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("errors") or data.get("findings") or []
    else:
        return debt, {"flux_local_errors": 0}, fps

    for item in items:
        if isinstance(item, dict):
            msg = sanitize_text(item.get("message") or item.get("error") or str(item))
            loc = normalize_path(item.get("path") or item.get("kustomization") or "")
            count += 1
            debt.append(
                {
                    "tool": "flux-local",
                    "rule": str(item.get("rule") or "flux-build"),
                    "severity": "error",
                    "location": loc or "-",
                    "message": msg,
                }
            )
            fps.append(f"flux-local:{loc}:{msg[:40]}")
        elif isinstance(item, str) and item.strip():
            msg = sanitize_text(item)
            count += 1
            debt.append(
                {
                    "tool": "flux-local",
                    "rule": "flux-build",
                    "severity": "error",
                    "location": "-",
                    "message": msg,
                }
            )
            fps.append(f"flux-local:{msg[:40]}")
    return debt, {"flux_local_errors": count}, fps


FLUTTER_UNUSED_CODES = frozenset(
    {
        "unused_import",
        "unused_local_variable",
        "unused_element",
        "unused_field",
        "dead_code",
        "unnecessary_import",
    }
)


def parse_flutter_analyze(
    data: Any,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, int], List[str]]:
    deletable: List[Dict[str, Any]] = []
    debt: List[Dict[str, Any]] = []
    fps: List[str] = []
    count = 0
    if not isinstance(data, dict):
        return deletable, debt, {"flutter_analyze_issues": 0}, fps

    diagnostics = data.get("diagnostics") or []
    if not isinstance(diagnostics, list):
        return deletable, debt, {"flutter_analyze_issues": 0}, fps

    for diag in diagnostics:
        if not isinstance(diag, dict):
            continue
        code = str(diag.get("code") or "dart-diagnostic").strip()
        severity = str(diag.get("severity") or "warning").lower()
        msg = sanitize_text(diag.get("problemMessage") or diag.get("message") or "")
        loc_obj = diag.get("location") if isinstance(diag.get("location"), dict) else {}
        fp = normalize_path(loc_obj.get("file") or "")
        start = ((loc_obj.get("range") or {}).get("start") or {}) if isinstance(loc_obj.get("range"), dict) else {}
        line = start.get("line", "")
        loc = f"{fp}:{line}" if (fp and line) else fp
        count += 1
        fps.append(f"flutter-analyze:{code}:{fp}:{line}")

        if code.lower() in FLUTTER_UNUSED_CODES:
            deletable.append(
                {
                    "tool": "flutter-analyze",
                    "kind": code.lower(),
                    "target": loc or code,
                    "reason": msg or f"Dart analyzer 诊断: {code}",
                    "confidence": "高",
                }
            )
        else:
            debt.append(
                {
                    "tool": "flutter-analyze",
                    "rule": code,
                    "severity": severity,
                    "location": loc or "-",
                    "message": msg,
                }
            )
    return deletable, debt, {"flutter_analyze_issues": count}, fps


def parse_dart_code_linter(
    data: Any,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, float], Dict[str, int], List[str]]:
    deletable: List[Dict[str, Any]] = []
    debt: List[Dict[str, Any]] = []
    complexity_by_file: Dict[str, float] = {}
    counts = {
        "dcl_lint_issues": 0,
        "dcl_complexity_findings": 0,
        "dcl_unused_files": 0,
    }
    fps: List[str] = []
    if not isinstance(data, dict):
        return deletable, debt, complexity_by_file, counts, fps

    for uf in data.get("unusedFiles") or []:
        path = normalize_path(uf.get("path", "") if isinstance(uf, dict) else str(uf))
        if not path:
            continue
        counts["dcl_unused_files"] += 1
        deletable.append(
            {
                "tool": "dart-code-linter",
                "kind": "unused-file",
                "target": path,
                "reason": "未被 lib/ 入口引用的孤儿 Dart 文件",
                "confidence": "高",
            }
        )
        fps.append(f"dart-code-linter:unused-file:{path}")

    for rec in data.get("records") or []:
        if not isinstance(rec, dict):
            continue
        fp = normalize_path(rec.get("path") or "")
        for key in ("issues", "antiPatternCases"):
            for issue in rec.get(key) or []:
                if not isinstance(issue, dict):
                    continue
                rule_id = str(issue.get("ruleId") or "dcl-rule").strip()
                severity = str(issue.get("severity") or "warning").lower()
                msg = sanitize_text(issue.get("message") or "")
                span = issue.get("location") if isinstance(issue.get("location"), dict) else {}
                start = span.get("start") if isinstance(span.get("start"), dict) else {}
                line = start.get("line", "")
                loc = f"{fp}:{line}" if (fp and line) else fp
                counts["dcl_lint_issues"] += 1
                debt.append(
                    {
                        "tool": "dart-code-linter",
                        "rule": rule_id,
                        "severity": severity,
                        "location": loc or "-",
                        "message": msg,
                    }
                )
                fps.append(f"dart-code-linter:{rule_id}:{fp}:{line}")

        functions = rec.get("functions")
        if isinstance(functions, dict):
            for fn_name, fn_info in functions.items():
                if not isinstance(fn_info, dict):
                    continue
                for metric in fn_info.get("metrics") or []:
                    if not isinstance(metric, dict):
                        continue
                    metric_id = str(metric.get("metricsId") or metric.get("id") or "").strip().lower()
                    if metric_id not in ("cyclomatic-complexity", "maximum-nesting-level"):
                        continue
                    raw_val = metric.get("value")
                    if not isinstance(raw_val, (int, float)):
                        continue
                    level = str(metric.get("level") or "").strip().lower()
                    threshold = 20 if metric_id == "cyclomatic-complexity" else 5
                    if level in ("warning", "alarm") or raw_val > threshold:
                        counts["dcl_complexity_findings"] += 1
                        if fp:
                            complexity_by_file[fp] = complexity_by_file.get(fp, 0.0) + float(raw_val)
                        fps.append(f"dart-code-linter:{metric_id}:{fp}:{fn_name}")

    return deletable, debt, complexity_by_file, counts, fps


def _size_mb(item: Dict[str, Any]) -> float:
    if item.get("size_mb") is not None:
        return float(item["size_mb"])
    if item.get("size_bytes") is not None:
        return float(item["size_bytes"]) / BYTES_PER_MB
    return 0.0


def parse_db_readonly(
    data: Any,
    min_index_mb: float = 16.0,
    min_stats_days: int = 30,
) -> Tuple[Optional[Dict[str, Any]], Dict[str, int], List[str]]:
    counts = {"db_unused_indexes": 0, "db_zombie_tables": 0}
    fps: List[str] = []
    if not isinstance(data, dict):
        return None, counts, fps

    global_stats_days = data.get("stats_reset_days")
    stats_reset_at = sanitize_text(data.get("stats_reset_at") or "unknown", max_len=64)

    qualified_indexes: List[Dict[str, Any]] = []
    filtered_out = 0
    for idx in data.get("unused_indexes") or []:
        if not isinstance(idx, dict):
            continue
        idx_scan = int(idx.get("idx_scan") or 0)
        is_pk = bool(idx.get("is_primary") or idx.get("indisprimary"))
        is_unique = bool(idx.get("is_unique") or idx.get("indisunique"))
        size_mb = _size_mb(idx)
        stats_days = idx.get("stats_reset_days", global_stats_days)
        stats_days_val = float(stats_days) if stats_days is not None else 0.0
        if (
            idx_scan == 0
            and not is_pk
            and not is_unique
            and size_mb >= min_index_mb
            and stats_days_val >= min_stats_days
        ):
            rec = {
                "schema": sanitize_text(idx.get("schema") or "public", 64),
                "table": sanitize_text(idx.get("table") or "-", 96),
                "index": sanitize_text(idx.get("index") or "-", 96),
                "size_mb": round(size_mb, 2),
                "idx_scan": idx_scan,
                "stats_reset_days": int(stats_days_val),
            }
            qualified_indexes.append(rec)
            fps.append(f"db:unused-index:{rec['schema']}.{rec['table']}.{rec['index']}")
        else:
            filtered_out += 1

    qualified_indexes.sort(key=lambda r: r["size_mb"], reverse=True)

    zombie_tables: List[Dict[str, Any]] = []
    for tbl in data.get("zombie_tables") or []:
        if not isinstance(tbl, dict):
            continue
        seq_scan = int(tbl.get("seq_scan") or 0)
        idx_scan = int(tbl.get("idx_scan") or 0)
        size_mb = _size_mb(tbl)
        rec = {
            "schema": sanitize_text(tbl.get("schema") or "public", 64),
            "table": sanitize_text(tbl.get("table") or "-", 96),
            "seq_scan": seq_scan,
            "idx_scan": idx_scan,
            "n_live_tup": int(tbl.get("n_live_tup") or 0),
            "size_mb": round(size_mb, 2),
        }
        zombie_tables.append(rec)
        fps.append(f"db:zombie-table:{rec['schema']}.{rec['table']}")

    zombie_tables.sort(key=lambda r: r["size_mb"], reverse=True)

    counts["db_unused_indexes"] = len(qualified_indexes)
    counts["db_zombie_tables"] = len(zombie_tables)
    snapshot = {
        "stats_reset_at": stats_reset_at,
        "stats_reset_days": int(float(global_stats_days)) if global_stats_days is not None else None,
        "min_index_mb": min_index_mb,
        "min_stats_days": min_stats_days,
        "filtered_out_indexes": filtered_out,
        "unused_indexes": qualified_indexes,
        "zombie_tables": zombie_tables,
        "note": sanitize_text(data.get("note") or "", 240),
    }
    return snapshot, counts, fps


def build_hotspots(
    churn: Dict[str, Dict[str, int]],
    complexity_by_file: Dict[str, float],
    dup_by_file: Dict[str, float],
) -> List[Dict[str, Any]]:
    all_files = set(churn.keys()) | set(complexity_by_file.keys()) | set(dup_by_file.keys())
    hotspots: List[Dict[str, Any]] = []
    for path in all_files:
        ch = churn.get(path) or {"commits": 0, "lines_changed": 0}
        commits = int(ch["commits"])
        lines_changed = int(ch["lines_changed"])
        cog = float(complexity_by_file.get(path, 0.0))
        dup = float(dup_by_file.get(path, 0.0))
        # Prioritize files with either complexity/duplication debt or actual churn.
        if commits == 0 and cog == 0.0 and dup == 0.0:
            continue
        score = compute_hotspot_score(commits, cog, dup)
        hotspots.append(
            {
                "path": path,
                "commits_90d": commits,
                "lines_changed_90d": lines_changed,
                "cognitive_complexity": round(cog, 2),
                "duplicated_lines": int(round(dup)),
                "score": round(score, 4),
            }
        )
    hotspots.sort(
        key=lambda h: (-h["score"], -h["commits_90d"], -h["lines_changed_90d"], h["path"])
    )
    return hotspots


def severity_rank(sev: str) -> int:
    s = sev.lower()
    if s in ("error", "high", "critical"):
        return 0
    if s in ("warning", "warn", "medium"):
        return 1
    return 2


def normalize_status_manifest(
    raw_status: Any,
    provided_flags: Dict[str, bool],
) -> Dict[str, Dict[str, str]]:
    manifest: Dict[str, Dict[str, str]] = {}
    if isinstance(raw_status, dict):
        # Support either {"tools": {...}} or flat {"knip": ...}
        source = raw_status.get("tools") if isinstance(raw_status.get("tools"), dict) else raw_status
        for k, v in source.items():
            name = normalize_tool_name(k)
            if isinstance(v, dict):
                status = str(v.get("status") or "skipped (n/a)").strip()
                manifest[name] = {
                    "status": status,
                    "reason": sanitize_text(v.get("reason") or "", 200),
                    "link": sanitize_text(v.get("link") or "", 300),
                }
            else:
                manifest[name] = {"status": str(v).strip(), "reason": "", "link": ""}

    for tool in ALL_TRACKED_TOOLS:
        if tool not in manifest:
            if provided_flags.get(tool):
                manifest[tool] = {"status": "ok", "reason": "", "link": ""}
            else:
                manifest[tool] = {
                    "status": "skipped (n/a)",
                    "reason": "未提供输入或未启用",
                    "link": "",
                }
    return manifest


def compute_delta_summary(
    current_metrics: Dict[str, int],
    current_fps: List[str],
    prev_baseline: Optional[Dict[str, Any]],
) -> Tuple[int, int]:
    if not isinstance(prev_baseline, dict):
        return 0, 0
    prev_fps = prev_baseline.get("findings_fingerprints")
    if isinstance(prev_fps, list):
        cur_set = set(current_fps)
        prev_set = set(str(x) for x in prev_fps)
        return len(cur_set - prev_set), len(prev_set - cur_set)
    prev_metrics = prev_baseline.get("metrics") or {}
    added = 0
    removed = 0
    for key, _ in METRIC_LABELS:
        if key in ("deletable_candidates", "refactor_hotspots"):
            continue
        diff = current_metrics.get(key, 0) - int(prev_metrics.get(key, 0) or 0)
        if diff > 0:
            added += diff
        elif diff < 0:
            removed += -diff
    return added, removed


def render_report(
    *,
    repo: str,
    week: str,
    sha: str,
    branch: str,
    run_url: str,
    elapsed: str,
    metrics: Dict[str, int],
    prev_baseline: Optional[Dict[str, Any]],
    deletable: List[Dict[str, Any]],
    hotspots: List[Dict[str, Any]],
    debt_items: List[Dict[str, Any]],
    db_snapshot: Optional[Dict[str, Any]],
    status_manifest: Dict[str, Dict[str, str]],
    added_count: int,
    removed_count: int,
) -> str:
    short_sha = sha[:12] if sha else "unknown"
    run_url_display = sanitize_text(run_url, 300) if run_url else "local/manual"
    elapsed_display = sanitize_text(elapsed, 64) if elapsed else "n/a"

    integrity_parts = []
    for tool in INTEGRITY_TOOLS:
        st = status_manifest.get(tool, {}).get("status", "skipped (n/a)")
        integrity_parts.append(f"{tool}: {st}")
    integrity_line = " | ".join(integrity_parts)

    deletable_total = len(deletable)
    hotspots_total = len(hotspots)

    lines: List[str] = [
        f"# 周度静态分析与技术债巡检 — {repo} ({week})",
        "",
        f"- 基线提交: `{short_sha}` (`{branch}`)",
        f"- 运行链接: {run_url_display}（耗时: {elapsed_display}）",
        f"- 执行完整性: {integrity_line}",
        f"- 摘要: 新增 +{added_count} / 消除 -{removed_count} 项；可直接删除候选 {deletable_total} 项；建议重构热点 {hotspots_total} 个。",
        "",
        "## 1. 指标趋势（对比上周基线）",
        "",
    ]

    prev_metrics = prev_baseline.get("metrics") if isinstance(prev_baseline, dict) else None
    prev_week = prev_baseline.get("week", "上周基线") if isinstance(prev_baseline, dict) else None
    if isinstance(prev_metrics, dict):
        lines.append(f"对比基线: `{prev_week}` (`{str(prev_baseline.get('sha', 'unknown'))[:12]}`)")
        lines.append("")
        lines.append("| 指标 | 上周 | 本周 | 变化 |")
        lines.append("| --- | ---: | ---: | ---: |")
        for key, label in METRIC_LABELS:
            cur = metrics.get(key, 0)
            prev = int(prev_metrics.get(key, 0) or 0)
            if cur == 0 and prev == 0 and key not in ("deletable_candidates", "refactor_hotspots"):
                continue
            delta = cur - prev
            delta_s = f"+{delta}" if delta > 0 else str(delta)
            lines.append(f"| {label} | {prev} | {cur} | {delta_s} |")
    else:
        lines.append("无上周基线（首周采集，已生成当前基线供下周对比）。")
        lines.append("")
        lines.append("| 指标 | 本周 |")
        lines.append("| --- | ---: |")
        for key, label in METRIC_LABELS:
            cur = metrics.get(key, 0)
            if cur == 0 and key not in ("deletable_candidates", "refactor_hotspots"):
                continue
            lines.append(f"| {label} | {cur} |")

    lines.extend(["", "## 2. 本周可立刻删除 Top 10（死代码 / 孤儿文件 / 僵尸依赖）", ""])
    if deletable:
        lines.append("| # | 工具 | 类型 | 目标 | 依据 | 置信度 |")
        lines.append("| ---: | --- | --- | --- | --- | --- |")
        for idx, item in enumerate(deletable[:10], start=1):
            lines.append(
                f"| {idx} | {item['tool']} | {item['kind']} | `{sanitize_text(item['target'], 140)}` | {sanitize_text(item['reason'], 120)} | {item['confidence']} |"
            )
    else:
        lines.append("无")

    lines.extend(["", "## 3. 重构热点 Top 10（近 90 天 Churn × 复杂度 / 重复度）", ""])
    lines.append("评分公式: `score = log2(1 + commits_90d) * (1 + cognitive_complexity/20 + duplicated_lines/50)`")
    lines.append("")
    if hotspots:
        lines.append("| # | 文件 | 90d Commits | 90d 变更行 | 认知复杂度 | 重复行 | 热点评分 |")
        lines.append("| ---: | --- | ---: | ---: | ---: | ---: | ---: |")
        for idx, hs in enumerate(hotspots[:10], start=1):
            lines.append(
                f"| {idx} | `{sanitize_text(hs['path'], 140)}` | {hs['commits_90d']} | {hs['lines_changed_90d']} | {hs['cognitive_complexity']:.1f} | {hs['duplicated_lines']} | {hs['score']:.2f} |"
            )
    else:
        lines.append("无")

    lines.extend(["", "## 4. 历史遗留债 / 架构违规 Top 10（Opengrep / depcruise / KubeLinter）", ""])
    if debt_items:
        sorted_debt = sorted(
            debt_items,
            key=lambda d: (severity_rank(d["severity"]), d["tool"], d["rule"], d["location"]),
        )
        lines.append("| # | 工具 | 严重度 | 规则 | 位置 | 说明 |")
        lines.append("| ---: | --- | --- | --- | --- | --- |")
        for idx, item in enumerate(sorted_debt[:10], start=1):
            lines.append(
                f"| {idx} | {item['tool']} | {item['severity']} | `{sanitize_text(item['rule'], 80)}` | `{sanitize_text(item['location'], 120)}` | {sanitize_text(item['message'], 120)} |"
            )
    else:
        lines.append("无")

    lines.extend(["", "## 5. 数据库健康快照（仅含 DB 巡检仓展示，脱敏聚合）", ""])
    if db_snapshot is None:
        lines.append("不适用（本仓库未启用只读 DB 巡检，或未提供脱敏快照）。")
    else:
        reset_days = db_snapshot.get("stats_reset_days")
        reset_days_s = f"{reset_days} 天" if reset_days is not None else "未知"
        lines.append(
            f"- 统计窗口: `stats_reset_at = {db_snapshot['stats_reset_at']}`（距今 {reset_days_s}）"
        )
        lines.append(
            f"- 过滤阈值: `idx_scan = 0`、非主键/非唯一、大小 `>= {db_snapshot['min_index_mb']:.0f}MB`、`stats_reset >= {db_snapshot['min_stats_days']}d`（已过滤不符合阈值项: {db_snapshot['filtered_out_indexes']}）"
        )
        if reset_days is not None and reset_days < db_snapshot["min_stats_days"]:
            lines.append(
                f"- **警告**: 当前统计窗口不足 {db_snapshot['min_stats_days']} 天，以下结果仅供参考，严禁据此清理索引。"
            )
        lines.append("")
        lines.append("### 5.1 未使用索引（Top 10）")
        lines.append("")
        if db_snapshot["unused_indexes"]:
            lines.append("| # | Schema.Table | 索引 | 大小 (MB) | idx_scan | stats_reset (d) |")
            lines.append("| ---: | --- | --- | ---: | ---: | ---: |")
            for idx, rec in enumerate(db_snapshot["unused_indexes"][:10], start=1):
                lines.append(
                    f"| {idx} | `{rec['schema']}.{rec['table']}` | `{rec['index']}` | {rec['size_mb']:.2f} | {rec['idx_scan']} | {rec['stats_reset_days']} |"
                )
        else:
            lines.append("无符合阈值项")
        lines.append("")
        lines.append("### 5.2 僵尸表（Top 10）")
        lines.append("")
        if db_snapshot["zombie_tables"]:
            lines.append("| # | Schema.Table | seq_scan | idx_scan | 估算行数 | 大小 (MB) |")
            lines.append("| ---: | --- | ---: | ---: | ---: | ---: |")
            for idx, rec in enumerate(db_snapshot["zombie_tables"][:10], start=1):
                lines.append(
                    f"| {idx} | `{rec['schema']}.{rec['table']}` | {rec['seq_scan']} | {rec['idx_scan']} | {rec['n_live_tup']} | {rec['size_mb']:.2f} |"
                )
        else:
            lines.append("无")
        lines.append("")
        lines.append(
            "> **谨慎提示**：索引清理必须经过人工评审与业务确认，在低峰窗口使用 `DROP INDEX CONCURRENTLY` 并提前保留回建 DDL；本报告为只读脱敏聚合，严禁自动执行任何 DDL。"
        )
        if db_snapshot.get("note"):
            lines.append(f"> 备注: {db_snapshot['note']}")

    lines.extend(["", "## 6. 未运行 / 失败项与排查链接", ""])
    non_ok: List[Tuple[str, Dict[str, str]]] = []
    seen = set()
    for tool in ALL_TRACKED_TOOLS:
        info = status_manifest.get(tool)
        if info and info.get("status", "").lower() != "ok":
            non_ok.append((tool, info))
            seen.add(tool)
    for tool, info in sorted(status_manifest.items()):
        if tool not in seen and info.get("status", "").lower() != "ok":
            non_ok.append((tool, info))

    if not non_ok:
        lines.append("无")
    else:
        lines.append("| 工具 | 状态 | 原因 | 排查链接 |")
        lines.append("| --- | --- | --- | --- |")
        for tool, info in non_ok:
            reason = info.get("reason") or "-"
            link = info.get("link") or run_url_display or "-"
            lines.append(f"| `{tool}` | {info['status']} | {sanitize_text(reason, 180)} | {sanitize_text(link, 240)} |")

    lines.append("")
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Render 6-section weekly static-analysis & tech-debt Markdown report (stdlib only)."
    )
    p.add_argument("--knip", help="Path to knip JSON output")
    p.add_argument("--deadcode", help="Path to Go deadcode JSON output")
    p.add_argument("--deadcode-test", help="Path to Go deadcode -test JSON output")
    p.add_argument("--golangci", help="Path to golangci-lint JSON output")
    p.add_argument("--jscpd", help="Path to jscpd JSON output")
    p.add_argument("--depcruise", help="Path to dependency-cruiser JSON output")
    p.add_argument("--opengrep", help="Path to Opengrep JSON output")
    p.add_argument("--sqlfluff", help="Path to SQLFluff JSON output")
    p.add_argument("--squawk", help="Path to Squawk JSON output")
    p.add_argument("--kubelinter", help="Path to KubeLinter JSON output")
    p.add_argument("--flux-local", help="Path to flux-local JSON output")
    p.add_argument("--db-readonly", help="Path to redacted read-only DB snapshot JSON")
    p.add_argument("--flutter-analyze", help="Path to dart analyze --format=json output")
    p.add_argument("--dart-code-linter", help="Path to merged dart_code_linter JSON output")
    p.add_argument("--status-json", help="Path to tool execution status manifest JSON")
    p.add_argument("--prev-baseline-json", help="Path to previous week baseline JSON")
    p.add_argument("--repo", default="unknown/unknown", help="Repository label (<org>/<repo>)")
    p.add_argument("--sha", default="", help="Baseline commit SHA")
    p.add_argument("--branch", default="main", help="Baseline branch name")
    p.add_argument("--week", default="", help="ISO week label (e.g. 2026-W52)")
    p.add_argument("--run-url", default="", help="GitHub Actions run URL")
    p.add_argument("--elapsed", default="", help="Workflow elapsed time (e.g. 1m 42s)")
    p.add_argument("--git-repo", default="", help="Git repository path for 90-day churn calculation")
    p.add_argument("--churn-days", type=int, default=90, help="Days lookback for git churn (default 90)")
    p.add_argument("--min-index-mb", type=float, default=16.0, help="Minimum unused index size in MB (default 16)")
    p.add_argument("--min-stats-days", type=int, default=30, help="Minimum stats_reset window in days (default 30)")
    p.add_argument("--output", default="", help="Output Markdown path (defaults to stdout)")
    p.add_argument("--output-baseline-json", default="", help="Optional path to emit current baseline JSON")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    week = args.week.strip() or current_iso_week()

    # Track load errors explicitly without silently swallowing failures.
    parse_errors: Dict[str, str] = {}
    tool_files: Dict[str, Optional[str]] = {
        "knip": args.knip,
        "deadcode": args.deadcode,
        "deadcode-test": args.deadcode_test,
        "golangci-lint": args.golangci,
        "jscpd": args.jscpd,
        "depcruise": args.depcruise,
        "opengrep": args.opengrep,
        "sqlfluff": args.sqlfluff,
        "squawk": args.squawk,
        "kubelinter": args.kubelinter,
        "flux-local": args.flux_local,
        "db-readonly": args.db_readonly,
        "flutter-analyze": args.flutter_analyze,
        "dart-code-linter": args.dart_code_linter,
    }
    loaded: Dict[str, Any] = {}
    provided_flags: Dict[str, bool] = {}
    for tool, fpath in tool_files.items():
        if fpath:
            provided_flags[tool] = True
            data, err = load_json_file(fpath)
            if err:
                parse_errors[tool] = err
                loaded[tool] = None
            else:
                loaded[tool] = data
        else:
            provided_flags[tool] = False
            loaded[tool] = None

    raw_status, status_err = load_json_file(args.status_json)
    if status_err:
        print(f"warning: {status_err}", file=sys.stderr)
    prev_baseline, prev_err = load_json_file(args.prev_baseline_json)
    if prev_err:
        print(f"warning: {prev_err}", file=sys.stderr)

    status_manifest = normalize_status_manifest(raw_status, provided_flags)
    for tool, err in parse_errors.items():
        status_manifest[tool] = {
            "status": "failed",
            "reason": err,
            "link": status_manifest.get(tool, {}).get("link", ""),
        }

    metrics: Dict[str, int] = {k: 0 for k, _ in METRIC_LABELS}
    deletable: List[Dict[str, Any]] = []
    debt_items: List[Dict[str, Any]] = []
    complexity_by_file: Dict[str, float] = {}
    dup_by_file: Dict[str, float] = {}
    fingerprints: List[str] = []

    if loaded["knip"] is not None:
        d, c, fp = parse_knip(loaded["knip"])
        deletable.extend(d)
        metrics.update(c)
        fingerprints.extend(fp)

    if loaded["deadcode"] is not None:
        d, c, fp = parse_deadcode(loaded["deadcode"], "deadcode", "deadcode_funcs")
        deletable.extend(d)
        metrics.update(c)
        fingerprints.extend(fp)

    if loaded["deadcode-test"] is not None:
        d, c, fp = parse_deadcode(loaded["deadcode-test"], "deadcode-test", "deadcode_test_funcs")
        deletable.extend(d)
        metrics.update(c)
        fingerprints.extend(fp)

    if loaded["golangci-lint"] is not None:
        d, debt, cog, c, fp = parse_golangci(loaded["golangci-lint"])
        deletable.extend(d)
        debt_items.extend(debt)
        for k, v in cog.items():
            complexity_by_file[k] = complexity_by_file.get(k, 0.0) + v
        metrics.update(c)
        fingerprints.extend(fp)

    if loaded["jscpd"] is not None:
        dup, c, fp = parse_jscpd(loaded["jscpd"])
        for k, v in dup.items():
            dup_by_file[k] = dup_by_file.get(k, 0.0) + v
        metrics.update(c)
        fingerprints.extend(fp)

    if loaded["depcruise"] is not None:
        debt, c, fp = parse_depcruise(loaded["depcruise"])
        debt_items.extend(debt)
        metrics.update(c)
        fingerprints.extend(fp)

    if loaded["opengrep"] is not None:
        debt, c, fp = parse_opengrep(loaded["opengrep"])
        debt_items.extend(debt)
        metrics.update(c)
        fingerprints.extend(fp)

    if loaded["sqlfluff"] is not None:
        c, fp = parse_sqlfluff(loaded["sqlfluff"])
        metrics.update(c)
        fingerprints.extend(fp)

    if loaded["squawk"] is not None:
        debt, c, fp = parse_squawk(loaded["squawk"])
        debt_items.extend(debt)
        metrics.update(c)
        fingerprints.extend(fp)

    if loaded["kubelinter"] is not None:
        debt, c, fp = parse_kubelinter(loaded["kubelinter"])
        debt_items.extend(debt)
        metrics.update(c)
        fingerprints.extend(fp)

    if loaded["flux-local"] is not None:
        debt, c, fp = parse_flux_local(loaded["flux-local"])
        debt_items.extend(debt)
        metrics.update(c)
        fingerprints.extend(fp)

    if loaded["flutter-analyze"] is not None:
        d, debt, c, fp = parse_flutter_analyze(loaded["flutter-analyze"])
        deletable.extend(d)
        debt_items.extend(debt)
        metrics.update(c)
        fingerprints.extend(fp)

    if loaded["dart-code-linter"] is not None:
        d, debt, cog, c, fp = parse_dart_code_linter(loaded["dart-code-linter"])
        deletable.extend(d)
        debt_items.extend(debt)
        for k, v in cog.items():
            complexity_by_file[k] = complexity_by_file.get(k, 0.0) + v
        metrics.update(c)
        fingerprints.extend(fp)

    db_snapshot = None
    if loaded["db-readonly"] is not None:
        db_snapshot, c, fp = parse_db_readonly(
            loaded["db-readonly"],
            min_index_mb=args.min_index_mb,
            min_stats_days=args.min_stats_days,
        )
        metrics.update(c)
        fingerprints.extend(fp)

    churn = compute_git_churn(args.git_repo, days=args.churn_days)
    hotspots = build_hotspots(churn, complexity_by_file, dup_by_file)

    metrics["deletable_candidates"] = len(deletable)
    metrics["refactor_hotspots"] = len(hotspots)

    added_count, removed_count = compute_delta_summary(
        metrics,
        fingerprints,
        prev_baseline if isinstance(prev_baseline, dict) else None,
    )

    report = render_report(
        repo=args.repo,
        week=week,
        sha=args.sha,
        branch=args.branch,
        run_url=args.run_url,
        elapsed=args.elapsed,
        metrics=metrics,
        prev_baseline=prev_baseline if isinstance(prev_baseline, dict) else None,
        deletable=deletable,
        hotspots=hotspots,
        debt_items=debt_items,
        db_snapshot=db_snapshot,
        status_manifest=status_manifest,
        added_count=added_count,
        removed_count=removed_count,
    )

    if args.output_baseline_json:
        baseline_payload = {
            "schema_version": "1",
            "repo": args.repo,
            "week": week,
            "sha": args.sha,
            "branch": args.branch,
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
            "metrics": metrics,
            "findings_fingerprints": sorted(set(fingerprints)),
            "status": status_manifest,
        }
        out_b = Path(args.output_baseline_json)
        out_b.parent.mkdir(parents=True, exist_ok=True)
        tmp_b = out_b.with_suffix(out_b.suffix + ".tmp")
        tmp_b.write_text(json.dumps(baseline_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_b, out_b)

    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = out_p.with_suffix(out_p.suffix + ".tmp")
        tmp_p.write_text(report, encoding="utf-8")
        os.replace(tmp_p, out_p)
    else:
        sys.stdout.write(report)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
