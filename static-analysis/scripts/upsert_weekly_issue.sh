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
  --dry-run               Print intended gh command without mutating GitHub Issues
  -h, --help              Show this help message
EOF
}

REPO=""
WEEK=""
BODY_FILE=""
LABEL="tech-debt-audit"
TITLE_PREFIX="周度静态分析与技术债巡检"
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

MARKER="[${REPO}] ${WEEK}"
TITLE="${TITLE_PREFIX} — ${REPO} (${WEEK}) ${MARKER}"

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
    --body-file "$BODY_FILE"
else
  echo "Creating new issue in ${REPO} for ${WEEK}"
  gh issue create \
    --repo "$REPO" \
    --label "$LABEL" \
    --title "$TITLE" \
    --body-file "$BODY_FILE"
fi
