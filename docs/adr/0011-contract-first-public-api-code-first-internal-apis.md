# ADR-0011: Contract-first public API, code-first internal APIs

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | api | [002 APIs Q7](../discussions/002-apis.md) |

## Context

The consumer API is a public contract for many teams; internal APIs change faster and have one client.

## Decision

The consumer API is defined **first** as OpenAPI YAML in `api/openapi/`. Control-plane APIs are **code-first** (FastAPI) with a committed OpenAPI snapshot and a CI breaking-change check.

## Consequences

Stable public contract; fast internal iteration with drift protection.

## Alternatives considered

All code-first (public contract drifts with implementation); all contract-first (slow for internal change).
