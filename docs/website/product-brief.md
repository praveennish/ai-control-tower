---
doc_type: website-product-brief
product: AI Control Tower
audience: website builder agent, then human visitors
last_updated: 2026-12-19
source_of_truth: docs/requirements/requirements.md (v1.1), docs/hld/, docs/adr/
status_vocabulary: [Built, In progress, Planned, Backlog]
repo: https://github.com/praveennish/ai-control-tower
branch: claude/tender-turing-1amkjh
---

# AI Control Tower: Product Brief for the Website

> **For the website builder agent.** This file is the single source for website copy. Use every
> section. Keep the status of each feature exactly as given in the tables (Built, In progress, Planned,
> Backlog), and never present a planned feature as available today. Section 14 lists the claims the site
> must **not** make. Diagrams to embed are listed in section 13.

## 1. Quick facts

| Field | Value |
|---|---|
| Product name | **AI Control Tower** |
| One-line description | A governed front door for every AI call in a regulated bank: one place to see, control, secure, measure and pay for models, agents and MCP tools. |
| Category | Enterprise AI platform governance: AI gateway + AI control tower |
| Reference context | A UAE bank (CBUAE-regulated): data residency, sensitive-data handling, three lines of defence |
| What it is today | A **reference implementation and working demo**, built in public, milestone by milestone. Not a commercial product. |
| Current phase | Design complete (requirements, APIs, HLDs and 29 ADRs frozen or accepted). **Milestone 1: every component is built and tested** (the consumer API contract, the mock provider, the AI Gateway, the Control Tower with signed policy bundles, the kill switch, the hard spend cap, end-to-end telemetry, the Control Tower UI, supply-chain checks and the performance gate). **Remaining: the first cloud deployment** with Terraform in the UAE region (step 7). Today the stack runs locally and in CI, not yet on AWS. |
| Hosting | AWS **me-central-1 (UAE)**, created on demand with Terraform and destroyed after each demo |
| Licence / source | Public GitHub repository |
| Data | **Synthetic data only.** No real customer data, ever. |

## 2. Taglines and hero copy (pick or adapt)

- **Governed or not served.** Every AI call in the bank goes through one control point, or it doesn't go at all.
- One front door for every model, agent and MCP tool.
- See it. Control it. Prove it. Pay for what works.
- AI governance that runs at request time, not on a slide.
- Built for a bank: UAE data residency, Emirates ID and IBAN detection, tamper-evident audit.

**Hero paragraph:**
Banks want the speed of generative AI and AI agents, but they can't accept unknown data flows, unowned
models, surprise bills or agents acting with no one watching. AI Control Tower puts a single, policy-enforcing
gateway in front of every AI call and pairs it with a control tower that owns the catalog, the policies,
the evidence and the costs. If governance can't be verified, traffic stops, and the operator sees why.

## 3. The problem

| Pain | What happens without a control tower |
|---|---|
| AI sprawl | Teams call models and build agents directly. No inventory, no owner, no risk tier. |
| Data leakage | Prompts with Emirates IDs, IBANs or card numbers reach endpoints outside the UAE |
| Agents acting unchecked | Agents call tools and bank APIs with no identity, no approval step and no way to stop them |
| Invisible reliability | When a provider slows down or fails, nobody knows until customers complain |
| Cost surprises | Token bills arrive at month end, with no attribution to team, use case or outcome |
| Audit pain | Evidence is assembled by hand from screenshots and spreadsheets before every audit |
| Vendor lock-in | Apps code against one provider's API, so switching or failing over is a rewrite |

## 4. The solution in one picture

The design follows the **four-layer reference model** for AI agent control towers (as described by IBM):

1. **AI agents and apps**: the bank's consumers, outside our boundary.
2. **Control Tower** (decides and observes): catalog, policies, lifecycle, spend, audit, SLOs, evidence, UI and dashboards.
3. **Runtime control plane** (enforces): the AI Gateway for LLM calls and the MCP Gateway for tool calls.
4. **Enterprise systems and data**: LLM providers, MCP servers and bank APIs, reached only through layer 3.

