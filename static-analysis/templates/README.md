# Reusable Static-Analysis Templates & 3-Phase Onboarding Guide

Analyze-only configuration templates, read-only SQL catalog audit script, and copy-pasteable weekly caller workflows for **shipyard-kit**, **cloud-neutral-infra**, and **shipyard-products**.

> **Shared foundation location**: `shipyard-kit/.github`
> - Reusable workflow engine: `.github/workflows/reusable-static-audit.yml`
> - Shared Opengrep rule pack (8 LGPL-2.1 rules): `static-analysis/opengrep/legacy-rules.yaml`
> - Templates & caller workflows (this directory): `static-analysis/templates/`

---

## 1. Strict Read-Only Guardrails

1. **Analyze-only (只分析不修复)**: Every template, workflow, and script runs in report-only mode. **Zero** `--fix`, `--write`, auto-format, or automated refactoring steps are allowed.
2. **No PR write-back commits**: Weekly workflows run with `permissions: contents: read`. Optional issue upsert (`upsert_issue: true`, `issues: write`) is disabled by default (`false`).
3. **No secrets, no superuser DB credentials**: `weekly-db-readonly.yml` is gated behind `if: vars.ENABLE_DB_READONLY_AUDIT == 'true'` and MUST receive a least-privilege read-only role DSN pointing to a **read replica** via Vault OIDC.
4. **`DROP INDEX CONCURRENTLY` caution**: `pg-unused-objects.sql` inspects catalog metadata only (`pg_stat_user_indexes`, `pg_stat_user_tables`, `pg_relation_size`, `pg_stat_database.stats_reset`). It enforces `idx_scan = 0`, non-PK/non-unique, `>= 16 MB`, and `stats_reset >= 30 days`. Never drop indexes automatically: verify primary vs. replica scan counts and batch/seasonal workloads first, then execute `CONCURRENTLY` manually outside a transaction block with a rollback DDL saved.
5. **No historical migration rewrites**: `.sqlfluff` runs in report-only debt mode and `.squawk.toml` targets incremental `*.up.sql` migrations only (excluding `sql/migrations/tests/` and `sql/init/`). Never bulk-reformat applied migrations.
6. **GitOps remains YAML-only**: Target GitOps repositories (`cloud-neutral-infra/gitops`) copy only `.kube-linter.yaml` and the caller workflow YAML. Zero `.json` config files or custom shell audit scripts are added to `gitops`.
7. **Non-core audit callers use `@main`**: Pilot read-only weekly audit caller workflows reference `shipyard-kit/.github/.github/workflows/reusable-static-audit.yml@main` for zero-friction template updates. Core release/deploy workflows and all actions/binaries inside `reusable-static-audit.yml` remain strictly pinned to commit SHAs and official SHA-256 digests.

---

## 2. Three-Phase Onboarding Plan & Pilot Matrix

