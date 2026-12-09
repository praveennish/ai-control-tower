# 001 — Requirements discussion

- **Date:** 2026-12-09
- **Status:** **Frozen v1.0 for Milestone 1.** Milestones 2 to 5 are provisional and will be re-analysed after Milestone 1.
- **Output:** [`docs/requirements/requirements.md`](../requirements/requirements.md) (v1.0)

## Round 1 — Claude proposed draft v0.1

- About 75 functional requirements across 13 areas (A–M) mapped to the role's accountabilities
- 19 NFRs
- Four framing principles:
  1. Fail-closed for security controls, fail-open for conveniences
  2. Static stability of the gateway when the control plane is down
  3. Three lines of defence
  4. Honest data residency: the Anthropic endpoint is non-resident, synthetic data only

## Round 1 — Praveen's decisions and inputs

| # | Topic | Decision |
|---|---|---|
| 1 | Demo hosting | Must run in the **cloud** and be showable from any system |
| 2 | Providers | **Mock** for development; **Anthropic** (owner has credits) for testing and demo; selectable by run configuration |
| 3 | Audience | Interview panel well versed in AI who will **probe deep** |
| 4 | UI | Grafana dashboards + light Python UI, decent enough for a demo |
| 5 | Banking context | **Essential.** Banking controls, data residency, sensitive-data handling and UAE bank security and compliance must be visible, or the work has no value for the audience. |
| 6 | Accountabilities 10–11 | Express them as **cross-team governance, principles and guardrails** |
| 7 | Control plane down | **Disagreed with "static stability".** Live traffic should be blocked, or get a retry header, when the control plane is down: "else what is the use of this solution". See open decision D-001. |
| 8 | Priority | Focus on **M (Must)** only for now. Keep the S (Should) list for future iterations. |
| 9 | Cloud | **AWS**, with **Terraform** for clean provisioning and teardown |
| 10 | Spend | Anthropic USD 5/day cap is fine during demos. Keep AWS, Anthropic and any third-party cost to the **minimum**. **Ask before spending, with justification.** Do not compromise quality. |
| 11 | Size | 55 Must items is too much at once. Split into **5 milestones**. |
| 12 | Demo stories | Agreed: (1) residency block + PII tokenisation; (2) outage → burn-rate alert → automated failover → incident with evidence; (3) canary release → eval regression → automatic rollback |
| 13 | Fail-closed principle | Agreed |
| 14 | Repo | `praveennish/ai-control-tower` |

## Open decision D-001 — Gateway behaviour when the control plane is down

**Praveen's position:** no governance means no traffic. Block the request or return `Retry-After`.

**Claude's analysis:**
- The concern is right. Ungoverned traffic is unacceptable in a bank.
- But "static stability" never meant ungoverned. The gateway still enforces every policy locally
  (authorisation, residency, PII, quotas) from the last signed policy bundle. What is lost during a
  control-plane outage is only the ability to *change* things (onboarding, approvals, new policies).
- A **per-request** call to the control plane would:
  - make the control plane a single point of failure for every AI call in the bank;
  - add latency to every request;
  - turn a control-plane deploy into a bank-wide AI outage.
- **Proposed middle ground: bounded staleness, then fail closed.**
  - The gateway enforces a signed policy bundle that has a maximum age (default 5 min, configurable).
  - Within that age, traffic is served and fully governed.
  - Past it, the gateway returns `503` + `Retry-After` with error code `governance_unavailable`
    (fail closed).
  - The audit trail follows the same rule. Audit events are buffered durably on the gateway. If the
    buffer cannot be written, the request is refused ("no audit, no service").
  - This becomes a demo moment: stop the control plane, show governed traffic continuing, show the
    staleness clock, show fail-closed at expiry.

| Option | Description |
|---|---|
| A | Strict: every request depends on a live control plane; 503 + `Retry-After` otherwise |
| B | **Bounded staleness then fail closed (recommended)** |

**Decision (Round 2): Option B, bounded staleness then fail closed.** Praveen accepted Claude's recommendation. This can be revisited after Milestone 1 if the demo shows otherwise.

## Round 2 — Freeze

| # | Topic | Decision |
|---|---|---|
| 1 | D-001 | **Option B**: the gateway enforces a signed policy bundle up to a maximum age (default 5 min); after that it fails closed with `503 governance_unavailable` + `Retry-After` |
| 2 | Milestones | **Milestone 1 accepted.** Build it, then analyse the next milestone. Milestones 2 to 5 stay provisional. |
| 3 | NFRs | Accepted as is for Milestone 1 |
| 4 | Region | AWS **me-central-1 (UAE)**, with opt-in availability **to be confirmed by Praveen** |

## Next step

Phase 2: APIs for Milestone 1. See [002-apis](002-apis.md).
