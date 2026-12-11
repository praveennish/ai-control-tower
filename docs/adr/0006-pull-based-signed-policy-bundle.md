# ADR-0006: Pull-based, signed policy bundle

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | governance | [UC-3](../hld/uc-03-policy-bundle-sync.md) |

> **Terminology (2026-12-11, [ADR-0026](0026-adopt-ibm-four-layer-terminology.md)):** "control plane" renamed to "Control Tower" for the Python governance service. The decision is unchanged.

## Context

The gateway must enforce catalog, identity and spend policy without calling the Control Tower per request, and must prove the policy is authentic.

## Decision

The gateway **polls** `GET /api/v1/gateway/bundle` every 15 s with `If-None-Match`. The bundle is canonical JSON **signed with Ed25519**; the gateway verifies it with the public key and swaps it in atomically. On `304`, the Control Tower returns a signed heartbeat so freshness is still proven.

## Consequences

No per-request dependency; scales to N gateways; the gateway owns its freshness clock; tampering is detectable. Up to 15 s propagation delay for changes (acceptable; documented).

## Alternatives considered

Push from the Control Tower (must track every gateway; firewall issues); unsigned bundle (no integrity proof).