**Core contract between layers 2 and 3:** the Control Tower publishes a **signed policy bundle**
(Ed25519). The gateway pulls it every 15 s and enforces it in memory, with no network call on the request
path. If the bundle is older than 5 minutes, the gateway **fails closed** with `503 governance_unavailable`
and a `Retry-After` header. This rule is called **D-001: bounded staleness, then fail closed.**

Diagram: `docs/diagrams/svg/align-ibm-four-layers.svg` (section 13).

## 5. Who it is for

| Audience | What they get |
|---|---|
| Head of AI platform | One service to run, measure and improve: catalog, SLOs, cost per successful task, vendor scorecards |
| Application and agent teams | One OpenAI-compatible API, logical model names, no provider keys in apps, fast onboarding |
| CISO and Cybersecurity | Key-based identity, policy-as-code, PII detection, kill switch, security events to the SIEM |
| Risk and Compliance (second line) | Risk tiering, control register, escalation of risk acceptance, regulatory mapping |
| Internal Audit (third line) | Read-only, tamper-evident evidence that can be verified |
| Finance and FinOps | Hard spend caps, attribution by team and use case, cost per successful task |
| Vendor management | Provider scorecards from real telemetry, concentration view, exit readiness |

## 6. Design principles (show as a principles section)

| # | Principle | In plain words |
|---|---|---|
| P1 | **Fail closed for controls, fail open for conveniences** | If authorisation, residency, PII checks or audit can't run, the request is refused. If a cache or telemetry export fails, traffic continues. |
| P2 | **Governed or not served** | No request is served without current, verifiable, signed policy |
| P3 | **Three lines of defence** | The platform runs controls and collects evidence (first line). It escalates risk acceptance to Risk (second line) and gives Audit (third line) read-only evidence. It never approves its own risk. |
| P4 | **Honest data residency** | Every endpoint is tagged with where it processes data. Confidential data and above stay in the UAE. Non-resident endpoints get only Public or Internal data. |
| P5 | **Evidence by default** | Every control produces timestamped, tamper-evident evidence automatically |
| P6 | **Minimum cost, uncompromised quality** | Infrastructure exists only when needed; spend is capped; no surprise bills |

## 7. Capabilities by pillar (all milestones)

Status legend: **Built** = in the repository and passing CI. **In progress** = Milestone 1, being built now.
**Planned** = committed to a later milestone (M2 to M5). **Backlog** = Should/Could items for future iterations.

### 7.1 Access and integration (AI Gateway and MCP Gateway)

| ID | Capability | Milestone | Status |
|---|---|---|---|
| B1 | OpenAI-compatible `POST /v1/chat/completions` and `GET /v1/models`: one API, whatever the provider behind it | M1 | **Built** |
| B2 | Provider adapters: a mock provider (configurable latency, errors, rate limits) and Anthropic (tested against the mock with the official SDK; first real Anthropic calls come with the cloud deployment) | M1 | **Built** |
| B3 | Per-consumer API keys, stored only as hashes | M1 | **Built** |
| B6 | Logical model aliases (e.g. `bank-chat-standard`) mapped to physical models through versioned routes | M1 | **Built** |
| B4 | Policy-as-code authorisation (OPA) on every call: consumer × model or tool × data class × region | M2 | Planned |
| B5 | Quotas and rate limits per consumer, with `429` and `Retry-After` | M2 | Planned |
| B8 | **MCP Gateway**: governs agent tool calls with a per-agent tool allow-list, argument validation and audit | M2 | Planned |
| B13 | **Agent identity**: each agent has its own credential; the agent is identified by its key, not a header | M2 | Planned |
| B14 | **Human approval for high-impact tool calls**: held in an approval queue; no answer in time means deny | M2 | Planned |
| B7 | Failover across providers that **never breaks data residency** | M3 | Planned |
| B3b | Single sign-on (OIDC) for the UI and admin APIs | — | Backlog |
| B9 | Exact-match response cache with tenant isolation, disabled for Confidential data | — | Backlog |
| B10 | Automatic repair of malformed tool-call JSON | — | Backlog |
| B11 | Streaming responses (SSE) with metering | — | Backlog |
| B12 | API versioning and deprecation headers | — | Backlog |