| Phase | Goal | Pilot Repo(s) | Tooling & Templates | Caller Workflow |
| --- | --- | --- | --- | --- |
| **Phase 1** | **立刻能删代码** (Quick wins: dead files, unreachable functions, legacy org/supply-chain rules) | `shipyard-kit/portal` | `knip` (`configs/knip.yaml`) + shared 8 Opengrep rules (`static-analysis/opengrep/legacy-rules.yaml`) | `workflows/weekly-ts-nextjs.yml` |
| **Phase 1** | 立刻能删代码 | `shipyard-kit/xconnect-controller` | `deadcode -test` + `deadcode` + shared 8 Opengrep rules | `workflows/weekly-go-service.yml` |
| **Phase 1** | 立刻能删代码 | `shipyard-kit/accounts` | `deadcode ./cmd/...` + `go vet` + shared 8 Opengrep rules | `workflows/weekly-go-service.yml` |
| **Phase 2** | **指导重构拆解** (Architecture boundaries, duplication, 90d Churn hotspot ranking) | `shipyard-kit/portal` | `dependency-cruiser` (`configs/dependency-cruiser.cjs`) + `jscpd` (`configs/jscpd.yaml`) | `workflows/weekly-ts-nextjs.yml` |
| **Phase 2** | 指导重构拆解 | `shipyard-kit/xconnect-controller`, `shipyard-kit/accounts` | `golangci-lint` Go `1.25.1` (`configs/golangci.yml`) + `jscpd` (`configs/jscpd.yaml`) | `workflows/weekly-go-service.yml` |
| **Phase 2** | 指导重构拆解 | Flutter / Dart UI repos (opt-in) | `analysis_options.yaml` (`configs/analysis_options.yaml`) + `flutter analyze` + `dart_code_linter` (`enable_flutter_analyze` / `enable_dart_code_linter`, default `false`) + `jscpd` (`configs/jscpd.yaml`) | `workflows/weekly-flutter-dart.yml` |
| **Phase 3** | **配置与 DB 债** (YAML-only infra lint, incremental DDL safety, read-only DB catalog health) | `cloud-neutral-infra/gitops` | YAML-only: `.kube-linter.yaml` (`configs/kube-linter.yaml`) + `kubeconform` + `flux-local` + `actionlint` (zero `.json` or scripts) | `workflows/weekly-gitops-yaml.yml` |
| **Phase 3** | 配置与 DB 债 | `shipyard-kit/accounts` | `.sqlfluff` (`configs/sqlfluff.ini`, report-only) + `.squawk.toml` (`configs/squawk.toml`, incremental `*.up.sql` only; exclude `sql/migrations/tests/` & `sql/init/`) | `workflows/weekly-go-service.yml` (enable SQL flags) |
| **Phase 3** | 配置与 DB 债 | `shipyard-kit/postgresql` | `helm lint` + `kubeconform` + read-only `sql/pg-unused-objects.sql` (gated on `vars.ENABLE_DB_READONLY_AUDIT == 'true'` + Vault OIDC + read replica DSN) | `workflows/weekly-db-readonly.yml` |

### Hotspot Ranking Formula (Phase 2)

Rank refactoring candidates using 90-day git history (`fetch_days: 95` or `fetch-depth: 0`):

```text
score = log2(1 + commits_90d) * (1 + cognitive_complexity / 20 + duplicated_lines / 50)
```

- TS/Next.js note: `cognitive_complexity` defaults to `0` until a dedicated TS complexity analyzer is wired; duplication (`jscpd`) and churn still surface top hotspots cleanly.
- Go note: `golangci-lint` enables `gocognit` (`min-complexity: 20`) and `nestif` (`min-complexity: 5`).

### Shared 8 Opengrep Rules (LGPL-2.1)

See `static-analysis/opengrep/legacy-rules.yaml` and `static-analysis/opengrep/README.md`:
1. `legacy-org-x-evor`
2. `legacy-org-haitaopanhq`
3. `legacy-org-cloud-neutral-toolkit`
4. `legacy-org-ai-workspace-services`
5. `legacy-gcp-project-xzerolab`
6. `legacy-action-returntocorp-semgrep`
7. `retired-gateway-apisix`
8. `gha-unverified-curl-tar-binary`

---

## 3. Current Baseline Summary (Phase 1 & Wave 2 Audit Snapshot)

Snapshot captured on `2026-12-22` from isolated audit clones (before merging local Wave 2 remediation branches):

