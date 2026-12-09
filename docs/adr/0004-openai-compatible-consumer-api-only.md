# ADR-0004: OpenAI-compatible consumer API only

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | api | [002 APIs Q1](../discussions/002-apis.md) |

## Context

Bank applications use many frameworks (LangChain, LangGraph, CrewAI, OpenAI SDKs). The provider behind the gateway changes by profile (mock, Anthropic, later in-region models).

## Decision

Consumers call **only** `POST /v1/chat/completions` and `GET /v1/models` (OpenAI-compatible). The gateway translates to each provider's native API. No Anthropic-native endpoint is exposed.

## Consequences

One contract and one place to apply controls; any SDK works by changing `base_url`. Some provider-specific features (prompt caching hints, extended thinking controls) are not reachable by consumers.

## Alternatives considered

Also exposing `/v1/messages` (two contracts to govern, test and version).