### 7.2 Catalog, inventory and oversight

| ID | Capability | Milestone | Status |
|---|---|---|---|
| A1 | Service catalog of providers, models, agents, MCP servers, tools and consumer apps. Each entry has an owner, team, risk tier, maximum data class, region and lifecycle state. Agents also record purpose, models, allowed tools, datasets and MCP connections. | M1 | **Built** |
| A2 | The gateway routes only to catalogued assets that have an owner and are approved | M1 | **Built** |
| A5 | **Kill switch**: suspend a consumer, a model alias, a route, or **all AI traffic** from the API or the UI, effective within 15 seconds (about 1–1.5 s in tests with a 2 s poll), fully audited. Agent-level suspension arrives with agent identity in M2. | M1 | **Built** |
| A3 | Dependency graph and impact analysis | — | Backlog |
| A4 | Reference integration pattern catalog | — | Backlog |
| A6 | **Shadow-agent discovery**: flags traffic from unregistered agents | — | Backlog (target M3) |

### 7.3 Data protection and UAE banking guardrails

| ID | Capability | Milestone | Status |
|---|---|---|---|
| C8 | Provider secrets held in AWS SSM Parameter Store (SecureString); never in config, logs, UI, Terraform state or git (today: a git-ignored local file, with CI checks that no secret is committed; SSM arrives with the cloud deployment) | M1 | In progress |
| C1 | Data classification per request: the higher of the declared and the detected class wins | M2 | Planned |
| C2 | **UAE sensitive-data detection**: Emirates ID, UAE IBAN (checksum verified), card PAN (Luhn), +971 phone numbers, passport numbers, email addresses | M2 | Planned |
| C3 | Redaction or tokenisation before any non-resident endpoint | M2 | Planned |
| C4 | **Residency enforcement**: Confidential data and above go only to UAE-resident endpoints; otherwise the request is rerouted or blocked, with the reason explained | M2 | Planned |
| C7 | No prompt or response stored by default; payload logging is redacted, opt-in and time-limited | M2 | Planned |
| C3b | Reversible tokenisation with an in-region vault | — | Backlog |
| C5 | Prompt-injection and jailbreak detection on inputs and tool outputs | — | Backlog |
| C6 | Output guardrails (sensitive-data leakage, unapproved financial advice) | — | Backlog |

### 7.4 Reliability and recovery

| ID | Capability | Milestone | Status |
|---|---|---|---|
| D1 | SLOs per service (availability, p95 latency, task success) with error budgets and burn-rate alerts | M3 | Planned |
| D2 | Provider health checks and circuit breakers | M3 | Planned |
| D3 | Fault injection on the mock provider (fail, slow down, rate-limit) for live demos and drills | M3 | Planned |
| D5 | **Automated remediation runbooks** (failover, load shedding, disabling a route), each pre-approved or needs-approval, every action recorded | M3 | Planned |
| D6 | Incident records created from alerts, with timeline, RCA template and action items | M3 | Planned |
| D4 | Full load and capacity testing with a capacity report | — | Backlog |
| D7 | Backup, restore and disaster-recovery drill evidence | — | Backlog |

### 7.5 Observability and performance intelligence

| ID | Capability | Milestone | Status |
|---|---|---|---|
| E1 | End-to-end OpenTelemetry tracing with **GenAI semantic conventions**: consumer → gateway → provider | M1 | **Built** |
| E2 | Metrics by consumer, model and provider: requests, errors, latency, tokens | M1 | **Built** |
| E3 | Structured JSON logs correlated by `trace_id` | M1 | **Built** |
| M3 | Grafana dashboards provisioned as code | M1 | **Built** |
| E4 | Quality signals: task-outcome feedback, eval scores, guardrail rates | M3 | Planned |
| E5 | One correlated view of availability, latency, quality and consumption, drilling down to a single trace | M3 | Planned |
| E6 | Agent-run view (a multi-step agent run as one story) | — | Backlog |
| E7 | Agent behaviour anomaly detection, with optional automatic suspension after approval | — | Backlog (target M3) |
| E8 | Human-intervention rate per agent (approvals, denials, overrides) | — | Backlog (target M5) |