| Repository | Legacy Org / Hardcoded Ref Gaps (`origin/main`) | `gitleaks` v8.21.2 SHA-256 Verification | Dead-Code / Lint Baseline | Wave 2 / Follow-up Notes |
| --- | --- | --- | --- | --- |
| `shipyard-kit/portal` | `ci-pipeline.yml` (`haitaopanhq/knowledge`), `console-uat-pipeline.yml` & `xconnect-pages-pipeline.yml` (`ai-workspace-services/*`, `ai-workspace-infra/gitops`), `validate-capabilities-parity.yml` (legacy org `.github` redirect) | Missing SHA-256 check before `tar -xzf` in `validate-release-pr.yml` | `knip`: 49 unused files (**35 real** / 14 false positives), 6 unused deps (**3 real** / 3 retained), 1 unlisted dep (`ws`), 18 unused exports, 67 unused exported types; Zustand stores currently exist outside `src/state` in 3 files (`src/components/theme/store.ts`, `src/i18n/LanguageProvider.tsx`, `src/lib/userStore.ts`) | Wave 2 local branch `fix/ci-org-and-gitleaks-sha256` (`4d6c92d`) fixes CI org refs + gitleaks SHA-256; Phase 1 cleanup removed 56 stale files (`80d2e5c8`). Remaining follow-up: `NEXT_PUBLIC_GISCUS_REPO` default. |
| `shipyard-kit/accounts` | `.github/scripts/{accounts-pr-image-evidence,write-main-image-build}.py` & tests hardcoded `ai-workspace-services/accounts` & `ghcr.io/ai-workspace-services/accounts` | Missing SHA-256 check before `tar -xzf` in `validate-release-pr.yml` | `go vet ./...`: 1 pre-existing finding (`api/overlay_admin.go:628` unreachable code). `deadcode`: **86** (`./cmd/...`), **85** (`-test ./cmd/...`), **40** (`-test ./...`, **39** truly unreachable) | Wave 2 local branch `fix/ci-org-and-gitleaks-sha256` (`5687606`) fixes CI scripts + gitleaks SHA-256; Phase 1 cleanup removed 47 stale files (`aad2530`). Vault `sit`/`uat`/`prod` roles already use `shipyard-kit/accounts`. |
| `shipyard-kit/billing-service` | `.github/scripts/*` & `ci-pipeline.yml` hardcoded `ai-workspace-services/{billing-service,accounts}`; `sql/native-finops.manifest.json` & `scripts/verify-native-finops-schema.py` still carry legacy `owner`; Cloud Run manifests use legacy GCP project `xzerolab-480008` | Missing SHA-256 check before `tar -xzf` in `validate-release-pr.yml` | `go vet ./...`: PASS (0 findings). `deadcode`: **6** (`./cmd/...`), **5** (`-test ./cmd/...`), **2** (`-test ./...`) | Wave 2 local branch `fix/ci-org-and-gitleaks-sha256` (`3b5dd47`) fixes `.github/` org refs + gitleaks SHA-256; Phase 1 cleanup removed 5 stale files (`ccacd5ef`). |
| `shipyard-kit/content-service` | `.github/scripts/write-main-image-build.py` & `deploy-content-edge.yml` hardcoded `ai-workspace-services/*`; `cmd/oink-sync/main.go`, `sites/blogs-oink/go.mod`, `.env*`, Cloud Run defaults still carry legacy org / `xzerolab-480008` | Missing SHA-256 check before `tar -xzf` in `validate-release-pr.yml` | `go vet ./...`: PASS. `deadcode`: **1** / **1** / **1**. `workers/content-edge`: `tsc --noEmit` PASS, `npm test` 10/10, `knip` 0 issues | Wave 2 local branch `fix/ci-org-and-gitleaks-sha256` (`cc68618`) fixes `.github/` org refs + gitleaks SHA-256; Phase 1 cleanup removed 28 stale files (`2a96c86e`). |
| `shipyard-kit/postgresql` | `.github/scripts/write-main-image-build.py`, `package-push-chart.sh` fallback legacy org; `ci-pipeline.yml` ran `helm package` without `helm lint` | Missing SHA-256 check before `tar -xzf` in `validate-release-pr.yml` | `helm lint deploy/helm/postgresql` failed on `_helpers.tpl:79` (fixed in Wave 2 Track C commit `a8fb285`); `bash -n` 34/34 PASS | **CRITICAL FORK DIVERGENCE**: see warning below. Do not enable `weekly-db-readonly.yml` until repo alignment + read-only Vault OIDC replica DSN are complete. |

