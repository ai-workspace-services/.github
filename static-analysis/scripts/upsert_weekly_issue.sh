#!/usr/bin/env bash
set -euo pipefail

# Idempotently create or update a weekly static-analysis & tech-debt audit GitHub Issue.
# Search key: label (default: tech-debt-audit) + exact title marker "[repo] YYYY-Www".
# Analyze-only helper: never modifies repository files, branches, or PRs.

usage() {
  cat <<'EOF'
Usage:
  upsert_weekly_issue.sh --repo <org/repo> --week <YYYY-Www> --body-file <path> [options]

Options:
  --repo <org/repo>       Target GitHub repository (required)
  --week <YYYY-Www>       ISO week identifier, e.g. 2026-W52 (required)
  --body-file <path>      Path to rendered Markdown report (required)
  --label <label>         Issue label used for grouping (default: tech-debt-audit)
  --title-prefix <text>   Optional title prefix (default: 周度静态分析与技术债巡检)
  --mode <rolling|weekly> Issue lifecycle mode (default: rolling — one pinned Issue per repo)
  --baseline-json <path>  Optional baseline.json embedded as HTML comment for week-over-week diffs
  --dry-run               Print intended gh command without mutating GitHub Issues
  -h, --help              Show this help message
EOF
}

REPO=""
WEEK=""
BODY_FILE=""
LABEL="tech-debt-audit"
TITLE_PREFIX="周度静态分析与技术债巡检"
MODE="rolling"
BASELINE_JSON=""
DRY_RUN="false"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo)
      REPO="${2:-}"
      shift 2
      ;;
    --week)
      WEEK="${2:-}"
      shift 2
      ;;
    --body-file)
      BODY_FILE="${2:-}"
      shift 2
      ;;
    --label)
      LABEL="${2:-}"
      shift 2
      ;;
    --title-prefix)
      TITLE_PREFIX="${2:-}"
      shift 2
      ;;
    --mode)
      MODE="${2:-}"
      shift 2
      ;;
    --baseline-json)
      BASELINE_JSON="${2:-}"
      shift 2
      ;;
    --dry-run)
      DRY_RUN="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "ERROR: Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$REPO" || -z "$WEEK" || -z "$BODY_FILE" ]]; then
  echo "ERROR: --repo, --week, and --body-file are required." >&2
  usage >&2
  exit 2
fi

if [[ ! -f "$BODY_FILE" ]]; then
  echo "ERROR: body file does not exist: $BODY_FILE" >&2
  exit 2
fi

if [[ "$MODE" == "rolling" ]]; then
  MARKER="[${REPO}] [rolling-audit]"
  TITLE="${TITLE_PREFIX} — ${REPO} (滚动趋势汇总 / 最新: ${WEEK}) ${MARKER}"
elif [[ "$MODE" == "weekly" ]]; then
  MARKER="[${REPO}] ${WEEK}"
  TITLE="${TITLE_PREFIX} — ${REPO} (${WEEK}) ${MARKER}"
else
  echo "ERROR: --mode must be 'rolling' or 'weekly' (got: ${MODE})" >&2
  exit 2
fi

EFFECTIVE_BODY_FILE="$BODY_FILE"
if [[ -n "$BASELINE_JSON" && -f "$BASELINE_JSON" ]]; then
  TMP_BODY="$(mktemp)"
  trap 'rm -f "$TMP_BODY"' EXIT
  cp "$BODY_FILE" "$TMP_BODY"
  python3 - "$BASELINE_JSON" "$TMP_BODY" <<'PYEOF'
import json, pathlib, sys
baseline = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
body_path = pathlib.Path(sys.argv[2])
body = body_path.read_text(encoding="utf-8")
# Reserve space for the HTML comment inside GitHub's 65536-char Issue body limit.
MAX_TOTAL = 64000
compact = json.dumps(baseline, ensure_ascii=False, separators=(",", ":"))
comment = "\n\n<!-- static-audit-baseline:" + compact + " -->\n"
if len(body) + len(comment) > MAX_TOTAL:
    # Keep compact numeric/metadata summary only so week-over-week metric deltas still work.
    slim = {
        k: v for k, v in baseline.items()
        if isinstance(v, (int, float, str, bool)) or v is None
        or k in ("metrics", "counts", "week", "repo", "sha", "branch", "summary")
    }
    compact = json.dumps(slim, ensure_ascii=False, separators=(",", ":"))
    comment = "\n\n<!-- static-audit-baseline:" + compact + " -->\n"
if len(body) + len(comment) > MAX_TOTAL:
    keep = max(0, MAX_TOTAL - len(comment) - 120)
    body = body[:keep] + "\n\n> *(Report truncated to fit GitHub Issue 65,536-char limit; see workflow artifact for full Markdown.)*\n"
body_path.write_text(body + comment, encoding="utf-8")
PYEOF
  EFFECTIVE_BODY_FILE="$TMP_BODY"
fi

if [[ "$DRY_RUN" == "true" ]]; then
  echo "[dry-run] repo: ${REPO}"
  echo "[dry-run] label: ${LABEL}"
  echo "[dry-run] marker: ${MARKER}"
  echo "[dry-run] title: ${TITLE}"
  echo "[dry-run] body-file: ${BODY_FILE}"
  echo "[dry-run] gh issue list --repo \"${REPO}\" --label \"${LABEL}\" --state all --limit 100 --json number,title"
  echo "[dry-run] if match found: gh issue edit <number> --repo \"${REPO}\" --title \"${TITLE}\" --body-file \"${BODY_FILE}\""
  echo "[dry-run] else: gh issue create --repo \"${REPO}\" --label \"${LABEL}\" --title \"${TITLE}\" --body-file \"${BODY_FILE}\""
  exit 0
fi

if ! command -v gh >/dev/null 2>&1; then
  echo "ERROR: gh CLI is required when not running with --dry-run." >&2
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 is required to parse gh JSON output safely." >&2
  exit 1
fi

ISSUES_JSON="$(gh issue list \
  --repo "$REPO" \
  --label "$LABEL" \
  --state all \
  --limit 100 \
  --json number,title)"

EXISTING_NUMBER="$(
  ISSUES_JSON="$ISSUES_JSON" MARKER="$MARKER" python3 - <<'PY'
import json, os, sys
marker = os.environ["MARKER"]
issues = json.loads(os.environ["ISSUES_JSON"] or "[]")
for item in issues:
    title = str(item.get("title") or "")
    if marker in title:
        print(item.get("number", ""))
        break
PY
)"

if [[ -n "$EXISTING_NUMBER" ]]; then
  echo "Updating existing issue #${EXISTING_NUMBER} in ${REPO} for ${WEEK}"
  gh issue edit "$EXISTING_NUMBER" \
    --repo "$REPO" \
    --title "$TITLE" \
    --body-file "$EFFECTIVE_BODY_FILE"
else
  echo "Creating new issue in ${REPO} for ${WEEK}"
  gh issue create \
    --repo "$REPO" \
    --label "$LABEL" \
    --title "$TITLE" \
    --body-file "$EFFECTIVE_BODY_FILE"
fi
