# ADR-0018: Hard daily spend cap through cost reservation

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | cost | [UC-4](../hld/uc-04-spend-cap.md) |

## Context

Paid-provider spend must never exceed the daily cap (L4), even under concurrency.

## Decision

Before each paid call the gateway **reserves the worst-case cost** ((estimated input + `max_tokens`) × price) and settles the actual cost afterwards. The authoritative daily total is aggregated by the control plane and returned in the bundle. The business day is **Asia/Dubai**.

## Consequences

Hard cap on a single gateway; bounded overshoot across several gateways; requests near the cap may be refused conservatively.

## Alternatives considered

Check after the call (concurrent overshoot); per-request control-plane check (latency, single point of failure).
