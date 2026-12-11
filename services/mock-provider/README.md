# Mock provider

A small service that answers like the Anthropic Messages API, so the AI Gateway can be built,
tested and demoed **without paying for model calls** ([ADR-0009](../../docs/adr/0009-mock-provider-as-a-separate-service-speaking-the-anthropic-a.md)).
All replies are synthetic.

```bash
uv run uvicorn act_mock_provider.app:app --port 8002
```

```bash
curl -s localhost:8002/v1/messages -H 'x-api-key: demo' -H 'anthropic-version: 2026-10-21' \
  -d '{"model":"claude-haiku-5-5","max_tokens":100,"messages":[{"role":"user","content":"Hello"}]}'
```

## Endpoints

| Endpoint | What it does |
|---|---|
| `POST /v1/messages` | Text or `tool_use` replies with `usage` token counts. Errors use the Anthropic error envelope. |
| `GET /v1/models` | Lists the models the mock serves |
| `GET /healthz` | Liveness |

## What it checks, like the real API

- **Headers:** `x-api-key` or `Authorization: Bearer` (401 if missing). `anthropic-version` must be
  `2023-06-01` or `2026-10-21`.
- **Body:** unknown fields are rejected (400, "Extra inputs are not permitted"). `model`,
  `max_tokens` and `messages` are required.
- **API version `2026-10-21`:** `temperature`, `top_p` and `top_k` are rejected (400).
- **Forced tool choice:** `tool_choice` `any` or `tool` is rejected on `claude-opus-5-5` and
  `claude-sonnet-5-5` (400), as on the real models.
- Unknown model: 404 `not_found_error`. `stream: true`: 400, because streaming is not in Milestone 1.

## How it replies

| Situation | Reply | `stop_reason` |
|---|---|---|
| Tools offered, `tool_choice` is not `none`, new user turn | `tool_use` block; arguments are built from the tool's `input_schema` (required fields only) | `tool_use` |
| Last message holds a `tool_result` | Text that quotes the result | `end_turn` |
| Otherwise | Deterministic text: "Mock response to: …" | `end_turn` |
| Reply longer than `max_tokens` | Truncated text | `max_tokens` |
| Reply contains a stop sequence | Text up to the sequence | `stop_sequence` |

Token counts are estimated at about 4 characters per token. By default, each reply starts with an
empty `thinking` block, as current models return.

## Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `MOCK_MODELS` | `claude-opus-5-5,claude-sonnet-5-5,claude-haiku-5-5` | Models served; others get 404 |
| `MOCK_FORCED_TOOL_CHOICE_UNSUPPORTED` | `claude-opus-5-5,claude-sonnet-5-5` | Models that reject `tool_choice` `any` and `tool` |
| `MOCK_API_KEY` | unset (any key accepted) | When set, only this key is accepted |
| `MOCK_LATENCY_MS` / `MOCK_LATENCY_JITTER_MS` | `0` / `0` | Added delay per request |
| `MOCK_ERROR_RATE` / `MOCK_ERROR_STATUS` | `0` / `529` | Fraction of requests that fail, and with which status |
| `MOCK_RATE_LIMIT_RPM` | `0` (off) | Requests per minute per key; over the limit gets 429 with `retry-after` and `anthropic-ratelimit-*` headers |
| `MOCK_REPLY_TOKENS` | `40` | Approximate length of a text reply |
| `MOCK_EMIT_THINKING` | `true` | Start replies with an empty thinking block |
| `MOCK_SEED` | unset | Seed, so jitter and random errors repeat exactly |
| `MOCK_MAX_OUTPUT_TOKENS` | `128000` | Largest `max_tokens` accepted |

Bad values stop the service at start-up with a clear message.

## Per-request directives

Put these in the last user message to trigger a fault for one request, with no restart:

| Directive | Effect |
|---|---|
| `[mock:status=529]` | Return that error (400, 401, 403, 404, 413, 429, 500, 504 or 529) |
| `[mock:latency=2000]` | Wait 2000 ms first (at most 120000) |
| `[mock:no-tool]` | Answer with text even when tools are offered |

## Tests

`make test` runs about 70 tests. `tests/test_sdk_fidelity.py` drives the mock with the official
`anthropic` Python SDK (a dev-only dependency) and checks that the SDK parses every reply and maps
every error to the right exception class.