### 7.6 Operational controls and audit readiness

| ID | Capability | Milestone | Status |
|---|---|---|---|
| F1 | **Tamper-evident audit log** (hash chain) of admin changes, policy decisions, access and tool calls, verifiable from the command line | M2 | Planned |
| F5 | Security events forwarded to the SIEM (a mock sink in the demo) | M2 | Planned |
| F7 | Change management: every production change has a change record and **four-eyes approval** | M4 | Planned |
| F2 | **Control register** mapped to UAE and international frameworks; each control has an owner, a test and evidence | M4 | Planned |
| F4 | Remediation tracker: finding → action → owner → due date → status | M4 | Planned |
| F3 | Automated evidence collection | — | Backlog |
| F6 | Escalation of risk acceptance to the second line | — | Backlog |
| F8 | Audit evidence-pack export | — | Backlog |
| F9 | Excessive-permission report (entitlements nobody uses) | — | Backlog (target M4) |

### 7.7 Lifecycle management

| ID | Capability | Milestone | Status |
|---|---|---|---|
| G1 | Onboarding workflow for models, agents and MCP tools: request → risk tiering → checks → approval → active | M4 | Planned |
| G2 | Lifecycle states enforced by the gateway: proposed, approved, canary, active, deprecated, retired | M4 | Planned |
| G4 | **Eval gate**: a golden-dataset evaluation must pass before release | M4 | Planned |
| G5 | Canary or weighted rollout with **automatic rollback** on SLO or eval regression | M4 | Planned |
| G3 | Compatibility and contract checks | — | Backlog |
| G6 | Deprecation notices and retirement | — | Backlog |
| G7 | AI bill of materials (AI-BOM) export | — | Backlog |

### 7.8 Consumption, cost and capacity (FinOps)

| ID | Capability | Milestone | Status |
|---|---|---|---|
| L4 | **Hard daily spend cap** per paid provider (default USD 5). The gateway reserves the worst-case cost before each call, so concurrent requests can't overshoot. | M1 | **Built** |
| H1 | Metering per request (tokens in, out and cached; cost) against a versioned price book | M5 | Planned |
| H2 | Cost attribution by consumer, team, cost centre, use case and agent | M5 | Planned |
| H3 | **Cost per successful task**: what an outcome costs, not just what tokens cost | M5 | Planned |
| H4 | Budgets, alerts and quota recommendations | — | Backlog |
| H5 | Demand forecast | — | Backlog |
| H6 | Committed capacity vs pay-as-you-go modelling | — | Backlog |
| H7 | Optimisation recommendations | — | Backlog |

### 7.9 Vendor and partner management

| ID | Capability | Milestone | Status |
|---|---|---|---|
| J1 | **Provider scorecards from telemetry**: SLA attainment, latency, errors, attributed incidents, cost trend | M5 | Planned |
| J2 | Vendor register (SLA, processing location, exit plan) | — | Backlog |
| J3 | Concentration-risk view | — | Backlog |

### 7.10 Governance, principles and guardrails (cross-team)

| ID | Capability | Milestone | Status |
|---|---|---|---|
| K1 | Published **AI principles**, each traced to a guardrail, a control and its evidence | M4 | Planned |
| K2 | Use-case risk tiering (Tier 1–3); the tier sets the mandatory controls | M4 | Planned |
| K3 | RACI across Platform, consumer teams, Cybersecurity, Risk, Data Protection, Internal Audit and vendors | M4 | Planned |
| K4 | Governance forum charters (AI Design Authority, change board, service review) | — | Backlog |
| K5 | Policy exceptions register | — | Backlog |

### 7.11 Engineering quality and delivery

