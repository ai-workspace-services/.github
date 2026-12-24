# Changelog

All notable organization-level milestones for `shipyard-kit` are recorded in this file.

## [v2026.12.24-core-r2] - 2026-12-24

**English** — Organization-level build snapshot consolidating merged outcomes from static-analysis/DBA governance (`9b2415dd`), PG17.12 performance & Canary promotion (`34c43cf4`), and the ecosystem content-asset milestone (`879c0926`).

### Added & Improved (English)
- **SQL Baseline Freeze & `internal/overlay` Slimming (`shipyard-kit/accounts#421`, `#422`)**:
  - Froze historical migrations (`<=2026122301`), bumped `.squawk.toml` to `pg-version = "17.0"`, and added diff-only PR gate `.github/workflows/sql-migration-lint.yml`.
  - Slimmed `internal/overlay` to schema-only models (`-8,042` lines) and re-qualified PG17 manifests. Verified via `weekly-static-audit.yml` (Run `51517593748`, `headSha: 3311b219`, updating `accounts#415`): `deadcode_funcs` `202 → 66` (`-136`), `deadcode_test_funcs` `30 → 22` (`-8`), `deletable_candidates` `285 → 140` (`-145`), `golangci_issues` `390 → 372` (`-18`), `gocognit_findings` `337 → 320` (`-17`).
- **PG17.12 Incident Resolution, Caching & Read-Only DBA Stack (`accounts#423`, `#424`, `billing-service#78`, `postgresql#17`)**:
  - Resolved the PG17.12 `account` DB advisory-lock pileup (`public.expire_account_monthly_usage_reset` short-circuit hotfix restoring latency to `203 ms`, lock waits → `0`).
  - `accounts#423`: `2026122303` hotfix migration, session cleanup wiring, and batched admin user reads.
  - `accounts#424`: 30s TTL cache for usage summary traffic and USD wallet reads, paired with 2 online `CREATE INDEX CONCURRENTLY` executions on `prod-k3s-v6`.
  - `billing-service#78`: cached `GetBillingProfile`, deduplicated `GetQuotaState`, and switched to atomic upsert `RETURNING`.
  - `postgresql#17`: read-only DBA MCP, PG17–19 slow-query observability, encrypted S3+Vault backups, and PG18/19 CI alignment.
- **DBA Scenarios & Cross-Repo Hardening (`knowledge#507`, `#508`, `xworkmate-app#343`, `playbooks#1114`, `xconnect-controller#24`)**:
  - Added standard open-source PostgreSQL DBA audit matrix (`knowledge#507`) and scenario `#11` (`knowledge#508`), with matching XWorkMate scenario `#10` (`postgres-mcp`) and `#11` (`pg-dba-audit-optimization`) in `xworkmate-app#343` (`#342` superseded and closed unmerged).
  - `playbooks#1114`: zero-downtime `pull_tls_certs` allowing absent Gateway units.
  - `xconnect-controller#24`: batched periodic cleanup for expired enrollment sessions.
- **GitOps Production Promotions (`shipyard-platform/gitops#1278`–`#1283`)**:
  - Promoted `console` `sha-ccf099fa` (`#1278`), tuned PG17 `serverParameters` & backup `PGOPTIONS` (`#1279`), added `postgresql-exporter` ExternalSecret (`#1280`), promoted `billing-service` `sha-d9e61237` (`#1281`), promoted `accounts` `sha-f56d66af` (`#1282`), and promoted `accounts` `sha-3311b219` (`#1283`, rollback anchor `9307ebd8`) with Flagger Canary `web-saas-accounts` reaching `Succeeded` at `2026-12-24T05:29:32Z`.
- **Ecosystem Content Asset Milestone (`879c0926`)**:
  - Completed and verified **106 social media copy docs** (40 first-party core skills + 66 upstream skills, each with a free standalone PDF attachment and bottom bundle CTA; `missing_free=0`, `missing_cta=0`), backed up to Google Drive (`2026-12-24`).

### 新增与改进（中文）
- **SQL 基线冻结与 `internal/overlay` 瘦身（`shipyard-kit/accounts#421`、`#422`）**：
  - 冻结历史迁移（`<=2026122301`），将 `.squawk.toml` 升级至 `pg-version = "17.0"`，新增增量 PR 门禁 `.github/workflows/sql-migration-lint.yml`。
  - 将 `internal/overlay` 精简为纯 schema 模型（净删 `8,042` 行）并重新通过 PG17 校验；经 `weekly-static-audit.yml`（Run `51517593748`，`headSha: 3311b219`，更新 `accounts#415`）复核：`deadcode_funcs` `202 → 66`（`-136`）、`deadcode_test_funcs` `30 → 22`（`-8`）、`deletable_candidates` `285 → 140`（`-145`）、`golangci_issues` `390 → 372`（`-18`）、`gocognit_findings` `337 → 320`（`-17`）。
