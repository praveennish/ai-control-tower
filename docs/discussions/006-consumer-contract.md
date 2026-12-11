# 006 — Consumer API contract (Phase 5, step 1)

| | |
|---|---|
| Status | **Done** 2026-12-11 (owner: "Yes go ahead with API contract") |
| Output | [`api/openapi/consumer-v1.yaml`](../../api/openapi/consumer-v1.yaml) (OpenAPI 3.1), lint in CI |
| Requirements | B1, B3, B6, L1, L4, A5, N5; ADR-0004, ADR-0011 |

## 1. What was built

- **Endpoints:** `POST /v1/chat/completions` and `GET /v1/models`, an OpenAI-compatible subset,
  **including tool calling** (`tools`, `tool_choice`, `parallel_tool_calls`, assistant `tool_calls`, `tool` messages).
- **Request headers:** `Authorization: Bearer act_live_...`, plus the optional `traceparent` (W3C), `X-Data-Classification`,
  `X-Agent-Run-Id` and `X-Agent-Step-Id`.
- **Response headers:** `X-Request-Id`, `X-ACT-Route`, `X-ACT-Profile`, `X-ACT-Policy-Version`, and
  `Retry-After` on 429 and 503.
- **Errors:** the OpenAI error envelope, with 8 codes and an example for each.
- **Lint:** Redocly CLI 2.84.0 (pinned, telemetry off) runs as `make api-lint` and as the CI job
  `API contract (OpenAPI)`. It checks that every example conforms to its schema. I tested this with a
  deliberately broken example: an unknown field and `temperature: 1.7` were both caught.

## 2. Decisions made while writing the contract

Your go-ahead covered the outline. These are the details I settled inside it. Each one can be reversed
cheaply until the gateway handlers exist.

| # | Decision | Why |
|---|---|---|
| C1 | **Unknown fields → `400 invalid_request`** (`additionalProperties: false`) | You approved this. A client never believes a parameter took effect when it didn't. |
| C2 | New error `400 invalid_request` added to the code list | It was needed for C1, and for malformed JSON or broken constraints |
| C3 | `temperature` accepts **0 to 1**, not OpenAI's 0 to 2 | It maps one-to-one onto Anthropic. Values above 1 are rejected rather than silently rescaled. *Amended by CN-002 (2026-12-11): the route must also support sampling, otherwise 400; see ADR-0027.* |
| C4 | `n` is accepted only as `1`, and `stream` only as `false` | Some SDKs (for example LangChain) send these explicitly, so rejecting them would break clients for no gain. Streaming is backlog item B11. |
| C5 | Messages are **text only**, with roles `system`, `user`, `assistant` and `tool`; **tool calling is in scope** | As frozen in 002 and UC-1: agents depend on tools. Multimodal content and the `developer` role come later. |
| C6 | `max_tokens` is optional, from 1 to 8192, and capped by the route | The spend cap reserves cost against it (ADR-0018). If absent, the route's default applies. |
| C7 | The response `model` is the **alias**, never the physical model | Apps stay provider-neutral. The physical route is visible only in `X-ACT-Route`. |
| C8 | **The body is validated after authentication** | Unauthenticated callers can't probe the schema, and every 400 is tied to a known consumer. |
| C9 | `X-Data-Classification` is accepted and recorded in M1, and **enforced from M2** | The header shape stays stable now, so M2 doesn't break clients |
| C10 | `404 model_not_found` covers unknown, unapproved and unentitled aliases alike | Unentitled callers learn nothing about the catalog |

## 3. Correction made before commit

My first draft left out tool calling and the `traceparent` header. That contradicted the frozen API
(002, section 1) and UC-1, which keep tools in Milestone 1 because agents depend on them. I found it
while cross-checking the contract against the frozen documents, and fixed it before committing. Lesson
kept: **always diff a contract against the frozen API doc before calling it done.**

## 4. Learning: the check order

![Consumer check order](../diagrams/svg/dev-consumer-check-order.svg)

Each check maps to exactly one error code, and the cheapest checks that need no secrets come first.
Body validation comes after identity (C8). The spend reservation comes last before the provider, so a
request that will fail anyway never holds budget.

## 5. What changed elsewhere

- `002-apis.md`: `400 invalid_request` added to the error table.
- `uc-01-chat-completion.md`: the 400 row added to the error table.
- `api/openapi/README.md`: how to lint the contract.
- `Makefile`: `make api-lint`, which is now part of `make lint`.
- `.github/workflows/ci.yml`: new `api` job.
- `redocly.yaml`: the lint rules (the recommended set, plus 4xx responses, examples and security as errors).
