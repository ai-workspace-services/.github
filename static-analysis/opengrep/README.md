# Shared Opengrep Legacy & Supply-Chain Rule Pack

This directory hosts the shared, LGPL-2.1-compatible [Opengrep](https://github.com/opengrep/opengrep) rule pack for repositories across `shipyard-kit` and `cloud-neutral-infra`.

All rules use the portable Semgrep/Opengrep YAML rule schema (`languages: [generic]`) so they run identically across Go, TypeScript, Python, Shell, YAML, and Markdown without language-specific AST parsers.

## Local CLI Usage

```bash
# Scan the current repository
opengrep scan --config static-analysis/opengrep/legacy-rules.yaml .

# Scan only files changed relative to origin/main
opengrep scan \
  --config static-analysis/opengrep/legacy-rules.yaml \
  $(git diff --name-only --diff-filter=ACMR origin/main...HEAD)

# Validate rule syntax & fixture tests (no Opengrep binary required)
python3 static-analysis/opengrep/tests/test_legacy_rules.py
```

## Rollout Layers

| Layer | Trigger & Scope | Failure Policy | Purpose |
| --- | --- | --- | --- |
| **Layer 2 — PR Diff Gate** | Pull requests, scanning added/changed lines or changed files only (`origin/main...HEAD`) | Block merge on `ERROR`; annotate `WARNING` | Prevent new legacy org references, unpinned `curl \| tar` downloads, legacy Semgrep actions, and new APISIX deployments from entering `main`. |
| **Layer 3 — Weekly Audit** | Scheduled weekly full-repo scan across default branches | Non-blocking report / issue triage | Track remaining legacy references (historical docs, coupled compatibility shims, API contracts) and verify progressive burn-down. |

## Scoped Exclusions

Every rule excludes:
- `docs/archive/**`
- `CHANGELOG*`
- `*.lock` (plus `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `go.sum`, `Cargo.lock`, `poetry.lock`, `uv.lock`)
- `static-analysis/opengrep/**` (the rule pack, README, and fixture tests themselves)

## Rule IDs & Remediation

| Rule ID | Severity | Scope | Remediation |
| --- | --- | --- | --- |
| `legacy-org-x-evor` | `ERROR` | All files | Replace `x-evor/` org and GHCR image references with `shipyard-kit/` or `cloud-neutral-infra/`. |
| `legacy-org-haitaopanhq` | `ERROR` | All files | Replace `haitaopanhq/` references with `shipyard-kit/` or `cloud-neutral-infra/`. |
| `legacy-org-cloud-neutral-toolkit` | `WARNING` | All files | Migrate active `cloud-neutral-toolkit/` repo, Giscus, and image references to `shipyard-kit/` or `cloud-neutral-infra/`. |
| `legacy-org-ai-workspace-services` | `ERROR` | All files | Replace `ai-workspace-services/` checkout, image, and metadata references with `shipyard-kit/`. |
| `legacy-gcp-project-xzerolab` | `ERROR` | All files | Remove hardcoded `xzerolab` GCP project IDs and source the target project from GitOps/Vault. |
| `legacy-action-returntocorp-semgrep` | `ERROR` | All files | Replace `returntocorp/semgrep` / `returntocorp/semgrep-action` with Opengrep (LGPL-2.1). |
| `retired-gateway-apisix` | `WARNING` | All files | APISIX is superseded by `fluxgate` (and Caddy/Xray Unix sockets on regional edge nodes). Avoid new APISIX runtime/deploy references; harmless prose negations (e.g. `V2 不部署 APISIX`) are not flagged. |
| `gha-unverified-curl-tar-binary` | `ERROR` | `.github/workflows/*.{yml,yaml}` | Verify the downloaded tarball with `echo "<sha256>  <file>" \| sha256sum -c -` before running `tar -x...` in the same step. |

## Adding or Updating Rules

1. Keep rule IDs stable (`kebab-case`) and unique.
2. Include `paths.exclude` for archived docs, changelogs, lockfiles, and `static-analysis/opengrep/**`.
3. Add both positive (should match) and negative (should not match) fixtures in `tests/test_legacy_rules.py`.
4. Run `python3 static-analysis/opengrep/tests/test_legacy_rules.py` before opening a PR.
