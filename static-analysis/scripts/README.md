# Static Analysis Report & Issue Scripts

Read-only, analyze-only helpers backing `.github/workflows/reusable-static-audit.yml`.
These scripts **never** modify target repository code, open auto-fix PRs, or push commits.

## `render_weekly_report.py`

Pure standard-library Python 3.9+ CLI (tested with `/usr/bin/python3` — zero third-party dependencies).

```bash
/usr/bin/python3 static-analysis/scripts/render_weekly_report.py \
  --repo shipyard-kit/portal \
  --sha "$(git rev-parse HEAD)" \
  --branch main \
  --week 2026-W52 \
  --run-url "https://github.com/shipyard-kit/portal/actions/runs/123456" \
  --elapsed "1m 42s" \
  --git-repo . \
  --knip reports/knip.json \
  --jscpd reports/jscpd.json \
  --depcruise reports/depcruise.json \
  --opengrep reports/opengrep.json \
  --status-json reports/status.json \
  --prev-baseline-json baseline/prev-baseline.json \
  --output reports/weekly-report.md \
  --output-baseline-json reports/baseline.json
```

Supported optional tool JSON inputs:
- `--knip`, `--deadcode`, `--deadcode-test`, `--golangci`, `--jscpd`, `--depcruise`, `--opengrep`, `--sqlfluff`, `--squawk`, `--kubelinter`, `--flux-local`, `--db-readonly`

Key behaviors:
- Emits the exact 6-section Markdown report (`指标趋势`, `可立刻删除 Top 10`, `重构热点 Top 10`, `历史遗留债 / 架构违规 Top 10`, `数据库健康快照`, `未运行 / 失败项与排查链接`).
- Uses the exact hotspot score formula: `log2(1 + commits_90d) * (1 + cognitive_complexity/20 + duplicated_lines/50)`.
- Records every skipped or failed tool with reason and link in Section 6 (never silently hides gaps); prints `无` when all tools report `ok`.
- Redacts accidental DSNs/credentials from report text and enforces DB thresholds (`idx_scan = 0`, non-PK/unique, `>= 16MB`, `stats_reset >= 30d`).
- Writes `--output-baseline-json` atomically so future weeks can diff trends and added/removed finding counts.

## `upsert_weekly_issue.sh`

POSIX/bash helper using `gh` CLI to idempotently create or update the weekly audit issue by label (default `tech-debt-audit`) and title marker `[org/repo] YYYY-Www`.

```bash
# Preview without calling GitHub API
bash static-analysis/scripts/upsert_weekly_issue.sh \
  --repo shipyard-kit/portal \
  --week 2026-W52 \
  --body-file reports/weekly-report.md \
  --label tech-debt-audit \
  --dry-run
```

## Local Tests

```bash
/usr/bin/python3 -m unittest discover -s static-analysis/tests -p 'test_*.py' -v
```
