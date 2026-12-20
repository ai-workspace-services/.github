<!-- Target: ai-workspace-services/.github → profile/README.md (Chinese: profile/README_ZH.md) -->
<!-- Style mirrors ai-workspace-infra/.github profile/README.md. Spec: org-homepage-handoff.md -->

<p align="center">
  <img src="../assets/ai-workspace-services-poster.png" alt="ai-workspace-services: XConnect, XWorkmate and Open-Platform Core" width="100%" />
</p>

<h1 align="center">ai-workspace-services</h1>
<p align="center"><strong>Open Cloud-Native Services for AI Workspaces | 开放的 AI 云原生服务底座</strong></p>

<p align="center">
  <a href="https://console.svc.plus"><img src="https://img.shields.io/badge/Console-SVC%2B-0B5C7A?style=for-the-badge" alt="Console" /></a>
  <a href="https://github.com/ai-workspace-services"><img src="https://img.shields.io/badge/GitHub-Organization-181717?style=for-the-badge&logo=github" alt="GitHub Organization" /></a>
  <a href="https://github.com/ai-workspace-services?tab=repositories"><img src="https://img.shields.io/badge/Public%20Repos-17-2F855A?style=for-the-badge" alt="Public Repositories" /></a>
  <a href="#-quick-start"><img src="https://img.shields.io/badge/Self--Host-Deployment%20Guide-blue?style=for-the-badge&logo=gnubash&logoColor=white" alt="Self-Host deployment guide" /></a>
  <a href="https://github.com/ai-workspace-services/accounts"><img src="https://img.shields.io/badge/Auth-GitHub%20%7C%20Google%20OAuth-black?style=for-the-badge&logo=openid&logoColor=white" alt="OAuth" /></a>
</p>

<p align="center">
  <strong>🌐 English</strong> ｜ <a href="https://github.com/ai-workspace-services/.github/blob/main/profile/README_ZH.md">🇨🇳 简体中文</a>
</p>

---

## 🌐 Overview

