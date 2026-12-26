# Voyage `Dock` (All-in-One Vhost) Single-Host Blueprint
# Voyage `Dock`（All-in-One Vhost）单机部署蓝图

Cloud-neutral, zero-Cloudflare-dependency single-host blueprint running **`Fluxgate`** (ACME/TLS + API Gateway) + **`mcp-facade`** (Node 24 over Unix Domain Socket) + **`accounts`** (Core API v1) + **`PostgreSQL 18`** on a single `1C1G` or `2C4G` VPS.

云中立、零 Cloudflare 依赖的单机部署蓝图，在单台 `1C1G` 或 `2C4G` VPS 上运行 **`Fluxgate`**（TLS/ACME + API Gateway）+ **`mcp-facade`**（基于 Unix Domain Socket 的 Node 24 便携边缘层）+ **`accounts`**（Core API v1）+ **`PostgreSQL 18`**。

- **Roadmap ref / 路线图引用**: [next-version-core-edge-fluxgate-mcp-todo.md](../../docs/roadmap/next-version-core-edge-fluxgate-mcp-todo.md) (Track D.1)
- **Writer invariant / 写者铁律**: `single_writer: true`（单一 PostgreSQL 18 主库，无双写风险）
- **Reference baseline / 对齐基线**: `fluxgate` Stage G1 (`c963687`) · `accounts` `mcp-facade` (`99fe828`)

---

## 1. Architecture / 单机架构

```mermaid
flowchart LR
    Client["Client / AI Agent"] -->|"HTTPS :443 / HTTP :80"| FG["Fluxgate (Rust/Pingora)\nmem_limit: 64m\nsurface_guard + oidc_jwks"]
    FG -->|"/.well-known/jwks.json\n/healthz\n/v1/*"| ACC["accounts (Go Core API v1)\nmem_limit: 192m\n:8080"]
    FG -->|"/mcp (HTTP/1.1 over UDS)\n/run/shipyard-edge/mcp-facade.sock"| MCP["mcp-facade (Node 24)\nmem_limit: 96m\nWebCrypto JWKS + 9 tools"]
    MCP -->|"CORE_API_BASE_URL\nhttp://accounts:8080"| ACC
    ACC -->|"dock_internal TCP :5432\nsingle_writer: true"| PG["PostgreSQL 18\nmem_limit: 512m\npgdata volume"]
```

### Key Runtime Alignment Notes / 关键运行时对齐说明

1. **`CORE_API_BASE_URL` (not `CORE_API_ORIGIN`)**: `edge-services/workers/mcp-facade/src/entries/node.ts` reads `CORE_API_BASE_URL`, `JWKS_URL`, `UNIX_SOCKET`, `OIDC_ISSUER`, `OIDC_AUDIENCE`, `JWKS_CACHE_TTL_SECONDS`, `UPSTREAM_TIMEOUT_MS`, `CORS_ALLOWED_ORIGINS`, and `MAX_BODY_BYTES`.
2. **HTTP/1.1 UDS vs optional `h2c` UDS**: Node 24's built-in `node:http` server speaks HTTP/1.1 over Unix Domain Sockets, so `Fluxgatefile.example` configures `reverse_proxy unix//run/shipyard-edge/mcp-facade.sock` **without** `versions h2c 2`. If you swap in an `h2c`-capable runtime (such as `workerd` or a Go `h2c` server), switch to `unix+h2c//run/shipyard-edge/mcp-facade.sock` or uncomment `transport http { versions h2c 2 }`.
3. **Offline JWKS verification split**: `Fluxgate` enforces `oidc_jwks` offline on `/v1/*` (`include_prefix /v1/`). `/mcp` delegates offline WebCrypto JWKS verification to `mcp-facade` so unauthenticated CORS `OPTIONS /mcp` preflight requests succeed cleanly.
4. **UDS permissions**: `mcp-facade` runs as distroless `nonroot` (`65532:65532`) and calls `chmod 0660` on `/run/shipyard-edge/mcp-facade.sock`. Keep `EDGE_UID`/`EDGE_GID` aligned across `mcp-facade` and `fluxgate` (or shared `shipyard-edge` group in systemd).

