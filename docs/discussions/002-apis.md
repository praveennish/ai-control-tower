# 002 — APIs for Milestone 1

- **Date:** 2026-12-09
- **Status:** **FROZEN v1.1** (v1.0 2026-12-09, Praveen: "Agree all"; v1.1 2026-12-11, CN-001 kill switch approved)
- **Scope:** only the APIs needed by Milestone 1 requirements: L1, L4, B1, B2, B3, B6, A1, A2, A5, C8, E1–E3, M1, M3, N5

For every API this document answers four questions: **when** it is called, **why** it exists, **where**
it is used (who calls it), and **who maintains it**.

## Summary

| # | API | Owner component | Caller | Audience |
|---|---|---|---|---|
| 1 | `POST /v1/chat/completions` | Gateway (Go) | Bank apps and agents | **External contract** (consumers) |
| 2 | `GET /v1/models` | Gateway (Go) | Bank apps, SDKs | External contract |
| 3 | `GET /healthz` `/readyz` `/metrics` | Gateway and Control Tower | Docker/ELB health checks, Prometheus | Operations (internal) |
| 4 | Catalog API `/api/v1/{providers,models,routes,consumers,teams,agents,mcp-servers}` | Control Tower (Python) | UI, seed scripts, CI | Platform admin (internal) |
| 5 | Consumer key API `/api/v1/consumers/{id}/keys` | Control Tower | UI, onboarding | Platform admin (internal) |
| 6 | **Policy bundle API** `GET /api/v1/gateway/bundle` | Control Tower | Gateway | **Service-to-service** (D-001) |
| 7 | **Usage events API** `POST /api/v1/gateway/usage-events` | Control Tower | Gateway | Service-to-service (spend cap L4) |
| 8 | System API `GET /api/v1/system` | Control Tower | UI | Internal |
| 9 | Mock provider (Anthropic Messages API subset) | Mock provider | Gateway (dev and demo profiles) | Test double |
| 10 | **Suspension API** `/api/v1/suspensions` (kill switch, A5, CN-001) | Control Tower | UI, runbooks | Platform admin (internal) |

Interfaces we **consume but do not design**: Anthropic Messages API (outbound), OTLP (traces to the
OpenTelemetry Collector), Prometheus scrape format, AWS SSM Parameter Store.

---

## 1. `POST /v1/chat/completions` — the consumer contract

- **Why:** a single, provider-neutral contract for every AI call in the bank. The OpenAI-compatible
  shape is the de facto industry standard, so LangChain, LangGraph, CrewAI and the OpenAI SDKs work
  just by changing `base_url`. The provider (mock, Anthropic, or a future in-region model) is hidden
  behind a **logical model alias**.
- **When:** on every LLM call by a bank application or agent.
- **Where:** bank applications and agents → gateway → provider adapter.
- **Maintained by:** Platform team. This is a **public contract**: versioned by path (`/v1`), with
  breaking changes only in `/v2` and deprecation headers (B12, backlog).
- **Request:** OpenAI chat-completions subset (`model` = alias, `messages`, `max_tokens`,
  `temperature`, `tools`, `tool_choice`). Headers:
  - `Authorization: Bearer <consumer key>`
  - `traceparent` (W3C)
  - optional `X-Data-Classification` (accepted now, enforced from Milestone 2)
  - optional `X-Agent-Run-Id` / `X-Agent-Step-Id`
- **Response:** OpenAI shape, translated from the provider's response. Headers:
  - `X-Request-Id`
  - `X-ACT-Route` (alias and route version, for example `bank-chat-standard@v3`; CN-003)
  - `X-ACT-Profile` (`dev`/`test`/`demo`)
  - `X-ACT-Policy-Version` (bundle version)
- **Errors:** OpenAI error envelope plus our codes:

| HTTP | `code` | When |
|---|---|---|
| 400 | `invalid_request` | Malformed JSON, an **unknown field**, or a broken constraint (added with the contract, [006](006-consumer-contract.md)) |
| 401 | `invalid_api_key` | Unknown or revoked consumer key |
| 403 | `asset_suspended` | The consumer, agent, alias or route is suspended by the kill switch (A5). The body names the suspended asset kind, never the reason. |
| 404 | `model_not_found` | Alias does not exist or the consumer is not entitled to it (deliberately indistinguishable) |
| 429 | `spend_cap_exceeded` | Daily provider spend cap reached (L4), with `Retry-After` until the reset |
| 503 | `governance_unavailable` | Policy bundle older than the maximum staleness (D-001), with `Retry-After` |
| 502 | `upstream_error` | Provider failed |
| 504 | `upstream_timeout` | Provider timed out |

