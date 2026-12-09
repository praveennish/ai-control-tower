# ADR-0009: Mock provider as a separate service speaking the Anthropic API

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | testing | [002 APIs Q5](../discussions/002-apis.md) |

## Context

Development must cost nothing, and failures must be reproducible on demand, yet the code path must match production.

## Decision

A standalone Python service implements a **subset of the Anthropic Messages API** with configurable latency and errors. In `dev` the gateway's real Anthropic adapter talks to it. From Milestone 2 a second instance plays the in-region (UAE-resident) model.

## Consequences

Same adapter code in dev and demo; free fault injection; one more container.

## Alternatives considered

Fake inside the gateway (different code path; mock logic leaks into production code).
