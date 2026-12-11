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

## Technology direction (agreed)

| Area | Choice | Why |
|---|---|---|
| Data plane (LLM + MCP gateway) | **Go** | Hot path on every AI call. Reuses ResilientGate. Praveen learns Go here. |
| Control Tower, evals, FinOps, remediation | **Python** (FastAPI) | Owner's primary language; better ecosystem for analytics and evaluation |
| UI | **Grafana** dashboards + **a light, decent Python web UI** | Demo-quality without learning a frontend framework |
| Cloud | **AWS**, provisioned and torn down with **Terraform** | Clean setup and teardown per demo; minimum cost |
| LLM providers | **Mock** (development, fault injection) and **Anthropic** (test and demo), chosen by run profile | Zero-cost development; real model for demos |