**Decision Q1:** expose only the OpenAI-compatible API (recommended), or also an Anthropic-native
`/v1/messages`? Trade-off: one contract and one place to apply controls, versus losing some
Anthropic-specific features (prompt caching hints, extended thinking) through translation.

## 2. `GET /v1/models`

- **Why:** SDK model discovery. It also shows entitlement: a consumer sees **only** the aliases it is
  allowed to use (A2).
- **When:** application start-up, SDK discovery, the demo.
- **Where / maintained by:** consumers / Platform team (public contract).

## 3. Health and metrics

- `GET /healthz`: is the process alive? (liveness)
- `GET /readyz`: **ready only if the gateway holds a valid policy bundle within the staleness limit**
  (D-001), so load balancers stop sending traffic to an ungoverned instance.
- `GET /metrics`: Prometheus scrape (E2).
- **Where:** internal network only; never exposed through the public endpoint.

## 4. Catalog API (Control Tower)

- **Why:** the single source of truth for *what AI assets exist, who owns them, where they run, and
  what data they may receive* (A1). The gateway routes only to approved, owned assets (A2).
- **When:** at onboarding and change time (low frequency), never per request.
- **Where:** the Control Tower UI, demo seed scripts, and CI later (GitOps).
- **Maintained by:** Platform team. Internal and versioned `/api/v1`. OpenAPI generated by FastAPI, with
  a committed snapshot and a CI breaking-change check.
- **Resources (typed, recommended):**

| Resource | Key fields |
|---|---|
| `teams` | name, cost centre |
| `providers` | type (`mock`/`anthropic`), **region**, **resident (bool)**, base URL, secret reference (SSM path, never the secret), **`daily_cap_usd`** (required before a priced model is approved; changed with `PUT /api/v1/providers/{id}/cap`; CN-005) |
| `models` | provider, provider model id, **max data classification**, price per million tokens in/out, lifecycle state |
| `routes` | **alias** → ordered targets, **version**, state (versioned so we can roll back). Each target carries capability flags `supports_sampling` and `supports_forced_tool_choice` (CN-002, ADR-0027). |
| `consumers` | app name, owning team, risk tier, entitled aliases, quotas, lifecycle state |
| `agents`, `mcp-servers` | registered in Milestone 1 (owner, tier, region, state); enforced from Milestone 2 |

Every asset carries: `owner`, `team`, `risk_tier`, `lifecycle_state`, `created_by`, `updated_by`,
timestamps.

**Decision Q2:** typed resources (recommended: clearer contracts and validation) or one generic
`/assets` resource with a `type` field?

## 5. Consumer key API

- `POST /api/v1/consumers/{id}/keys`: issues a key. **The secret is shown exactly once.** Only a
  hash (SHA-256 of a high-entropy key) is stored and distributed to the gateway.
- `DELETE /api/v1/consumers/{id}/keys/{key_id}`: revokes a key. It is enforced on the gateway at the
  next bundle refresh (seconds).
- **Why:** B3. Per-consumer identity is the anchor for attribution, quotas and audit.

## 6. Policy bundle API — the heart of D-001

- `GET /api/v1/gateway/bundle` with `If-None-Match: <version>` → `200` with a new bundle, or `304`
  unchanged.
- **Contents:** catalog snapshot (approved assets only), routes, consumer key hashes and entitlements,
  quotas, spend-cap state, **active suspensions** (A5), profile, `issued_at`, `version`, **Ed25519 signature**.
- **When:** the gateway polls every 15 s (configurable), and also at start-up. The gateway refuses
  traffic until it has its first valid bundle.
- **Why pull, not push:** simpler, works through firewalls, scales to N gateways, and the gateway owns
  its own freshness clock, which is exactly what D-001 needs. Push would need the Control Tower to
  track every gateway.
- **Why signed:** the gateway can prove the policy came from the Control Tower and was not tampered
  with on disk or in transit. This is also an audit talking point.
- **Staleness:** `now − issued_at > POLICY_MAX_STALENESS` → fail closed (503 + `Retry-After`) and
  `/readyz` returns not ready.
- **Gateway authentication (Milestone 1):** a service token held in SSM. **mTLS is the production
  answer** (backlog).

**Decision Q3:** pull every 15 s (recommended) or push?
**Decision Q4:** service token for Milestone 1 with mTLS in the backlog (recommended), or mTLS now?

## 7. Usage events API

