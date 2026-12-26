# Shipyard Next-Version Target Roadmap & Cross-Repo TODO List (`post-v2026.12.25`)
# Shipyard 下一版规划路线图与跨仓实施 TODO 清单（`v2026.12.25` 后续演进）

- **Baseline Snapshot（基线快照）**: [`v2026.12.25`](../releases/v2026.12.25.md)
- **Target Architecture Whitepaper（配套目标架构白皮书）**: `shipyard-kit/knowledge` → `docs/reference/shipyard-next-core-edge-fluxgate-mcp-whitepaper.zh.md`
- **Status（状态）**: `In Progress (updated 2026-12-26)`（Track A、Track B.1–B.3/B.5、Track C G1–G3 与 Track D.1 已合入主干；其余 `[ ]` 项待实施/待验收）

---

## 1. Strategic Summary / 规划总览

### 中文摘要
1. **云中立 `core-services/` + `edge-services/` 分层（借鉴 Cloudflare Bindings，去厂商绑死）**：`edge-services/{apps,workers,gateways,stateful,shared}` 统一基于 WinterCG Web 标准（`Request`/`Response`、WebCrypto `crypto.subtle`）与 `Rigging` 六大抽象端口（HTTP、Crypto、`KVPort`、`DBPort`、`BlobPort`、`ActorPort`），确保同一套代码在本地、单机 Vhost、K8s、自建边缘节点与 Cloudflare 托管边缘零修改运行。
2. **`Fluxgate`（Rust / Pingora）演进为统一轻量可扩展 API Gateway**：以约 `5.4 MiB` 冷启动的 `Fluxgate` 作为自建与混合拓扑的核心南北向底座，渐进扩展 `G1`（三层调用面守卫 + 离线 JWKS 验签）、`G2`（无锁租户限流 + Core API v1 统一错误信封）、`G3`（受控 OTLP 追踪）与 `G4`（原生消费 `core-v1-tools.gen.json` 的 MCP-REST 契约转译）。
3. **五种弹性部署拓扑全覆盖**：统一支撑 `0. Workshop`（本地离线）、`1. Dock`（All-in-One Vhost 单机 `Fluxgate` + `h2c over UDS`）、`2. Fleet`（All-in-K8s 容器编排）、`3. Fleet + Self-Edge`（自建分布式区域边缘节点）与 `4. Horizon`（`core + edge` 混合配额分流与安全方法故障回退），全拓扑严守 **`single_writer: true` 单写者铁律**。
4. **Core API v1 `REST/RPC + MCP/Tool Schema` 唯一真源双暴露**：在 `shipyard-kit/accounts/api/openapi/core-v1.yaml` 增加 `x-mcp` 标注，由零依赖 `cmd/corev1gen` 自动生成 `sdk/mcp/core-v1-tools.gen.json`（首期暴露 9 个 Layer 2 只读/无副作用工具，硬阻断 7 个公钥发现/令牌重签/Layer 3 S2S 端点），供三载体便携式 `edge-services/workers/mcp-facade` 与 `Fluxgate` 共同消费。

### English Summary
1. **Vendor-Neutral `core-services/` + `edge-services/` Split**: Borrow the Cloudflare Workers/Bindings programming model via WinterCG Web Standards (`fetch`, WebCrypto) and `Rigging` capability ports (`KVPort`, `DBPort`, `BlobPort`, `ActorPort`) without locking into Cloudflare's proprietary runtime.
2. **`Fluxgate` (Rust / Pingora) as Lightweight Extensible API Gateway**: Evolve `Fluxgate` (`~5.4 MiB` cold-start RSS, Caddyfile DSL, `ArcSwap` hot-reload, Vault KV v2, Rust ACME DNS-01, multi-tier fallback & UTC `daily_budget`) across four plugin stages (`G1` Surface/Layer-3 guard + offline OIDC JWKS, `G2` lock-free tenant rate-limit + Unified Error Envelope, `G3` bounded OTLP tracing, `G4` native declarative `core-v1-tools.gen.json` MCP-to-REST bridge).
3. **Five Elastic Deployment Topologies**: Support `Workshop` (Local), `Dock` (All-in-One Vhost via `Fluxgate` + `h2c` over UDS), `Fleet` (All-in-K8s), `Fleet + Self-Edge` (Distributed Self-Hosted Edge VPS), and `Horizon` (Core + Managed/Self-Hosted Edge Hybrid), strictly preserving `single_writer: true` and safe-method-only failover.
4. **Single-Source Core API v1 REST + MCP Exposure**: Annotate all 16 operations in `accounts/api/openapi/core-v1.yaml` with `x-mcp`, extend `cmd/corev1gen` to emit `sdk/mcp/core-v1-tools.gen.json` (9 Layer-2 read-only/check tools exposed, 7 internal/credential endpoints blocked at compile time), and mount via a portable 3-target `edge-services/workers/mcp-facade` (`wrangler.jsonc`, `workerd.capnp`, Node 24 `Dockerfile` / UDS).

