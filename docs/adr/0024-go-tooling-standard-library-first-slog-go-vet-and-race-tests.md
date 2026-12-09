# ADR-0024: Go tooling: standard library first, slog, go vet and race tests

| Status | Date | Area | Source |
|---|---|---|---|
| **Proposed** | 2026-12-09 | tooling | Scaffold review |

## Context

The owner is learning Go; every dependency is something more to learn and audit.

## Decision

**Standard library first** (`net/http`, `log/slog`, `crypto/ed25519`). Third-party dependencies only for OpenTelemetry and Prometheus. CI runs `gofmt`, `go vet`, and `go test -race`. Go **1.24**.

## Consequences

Small, readable code; minimal supply chain. `slog` replaces zap (used in ResilientGate) because it is now standard.

## Alternatives considered

zap (extra dependency); frameworks such as Gin or Echo (hide `net/http`, which the owner should learn).
