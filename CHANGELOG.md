# Changelog

All notable organization-level milestones for `shipyard-kit` are recorded in this file.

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
