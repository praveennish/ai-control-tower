# High-Level Design — Milestone 1

- **Status:** **FROZEN v1.0** (2026-12-09). UC-6 added and **frozen** 2026-12-11 (CN-001, H10–H12).
- **Discussion:** [003-hld](../discussions/003-hld.md)
- **Inputs:** [Requirements v1.0](../requirements/requirements.md), [APIs v1.0](../discussions/002-apis.md)

## 1. Container view

![Container view](../diagrams/svg/hld-00-container-view.svg)

| Component | Language | Responsibility (Milestone 1) | Requirements |
|---|---|---|---|
| Edge proxy (Caddy) | — | Public TLS termination (automatic Let's Encrypt), path routing; the only public listener | N7, N18 |
| **AI Gateway** | **Go** | Data plane. OpenAI-compatible API, consumer authentication, entitlement, alias routing, spend cap, provider adapters, telemetry. Enforces the signed policy bundle (D-001). | B1, B2, B3, B6, A2, L4, E1–E3, N1, N5 |
| Mock LLM provider | Python | Anthropic Messages API subset, configurable latency and errors; plays the in-region model from Milestone 2 | B2, L1 |
| **Control Tower service** | **Python** | Catalog, consumer keys, signed policy bundle, usage ingestion and daily spend aggregation, system status | A1, A2, B3, L4, L1 |
| Control Tower UI | Python | Server-rendered admin UI (FastAPI + Jinja2 + HTMX). Calls the Control Tower API only. | M1 |
| PostgreSQL | — | Catalog, keys (hashes), usage events, daily spend | A1, L4 |
| OTel Collector, Tempo, Loki, Prometheus, Grafana | — | Traces, logs and metrics, plus dashboards as code | E1–E3, M3 |
| AWS SSM Parameter Store | — | Anthropic key, service token, bundle signing keys (SecureString) | C8 |

**Control Tower vs runtime control plane** (IBM four-layer terms, ADR-0026): the Control Tower *decides and observes*; the gateway is the runtime control plane that *enforces*. The gateway never calls the Control Tower on the request path. It works
from an in-memory, signed policy bundle that it pulls every 15 s. If the bundle is older than 5 min,
the gateway fails closed (D-001).

## 2. Deployment view

![Deployment view](../diagrams/svg/hld-01-deployment.svg)

**Cost-driven choices** (P6). Nothing here is provisioned until the owner approves the spend.

- **One EC2 instance** runs everything with docker compose. There is **no NAT gateway, ALB, RDS or
  Route 53**: these are the usual hidden cost drivers.
- **Hostname via `<ip>.sslip.io`**, with a free Let's Encrypt certificate obtained by Caddy, so no
  domain purchase is needed.
- **Secrets are put into SSM by a script, not by Terraform**, so they never land in Terraform state.
- **No SSH port.** Shell access is through SSM Session Manager (audited, IAM-controlled), which is a
  bank-grade answer.
- **`terraform destroy`** removes every billable resource. SSM standard parameters are free and stay
  for the next session.

## 3. Use cases

| UC | Name | Why it matters | Document |
|---|---|---|---|
| UC-0 | Environment lifecycle (setup and teardown) | Clean, cheap, repeatable demos | [uc-00](uc-00-environment-lifecycle.md) |
| UC-1 | Governed chat completion | The core request path, from client to provider and back | [uc-01](uc-01-chat-completion.md) |
| UC-2 | Onboard a consumer application | Ownership, entitlement and identity (A1, A2, B3) | [uc-02](uc-02-consumer-onboarding.md) |
| UC-3 | Policy bundle sync and fail-closed | D-001: governed or not served | [uc-03](uc-03-policy-bundle-sync.md) |
| UC-4 | Daily spend cap | L4: hard cost control | [uc-04](uc-04-spend-cap.md) |
| UC-5 | End-to-end telemetry | E1–E3: one trace from client to provider, correlated logs and metrics | [uc-05](uc-05-telemetry.md) |
| UC-6 | Kill switch: suspend and resume (CN-001) | A5: stop a consumer, alias, route or all traffic within 15 s, audited | [uc-06](uc-06-kill-switch.md) |

## 4. Cross-cutting design rules

| Rule | Detail |
|---|---|
| Fail closed for controls | Bundle staleness, unknown key, unentitled alias, spend cap: the request is refused |
| Fail open for conveniences | Telemetry export, usage-event flush: the request continues. Usage events are buffered in memory, bounded; overflow increments a dropped counter and raises an alert. |
| No content persistence | Prompts and responses are never stored or logged by default (C7 preview) |
| Identity everywhere | `consumer_id`, `team`, `request_id`, `trace_id` appear on every span, log line and usage event |
| Bounded resources | Body size limits, bounded queues, provider timeouts (lessons from ResilientGate) |
| Time | UTC everywhere. The business day for spend caps is **Asia/Dubai**. |
