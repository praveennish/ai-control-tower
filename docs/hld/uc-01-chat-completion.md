# UC-1 — Governed chat completion

**Goal:** a bank application calls a *logical* model and gets a governed answer from whichever
provider the route and profile select. **Actors:** Bank app or agent.
**Requirements:** B1, B2, B3, B6, A2, L1, L4, E1–E3, N1, N5.

## Component view (numbered request and response)

![UC-1 components](../diagrams/svg/hld-uc01-chat-completion.svg)

## Sequence (including every refusal path)

![UC-1 sequence](../diagrams/svg/hld-uc01-chat-completion-seq.svg)

## Steps

| Step | From → To | What happens |
|---|---|---|
| 1 | Client → Edge | `POST /v1/chat/completions`, `Authorization: Bearer <key>`, `model: bank-chat-standard`, W3C `traceparent` |
| 2 | Edge → Gateway | TLS terminated. Request forwarded on the internal network. |
| 3 | Gateway (in memory) | (a) bundle fresh? (b) SHA-256 of key maps to consumer (b2) no global stop, and consumer, alias and route not suspended (A5, UC-6) (c) consumer and target assets approved and owned (d) alias entitled, resolved to route vN (e) spend-cap reservation. **No network call.** Target < 1 ms. |
| 4 | Gateway → Provider | OpenAI request translated to Anthropic Messages. Sent to mock (`dev`) or Anthropic (`test`/`demo`). Provider key held in memory from SSM. |
| 5 | Provider → Gateway | Messages response including token usage |
| 6–7 | Gateway → Client | Translated to OpenAI format. Headers: `X-Request-Id`, `X-ACT-Route: bank-chat-standard@v3` (alias and route version; the physical model is in logs only, CN-003), `X-ACT-Profile`, `X-ACT-Policy-Version`. |
| 8 | Gateway → Control Tower | Asynchronous, batched usage event (no prompt content) |
| 9 | Gateway → Collector | Span with GenAI semantic-convention attributes |

## Translation scope (OpenAI ↔ Anthropic)

| OpenAI field | Anthropic mapping | Milestone 1 |
|---|---|---|
| `messages[role=system]` | top-level `system` | Yes |
| `messages[user/assistant]` | `messages` | Yes |
| `max_tokens` | `max_tokens` (required by Anthropic; gateway default if missing) | Yes |
| `stop` | `stop_sequences` | Yes |
| `temperature`, `top_p` | same, **only if the route supports sampling**; otherwise 400 `invalid_request` (CN-002, ADR-0027). Current Anthropic models don't. | Yes |
| `tools`, `tool_choice`, `tool_calls` | `tools` / `tool_use` / `tool_result` blocks. `tool_choice` `required` or named → `any` / `tool`, **only if the route supports forced tool choice**; otherwise 400 `invalid_request` (CN-002) | Yes (agents depend on it) |
| `stream` | SSE | No (B11 backlog). `stream: true` returns 400 `invalid_request` (contract C4; corrected by CN-002). |
| `usage` | `usage.input_tokens/output_tokens` → `prompt_tokens/completion_tokens` | Yes |
| `finish_reason` | `stop_reason` mapped (`end_turn`→`stop`, `max_tokens`→`length`, `tool_use`→`tool_calls`) | Yes |

## Failure behaviour

| Condition | Response | Category |
|---|---|---|
| Bundle older than 5 min | 503 `governance_unavailable` + `Retry-After` | Fail closed |
| Malformed body, unknown field or broken constraint ([contract](../../api/openapi/consumer-v1.yaml)) | 400 `invalid_request` | Fail closed |
| Unknown or revoked key | 401 `invalid_api_key` | Fail closed |
| Global stop, or consumer, alias or route suspended (kill switch, [UC-6](uc-06-kill-switch.md)) | 403 `asset_suspended` | Fail closed |
| Alias unknown, not entitled, or asset not approved | 404 `model_not_found` | Fail closed |
| `max_tokens` above the route maximum, or a parameter the route's model can't honour (CN-002) | 400 `invalid_request` with `param` | Fail closed |
| Spend cap | 429 `spend_cap_exceeded` + `Retry-After` | Fail closed |
| Provider 5xx / timeout | 502 `upstream_error` / 504 `upstream_timeout` (failover is Milestone 3) | — |
| Telemetry or usage flush fails | Request unaffected; dropped counter incremented | Fail open |
