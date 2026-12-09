# ADR-0013: Caddy with an sslip.io hostname for TLS

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | infrastructure | [003 HLD H2](../discussions/003-hld.md) |

## Context

The demo must be reachable over HTTPS from any browser at minimum cost.

## Decision

**Caddy** terminates TLS with an automatic Let's Encrypt certificate for `<public-ip>.sslip.io`. Caddy is the only public listener.

## Consequences

No domain purchase, no load balancer cost. Depends on the public sslip.io resolver; fallback is Caddy's internal CA. A Route 53 domain can be added later.

## Alternatives considered

ALB with ACM (about USD 20/month); buying a domain.
