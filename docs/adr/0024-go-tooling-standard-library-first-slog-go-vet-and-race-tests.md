# ADR-0024: Go tooling: standard library first, slog, go vet and race tests

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted**, amended 2026-12-18 | 2026-12-10 | tooling | Scaffold review; amendment from [012](../discussions/012-m1-remaining-scope.md) S4 |

## Context

The owner is learning Go; every dependency is something more to learn and audit.

## Decision

**Standard library first** (`net/http`, `log/slog`, `crypto/ed25519`). Third-party dependencies only for OpenTelemetry and Prometheus. CI runs `gofmt`, `go vet`, and `go test -race`. Go **1.24**.

## Consequences

Small, readable code; minimal supply chain. `slog` replaces zap (used in ResilientGate) because it is now standard.

## Alternatives considered

zap (extra dependency); frameworks such as Gin or Echo (hide `net/http`, which the owner should learn).

## Amendment (2026-12-18): Go 1.27

Go 1.24 left upstream security support when Go 1.26 was released, and the image scan (I3, step 6c)
would report its standard-library vulnerabilities. The gateway moves to **Go 1.27** (`go 1.27.0`,
toolchain `go1.27.5`, build image `golang:1.27.5-alpine`), with OpenTelemetry **v1.48.0** and
client_golang **v1.25.0**. Rule from now on: stay on a Go release that still gets security fixes (the
two newest), and move as a deliberate, separate step — never as a side effect of `go get`.

One behaviour changed: since Go 1.25, `encoding/json` reports array positions in a type error's
field path (`messages.0`). The gateway rewrites them in the contract's style (`messages[0]`), so the
`param` of a `400` is now more precise than before, and consistent with the validator's own paths.