| ID | Capability | Milestone | Status |
|---|---|---|---|
| — | Monorepo with a Go gateway and Python services, health endpoints and tests | M1 | **Built** |
| — | CI on every push: Go format, vet, race tests and fuzzing; Python lint, format, strict typing and tests; coverage gates at 80% (actual: Go 91%, Python 99%); container builds for all 4 images | M1 | **Built** |
| — | **Integration tests on the real stack** in CI (39 tests): requests, governance, spend cap, telemetry, outages (Control Tower, database, provider) and a real-browser test of the UI | M1 | **Built** |
| — | **Performance gate** with k6: gateway overhead p95 < 10 ms (N1), Control Tower API p95 < 300 ms and UI pages p95 < 2 s (N3); a separate workflow that fails on any missed target | M1 | **Built** |
| — | 29 Architecture Decision Records, all accepted | — | **Built** |
| — | Diagrams as code: Mermaid sources rendered to SVG and PNG | — | **Built** |
| — | **Explained guide**: eight chapters that walk through every flow diagram by diagram (`docs/guide/`) | — | **Built** |
| — | **Consumer API contract** (OpenAPI 3.1, OpenAI-compatible, tool calling included), linted in CI with schema-checked examples | M1 | **Built** |
| I3 | Full CI gates: adds policy tests, image scanning and SBOM (Trivy scans dependencies, secrets, Dockerfiles and every image; a CycloneDX SBOM per image) | M1 | **Built** |
| I1 | Python SDK and sample agent with trace propagation | — | Backlog |
| I2 | Golden-path template for new AI services | — | Backlog |
| I4 | Service maturity scorecards | — | Backlog |

### 7.12 Environment, demo and user interface

| ID | Capability | Milestone | Status |
|---|---|---|---|
| L5 | **Terraform** setup and teardown of all AWS resources, one command each way, no orphaned billable resources (next: step 7) | M1 | In progress |
| L6 | Cost guardrails: AWS Budgets alarm, the Anthropic daily cap, optional instance auto-stop (the daily cap is built; the AWS parts come with step 7) | M1 | In progress |
| L1 | Run profiles: `dev` (mock), `test` (Anthropic), `demo` (Anthropic + fault injection), visible in the UI header and the `X-ACT-Profile` response header | M1 | **Built** |
| M1 | Control Tower UI: overview and catalog pages, plus consumer onboarding (key shown once) and the kill switch, with three demo logins (viewer, operator, admin) | M1 | **Built** |
| L2 | Seeded synthetic bank data and scripted demo stories | M5 | Planned |
| L3 | One-click demo reset | M5 | Planned |
| M1+ | Complete Control Tower UI: access and policies, reliability, FinOps, controls and audit, lifecycle, vendors, governance | M5 | Planned |
| M2 | Role-based views | — | Backlog |

## 8. Roadmap (milestones)

| Milestone | Theme | Demonstrable outcome | Status |
|---|---|---|---|
| **M1** | Foundation and walking skeleton | `terraform apply` brings the stack up in the UAE region. A consumer calls a logical model through the gateway, sees the trace in Grafana, and an operator can hit the kill switch. `terraform destroy` removes everything. | **In progress** |
| **M2** | Banking guardrails and governed access | A Confidential prompt with an Emirates ID and IBAN is tokenised, blocked from the non-resident endpoint, rerouted in-region, audited, and reported to the SIEM. Agent tool calls are allow-listed, and high-impact ones wait for human approval. | Planned |
| **M3** | Reliability, recovery and performance intelligence | The mock provider is made to fail → the SLO burn-rate alert fires → a pre-approved runbook fails over automatically → an incident opens with timeline and evidence | Planned |
| **M4** | Lifecycle, change control and governance | A new model version is onboarded → passes the eval gate → canary release → a regression is detected → **automatic rollback**, with change record, four-eyes approval and audit trail | Planned |
| **M5** | FinOps, vendor management and demo polish | Cost per successful task by team and agent, provider scorecards, seeded data and one-click demo reset | Planned |

Counts: 55 Must requirements across the 5 milestones (18 / 12 / 8 / 10 / 7), plus about 35 Should and Could items in the backlog.

### Milestone 1 progress (build in public)

