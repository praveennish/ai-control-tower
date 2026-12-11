# ADR-0018: Hard daily spend cap through cost reservation

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | cost | [UC-4](../hld/uc-04-spend-cap.md) |

> **Terminology (2026-12-11, [ADR-0026](0026-adopt-ibm-four-layer-terminology.md)):** "control plane" renamed to "Control Tower" for the Python governance service. The decision is unchanged.

## Context

Paid-provider spend must never exceed the daily cap (L4), even under concurrency.

## Decision

Before each paid call the gateway **reserves the worst-case cost** ((estimated input + `max_tokens`) × price) and settles the actual cost afterwards. The authoritative daily total is aggregated by the Control Tower and returned in the bundle. The business day is **Asia/Dubai**.

## Consequences

Hard cap on a single gateway; bounded overshoot across several gateways; requests near the cap may be refused conservatively.

## Alternatives considered

Check after the call (concurrent overshoot); per-request Control Tower check (latency, single point of failure).
