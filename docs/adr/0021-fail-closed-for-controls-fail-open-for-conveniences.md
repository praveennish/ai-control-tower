# ADR-0021: Fail closed for controls, fail open for conveniences

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | principle | [Requirements P1](../requirements/requirements.md) |

## Context

ResilientGate failed open everywhere. In a bank, a control that silently stops working is worse than an outage.

## Decision

If authentication, entitlement, policy freshness, spend cap (and later residency, PII and audit) **cannot be applied, the request is refused**. If caching, healing, telemetry export or usage flush fails, **traffic continues** and the failure is counted and alerted.

## Consequences

Clear, testable failure semantics (N6), and a strong interview narrative.

## Alternatives considered

Fail open everywhere (ungoverned traffic); fail closed everywhere (telemetry outages become business outages).