| Step | What | Status |
|---|---|---|
| 1 | Consumer API contract (OpenAPI 3.1, OpenAI-compatible) | **Built** |
| 2 | Mock provider speaking the Anthropic Messages API, with fault injection | **Built** |
| 3 | AI Gateway core: keys, routing, translation to Anthropic, error mapping | **Built** |
| 4 | Control Tower: catalog, keys, Ed25519-signed policy bundles, kill switch | **Built** |
| 5 | Hard daily spend cap by cost reservation | **Built** |
| 6 | Telemetry: OpenTelemetry traces, Prometheus metrics, JSON logs, Grafana dashboards | **Built** |
| 6a | Toolchain on a supported Go release (1.27) | **Built** |
| 6b | Control Tower UI: login, overview, catalog, onboarding, kill switch | **Built** |
| 6c | Supply-chain gate: vulnerability, secret and configuration scans; SBOM per image | **Built** |
| 6d | Performance gate with k6 (N1, N3) | **Built** |
| 7 | Terraform and the first cloud run in AWS me-central-1 (UAE); next, after the owner approves the cost | In progress |

Milestone 1 is called done only when every test level passes and the stack has been brought up and torn
down in the cloud.

## 9. Signature demo moments (good for a "See it in action" section)

Moments 1–3 are built and run on every push in CI against the real stack; the UI makes moments 2 and 3 clickable. They become public demos with the cloud deployment.

1. **Governed or not served (M1).** Stop the Control Tower. Traffic keeps flowing on the last signed policy, with a staleness clock counting up on screen. At 5 minutes the gateway refuses with `503 governance_unavailable`. Start the Control Tower again and traffic recovers automatically.
2. **The big red button (M1).** Suspend a consumer, or all AI traffic. Within 15 seconds every call gets `403 asset_suspended`. Resume, and service returns. Every action appears in the audit trail.
3. **The spend cap holds (M1).** Fire concurrent requests at the paid provider near its daily cap. Reservations stop the overshoot, and callers get `429 spend_cap_exceeded` with a `Retry-After` until midnight Dubai time.
4. **Data stays in the UAE (M2).** The Emirates ID and IBAN story from the roadmap.
5. **An agent asks permission (M2).** An agent tries a high-impact tool call. It waits in the approval queue; a human approves or denies; silence means deny.
6. **Self-healing reliability (M3).** Fault injection → alert → automatic failover → incident record.
7. **Safe releases (M4).** Eval gate → canary → regression → automatic rollback.
8. **Cost per outcome (M5).** Cost per successful task by team and agent, next to provider scorecards.

## 10. Architecture and technology

| Component | Technology | Role |
|---|---|---|
| AI Gateway | **Go** 1.27 (standard library first, `slog`) | Runtime control plane: authentication, routing, policy, spend reservation, telemetry. Target overhead p95 < 10 ms. |
| MCP Gateway (M2) | Go | Runtime control for agent tool calls |
| Control Tower service | **Python** 3.12, FastAPI | Catalog, consumer keys, signed policy bundle, suspensions, usage and spend aggregation |
| Control Tower UI | FastAPI + Jinja2 + HTMX | Server-rendered admin UI that uses the Control Tower API only; role-based demo logins, CSRF protection and a strict Content-Security-Policy |
| Mock provider | Python, FastAPI | Speaks a subset of the Anthropic Messages API, with configurable faults |
| LLM provider (test/demo) | Anthropic API | Real model calls in `test` and `demo` profiles; flagged as **non-resident** |
| Database | PostgreSQL | Catalog, keys (hashed), suspensions, usage |
| Observability | OpenTelemetry Collector, Tempo, Loki, Prometheus, Grafana | Traces, logs, metrics, dashboards |
| Edge | Caddy with automatic TLS | HTTPS for the demo URL |
| Secrets | AWS SSM Parameter Store (SecureString) | Provider key, service tokens, bundle signing keys |
| Infrastructure | Terraform (S3 state with native locking), one EC2 instance running Docker Compose, AWS me-central-1 | Ephemeral, cheap, reproducible |
| Delivery | GitHub Actions, GitHub Container Registry | CI on every push, container images |
| Python tooling | uv workspace, Ruff, mypy (strict), pytest | |
| Quality gates | Trivy (vulnerabilities, secrets, misconfiguration, CycloneDX SBOM), k6 (performance), Playwright (browser) | Supply chain and performance checked like code |

