# ADR-0005: Typed catalog resources

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | api | [002 APIs Q2](../discussions/002-apis.md) |

> **Terminology (2026-12-11, [ADR-0026](0026-adopt-ibm-four-layer-terminology.md)):** "control plane" renamed to "Control Tower" for the Python governance service. The decision is unchanged.

## Context

The catalog (A1) holds providers, models, routes, consumers, teams, agents and MCP servers, each with different fields and validation rules.

## Decision

The Control Tower API exposes **one typed resource per asset kind** (`/providers`, `/models`, `/routes`, ...) rather than a generic `/assets`.

## Consequences

Clear OpenAPI contracts and validation; more endpoints to write.

## Alternatives considered

Generic `/assets` with a `type` field (weak validation, unclear contracts).
