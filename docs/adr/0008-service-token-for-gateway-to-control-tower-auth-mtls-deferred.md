# ADR-0008: Service token for gateway-to-Control-Tower auth (mTLS deferred)

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | security | [002 APIs Q4](../discussions/002-apis.md) |

> **Terminology (2026-12-11, [ADR-0026](0026-adopt-ibm-four-layer-terminology.md)):** "control plane" renamed to "Control Tower" for the Python governance service. The decision is unchanged.

## Context

The gateway must authenticate to the Control Tower for bundle and usage APIs. mTLS needs a private CA and certificate rotation.

## Decision

Milestone 1 uses a **random service token stored in SSM**, sent as a bearer token on the internal network. **mTLS is the production answer** and is in the backlog.

## Consequences

Simple and secure enough on a private Docker network; a known, documented gap to discuss with the panel.

## Alternatives considered

mTLS now (CA tooling cost before any business value).