**Request flow (chat completion):** Bank app → HTTPS edge → AI Gateway checks bundle freshness → key →
suspensions → entitlement → spend reservation → resolves the alias to a versioned route → calls the
provider → settles actual cost → returns the response with `X-Request-Id`, `X-ACT-Route`, `X-ACT-Profile`
and `X-ACT-Policy-Version` → sends telemetry and a usage event (never the prompt) asynchronously.

**Consumer error codes:** `401 invalid_api_key`, `403 asset_suspended`, `404 model_not_found`,
`429 spend_cap_exceeded`, `502 upstream_error`, `503 governance_unavailable`, `504 upstream_timeout`.

## 11. Security, compliance and the UAE banking context

Use the wording "**designed to support**" or "**mapped to**". Never write "compliant with" or "certified".

| Framework | How the design responds |
|---|---|
| CBUAE banking law (Federal Decretal Law No. 14 of 2018), customer data confidentiality | Tokenisation, residency enforcement, no payload persistence |
| CBUAE Consumer Protection Regulation and Standards | Data protection; explainable reasons when a request is blocked |
| CBUAE Outsourcing Regulation for Banks | Provider register, approvals, exit plans, concentration view |
| CBUAE Model Management Standards (2022) | Model inventory, eval evidence, monitoring, change control |
| UAE joint guidelines on enabling technologies (AI, cloud, API) | AI governance, explainability, API security |
| UAE Information Assurance Regulation (TDRA) | Security controls, logging, incident handling |
| UAE PDPL (Federal Decree-Law No. 45 of 2021) | Privacy baseline (banking data largely falls under sector rules) |
| PCI DSS v4.0 | Card number detection and masking |
| ISO/IEC 27001, ISO/IEC 42001, NIST AI RMF, OWASP Top 10 for LLM Applications, BCBS operational resilience | Control register mappings and guardrails |

Security baseline: TLS everywhere; least privilege; non-root containers; secrets only in SSM; API keys stored
as hashes; UI passwords hashed with scrypt (the UI holds only the hashes), signed SameSite=Strict
session cookies, CSRF tokens and a strict Content-Security-Policy; signed policy; every image scanned
and inventoried (SBOM) in CI; SSM Session Manager for host access (no SSH); tamper-evident audit (M2);
OWASP ASVS L2 target for APIs.

## 12. What makes it different

- **Enforcement at request time.** Policies aren't documents; the gateway applies them to every call.
- **Fails closed on purpose.** Bounded staleness (D-001) means "governed or not served", not "best effort".
- **Agent-ready.** MCP Gateway, agent identity, human approval and a kill switch, following the four-layer reference model.
- **Built for a bank in the UAE.** Residency tags on every endpoint and detectors for Emirates ID, UAE IBAN and PAN.
- **Cost as a control.** Hard caps by reservation, and the metric that matters: cost per successful task.
- **Evidence by default.** Controls produce their own evidence, and the audit trail can be verified.
- **Provider-neutral.** Apps use one OpenAI-compatible API and logical model names; routes can change underneath.
- **Engineered in the open.** Frozen requirements, use-case HLDs, 29 ADRs and CI from day one.

## 13. Visual assets (repository paths)

All diagrams exist as **SVG** (vector, preferred) in `docs/diagrams/svg/` and **PNG** (3x) in `docs/diagrams/png/`.
Raw URL pattern: `https://raw.githubusercontent.com/praveennish/ai-control-tower/claude/tender-turing-1amkjh/docs/diagrams/svg/<name>.svg`

| File name | Shows | Suggested website section |
|---|---|---|
| `align-ibm-four-layers` | The four-layer model with built and planned components | Solution / architecture |
| `hld-00-container-view` | All containers and how they connect | Architecture |
| `hld-01-deployment` | AWS deployment in the UAE region | Architecture / infrastructure |
| `hld-uc01-chat-completion` and `-seq` | A governed chat completion end to end | How it works |
| `hld-uc02-onboarding` | Onboarding a consumer app and issuing a key | How it works |
| `hld-uc03-bundle-sync` and `-seq` | Signed policy sync and fail-closed (D-001) | Principles / demo moment 1 |
| `hld-uc04-spend-cap` | The daily spend cap by reservation | FinOps / demo moment 3 |
| `hld-uc05-telemetry` | One trace from client to provider | Observability |
| `hld-uc06-kill-switch` and `-seq` | Suspend and resume within 15 s | Oversight / demo moment 2 |
| `guide-two-loops` | The two separate paths: requests decided in memory, policy pulled in the background | Home / how it works |
| `guide-catalog-lifecycle` | The approval chain from team to signed bundle | Catalog |
| `guide-test-levels` | The test levels behind the definition of done | Engineering |

