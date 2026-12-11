# AI Control Tower — Requirements

| | |
|---|---|
| Version | **1.1 — FROZEN for Milestone 1** (CN-001 applied; Milestones 2 to 5 provisional) |
| Date | 2026-12-11 |
| Owner | Praveen |
| Discussion log | [001-requirements](../discussions/001-requirements.md) |

> Scope for now: **Must (M)** requirements only, delivered in 5 milestones.
> Should (S) and Could (C) requirements are kept in the [backlog](#6-backlog-s-and-c-future-iterations)
> for future iterations.

## 1. Purpose

A **working, cloud-hosted interview demo** of an enterprise **AI Control Tower** for a regulated UAE
bank. It provides secure, governed, observable and cost-managed access to models, agents and MCP
tools, and it shows how each accountability of an AI platform leadership role is met with running
software, controls and evidence.

## 2. Framing principles

| # | Principle | Meaning |
|---|---|---|
| P1 | **Fail closed for controls, fail open for conveniences** | If authorisation, residency, PII or audit cannot be applied, the request is refused. If the cache, healing or telemetry export fails, traffic continues. |
| P2 | **Governed or not served** | No request is served without current, verifiable governance. The gateway enforces a **signed policy bundle** with a maximum age (default 5 min). Past that age it fails closed with `503 governance_unavailable` + `Retry-After` (D-001, option B). |
| P3 | **Three lines of defence** | The Control Tower is the first line: it operates controls and collects evidence. It routes security events to Cybersecurity, escalates risk acceptance to Risk (second line) and never self-approves. Internal Audit (third line) gets read-only evidence. |
| P4 | **Honest data residency** | Every endpoint is tagged with its processing region. The Anthropic API is **non-resident** and receives Public/Internal data only. Confidential data and above go to in-region endpoints only. **Synthetic data only** in the demo. |
| P5 | **Evidence by default** | Every control produces machine-generated, timestamped, tamper-evident evidence. |
| P6 | **Minimum cost, uncompromised quality** | Ephemeral infrastructure (Terraform up/down), hard spend caps, and approval before any spend. |

## 3. Regulatory and control context

Requirements trace to these sources. The names and intent are firm. **Clause-level mappings are to be
verified against the current publications**, including any CBUAE AI-specific guidance in force at
build time.

| Source | Drives |
|---|---|
| CBUAE banking law (Federal Decretal Law No. 14 of 2018): customer data confidentiality | Tokenisation, residency, no payload persistence |
| CBUAE Consumer Protection Regulation and Standards | Data protection, fair and explainable customer outcomes |
| CBUAE Outsourcing Regulation for Banks | Provider register, approvals, exit plans, concentration |
| CBUAE Model Management Standards and Guidance (2022) | Model inventory, validation and eval evidence, monitoring, change control |
| Joint UAE regulators: *Guidelines for Financial Institutions Adopting Enabling Technologies* (AI, cloud, API) | AI governance, explainability, API security |
| UAE Information Assurance Regulation (TDRA, formerly NESA) | Security controls, logging, incident handling |
| UAE PDPL (Federal Decree-Law No. 45 of 2021) | Privacy baseline. Banking data regulated by sector law is largely carved out, so CBUAE rules take precedence. |
| PCI DSS v4.0 | PAN detection and masking |
| ISO/IEC 27001, ISO/IEC 42001, NIST AI RMF, OWASP Top 10 for LLM Applications, BCBS operational resilience principles | Control register mappings and guardrails |

## 4. Functional requirements — Must, by milestone

Each milestone ends with a **demonstrable outcome** and a short demo script.

### Milestone 1 — Foundation and walking skeleton

**Outcome:** `terraform apply` brings the stack up on AWS. A consumer calls a logical model through the
gateway (mock or Anthropic by profile) and the trace is visible in Grafana. `terraform destroy` removes
everything.

| ID | Requirement |
|---|---|
| L5 | **Terraform** provisioning and teardown of all AWS resources. One command each way. No orphaned billable resources after destroy. |
| L6 | **Cost guardrails**: AWS Budgets alarm, Anthropic hard daily cap (L4), instance auto-stop option |
| L1 | Run profiles chosen by environment variable: `dev` (mock), `test` (Anthropic), `demo` (Anthropic + mock fault injection). The active profile is visible in the UI and response headers. |
| L4 | Hard daily spend cap for Anthropic (default USD 5). Fail closed once reached. |
| B1 | OpenAI-compatible `POST /v1/chat/completions` for consumers, independent of the provider behind it |
| B2 | Provider adapters: **mock** (configurable latency, errors, rate limiting) and **Anthropic** |
| B3 | Consumer authentication with per-consumer API keys (stored hashed) |
| B6 | Logical model aliases (e.g. `bank-chat-standard`) mapped to physical models through **versioned routes** |
| A1 | Service catalog: providers and endpoints, models, agents, MCP servers and tools, consumer apps. Each entry has owner, team, risk tier, **maximum data classification**, hosting region and lifecycle state. **Agent** entries also record purpose, models used, allowed tools, datasets touched and MCP server connections (CN-001). |
| A2 | The gateway routes only to catalogued assets that have an owner and are in an approved state |
| A5 | **Kill switch** (CN-001): suspend a consumer, alias, route, or **all AI traffic** (`global`) from the Control Tower; agent suspension follows in M2 with B13 (UC-6, H10–H12). The gateway enforces it within one bundle interval (≤ 15 s) with `403 asset_suspended`; every suspend and resume is audited. |
| C8 | Provider secrets are held in a secrets store (AWS SSM Parameter Store SecureString) and never appear in config, logs or the UI |
| E1 | OpenTelemetry tracing with **GenAI semantic conventions**, consumer → gateway → provider |
| E2 | Metrics by consumer, model and provider: requests, errors, latency, tokens |
| E3 | Structured JSON logs correlated by `trace_id` |
| I3 | CI gates: lint, type checks, unit tests, policy tests, image scan, SBOM |
| M1 | Control Tower UI shell (Python): overview and catalog pages |
| M3 | Grafana dashboards provisioned as code |

### Milestone 2 — Banking guardrails and governed access

**Demo story 1:** a Confidential prompt containing an Emirates ID and IBAN is **tokenised**,
**blocked from the non-resident Anthropic endpoint**, rerouted in-region, audited, and a security event
is sent to the SIEM.

| ID | Requirement |
|---|---|
| B4 | **Policy-as-code authorisation** (OPA) on every call: consumer × model or tool × data class × region |
| B5 | Quotas and rate limits per consumer (requests per minute, tokens per day); `429` + `Retry-After` |
| C1 | Per-request data classification. The effective class is the higher of the declared class (`X-Data-Classification`) and the detected class. |
| C2 | UAE sensitive-data detection: Emirates ID (`784-YYYY-NNNNNNN-C`), UAE IBAN (`AE` + 21, checksum verified), card PAN (Luhn), +971 phone numbers, passport numbers, email addresses |
| C3 | Redaction or tokenisation before any non-resident endpoint (reversible tokenisation is S) |
| C4 | **Residency enforcement**: Confidential data and above go only to UAE-resident endpoints; otherwise reroute or block with an explained reason |
| C7 | No prompt or response persistence by default. Payload logging is redacted, opt-in per asset and time-limited. |
| B8 | **MCP gateway**: proxies `tools/list` and `tools/call`, enforces a per-agent tool allow-list, validates arguments, audits every call |
| B13 | **Agent identity** (CN-001): each agent has its own credential under its consumer app. The gateway derives the agent ID from the credential, not from a header; `X-Agent-Run-Id` is for correlation only. |
| B14 | **Human approval for high-impact tool calls** (CN-001): MCP tools tagged `requires_approval` are held in an approval queue in the UI. Approve or deny is audited. Timeout = **deny** (fail closed, ADR-0021). |
| F1 | **Tamper-evident audit log** (hash chain) of admin changes, policy decisions, access and tool calls; verifiable by CLI |
| F5 | Security events forwarded to a **SIEM** (mock sink in the demo) |

### Milestone 3 — Reliability, recovery and performance intelligence

**Demo story 2:** the mock provider is set to fail → the SLO burn-rate alert fires → a pre-approved
runbook fails over automatically → an incident is opened with timeline and evidence.

| ID | Requirement |
|---|---|
| B7 | Failover across providers on errors and timeouts, **never breaking residency** |
| D1 | SLOs per service (availability, p95 latency, task success) with error budgets and multi-window burn-rate alerts |
| D2 | Provider health checks and circuit breakers |
| D3 | **Fault injection** on the mock provider through an admin API (fail, slow, rate-limit) |
| D5 | **Automated remediation runbooks** (failover, load shedding, disabling a route), each classed as pre-approved or needs-approval; every action recorded |
| D6 | Incident records created from alerts: timeline, RCA template, action items |
| E4 | Quality signals: task-outcome feedback API, eval scores, guardrail rates |
| E5 | Correlated view of availability, latency, quality and consumption, with drill-down to the trace |

### Milestone 4 — Lifecycle, change control and governance

**Demo story 3:** a new model version goes through onboarding → the eval gate passes → canary release →
an eval regression is detected → **automatic rollback**, with change record, approvals and audit trail.

| ID | Requirement |
|---|---|
| G1 | Onboarding workflow for models, agents and MCP tools: request → risk tiering → checks → approval → active |
| G2 | Lifecycle states enforced by the gateway: proposed, approved, canary, active, deprecated, retired |
| G4 | **Eval gate**: a golden-dataset evaluation must pass its threshold before release |
| G5 | Canary or weighted rollout with **automatic rollback** on SLO or eval regression |
| F7 | Change management: every production change has a change record and **four-eyes approval** |
| F2 | **Control register** mapped to section 3; each control has an owner, a test and evidence |
| F4 | Remediation and action tracker: finding → action → owner → due date → status |
| K1 | Published **AI principles**, each mapped to enforceable guardrails: principle → guardrail → control → evidence |
| K2 | **Use-case risk tiering** (Tier 1–3); the tier determines the mandatory controls |
| K3 | **RACI** across Platform, consumer teams, Cybersecurity, Risk, Data Protection, Internal Audit and vendors |

### Milestone 5 — FinOps, vendor management and demo polish

**Outcome:** cost per successful task by team and agent, provider scorecards, and a polished end-to-end
demo with seeded data and one-click reset.

| ID | Requirement |
|---|---|
| H1 | Metering per request (tokens in, out and cached; cost) against a **versioned price book** |
| H2 | Cost attribution by consumer, team, cost centre, use case and agent |
| H3 | **Cost per successful task** |
| J1 | **Provider scorecards from telemetry**: SLA attainment, latency, errors, attributed incidents, cost trend |
| L2 | Seeded synthetic bank data and scripted demo stories |
| L3 | One-click demo reset |
| M1+ | Complete Control Tower UI: access and policies, reliability, FinOps, controls and audit, lifecycle, vendors, governance |

**Must count:** 55 across 5 milestones (18 / 12 / 8 / 10 / 7, with M1 counted in both milestones 1 and 5).

## 5. Non-functional requirements

| ID | Category | Target | Milestone |
|---|---|---|---|
| N1 | Gateway overhead | p95 < 10 ms without guardrails; < 30 ms with PII scanning on an 8 KB prompt (provider time excluded) | 1 / 2 |
| N2 | Throughput | At least 200 RPS against the mock provider on the demo instance (verified with a lightweight load script) | 3 |
| N3 | Control Tower API and UI | API p95 < 300 ms; UI pages < 2 s | 1 |
| N4 | Availability design | Designed for 99.9%. The demo runs on a single instance, and the scale-out path is documented. | 1 |
| N5 | Control Tower dependency | **Bounded staleness, then fail closed** (D-001 = B). The gateway serves governed traffic from a signed bundle no older than `POLICY_MAX_STALENESS` (default 5 min). After that it returns 503 + `Retry-After`. Verified by a test that stops the Control Tower. | 1 |
| N6 | Failure semantics | P1 is tested explicitly for every control | 2 |
| N7 | Security baseline | TLS everywhere; OWASP ASVS L2 for APIs; OWASP LLM Top 10 coverage matrix; least privilege; non-root containers; SBOM | 1–2 |
| N8 | Data residency | Demo infrastructure in AWS **me-central-1 (UAE)** (opt-in availability to be confirmed by owner). Anthropic is the only non-resident endpoint and is flagged as such. Synthetic data only. | 1 |
| N9 | Encryption at rest | Encrypted volumes and database; token or redaction material under a separate key | 2 |
| N10 | Retention | Audit at least 5 years (configurable, per records policy); traces 30 days; prompt payloads none by default | 2 |
| N11 | Auditability | Every admin action records who, what, when and why; the hash chain is verifiable | 2 |
| N12 | Observability coverage | 100% of requests traced in the demo; sampling configurable | 1 |
| N13 | Scalability | Stateless gateway, horizontally scalable by design | 1 |
| N15 | Maintainability | Core coverage at least 80%; Python typed (mypy strict); Go passes `go vet` and race tests; ADR per decision | all |
| N16 | Reproducibility | `terraform apply` / `destroy`, then `docker compose`, from a clean AWS account | 1 |
| N17 | Cost | Infrastructure exists only during build and demo sessions. Spend caps enforced. **Approval before any spend.** | all |
| N18 | Demo accessibility | HTTPS URL reachable from any browser; demo logins per role | 1 |
| N19 | Learnability | Every component has a "how it works" doc and a PNG diagram; Go code commented for a learner | all |

## 6. Backlog (S and C, future iterations)

| ID | Requirement | Priority |
|---|---|---|
| A3 | Dependency graph and impact analysis | S |
| A4 | Reference integration pattern catalog | C |
| B3b | OIDC for the UI and admin APIs (demo uses local role logins) | S |
| B9 | Exact-match cache with tenant isolation, disabled for Confidential and above (ResilientGate) | S |
| B10 | Tool-call JSON healing (ResilientGate healer) | S |
| B11 | Streaming (SSE) pass-through with metering | S |
| B12 | API versioning and deprecation headers | S |
| C3b | Reversible tokenisation with an in-region vault | S |
| C5 | Prompt-injection and jailbreak detection on inputs and tool outputs | S |
| C6 | Output guardrails (sensitive-data leakage, unapproved financial advice) | C |
| D4 | Full load and capacity testing with k6 and a capacity report (tool changed from Locust by ADR-0028) | S |
| D7 | Backup and restore, RTO/RPO, DR drill evidence (supports former N14) | S |
| E6 | Agent-run view | S |
| F3 | Automated evidence collection | S |
| F6 | Risk-acceptance escalation workflow to the second line | S |
| F8 | Audit evidence-pack export | C |
| G3 | Compatibility and contract checks | S |
| G6 | Deprecation notices and retirement | S |
| G7 | AI-BOM export | C |
| H4 | Budgets, alerts, quota recommendations | S |
| H5 | Demand forecast | S |
| H6 | Committed capacity vs pay-as-you-go modelling | C |
| H7 | Optimisation recommendations | C |
| I1 | Python SDK and sample agent with trace propagation | S |
| I2 | Golden-path template | C |
| I4 | Service maturity scorecards | S |
| J2 | Vendor register (SLA, processing location, exit plan) | S |
| J3 | Concentration-risk view | C |
| K4 | Governance forum charters (AI Design Authority, CAB, service review) | S |
| K5 | Policy exceptions register | S |
| M2 | Role-based views | S |
| N14 | Control Tower RPO 15 min / RTO 1 h with a drilled DR | S |
| A6 | Shadow-agent discovery: flag traffic from unregistered agent IDs, or keys used by more agents than registered (CN-001, target M3). Sees only gateway traffic; bank egress controls cover the rest. | S |
| E7 | Agent behaviour anomaly detection: spikes in tool-call rate, denied-tool attempts or tokens; optional suspend via A5 as a needs-approval runbook (CN-001, target M3) | S |
| F9 | Excessive-permission report: entitlements unused for N days, with a revoke recommendation (CN-001, target M4) | S |
| E8 | Human-intervention rate per agent: approvals, denials, overrides (CN-001, target M5) | S |

## 7. Freeze record

| Version | Date | Frozen by | Notes |
|---|---|---|---|
| 0.1 | 2026-12-09 | — | Initial draft (chat) |
| 0.2 | 2026-12-09 | — | Milestones, M-only scope, AWS/Terraform, cost rules, D-001 opened |
| 1.0 | 2026-12-09 | Praveen | Frozen for Milestone 1. D-001 = B. Milestones 2 to 5 provisional; re-analysed after Milestone 1. |
| 1.1 | 2026-12-11 | Praveen | CN-001 ([005](../discussions/005-ibm-control-tower-alignment.md)): A1 amended, A5 added to M1; B13, B14 added to M2; A6, E7, F9, E8 added to the backlog. Terminology per ADR-0026. |
| 1.1 (note) | 2026-12-11 | Praveen | Backlog D4: load-test tool changed from Locust to k6 (ADR-0028). Scope unchanged. |