---

## 2. Five-Topology Coverage Matrix / 五种弹性拓扑覆盖目标

| Mode / 拓扑 | `Voyage` | `core-services/` | `edge-services/` | API Gateway & Dispatch | Primary Acceptance / 首要验收标准 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **0. Local Dev** | `Workshop` | Local Go + Local PG | Local Node 24 / `workerd` | Direct or local `Fluxgate` | Zero cloud account needed; full Web + REST `/v1/*` + `/mcp` loop runs offline. |
| **1. All-in-One Vhost** | `Dock` | Single VPS (Compose / systemd) Go + PG | Co-located via `h2c` over Unix Domain Socket | Single `Fluxgate` (ACME TLS + API Gateway + UDS) | Complete SaaS + static docs + MCP on a single `1C1G`/`2C4G` VPS with zero external CDN dependency and zero OOM. |
| **2. All-in-K8s** | `Fleet` | K3s/K8s Deployments + PG | In-cluster `workerd` / Node 24 Distroless Pods | K8s Gateway API / Traefik + `Fluxgate` + Flagger Canary | Pure OCI/Helm delivery portable across air-gapped or any managed Kubernetes cluster. |
| **3. All-in-Distributed (Self-Edge)** | `Fleet + Self-Edge` | Central K3s/VPS (`single_writer: true`) | Regional self-hosted `1C1G` Edge VPS (`jp`/`hk`/`ph`...) | GeoDNS → Regional `Fluxgate` (Vault CAS certs + local UDS `edge-services`) | Regional static cache, offline JWKS auth, and MCP read aggregation `<50 MiB` gateway RSS; writes pinned to central primary. |
| **4. Core + Edge Hybrid** | `Horizon` | Self-hosted Core + optional Cloud Run burst/canary | Cloudflare Workers/Pages + Self-Hosted `Fluxgate` dual-active | `EdgeRoutingConfig` + `Fluxgate` ordered multi-tier fallback & UTC `daily_budget` | Seamless quota/fault failover across managed edge, self-hosted edge, and core cluster with zero dual-writer risk. |

---

## 3. Cross-Repository Actionable TODO List / 跨仓实施待办清单

### Track A · Core API v1 `x-mcp` Single Source & Codegen (`shipyard-kit/accounts`)