- `POST /api/v1/gateway/usage-events` with `{gateway_instance, events: [{seq, request_id, consumer_id, alias,
  route_version, provider_id, model, tokens_in, tokens_out, cost_nano_usd, status, latency_ms, day, at,
  trace_id}]}` (CN-005). Money is an integer in nano-USD; `day` is the Asia/Dubai business day; the
  Control Tower ignores an event it already has (same `gateway_instance` and `seq`), so resending is safe.
- `GET /api/v1/spend?day=` shows spend per provider against its cap, and per consumer (CN-005).
- **When:** the gateway flushes every few seconds and on shutdown.
- **Why:** the **daily spend cap (L4) must be global** across gateway instances. The Control Tower
  aggregates spend and returns the cap state in the next bundle. Each gateway also keeps a local
  counter, so a single instance can never overshoot by more than one flush interval. These events are
  also the foundation for FinOps (H1–H3, Milestone 5).
- **Contains no prompt or response content** (C7).

## 8. System API

- `GET /api/v1/system` → active profile, component versions, latest bundle version, and each
  gateway's last fetch time (staleness clock).
- **Why:** L1 (profile visible in the UI) and the D-001 demo moment.

## 9. Mock provider

- **Recommendation:** a separate small service that implements a **subset of the Anthropic Messages
  API**, so that in `dev` the gateway exercises **the same Anthropic adapter code path** it uses
  against the real Anthropic API. High test fidelity at zero cost.
- Behaviour configured by environment variables in Milestone 1 (latency, error rate). The runtime
  fault-injection admin API (D3) arrives in Milestone 3.
- From Milestone 2, a second instance tagged `region=me-central-1, resident=true` plays the
  **in-region model** for the residency story.

**Decision Q5:** mock as a separate service speaking the Anthropic API (recommended), or a built-in
fake inside the gateway?

## 10. Suspension API (kill switch, A5) — added by CN-001

- `POST /api/v1/suspensions` with `{asset_kind: consumer|alias|route|global, asset_id, reason}` (`agent` from Milestone 2 with B13; `asset_id` is omitted for `global`) → `201` with the
  suspension record. `DELETE /api/v1/suspensions/{id}` resumes the asset. `GET /api/v1/suspensions` lists the active ones.
- **When:** an operator presses *Suspend* in the UI, or a needs-approval runbook does it after approval (D5, E7).
- **Why:** the IBM reference names pause/stop as a core human-oversight capability; a bank needs to stop
  a misbehaving agent or a compromised consumer **now**, without a deploy.
- **How it takes effect:** the suspension is written, the bundle version is bumped, and every gateway picks it up
  on its next poll (≤ 15 s). There is no new path from the Control Tower to the gateway, so D-001 is unchanged.
- **Audit:** every suspend and resume records who, when and why (F1 hash chain from Milestone 2).
- **Maintained by:** Platform team, code-first FastAPI (ADR-0011).

## Cross-cutting decisions

- **Q6, UI access:** the UI calls the Control Tower API only and never reads the database directly
  (recommended). The UI is just another client, so every UI action is an audited API call.
- **Q7, contract style:**
  - consumer API (1–2): **contract-first OpenAPI YAML** in `api/`, because it is a public contract;
  - Control Tower APIs: code-first FastAPI with a committed OpenAPI snapshot and a CI diff check.
  - Recommended.

## Decisions

| # | Question | Recommendation | Decision |
|---|---|---|---|
| Q1 | Consumer API style | OpenAI-compatible only | **Agreed** |
| Q2 | Catalog resources | Typed | **Agreed** |
| Q3 | Bundle distribution | Pull every 15 s | **Agreed** |
| Q4 | Gateway-to-Control-Tower authentication | Service token now, mTLS backlog | **Agreed** |
| Q5 | Mock provider | Separate service, Anthropic API subset | **Agreed** |
| Q6 | UI access | API only | **Agreed** |
| Q7 | Contract style | Contract-first public, code-first internal | **Agreed** |
| CN-001 | Kill switch: `403 asset_suspended` + Suspension API, delivered through the bundle | As tabled in 005 | **Agreed** (2026-12-11) |
| CN-005 | Spend cap details: provider `daily_cap_usd`, cap and spend endpoints, exact usage-event fields, bundle spend section with acks | As tabled in [010](010-spend-cap.md) §4 | **Agreed** (2026-12-18) |
| CN-003 | `X-ACT-Route` is `alias@vN`; the physical model is not exposed to callers | As tabled in [008](008-gateway-core.md) Q1 | **Agreed** (2026-12-11) |
| CN-002 | Parameters the route's model can't honour (`temperature`, `top_p`, forced `tool_choice`) → `400 invalid_request`; route capability flags in the catalog and bundle | As tabled in [007](007-mock-provider.md), ADR-0027 | **Agreed** (2026-12-11) |