> **WARNING — `postgresql` Fork Divergence**
>
> `shipyard-kit/postgresql@main` (`1ee4395`, `fork: true`) and `cloud-neutral-infra/postgresql.svc.plus@main` (`34c51b4`, `fork: false`) have diverged from merge base `a2fdb98`: **`shipyard-kit/postgresql` is 11 commits ahead and 10 commits behind** `cloud-neutral-infra/postgresql.svc.plus`.
> - Production cluster Vault roles (`sit`/`uat`/`prod`) and the deployed image tag (`v2026.11.19-r2`) point to `shipyard-kit/postgresql`, whereas `postgresql.svc.plus` only binds `infra-sit` and removed `deploy/helm/postgresql` (`74f9dfa`).
> - Do **not** unilaterally cherry-pick PG major-version or backup-script commits, and do **not** delete `deploy/helm/postgresql` while `ci-pipeline.yml`, `Makefile`, and `tests/test_ci_auth_boundary.py` still reference it. Complete the canonical-repo reconciliation plan before enabling Phase 3 DB automation.

---

## 4. Template Inventory & Mapping

| Template File | Copy To (Target Repo) | Target Stack |
| --- | --- | --- |
| `configs/knip.yaml` | `knip.yaml` | Next.js App Router / TS Worker (`portal`, `xconnect-controller-edge`) |
| `configs/dependency-cruiser.cjs` | `.dependency-cruiser.cjs` | Next.js App Router (`portal`) |
| `configs/jscpd.yaml` | `.jscpd.yaml` | TS / Next.js & Go services |
| `configs/golangci.yml` | `.golangci.yml` | Go `1.25.1` (`accounts`, `xconnect-controller`, `billing-service`, `content-service`) |
| `configs/analysis_options.yaml` | `analysis_options.yaml` | Flutter / Dart UI (`flutter_lints` + `dart_code_linter`, excludes generated files) |
| `configs/kube-linter.yaml` | `.kube-linter.yaml` | GitOps YAML-only (`cloud-neutral-infra/gitops`) |
| `configs/sqlfluff.ini` | `.sqlfluff` | PostgreSQL SQL debt report (`shipyard-kit/accounts`) |
| `configs/squawk.toml` | `.squawk.toml` | Incremental `*.up.sql` migrations (`shipyard-kit/accounts`) |
| `configs/surface-audit.yaml` | Referenced by `reusable-surface-audit.yml` | Weekly cross-repo Surface Inventory Audit (7 core repos + 3 extended interface categories) |
| `sql/pg-unused-objects.sql` | Executed by reusable engine (read-only) | PostgreSQL catalog health (`shipyard-kit/postgresql`) |
| `workflows/weekly-ts-nextjs.yml` | `.github/workflows/weekly-static-audit.yml` | TS / Next.js / TS Worker |
| `workflows/weekly-go-service.yml` | `.github/workflows/weekly-static-audit.yml` | Go services |
| `workflows/weekly-flutter-dart.yml` | `.github/workflows/weekly-static-audit.yml` | Flutter / Dart UI (opt-in `enable_flutter_analyze` & `enable_dart_code_linter`) |
| `workflows/weekly-gitops-yaml.yml` | `.github/workflows/weekly-static-audit.yml` | GitOps YAML-only |
| `workflows/weekly-db-readonly.yml` | `.github/workflows/weekly-db-readonly-audit.yml` | DB read-only (gated by `vars.ENABLE_DB_READONLY_AUDIT == 'true'`) |
| `workflows/weekly-surface-audit.yml` | `.github/workflows/weekly-surface-audit.yml` | Cross-repo API/SSR/Frontend & extended-interface weekly audit (label `surface-audit`) |

---

## 5. Local Validation

Run the template test suite using system Python (requires only stdlib + PyYAML; runs `node --check` on `dependency-cruiser.cjs` when `node` is installed):

```bash
/usr/bin/python3 static-analysis/templates/tests/test_templates.py
```
