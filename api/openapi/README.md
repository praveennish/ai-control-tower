# Public API contracts (contract-first, ADR-0011)

`consumer-v1.yaml` (OpenAI-compatible `/v1/chat/completions` and `/v1/models`) is written **before**
the gateway handlers, as the first step of the Milestone 1 build.

Internal Control Tower APIs are code-first (FastAPI); their OpenAPI snapshot is committed next to the
service and checked for breaking changes in CI.
