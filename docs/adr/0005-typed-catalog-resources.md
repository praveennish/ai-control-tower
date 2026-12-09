# ADR-0005: Typed catalog resources

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | api | [002 APIs Q2](../discussions/002-apis.md) |

## Context

The catalog (A1) holds providers, models, routes, consumers, teams, agents and MCP servers, each with different fields and validation rules.

## Decision

The control-plane API exposes **one typed resource per asset kind** (`/providers`, `/models`, `/routes`, ...) rather than a generic `/assets`.

## Consequences

Clear OpenAPI contracts and validation; more endpoints to write.

## Alternatives considered

Generic `/assets` with a `type` field (weak validation, unclear contracts).