**Grafana screenshots** (JPEG, synthetic traffic, real stack): `docs/guide/images/grafana/`, starting
with `00-how-it-fits-together.jpg` (Prometheus, Tempo and Loki in one drill-down), then the dashboards,
an exemplar, a trace expanded and collapsed, and a log line linked to its trace.

**UI screenshots** (PNG, synthetic test data): `docs/guide/images/ui-overview.png` (the live overview) and
`docs/guide/images/ui-kill-switch.png` (the kill switch). Raw URL pattern:
`https://raw.githubusercontent.com/praveennish/ai-control-tower/claude/tender-turing-1amkjh/docs/guide/images/<name>.png`

## 14. Claims the website must NOT make

- No customers, users, deployments or production traffic. It's a reference implementation and demo.
- Don't say it runs in the cloud yet: until step 7 it runs locally and in CI only.
- Quote performance numbers only from the CI performance gate, and say they were measured on a CI runner against the mock provider.
- No "compliant with" or "certified" for any regulation or standard; use "designed to support" or "mapped to".
- Don't describe Planned or Backlog features as available. Label them "Roadmap" or "Coming in Mx".
- No real bank names, logos or customer data; the demo uses **synthetic data only**.
- Don't name or imply endorsement by IBM, Anthropic, AWS or any vendor. Saying the design follows a published four-layer reference model is fine.
- Don't publish any secrets, keys, hostnames of live demo instances or personal contact details unless the owner supplies them.

## 15. Suggested site map

1. **Home**: hero, problem, four-layer picture, three headline capabilities, call to action (view on GitHub / watch demo)
2. **How it works**: request flow, D-001, kill switch, spend cap
3. **Capabilities**: the 12 pillars from section 7, each with status badges
4. **Banking and UAE**: residency, sensitive-data detection, regulatory mapping (section 11 wording)
5. **Roadmap**: milestones M1–M5 with demo outcomes, plus the backlog
6. **Architecture**: tech stack, diagrams, ADR highlights
7. **Demo**: the signature demo moments (section 9), with video or screenshots as they become available
8. **FAQ**: section 16

## 16. FAQ (ready to use)

**Why does the gateway refuse traffic when the Control Tower is down?**
Because a bank shouldn't serve AI traffic it can't prove is governed. The gateway keeps serving on the last
signed policy for up to 5 minutes, so short outages and deploys are invisible. After that it fails closed
and tells callers when to retry.

**Why not call the Control Tower on every request?**
That would make it a single point of failure for every AI call in the bank and add latency. Policy is pulled,
verified and enforced in memory instead.

**Does data leave the UAE?**
Endpoints are tagged with their processing region. Confidential data and above only go to UAE-resident
endpoints (M2). The Anthropic API is used for Public or Internal synthetic data only and is flagged as non-resident.

**Why an OpenAI-compatible API?**
It's the most widely supported client format, so apps and SDKs work unchanged, and the provider behind
each logical model can change without touching apps.

**How do you stop a misbehaving agent?**
The kill switch suspends a consumer, alias, route or all traffic within 15 s (M1); agent-level suspension
arrives with agent identity (M2). High-impact tool calls can require human approval (M2).

**How are costs controlled?**
A hard daily cap per paid provider, enforced by reserving the worst-case cost before each call. FinOps
reporting (M5) adds attribution and cost per successful task.

**What does it cost to run the demo?**
Infrastructure exists only during build and demo sessions and is destroyed afterwards. Model spend is capped
at USD 5 per day by default.

**Is the code open?**
Yes. The repository is public, including requirements, designs, ADRs and diagrams.

## 17. Keeping this brief current

Update the **Status** columns and `last_updated` at the end of each milestone, or whenever a
requirement changes (change notes are recorded in `docs/discussions/`).
