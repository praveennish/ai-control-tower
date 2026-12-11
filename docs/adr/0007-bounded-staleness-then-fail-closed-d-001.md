# ADR-0007: Bounded staleness, then fail closed (D-001)

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | governance | [001 requirements D-001](../discussions/001-requirements.md) |

> **Terminology (2026-12-11, [ADR-0026](0026-adopt-ibm-four-layer-terminology.md)):** "control plane" renamed to "Control Tower" for the Python governance service. The decision is unchanged.

## Context

Owner position: no traffic without governance. Engineering concern: a per-request Control Tower dependency makes the Control Tower a single point of failure for all AI traffic.

## Decision

The gateway serves traffic only while its bundle is younger than `POLICY_MAX_STALENESS` (default 5 min). Past that, it returns `503 governance_unavailable` with `Retry-After`, and `/readyz` reports not ready.

## Consequences

Governed-or-not-served is guaranteed; short Control Tower outages and deploys are invisible to consumers; long outages fail closed. The staleness clock becomes a demo moment.

## Alternatives considered

Strict per-request dependency (option A); unbounded static stability (ungoverned risk).
