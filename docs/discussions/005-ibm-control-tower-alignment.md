# 005 — Alignment with the IBM "AI agent control tower" reference

| | |
|---|---|
| Status | **Closed** 2026-12-11: CN-001 and the terminology rename approved ("Both approved") |
| Date | 2026-12-10 (closed 2026-12-11) |
| Reference | IBM Think, *What is an AI agent control tower?* (https://www.ibm.com/think/topics/ai-agent-control-tower) |
| Affects | Requirements v1.0 → **v1.1**, APIs v1.0 → **v1.1**, HLD wording, [ADR-0026](../adr/0026-adopt-ibm-four-layer-terminology.md) |

## 1. Question

> "Confirm if we are adhering to Enterprise AI control tower Architecture."

Short answer: **yes, the architecture matches.** We have the same layers, with the
same separation between governance and runtime enforcement. We go further than the
article on cost, residency, reliability and regulatory evidence. But the article
also names **four agent-specific capabilities that we have not covered**, and one
name in our docs clashes with its terms. Both are fixable with a small change
note. The change is cheap now and expensive after Milestone 1.

IBM's article is a reference framing, not a standard. We use it as a checklist
and as shared vocabulary for the interview panel. It is not a compliance target.
Our compliance targets are still the CBUAE and UAE frameworks in the requirements.

## 2. The IBM model in one paragraph

IBM separates three terms:

- **AI control tower**: the broadest one. An organization-wide view across all
  models and AI workloads.
- **AI agent control tower**: the same idea, focused on the agent fleet.
- **AI agent control plane**: enforces at runtime. It handles identity,
  permissions, tool access and policy.

It places them in four layers:

1. AI agents (execution)
2. Control tower (visibility, governance, oversight)
3. Control plane (runtime enforcement)
4. Enterprise systems and data, including MCP servers

## 3. How our architecture maps

![Four-layer alignment](../diagrams/svg/align-ibm-four-layers.svg)

Green boxes exist in our design. Amber dashed boxes are gaps now planned by CN-001, with their requirement ID and milestone. Orange boxes are outside our boundary.

| IBM layer | Our component(s) | Notes |
|---|---|---|
| 1. AI agents | Bank consumer apps and agents (synthetic in the demo) | Outside our boundary. We govern them; we don't build them. |
| 2. Control tower | **Control Tower service** (catalog, lifecycle, spend, audit, SLOs, evidence) + Control Tower UI + Grafana | Renamed from "control plane" to match IBM (section 6, ADR-0026) |
| 3. Control plane | **AI Gateway** (Go) + **MCP Gateway** (M2) | Enforces the signed policy bundle on every call (ADR-0006/0007) |
| 4. Enterprise systems and data | LLM providers (mock, Anthropic), MCP servers, bank APIs | Reached only through layer 3 |

The core rule is the same in both models: **governance is decided in the tower and
enforced in the plane, and agents never reach enterprise systems directly.** In our
design the gateway enforces the last policy bundle it verified. If that bundle is
too old, the gateway fails closed (D-001). That is a stronger guarantee than the
article describes.

## 4. Capability checklist

The article lists capabilities for the control tower. Each row compares one with our current plan.

| IBM capability | Our coverage | Where | Verdict |
|---|---|---|---|
| Agent discovery and inventory | Catalog of agents, MCP servers and tools, each with an owner, risk tier, maximum data class, region and lifecycle state | A1, A2 (M1) | ◐ **Partial**: missing purpose, datasets, MCP connections and allowed tools per agent. No discovery of unregistered (shadow) agents. |
| Lifecycle management | Lifecycle states enforced at the gateway, onboarding workflow, eval gate, canary with rollback | G1, G2, G4, G5 (M4) | ● Covered (and beyond) |
| Observability | OTel GenAI traces, metrics, logs, SLOs, correlated view | E1–E3 (M1), D1, E5 (M3) | ● Covered. A per-agent-run view is E6 (S). |
| Identity and access | Per-consumer API keys, catalog-gated routing, OPA, per-agent tool allow-list | B3, A2 (M1), B4, B8 (M2) | ◐ **Partial**: the agent is identified only by an unauthenticated `X-Agent-Run-Id` header. The credential belongs to the *app*, not the *agent*. |
| Policy enforcement, including approval before high-impact actions | OPA on every call, residency, classification, spend cap | B4, C1–C4 (M2), L4 (M1) | ◐ **Partial**: no human approval step for high-impact tool calls |
| Human oversight: approval and escalation, pause/stop ("kill switch") | Remediation runbooks classed as pre-approved or needs-approval; risk-acceptance escalation is S | D5 (M3), F6 (S) | ○ **Gap**: no approval queue for agent actions and no immediate suspend of an agent, consumer or model |
| Risk and compliance: violations, unusual behavior, excessive permissions, audit trail | Tamper-evident audit, SIEM forwarding, control register, regulatory mapping | F1, F5 (M2), F2 (M4) | ◐ **Partial**: no behavior anomaly detection and no excessive-permission report |
| Performance and optimization: task success, latency, cost, human intervention | SLOs with task success, cost per successful task, provider scorecards | D1, E4 (M3), H3, J1 (M5) | ◐ **Partial**: no human-intervention-rate metric |
| CMDB / ITSM integration (e.g. ServiceNow) | Not planned | — | Out of scope for the demo. The catalog has an API, so a sync is a later adapter. |

### Where we go further than the article

These are the strongest talking points for a bank panel.

- **FinOps as a hard control.** The spend cap reserves cost before each call (ADR-0018), and we report cost per successful task.
- **Data residency and classification,** enforced per request, with UAE-specific detection (Emirates ID, UAE IBAN, PAN).
- **Signed, bounded-staleness policy.** The gateway fails closed when governance is unavailable (D-001, ADR-0007).
- **Reliability engineering:** SLOs, burn-rate alerts, fault injection, residency-safe failover.
- **A regulatory evidence chain:** principle → guardrail → control → evidence, mapped to CBUAE, PDPL, PCI DSS, ISO 42001 and NIST AI RMF.
- **Cross-team governance:** RACI, three lines of defence, risk tiering (accountabilities 10–11).

## 5. Proposed change note CN-001

Requirements v1.0 and APIs v1.0 are frozen, so these changes need your approval.
I placed each one at the cheapest milestone where it fits.

| ID | Requirement | Priority | Milestone | Why there |
|---|---|---|---|---|
| A1 (amend) | Agent catalog entries also record **purpose, models used, allowed tools, datasets touched, MCP server connections** | M | **M1** | A schema change only. Adding fields after M1 means a data migration. |
| A5 | **Kill switch**: suspend an agent, consumer, model or route from the Control Tower. The gateway enforces it within one bundle interval (≤ 15 s), returning `403 asset_suspended`. Every suspension and resume is audited. | M | **M1** | It rides on the bundle sync we already build (UC-03), and it makes a strong live demo moment. |
| B13 | **Agent identity**: each agent gets its own credential under its consumer app. The gateway derives the agent ID from the credential, not from a header. `X-Agent-Run-Id` stays for correlation only. | M | **M2** | It goes with OPA (B4) and the per-agent tool allow-list (B8), which both need a trustworthy agent ID |
| B14 | **Human approval for high-impact tool calls**: MCP tools tagged `requires_approval` are held in an approval queue in the UI. Approve or deny is audited. A timeout means **deny** (fail closed, ADR-0021). | M | **M2** | It needs the MCP gateway (B8) |
| A6 | **Shadow-agent discovery**: flag traffic from unregistered agent IDs, or from keys used by more agents than registered | S | M3 | Built on telemetry. Limit: it can see only traffic that passes through the gateway, so in a real bank, network egress controls must cover the rest. |
| E7 | **Agent behavior anomaly detection**: alert on spikes in tool-call rate, denied-tool attempts or token use. Optionally suspend through A5, as a needs-approval runbook (D5). | S | M3 | It sits with SLOs and runbooks |
| F9 | **Excessive-permission report**: entitlements (models, tools) unused for N days, with a recommendation to revoke | S | M4 | It sits with the control register (F2) |
| E8 | **Human-intervention rate** per agent: approvals, denials, overrides | S | M5 | It sits with the FinOps and scorecard views |

> **Refined at the UC-6 freeze (H10–H12, 2026-12-11):** Milestone 1 suspends consumer, alias, route and `global` (all traffic); agent suspension arrives with B13 in Milestone 2; a suspended route returns `403` until failover (B7, M3).

API impact (it changes the frozen `002-apis.md`):

- New error code `403 asset_suspended`.
- New admin endpoints, internal and code-first per ADR-0011:
  - `POST /api/v1/suspensions`
  - `DELETE /api/v1/suspensions/{id}`
  - `GET /api/v1/suspensions`
- The agent credential (M2) reuses the existing key model, with an `agent_id` claim.

Milestone 1 grows from 17 items to 18 (A5), plus one amended item (A1). I estimate
that adds about half a day.

## 6. Terminology fix (done, ADR-0026)

Our "control plane" is IBM's **control tower**, and IBM's "control plane" is our
**gateway**. A panel that has read the IBM piece will catch the mismatch.

Renamed everywhere on 2026-12-11, while it was only scaffolding:

- docs and diagrams: "Control Plane API" → **"Control Tower service"**
- `services/control-plane` → `services/control-tower`
- package `act_control_plane` → `act_control_tower`
- the compose service name

The gateway is now described as "the runtime control plane". Accepted ADRs got a
dated terminology note; their decisions are unchanged. ADR files whose names
contained "control-plane" (0003, 0008, 0010) were renamed, with links updated.

## 7. Decisions needed

| # | Question | Recommendation | Decision |
|---|---|---|---|
| Q1 | Approve CN-001 as tabled (A1 amend + A5 in M1; B13, B14 in M2; A6, E7, F9, E8 as S)? | Yes | **Agreed** 2026-12-11 |
| Q2 | Approve the terminology rename, including the code directory and package? | Yes, it's cheapest now | **Agreed** 2026-12-11 (and update all docs and diagrams) |

## 8. Learnings

- "Control tower" and "control plane" are **two layers, not synonyms**.
  The tower *decides and observes*. The plane *enforces at runtime*. Our D-001
  design is the contract between them: signed, versioned and bounded in staleness.
- Agent governance adds three things that model governance doesn't need:
  **identity per agent**, **approval before action**, and **the ability to stop an agent now**.