- [x] **A1. Annotate all 16 operations in `api/openapi/core-v1.yaml` with `x-mcp`** — *Merged via [`shipyard-kit/accounts#432`](https://github.com/shipyard-kit/accounts/pull/432) (`1ac0ec8`)*
  - Expose (`expose: true`, `layer: client`, `mode: readonly`) exact **9** tools:
    `core_get_principal`, `core_list_tenants`, `core_list_tenant_members`, `core_list_catalog_products`, `core_get_catalog_product`, `core_list_catalog_capabilities`, `core_get_tenant_entitlements`, `core_check_tenant_entitlement` (`POST .../entitlements:check`), `core_list_tenant_audit_events`.
  - Block (`expose: false`) exact **7** operations:
    `getJWKS`, `switchTenant`, `introspectToken`, `grantEntitlement`, `revokeEntitlement`, `ingestUsageEvents`, `recordAuditEvent`.
- [x] **A2. Extend zero-dependency `cmd/corev1gen` with `-mcp-out sdk/mcp/core-v1-tools.gen.json`** — *Merged via [`shipyard-kit/accounts#432`](https://github.com/shipyard-kit/accounts/pull/432) (`1ac0ec8`)*
  - Resolve `#/components/parameters/*` and `#/components/schemas/*` into deterministic self-contained JSON Schema `tools[]` + declarative `httpBindings`.
  - Enforce `--check` drift verification in CI alongside `types.gen.go` and `core-v1.gen.ts`.
- [x] **A3. Add fail-closed compile-time guardrails & unit tests in `cmd/corev1gen`** — *Merged via [`shipyard-kit/accounts#432`](https://github.com/shipyard-kit/accounts/pull/432) (`1ac0ec8`)*
  - Fail build if any `/v1/internal/*`, `/.well-known/*`, `/v1/introspect`, or `/switch` path sets `x-mcp.expose: true`, if any operation omits `x-mcp`, if `BearerOIDC` security is missing on an exposed tool, or if forbidden commercial/protocol fields (`stripe_price_id`, `apple_product_id`, etc.) appear.

### Track B · Portable `edge-services` Rigging & `mcp-facade` (`shipyard-kit/accounts` / `edge-gateway` / `portal`)

> **Default Placement (`D1`)**: Bootstrap inside `shipyard-kit/accounts/edge-services/workers/mcp-facade/` so `corev1gen --check` and `mcp-facade` tests run atomically against `../../sdk/mcp/core-v1-tools.gen.json`; extract shared packages to `edge-shared` once consumed by 2+ repositories.

- [x] **B1. Define `edge-services/shared/runtime-rigging` minimal TypeScript interfaces** — *Merged via [`shipyard-kit/accounts#433`](https://github.com/shipyard-kit/accounts/pull/433) (`99fe828`; placed in `edge-services/workers/mcp-facade/src/rigging.ts`, ready to extract to `edge-shared` once 2+ repos consume it)*
  - Standardize `EdgeEnv`, `KVPort` (in-memory LRU default + optional KV/Valkey adapter), and Web Standards `fetch(req, env)` entrypoint signature with zero `cloudflare:*` imports in `src/`.
- [x] **B2. Implement `edge-services/workers/mcp-facade` core & 3 thin runtime entries** — *Merged via [`shipyard-kit/accounts#433`](https://github.com/shipyard-kit/accounts/pull/433) (`99fe828`)*
  - Core (`src/`): MCP Streamable HTTP (`POST /mcp`: `initialize`, `ping`, `tools/list`, `tools/call`), offline `crypto.subtle` JWKS JWT verification with ETag/TTL cache, zero S2S secret storage (passthrough caller `BearerOIDC`), W3C `traceparent`/`baggage` + `X-Request-Id` propagation, `/v1/internal/*` hard block, and Core API v1 Unified Error Envelope normalization.
  - Entries: `entries/cloudflare.ts` + `wrangler.jsonc`; `entries/node.ts` (supporting both `PORT` TCP and `UNIX_SOCKET` UDS for `Fluxgate`) + Node 24 `Dockerfile`; `workerd.capnp` for self-hosted `workerd`.
- [x] **B3. Author cross-runtime test suite (`mcp-facade.test.ts`)** — *Merged via [`shipyard-kit/accounts#433`](https://github.com/shipyard-kit/accounts/pull/433) (`99fe828`, Node 24 `node:test` 7/7 passing)*
  - Verify `401` on missing/invalid JWT, exact 9-tool `tools/list` output, `tools/call` path/query/body binding & upstream error envelope passthrough, Layer-3 path rejection, and UDS listener startup.
- [ ] **B4. Compose ecosystem read-only MCP manifests (`content-service` & `distribution`)**
  - Export `docs_search` / `docs_read` (`content-service`) and `distribution_get_latest` / `distribution_get_install_cmd` (`distribution`) in compatible `*-tools.gen.json` format for multi-manifest composition in `mcp-facade`.
- [x] **B5. Integrate MCP surface drift audit (`shipyard-kit/portal` & `shipyard-kit/.github`)** — *Scanner & tests merged via [`shipyard-kit/portal#689`](https://github.com/shipyard-kit/portal/pull/689) (`1415b1a4`, 16/16 pass, 0 MCP drifts against `accounts` `99fe828`; `weekly-surface-audit.yml` scheduled run follow-up pending)*
  - Update `portal/scripts/discover-surface-inventory.mjs` and `weekly-surface-audit.yml` to audit `core-v1-tools.gen.json` and fail/alert if any Layer-1 Cookie BFF or Layer-3 S2S route leaks into MCP exposure.

### Track C · `Fluxgate` Lightweight Extensible API Gateway Evolution (`shipyard-platform/fluxgate`)

- [x] **C1. Stage `G1` — Declarative Surface Guard & Native Offline JWKS Auth (`surface_guard` + `oidc_jwks`)** — *Merged via [`shipyard-platform/fluxgate#28`](https://github.com/shipyard-platform/fluxgate/pull/28) (`c963687`, 70/70 tests + dual-arch CI green)*
  - Block public ingress to `/v1/internal/*` and `/v1/introspect` in `Fluxgatefile`; add lock-free `ArcSwap`-cached JWKS verification for Layer-2 `BearerOIDC` routes in Rust.
- [x] **C2. Stage `G2` — Lock-Free Tenant Rate Limiting & Unified Error Envelope (`rate_limit` + `error_envelope`)** — *Merged via [`shipyard-platform/fluxgate#29`](https://github.com/shipyard-platform/fluxgate/pull/29) (`676f8d7`, 82/82 default + 83/83 `--features apm` + dual-arch CI green)*
  - Enforce token-bucket rate limits per IP / `tenant_id` / route prefix and emit Core API v1 JSON Error Envelopes (`{ error: { code, message, retryable, request_id } }`) instead of plain HTML/text gateway errors.
- [x] **C3. Stage `G3` — Bounded OTLP First-Hop Tracing (`otel_trace`)** — *Merged via [`shipyard-platform/fluxgate#29`](https://github.com/shipyard-platform/fluxgate/pull/29) (`676f8d7`, Cargo feature `apm`)*
  - Mint/propagate `X-Request-Id` and W3C `traceparent`/`baggage` with bounded async OTLP export and `OTEL_SDK_DISABLED=true` zero-overhead bypass.
- [ ] **C4. Stage `G4` — Native Declarative OpenAPI-to-MCP Bridge (`openapi_mcp_bridge`)**
  - Allow `Fluxgate` to load `core-v1-tools.gen.json` directly on ultra-lean `1C1G` nodes to serve `POST /mcp` (`tools/list`, `tools/call`) → `/v1/*` without spawning an external JS/V8 runtime when desired.

### Track D · Five-Topology Delivery Templates & Cutover Drills (`shipyard-platform/gitops` & `playbooks` & `shipyard-kit/.github`)

- [x] **D1. `Dock` (All-in-One Vhost) Compose / systemd Blueprint** — *Merged via [`shipyard-kit/.github#88`](https://github.com/shipyard-kit/.github/pull/88) (`3060e71`, `templates/dock-all-in-one-vhost/`)*
  - Package single-host `Fluxgate` (ACME + API Gateway) + UDS-mounted `edge-services` + Go `core-services` + PostgreSQL; verify full offline/no-Cloudflare operation including `/mcp` within a `1C1G`/`2C4G` memory budget.
- [ ] **D2. `Fleet` (All-in-K8s) Helm & Six-Chain Canary Integration** — *Template probes added in `templates/flagger/six-chain-canary-checks.yaml` (optional `mcpFacade` pre-rollout/rollout checks); Helm / GitOps live cluster promotion still pending*
  - Add `mcp-facade` OCI workload option to Helm / GitOps manifests and extend `templates/flagger/six-chain-canary-checks.yaml` with secret-free `/mcp` health/protocol smoke probes.
- [ ] **D3. `Fleet + Self-Edge` Regional Node Rollout Drill**
  - Validate regional `Fluxgate` + Vault CAS shared TLS + local UDS `edge-services` static/JWKS/MCP offload while verifying mutating requests pin strictly to the central single-writer PostgreSQL plane.
- [ ] **D4. `Horizon` (Core + Edge Hybrid) Quota & Failover Drill**
  - Exercise `RuntimeSelection` + `EdgeRoutingConfig` + `Fluxgate` multi-tier fallback chain under simulated UTC `daily_budget` exhaustion and upstream 5xx injection; confirm zero dual-writer behavior and sub-second safe-method recovery.

---

## 4. Merge & Dependency Order / 跨仓推进与合入顺序

1. **Contract First**: Land **Track A** (`shipyard-kit/accounts` `core-v1.yaml` `x-mcp` + `cmd/corev1gen` `core-v1-tools.gen.json`) first so downstream consumers pin an immutable schema artifact.
2. **Portable Edge & Gateway Parallel**: Advance **Track B** (`mcp-facade` + `portal` surface audit) and **Track C** (`Fluxgate` `G1–G3`, then `G4`) in parallel against the frozen `core-v1-tools.gen.json` schema.
3. **Topology Drills**: Roll out **Track D** (`Dock` → `Fleet` → `Self-Edge` → `Horizon`) via isolated PRs in `playbooks` and `gitops`, promoting only immutable OCI digests after SIT/Canary verification.