- **PG17.12 锁等待故障修复、缓存优化与只读 DBA 能力（`accounts#423`、`#424`、`billing-service#78`、`postgresql#17`）**：
  - 修复 PG17.12 `account` 库 advisory-lock 堆积故障（`public.expire_account_monthly_usage_reset` 短路热修复，延迟恢复至 `203 ms`，锁等待归零）。
  - `accounts#423`：新增 `2026122303` 热修复迁移、接入会话清理及批量管理端用户查询。
  - `accounts#424`：为用量汇总流量与 USD 钱包读取增加 30s TTL 缓存，并在 `prod-k3s-v6` 在线执行 2 个 `CREATE INDEX CONCURRENTLY`。
  - `billing-service#78`：缓存 `GetBillingProfile`、去重 `GetQuotaState` 读取，并改用原子 upsert `RETURNING`。
  - `postgresql#17`：新增只读 DBA MCP、PG17–19 慢查询可观测性、S3+Vault 加密备份及 PG18/19 CI 对齐。
- **DBA 场景矩阵与跨仓加固（`knowledge#507`、`#508`、`xworkmate-app#343`、`playbooks#1114`、`xconnect-controller#24`）**：
  - 新增标准开源 PostgreSQL DBA 审计矩阵（`knowledge#507`）与场景 `#11`（`knowledge#508`）；在 `xworkmate-app#343` 中落地场景 `#10`（`postgres-mcp`）与 `#11`（`pg-dba-audit-optimization`）（`#342` 已被替代且未合并关闭）。
  - `playbooks#1114`：新增零停机 `pull_tls_certs` 并兼容无 Gateway 单元节点。
  - `xconnect-controller#24`：新增过期 enrollment 会话分批定期清理。
- **GitOps 生产晋级（`shipyard-platform/gitops#1278`–`#1283`）**：
  - 晋级 `console` `sha-ccf099fa`（`#1278`）、调优 PG17 `serverParameters` 与备份 `PGOPTIONS`（`#1279`）、新增 `postgresql-exporter` ExternalSecret（`#1280`）、晋级 `billing-service` `sha-d9e61237`（`#1281`）、晋级 `accounts` `sha-f56d66af`（`#1282`），并晋级 `accounts` `sha-3311b219`（`#1283`，回滚锚点 `9307ebd8`），`web-saas-accounts` Flagger Canary 已于 `2026-12-24T05:29:32Z` 自动切换至 `Succeeded`。
- **生态内容资产里程碑（`879c0926`）**：
  - 完成并核验 **106 篇自媒体文案**（自研核心 40 技能 + 上游 66 技能，每篇均含独立免费 PDF 附件与底部合集购买引导；`missing_free=0`、`missing_cta=0`），已归档备份至 Google Drive（`2026-12-24`）。

### Scope Note / 范围说明
- Release tag `v2026.12.24-core-r2` is applied solely to `shipyard-kit/.github` as the organization-level build snapshot manifest (business repos are **not** re-tagged). / 标签 `v2026.12.24-core-r2` 仅打在 `shipyard-kit/.github` 作为组织级构建快照清单（不批量重打业务仓库标签）。
- See [docs/releases/v2026.12.24-core-r2.md](docs/releases/v2026.12.24-core-r2.md) for the bilingual full snapshot, exact SHA matrix, and static-audit comparison. / 完整中英双语快照、精确 SHA 矩阵与静态审计前后对比见 [docs/releases/v2026.12.24-core-r2.md](docs/releases/v2026.12.24-core-r2.md)。

## [v2026.12.23-core-r1] - 2026-12-23

Converged Core API v1 build snapshot capturing all merged **P1 hardening**, **P2 durable tables / handlers / feature-flag gate**, **deterministic Go + TypeScript type generation**, **weekly read-only surface audit onboarding**, and **cross-repo `/referrals*` boundary-drift remediation**.

