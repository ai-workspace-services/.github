# Changelog

All notable organization-level milestones for `shipyard-kit` are recorded in this file.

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
