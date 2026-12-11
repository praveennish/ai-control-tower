# ADR-0003: Go for the gateway, Python for the Control Tower

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | language | [000 working agreement](../discussions/000-working-agreement.md) |

> **Terminology (2026-12-11, [ADR-0026](0026-adopt-ibm-four-layer-terminology.md)):** "control plane" renamed to "Control Tower" for the Python governance service. The decision is unchanged.

## Context

The gateway sits on every AI call (N1: under 10 ms p95 overhead) and must be small, concurrent and memory-bounded. The owner's primary language is Python and the owner is learning Go.

## Decision

The **gateway is written in Go**. The **Control Tower, UI and mock provider are written in Python** (FastAPI).

## Consequences

Hot path gets static binaries, goroutines and predictable latency. Python keeps the larger, slower-changing surface productive. Two toolchains to maintain.

## Alternatives considered

All Python (hot-path latency and memory under load); all Go (slows the owner; weaker evaluation and analytics libraries).
