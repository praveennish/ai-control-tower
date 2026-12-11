# Public API contracts (contract-first, ADR-0011)

| File | What | Status |
|---|---|---|
| [`consumer-v1.yaml`](consumer-v1.yaml) | OpenAI-compatible `POST /v1/chat/completions` and `GET /v1/models`: the only API bank apps and agents call | **v1.0** (written before the gateway handlers) |

Design notes and decisions: [docs/discussions/006-consumer-contract.md](../../docs/discussions/006-consumer-contract.md).

## Lint

```bash
make api-lint
```

This runs Redocly CLI (pinned version, telemetry off) with [`redocly.yaml`](../../redocly.yaml). It also checks that every
example in the contract conforms to its schema. CI runs the same check in the `API contract (OpenAPI)` job.

## Internal APIs

Internal Control Tower APIs are code-first (FastAPI). Their OpenAPI snapshot is committed next to the
service and checked for breaking changes in CI.