### Added
- **Accounts P1 Hardening + P2 Durable Implementation (`shipyard-kit/accounts#418`, `#420`)**:
  - Upgraded `assertJSONMatchesCoreV1Schema()` to recursive OpenAPI 3.1 validation (`$ref`, `oneOf`, types/int64/RFC3339, `enum`, `const`, `pattern`, bounds, `additionalProperties: false`, nested `QuotaAllowance`), added `X-Request-Id` & `Idempotency-Replayed` header checks, `207` partial batch failure, `409 Conflict` `ErrorEnvelope`, and `ExpectedMinVersion == 0` overwrite rejection.
  - Added migration `2026122302_core_api_v1_durable_tables.{up,down}.sql`, updated `sql/init/accounts-native.{sql,manifest.json}` (`FullBusinessVersion = 2026122302`, `BusinessTableCount = 83`), and implemented `CoreV1Store` on both `*memoryStore` and `*postgresStore`.
  - Registered all 7 real Core API v1 HTTP handlers (`GET /v1/tenants/:tid/entitlements`, `POST /v1/tenants/:tid/entitlements:check`, `POST /v1/internal/entitlements/grants`, `POST /v1/internal/entitlements/revocations`, `POST /v1/internal/usage/events`, `POST /v1/internal/audit/events`, `GET /v1/tenants/:tid/audit-events`).
  - Added `ACCOUNTS_ENABLE_LEGACY_BILLING_ROUTES` gate (default `true`, `WithDisableLegacyBillingRoutes`) with tests covering both enabled and disabled states; updated `docs/architecture/single-writer-boundary.md`.
- **Billing Service P1 Hardening + P2 Durable Implementation (`shipyard-kit/billing-service#76`, `#77`)**:
  - Embedded pinned read-only `internal/httpapi/testdata/core-v1.yaml` (eliminating duplicated test-only DTOs), added recursive OpenAPI 3.1 validator, `207` partial failure, `409 Conflict` `ErrorEnvelope`, and `ExpectedMinVersion == 0`/nil overwrite rejection tests.
  - Added `TenantID`, `ProductID`, `DecisionVersion` to `LedgerEntry` & `QuotaState` plus `Source` & `AllowedActions` to `QuotaState`, removing hardcoded `subscription` / `connect` / `download` literals.
  - Added migration `sql/migrations/2026122301_core_v1_tables.up.sql` and wired all 7 real Core API v1 endpoints into `Handler.Routes()` via `CoreV1Store` / `MemoryCoreV1Store`.
- **Deterministic Go & TypeScript Type Generator (`shipyard-kit/accounts#419`)**:
  - Added pure-Go generator `cmd/corev1gen` (`--check` zero-drift mode, zero new deps in `go.mod`).
  - Generated types-only `pkg/corev1types/types.gen.go` (34 structs, 13 enums) and `sdk/typescript/core-v1.gen.ts` (34 interfaces, 13 unions), zero HTTP client code.
- **Weekly Surface Audit Enabled (`shipyard-kit/.github#75`)**:
  - Added `.github/workflows/weekly-surface-audit.yml` (strictly read-only `contents: read`, `upsert_issue: false`, Mondays `03:00 UTC`, `workflow_dispatch` enabled).

### Fixed & Changed
- **Boundary Drift Remediation (`shipyard-platform/gitops#1277`)**: Added `- /referrals*` under `spec.serverless.ssr[id=console].route_suffixes` across all 9 `topology/{prod,sit,uat}/{hybrid,selfhost,serverless}/runtime-topology.yaml` files. Confirmed `/api/auth/password/forgot*` is covered by `/api/auth/*` wildcard routed to `edge-gateway-auth-{sit,uat,prod}` (archived `frontend-router` untouched).
- **Org Docs & Portal Updates**: `shipyard-kit/knowledge#506` migrated org refs from `cloud-neutral-infra` to `shipyard-platform`; `shipyard-kit/portal#674` added header account dropdown menu with sign out and account cancel.

### Scope Note
- Release tag `v2026.12.23-core-r1` is applied solely to `shipyard-kit/.github` as the organization-level build snapshot manifest to avoid triggering per-repo image/binary release pipelines.
- See [docs/releases/v2026.12.23-core-r1.md](docs/releases/v2026.12.23-core-r1.md) for the exact 15-repo + `gitops` SHA matrix.

## [v2026.12.23-core-v1-p0] - 2026-12-23