---

## 2. Memory Budget (`1C1G` / `2C4G` VPS) / 内存预算

| Service | Compose `mem_limit` | systemd `MemoryMax` | Typical Cold RSS | `1C1G` Profile Notes |
| --- | ---: | ---: | ---: | --- |
| `fluxgate` | `64m` | `64M` | `~5.4 MiB` | `OTEL_SDK_DISABLED=true`; single north-south TLS/API gateway |
| `mcp-facade` | `96m` | `96M` | `~40–65 MiB` | Node 24 distroless; bounded in-memory LRU JWKS cache |
| `accounts` | `192m` | — | `~35–90 MiB` | Go Core API v1 binary (`:8080`) |
| `postgresql` | `512m` | — | `~128–320 MiB` | Tune `shared_buffers=128MB`, `max_connections=60` (reduce `mem_limit` to `384m` on tight `1C1G` hosts with swap) |
| **Total Ceiling** | **`864m`** | — | **`~210–480 MiB`** | Leaves headroom for OS/kernel on `1C1G`; ample margin on `2C4G` |

> **Tip (`1C1G`)**: On a 1 GiB host without swap, lower `POSTGRES_MEM_LIMIT=384m`, `POSTGRES_SHARED_BUFFERS=64MB`, and `ACCOUNTS_MEM_LIMIT=160m`. Never enable `:latest` tags; pin immutable `@sha256:...` digests in `.env`.

---

## 3. Quickstart / 快速启动

### Option A — Docker Compose

```bash
cd templates/dock-all-in-one-vhost

# 1. Configure environment (replace all placeholders and pin image digests)
cp .env.example .env
chmod 0600 .env

# 2. Prepare Fluxgate config & TLS certificate/key
cp Fluxgatefile.example Fluxgatefile
mkdir -p tls
# Place api.crt and api.key under ./tls/ (or switch to ACME DNS-01 using env(...) vars)

# 3. Validate template invariants & Fluxgate config offline
python3 validate_dock_template.py
# Requires PyYAML (e.g. /usr/bin/python3 on macOS or python3-yaml on Linux)

# 4. Bring up the stack
docker compose up -d
docker compose ps
```

### Option B — Hardened systemd Units (Bare-Metal / VPS)

```bash
sudo groupadd --system shipyard-edge
sudo useradd --system --no-create-home --shell /usr/sbin/nologin -g shipyard-edge shipyard-edge
sudo useradd --system --no-create-home --shell /usr/sbin/nologin -g shipyard-edge fluxgate

sudo install -d -m 0750 -o root -g shipyard-edge /etc/shipyard /etc/fluxgate
sudo install -m 0600 -o root -g shipyard-edge .env.example /etc/shipyard/dock.env   # edit secrets first
sudo install -m 0640 -o root -g shipyard-edge Fluxgatefile.example /etc/fluxgate/Fluxgatefile

sudo install -m 0644 systemd/shipyard-mcp-facade.service /etc/systemd/system/
sudo install -m 0644 systemd/fluxgate.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now shipyard-mcp-facade.service fluxgate.service
```

---

## 4. Zero-Cloudflare Offline Smoke Verification / 零 Cloudflare 离线冒烟校验

Run these checks directly against the single host (pass `--resolve api.example.invalid:443:127.0.0.1` when testing offline before DNS cutover):