`ai-workspace-services` is the application-services organization of AI Workspace Lab, built on top of [`ai-workspace-infra`](https://github.com/ai-workspace-infra). We combine unified identity, AI collaboration workspaces and a low-latency global network into a managed or self-hosted stack.

### Product Principles

- **Open, no lock-in**: every service is Apache-2.0, self-hostable and portable.
- **One identity**: a single account across console, billing and every product, with GitHub / Google sign-in.
- **Latency first**: networking tuned for streaming in AI tools like Cursor, Claude and ChatGPT.
- **Multi-tenant by default**: tenant isolation, secret governance and observability out of the box.

### Quick Links

- **Console**: [console.svc.plus](https://console.svc.plus)
- **Docs & knowledge base**: [knowledge](https://github.com/ai-workspace-services/knowledge)
- **Infrastructure org**: [ai-workspace-infra](https://github.com/ai-workspace-infra)

---

## 🧩 Core Products

<table>
<tr>
<td width="33%" align="center" valign="top">
  <h3>⚡<br/><a href="https://console.svc.plus/products/xstream">XConnect</a></h3>
  <p><strong>AI Workspace Acceleration</strong></p>
  <p align="left"><sub>Lower streaming latency for AI tools. Kernel-level BBR + FQ, automatic TLS. Self-host with 1 VPS + 1 domain, or use managed SaaS.</sub></p>
</td>
<td width="33%" align="center" valign="top">
  <h3>🤖<br/><a href="https://console.svc.plus/products/xworkmate">XWorkmate</a></h3>
  <p><strong>Autonomous AI Workspace</strong></p>
  <p align="left"><sub>Persistent context for multi-step AI workflows. Multi-agent team collaboration with state tracking.</sub></p>
</td>
<td width="33%" align="center" valign="top">
  <h3>🛡️<br/><a href="https://console.svc.plus">Open-Platform Core</a></h3>
  <p><strong>Unified Identity & Multi-Tenancy</strong></p>
  <p align="left"><sub>One-click GitHub / Google OAuth, tenant isolation, secret governance and end-to-end observability.</sub></p>
</td>
</tr>
</table>

---

## 🔀 Service Architecture

```mermaid
flowchart LR
    U[Users / AI tools] --> E[edge-gateway<br/>frontend-router]
    E --> P[portal<br/>Console]
    E --> G[ai-aggregator-gateway<br/>Model gateway]
    P --> S{Core services}
    S --> A[accounts<br/>Identity · MFA]
    S --> B[billing-service<br/>Billing]
    S --> C[content-service<br/>Content]
    A & B & C --> D[(postgresql<br/>pgvector · queue)]

    style U fill:#F3F4F6,stroke:#9CA3AF,stroke-width:1px
    style E fill:#DBEAFE,stroke:#3B82F6,stroke-width:2px
    style P fill:#DBEAFE,stroke:#3B82F6,stroke-width:1px
    style G fill:#F3E8FF,stroke:#8B5CF6,stroke-width:1px
    style S fill:#FEF3C7,stroke:#F59E0B,stroke-width:1px
    style D fill:#ECFDF5,stroke:#10B981,stroke-width:2px
```

---

## 🚀 Quick Start

| Path | Best for | How |
| :--- | :--- | :--- |
| ☁️ **Zero-ops cloud** | Try it now | Sign in at [console.svc.plus](https://console.svc.plus) with GitHub / Google |
| 📱 **Native client** | Daily use | [Download XConnect preview](https://console.svc.plus/products/xstream) (macOS / Windows / iOS / Linux) |
| 🖥️ **Self-hosted control plane** | Run Accounts, Billing, Console/Portal, Content and PostgreSQL | [Deployment and migration guide](../docs/control-plane-deployment-and-migration.md); isolated integration acceptance pending |
| 🔌 **Edge node onboarding** | Add one XConnect edge node to an existing control plane | Existing node installer and node credential contract |

| Script | Purpose | Inputs |
| :--- | :--- | :--- |
| [`install-control-plane.sh`](../scripts/install-control-plane.sh) | Fixed-commit Playbooks delegation | `--config`, full-SHA `--gitops-ref`, optional `--check` |
| [`migrate-core-data.sh`](../scripts/migrate-core-data.sh) | Accounts migration client for one-way core data transfer; isolated API acceptance pending | `MIGRATECTL_BIN` / `MIGRATECTL_SHA256`, source/target URL and authentication references; preview by default |
| [`setup-proxy.sh`](../scripts/setup-proxy.sh) | Edge node onboarding | Existing `--node` interface; unchanged implementation |

Control-plane candidate interface, from a reviewed immutable checkout:

```bash
export CONTROL_PLANE_CMDB='/secure/run/cmdb.json'
export CONTROL_PLANE_VARS_FILE='/secure/run/vars.yaml'
bash scripts/install-control-plane.sh \
  --config '<GitOps-relative YAML>' --gitops-ref '<full 40-character SHA>' --check
```

The wrapper requires Git, Python 3 and PyYAML; it fetches the fixed canonical
GitOps commit, its `execution.playbooks_sha`, and Billing at
`release.billing.source_sha` from three fixed canonical repositories, then passes
`BILLING_CHECKOUT` to the owner. Billing's schema path is fixed to
`sql/billing-service-schema.sql`; the owner verifies its reviewed digest and
applies empty-database DDL. No extra public flags are needed. Formal releases
provide fixed script URLs. This candidate is not yet marked runtime available.
`CONTROL_PLANE_VARS_FILE` holds nonsecret runtime policy and Vault references;
Playbooks resolves credentials inside the owner, without plaintext credentials in this file.
Before apply, the installer invokes the fixed Playbooks `vhosts/common`
controller preparation helper in a private collection directory, then parses
roles and deploys. `--check` does not install collections or contact hosts.

```bash
# Edge node onboarding; replace with a reviewed immutable release or full SHA.
curl -fsSL 'https://raw.githubusercontent.com/ai-workspace-services/.github/<release-or-SHA>/scripts/setup-proxy.sh' \
  | bash -s -- --node xhttp.example.com
```

Eight stages: **1** GitOps configuration → **2** IaC and CMDB → **3** five-repository
build snapshot → **4** install control plane → **5** one-way data migration →
**6** full candidate acceptance → **7** prepare handover for confirmation →
**8** confirmed writer/traffic handover and business acceptance.

Fresh deployment runs 1–4 and 6, recording why migration is skipped. Generation
upgrades run all eight; rolling updates use backup, non-destructive convergence
and explicit incremental migrations. PostgreSQL remains tunnel-only. The five
build repositories are `accounts`, `billing-service`, `portal`, `content-service`
and `postgresql`; snapshots are build-only, not deployment authorization.
Verify Actions/workflow settings and the actual dispatch identity first. For r101
all five tags exist; four service CI runs and release manifests were verified,
but PostgreSQL release is absent. GitHub App dispatch returned HTTP 422 again on
attempt 2, while personal admin API reports `enabled: true` / workflow `active`.
These observations show a rejected App dispatch path; they do not establish
globally disabled Actions.
Builds remain incomplete. No more build retries until actor configuration is
resolved; unchanged source keeps its tag, and only changed source SHA needs a new
immutable revision. Never move tags. [Build evidence](../docs/control-plane-deployment-and-migration.md#immutable-builds-and-releases).

Migration URL/API mode is pending isolated acceptance. Existing V4 lacks the new
API; V4→V5 retains the reviewed SSH/database path, with no implicit URL fallback.
See the [guide and existing V2/V3/V4 records](../docs/control-plane-deployment-and-migration.md#historical-records).

---

## 📦 Repositories

The `ai-workspace-services` organization hosts the Shipyard implementation. We will stabilize the Keel core contracts and plugin specification here before gradually establishing an independent Shipyard open-source community.

Use the proposed Shipyard architecture to locate implementations. Existing services host the Keel contracts. Accounts also handles parts of Ledger and Passbook.

| Shipyard | Repository | Current responsibility |
| --- | --- | --- |
| Deck | [`portal`](https://github.com/ai-workspace-services/portal) | Product sites, console and same-origin proxy |
| Deck | [`portal-public-config`](https://github.com/ai-workspace-services/portal-public-config) | Public configuration and overview fallback |
| Crew | [`accounts`](https://github.com/ai-workspace-services/accounts) | Identity, team APIs, Stripe checkout and entitlement writes |
| Ledger | [`billing-service`](https://github.com/ai-workspace-services/billing-service) | Usage snapshots, minute deltas and replay-safe accounting |
| Beacon | [`marketing-email-service`](https://github.com/ai-workspace-services/marketing-email-service) | Campaigns, onboarding and email preferences |
| Logbook | [`knowledge`](https://github.com/ai-workspace-services/knowledge) | Source content, whitepapers and guides |
| Logbook | [`content-service`](https://github.com/ai-workspace-services/content-service) | Documentation delivery API |
| Logbook | [`ebooks`](https://github.com/ai-workspace-services/ebooks) | Book sources and publishing tools |
| Cargo | [`distribution`](https://github.com/ai-workspace-services/distribution) | Multi-platform package catalogs and delivery |
| XConnect | [`xconnect-controller`](https://github.com/ai-workspace-services/xconnect-controller) | Overlay and agent control plane |
| XWorkmate | [`task-session-orchestrator`](https://github.com/ai-workspace-services/task-session-orchestrator) | Task session orchestration |
| XWorkmate | [`xworkmate-profile-bridge`](https://github.com/ai-workspace-services/xworkmate-profile-bridge) | Profile and bridge credentials |
| AI | [`ai-aggregator-gateway`](https://github.com/ai-workspace-services/ai-aggregator-gateway) | Model aggregation, adapters and deployment profiles |
| Rigging | [`frontend-router`](https://github.com/ai-workspace-services/frontend-router) | Frontend routing Worker |
| Rigging | [`edge-gateway`](https://github.com/ai-workspace-services/edge-gateway) | Edge API gateway |
| Hold | [`postgresql`](https://github.com/ai-workspace-services/postgresql) | PostgreSQL runtime and extensions (fork) |
| Community | [`.github`](https://github.com/ai-workspace-services/.github) | Organization profile, design assets and workflows |

Related gateway · [Fluxgate](https://github.com/ai-workspace-xstream/fluxgate)

---

## 🚦 Release Status

Registry discovery below shows artifact availability only, not deployment or runtime acceptance.

<!-- RELEASES:START — generated by CI, do not edit by hand -->
| Env | Purpose | Status | Latest | Updated (UTC) |
| :--- | :--- | :--- | :--- | :--- |
| `prod` | Production | ![none](https://img.shields.io/badge/-no_release-lightgrey) | — | — |
| `uat` | Pre-release | ![artifact found](https://img.shields.io/badge/-artifact_found-2F855A) | `uat-platform-rebuild-2026.07.27-r4` | 2026-07-27 05:38 |
| `sit` | Integration | ![artifact found](https://img.shields.io/badge/-artifact_found-2F855A) | `4a7176c` | 2026-07-27 05:40 |

<details>
<summary>Image tags</summary>

| Env | Image | Tag |
| :--- | :--- | :--- |
| sit | console | `4a7176c` |
| uat | accounts | `ca13285` · `latest` |
| uat | billing-service | `uat-platform-rebuild-2026.07.27-r4` |
| uat | docs | `uat-platform-rebuild-2026.07.27-r4` |
| uat | postgresql | `uat-platform-rebuild-2026.07.27-r4` |

</details>
<!-- RELEASES:END -->

---

<p align="center">
  <strong>Open · Unified · Low-Latency · Self-Hostable · AI-Native</strong><br/>
  <sub>开放 · 统一 · 低延迟 · 可自建 · AI 原生</sub>
</p>
