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

## `render_surface_audit.py`

Pure standard-library Python 3.9+ CLI backing `.github/workflows/reusable-surface-audit.yml`. Consumes `surface-inventory.json` from `shipyard-kit/portal`'s `scripts/discover-surface-inventory.mjs` (both schema `1.0.0` and extended `1.1.0+` schemas).

```bash
/usr/bin/python3 static-analysis/scripts/render_surface_audit.py \
  --inventory-json .audit-out/surface-inventory.json \
  --config static-analysis/templates/configs/surface-audit.yaml \
  --prev-baseline-json .audit-baseline/prev-baseline.json \
  --week 2026-W52 \
  --run-url "https://github.com/shipyard-kit/.github/actions/runs/123456" \
  --output .audit-out/surface-audit-report.md \
  --output-baseline-json .audit-out/surface-audit-baseline.json
```

Key behaviors:
- Emits all 5 core summary tables (`kind x repo`, SSR boundary matrix for `frontend_page`/`bff_api`, backend `repo x disposition`, `converge_to_core_v1` across the 4 Core API v1 contract groups, and global `surfaceLayer`/`authMode`/`disposition` + `boundaryDrifts[]`).
- Tracks all 3 extended interface categories (`webhook_async_event`, `independent_service_api` including `fluxgate` superseding archived `frontend-router`, and `non_http_surface` covering MCP tools, Client/DeepLink/A2A protocols, and DB contracts linked to `pg-unused-objects.sql`).
- Computes Week-over-Week metric deltas plus added/removed boundary drifts & legacy cutover endpoints, surfaces `missingSources` / `missingExtendedSources` / `nonMainSources` warnings, and writes atomic baseline JSON compatible with `upsert_weekly_issue.sh --label surface-audit`.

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