Milestone snapshot freezing the **Core API v1** P0 OpenAPI 3.1.0 contract, establishing the formal architecture whitepaper, rolling out the extended dynamic surface discovery & weekly audit framework, and recording exact `main` commit SHAs across all 15 `shipyard-kit` repositories.

### Added
- **Core API v1 P0 Contract (`shipyard-kit/accounts#417`)**: Froze `api/openapi/core-v1.yaml` (OpenAPI 3.1.0) covering 4 strict contract groups / 16 endpoints (Identity & Tenant, Catalog, Provisioning & Entitlements, Usage & Audit), 3-layer call-surface isolation (`BearerOIDC`, `ServiceToken`, `MutualTLS`), unified `ErrorEnvelope`, mandatory `Idempotency-Key` + `409 Conflict` on mutating endpoints, cursor pagination on list endpoints, `Deprecation`/`Sunset` headers, zero forbidden channel/protocol/model fields, and `api/core_openapi_contract_test.go` invariant tests (`7/7 PASS`).
- **Dynamic Surface Discovery v1.0 & v1.1 (`shipyard-kit/portal#670`, `#672`)**: Added zero-dependency Node.js ESM scanner `scripts/discover-surface-inventory.mjs` covering the 7 core repos (`757` surfaces in v1.0) and extended it to Schema `1.1.0` (`925` surfaces in live E2E) adding:
  - Webhook / async callbacks & workflow events (`webhook_callback`, `workflow_dispatch`)
  - Independent backend & edge service APIs (`xconnect-controller`, `marketing-email-service`, `task-session-orchestrator`, `fluxgate`, `ai-aggregator-gateway`)
  - Non-HTTP interface surfaces (`mcp_tool`, `client_protocol`, `db_contract`)
- **Weekly Surface Inventory Audit Framework (`shipyard-kit/.github#73`)**: Added pure stdlib Python 3.9+ `static-analysis/scripts/render_surface_audit.py` (5 core summary tables + 3 extended interface categories + boundary drifts + Week-over-Week baseline diff + DSN/secret redaction), `static-analysis/templates/configs/surface-audit.yaml`, strictly read-only `.github/workflows/reusable-surface-audit.yml` (40-hex SHA-pinned Actions, opt-in `upsert-issue` with label `surface-audit`), and caller template `static-analysis/templates/workflows/weekly-surface-audit.yml`.
- **Architecture Whitepaper Convergence & Inventory (`shipyard-kit/knowledge#504`)**: Renamed `portal-accounts-modularization-plan.zh.md` → `docs/reference/cloud-neutral-saas-architecture-whitepaper.zh.md` (`slug: cloud-neutral-saas-architecture-whitepaper`), updated all 5 internal references (no stub left behind), documented the Core API v1 blueprint and P0–P2 roadmap, and committed generated `docs/reference/core-api-v1-surface-inventory.zh.md`.

### Changed & Governance Baseline
- **Dual-License & Static Audit Baseline**: 14/14 active `shipyard-kit` repositories carry root `LICENSE` (13 Apache-2.0; `ebooks` dual CC BY-SA 4.0 + MIT), `LICENSE-MITNC-1.0`, and `weekly-static-audit.yml`.
- **Single-Writer & Edge Convergence**:
  - `shipyard-kit/frontend-router` archived (`#44`, superseded by `cloud-neutral-infra/fluxgate`).
  - APISIX contract fields removed (`accounts#413`, `portal#663`).
  - Legacy Overlay HTTP routes removed and Task-Session routes gated (`accounts#414`).
  - Content service simplified to static page generation + CF Worker/Pages delivery (`content-service#59`–`#65`, `knowledge#500`).
  - Docs consolidated from `cloud-neutral-infra/docs` and `shipyard-products/xconnect-docs` into `shipyard-kit/knowledge#503`; `portal#668` updated `xconnect.docsApi`; both legacy docs repos archived.
- **Tech-Debt & UX Updates**: `billing-service#75` resolved legacy org Opengrep hits; `content-service#65` deduplicated tag collection; `distribution#9` fixed cwd restore in `push_repo_files`; `knowledge#505` added XConnect/Console UX & domain-routing plan (UX-only).

### Scope Note
- Release tag `v2026.12.23-core-v1-p0` is applied solely to `shipyard-kit/.github` as an organization-level version snapshot manifest to avoid triggering per-repo container/binary release pipelines.
- See [docs/releases/v2026.12.23-core-v1-p0.md](docs/releases/v2026.12.23-core-v1-p0.md) for the exact 15-repository SHA matrix.