```bash
HOST="${PUBLIC_DOMAIN:-api.example.invalid}"
RESOLVE=(--resolve "${HOST}:443:127.0.0.1")

# 1. Public healthz & JWKS discovery (expect HTTP 200)
curl -fsS "${RESOLVE[@]}" "https://${HOST}/healthz"
curl -fsS "${RESOLVE[@]}" "https://${HOST}/.well-known/jwks.json" | grep -q '"keys"'

# 2. Layer-1 Surface Guard blocks internal surfaces (expect HTTP 403 + code "surface_forbidden")
curl -sS "${RESOLVE[@]}" -i "https://${HOST}/v1/internal/entitlements/grants"
# -> HTTP 403, {"error":{"code":"surface_forbidden",...}}
curl -sS "${RESOLVE[@]}" -i "https://${HOST}/v1/introspect"
# -> HTTP 403, {"error":{"code":"surface_forbidden",...}}

# 3. Layer-2 OIDC JWKS blocks unauthenticated /v1/* (expect HTTP 401 + code "unauthorized")
curl -sS "${RESOLVE[@]}" -i "https://${HOST}/v1/principal"
# -> HTTP 401, {"error":{"code":"unauthorized",...}}

# 4. /mcp unauthenticated request rejected by mcp-facade (expect HTTP 401)
curl -sS "${RESOLVE[@]}" -i -X POST \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' \
  "https://${HOST}/mcp"

# 5. /mcp authenticated tools/list returns exact 9 Core API v1 read-only tools
# Supply a valid short-lived BearerOIDC token via env var; never commit tokens.
curl -fsS "${RESOLVE[@]}" -X POST \
  -H "Authorization: Bearer ${TEST_OIDC_TOKEN}" \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  "https://${HOST}/mcp"
```

Expected 9 tools in `result.tools[].name`:
`core_check_tenant_entitlement`, `core_get_catalog_product`, `core_get_principal`, `core_get_tenant_entitlements`, `core_list_catalog_capabilities`, `core_list_catalog_products`, `core_list_tenant_audit_events`, `core_list_tenant_members`, `core_list_tenants`.

---

## 5. Offline Validation / 静态校验

```bash
# Template invariants (Compose YAML, image tags, mem_limit, UDS consistency, secret/IP/domain scan)
python3 templates/dock-all-in-one-vhost/validate_dock_template.py

# Fluxgate strict GitOps offline validation (zero network I/O)
fluxgate validate --strict-gitops --offline -c templates/dock-all-in-one-vhost/Fluxgatefile.example
```

---

## 6. Backup, Restore & Rollback (`single_writer: true`) / 备份恢复与回滚

- **PostgreSQL backup**:
  ```bash
  docker compose exec -T postgresql pg_dump -U "${POSTGRES_USER}" -Fc "${POSTGRES_DB}" \
    > "backup-$(date -u +%Y%m%dT%H%M%SZ).dump"
  ```
- **PostgreSQL restore** (stop `accounts` first to preserve `single_writer: true`):
  ```bash
  docker compose stop accounts mcp-facade
  docker compose exec -T postgresql pg_restore -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" --clean --if-exists \
    < backup-YYYYMMDDTHHMMSSZ.dump
  docker compose start accounts mcp-facade
  ```
- **Gateway state & config backup**: Back up `Fluxgatefile`, `./tls/` (or `fluxgate_acme` volume), and encrypted `.env`. Do **not** commit populated `.env` or TLS private keys to Git.
- **Image rollback**: Pin the previous immutable `@sha256:...` digest in `.env` and run `docker compose up -d --no-deps <service>`. For `Fluxgatefile` changes, validate offline first and send `SIGHUP` (`fluxgate reload` or `systemctl reload fluxgate`) for lock-free `ArcSwap` hot-reload.

---

## 7. Files / 文件清单

- [`docker-compose.yml`](docker-compose.yml) — 4-service single-host Compose stack (`postgresql`, `accounts`, `mcp-facade`, `fluxgate`)
- [`Fluxgatefile.example`](Fluxgatefile.example) — Stage G1 active config with commented G2/G3 stanzas
- [`systemd/shipyard-mcp-facade.service`](systemd/shipyard-mcp-facade.service) — Hardened Node 24 UDS systemd unit
- [`systemd/fluxgate.service`](systemd/fluxgate.service) — Hardened Fluxgate systemd unit
- [`.env.example`](.env.example) — Zero-secret environment variable template
- [`validate_dock_template.py`](validate_dock_template.py) — Offline validator (stdlib + PyYAML)
