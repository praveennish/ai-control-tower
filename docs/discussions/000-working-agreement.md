# 000 — Working agreement

- **Date:** 2026-12-09
- **Participants:** Praveen (owner), Claude (engineering partner)
- **Status:** Agreed

## Context

AI Control Tower is a **working interview demo** for an AI platform leadership role (AI Services
Ownership, Access & Integration, Reliability, Observability, Controls & Audit, Lifecycle, FinOps,
Engineering Capability, Vendor Management, Governance). It reuses learnings from the earlier
ResilientGate prototype (Go LLM proxy with JSON self-healing and caching), but it is a new product.

## Agreed way of working

1. **Nothing is built ahead of discussion.** Claude proposes, Praveen decides. Praveen can add
   inputs at any point.
2. **Phase gates, in this order.** Each phase ends only when Praveen explicitly freezes it:
   1. Requirements (FR + NFR) — traditional requirements baseline
   2. APIs — for each API: when, why, where it is used, who maintains it
   3. HLD — components and arrows, end-to-end request/response with a client;
      **one HLD per use case**
   4. Scaffold the project + ADRs
   5. Build together, one component at a time
3. **Records.**
   - Every discussion → `docs/discussions/NNN-<topic>.md`
   - Every learning or design → PNG diagram in `docs/diagrams/png/` with editable source next to it
   - Every decision → ADR in `docs/adr/` (from phase 4 onwards)
4. **Change after freeze** goes through a short change note. No silent edits.
5. **Cost.** Keep AWS, Anthropic and any third-party spend to the minimum. **Claude asks before
   any spend, with a justification.** Quality is not compromised.
6. **Milestone guides** (added 2026-12-11 at the owner's request). When a milestone is complete
   (item 10), create `docs/milestoneN/` with a guide that **even a fresher engineer can understand**:
   - plain-language docs for each component built (what it is, why it exists, how it works, how to run it)
   - a **code walkthrough**: the files to read, in order, and what each part does (amended 2026-12-11)
   - diagrams (PNG and SVG) for each flow
   - the milestone's test report: what was tested, at which level, and the results
   - beginner reading material, explained in our own words
   - links to further reading for advanced knowledge

   In the same step, the **website brief** ([`docs/website/product-brief.md`](../website/product-brief.md))
   gets a "Milestone N shipped" section, grouped by milestone (1…N), and its statuses move to
   **Built** only for what the milestone delivered and tested (amended 2026-12-11).
7. **Development log.** [`docs/development-log.md`](../development-log.md) is updated with every
   step, so the owner can follow the development from start to finish.
8. **Decision log** (added 2026-12-11 at the owner's request). Every decision, with its options and
   trade-offs, lives in a discussion decisions table, an ADR or a change note, and is listed in
   [`docs/decision-log.md`](../decision-log.md). A decision isn't final until it is indexed there.
9. **Resume facts** (added 2026-12-11 at the owner's request). A private Google Drive document,
   "AI Control Tower — resume facts" (folder "AI Control Tower"), lists what is **Built** versus
   **Designed / Planned**, with evidence, draft resume bullets and a "do not claim yet" list. It is
   updated at each milestone, and at any build step that changes what can honestly be claimed. It is
   kept out of this public repo.
10. **Definition of done** (added 2026-12-11 at the owner's request).
    - Every build step ships with tests for its positive, **edge and negative** scenarios, listed in
      the scenario catalogue ([`docs/testing/test-strategy.md`](../testing/test-strategy.md)).
    - A **milestone is done only when every test level that applies to it passes**: unit, component,
      contract, fuzz, concurrency (race detector), **integration (end-to-end)**, **performance** gates
      for that milestone's NFRs, and resilience (fail-closed) tests. Coverage stays at 80% or more (N15).
    - Only then: the milestone guide and code walkthrough (item 6), the website update (item 6), the
      resume facts (item 9), and the development log entry "Milestone N done".

11. **Documentation standard** (added 2026-12-18 at the owner's request: "Docs is for comprehensive
    explanation which when read with diagram can explain the full picture and then only code deep
    dive is needed").
    - Every flow is explained in **prose** in the guide ([`docs/guide/`](../guide/README.md)): the
      diagram first, then a walk through it arrow by arrow — what happens, in what order, and *why it
      was designed that way* — then failure behaviour, then a short map of where it lives in the code.
    - Tables are for reference (settings, error codes), never a substitute for explanation.
    - Discussions, HLDs and ADRs remain the **record** of decisions; the guide is the **explanation**
      and links to them. Every build step updates the guide chapter it touches.

## Technology direction (agreed)

| Area | Choice | Why |
|---|---|---|
| Data plane (LLM + MCP gateway) | **Go** | Hot path on every AI call. Reuses ResilientGate. Praveen learns Go here. |
| Control Tower, evals, FinOps, remediation | **Python** (FastAPI) | Owner's primary language; better ecosystem for analytics and evaluation |
| UI | **Grafana** dashboards + **a light, decent Python web UI** | Demo-quality without learning a frontend framework |
| Cloud | **AWS**, provisioned and torn down with **Terraform** | Clean setup and teardown per demo; minimum cost |
| LLM providers | **Mock** (development, fault injection) and **Anthropic** (test and demo), chosen by run profile | Zero-cost development; real model for demos |
