# 007 — Mock provider (Phase 5, step 2)

| | |
|---|---|
| Status | **Done** 2026-12-11 (owner: "yes go ahead with mock provider") |
| Output | [`services/mock-provider`](../../services/mock-provider/README.md), 73 tests |
| Requirements | ADR-0009; supports B1, B3, N5 and the failure demos in M3 |

## 1. What was built

A small Python service that **answers like the Anthropic Messages API** (`POST /v1/messages`),
so the gateway's real Anthropic adapter can be built and tested at zero model cost.

- **Replies:** deterministic text, or a `tool_use` block whose arguments are built from the tool's
  `input_schema`. A `tool_result` turn gets a text answer. `max_tokens` and `stop_sequences` give the
  right `stop_reason`. Token usage is estimated (about 4 characters per token).
- **Checks like the real API:** API key, `anthropic-version`, unknown fields rejected, unknown model
  404, and the current-model rules listed in section 3.
- **Errors:** the Anthropic error envelope (`{"type":"error","error":{...},"request_id":...}`) plus
  the `request-id` header, on every error, including unknown paths.
- **Faults on demand:** latency and jitter, a random error rate (500 or 529), and a per-key rate limit
  with `retry-after` and `anthropic-ratelimit-*` headers. All are set by environment variables.
  **Per-request directives** such as `[mock:status=529]` and `[mock:latency=2000]` trigger one fault
  without a restart, which suits tests and live demos.
- **Fidelity tests:** the official `anthropic` Python SDK (a dev-only dependency, never in the image)
  drives the mock through a full tool loop and checks that every error maps to the SDK's exception
  class (`OverloadedError`, `RateLimitError`, `NotFoundError`, and so on).

![Mock provider request pipeline](../diagrams/svg/dev-mock-provider-pipeline.svg)

## 2. Decisions made while building

| # | Decision | Why |
|---|---|---|
| M1 | The mock follows the **current** API (`2026-10-21`) and also accepts `2023-06-01` | The gateway must work against today's API. The older version keeps simple curl examples working. |
| M2 | Unknown fields → 400, like the real API | A gateway bug that sends a wrong field fails in development, not in the demo |
| M3 | Replies are **deterministic** (same request, same text) | Tests and demos are repeatable. IDs stay unique. |
| M4 | Faults through environment variables **and** in-message directives | Environment variables set the background behaviour. Directives let one test or one demo request fail on purpose. The runtime admin API stays in M3 (D3). |
| M5 | `stream: true` → 400 | Streaming is backlog B11. A clear error beats a fake stream. |
| M6 | Accepted and ignored: `thinking`, `output_config`, `metadata`, `service_tier`, `inference_geo`, `cache_control` | They change how a real model thinks or bills, not the reply shape. The adapter may send them. |
| M7 | Empty `thinking` block first, by default | Current models return one. The adapter must learn to skip it now, not in production. |
| M8 | The `anthropic` SDK is a **dev dependency only** | It gives SDK-level fidelity in tests. The runtime image stays small (`uv sync --no-dev`). |
| M9 | Compose runs the mock with 300 ms ± 200 ms latency | Dashboards and timeouts look realistic in dev |

## 3. Findings that affect the gateway — CN-002 (**Agreed** 2026-12-11)

While checking the current Anthropic API, I found two rules that clash with the frozen consumer
contract (006). The mock already enforces both, so the gateway can't miss them.

**F1. `temperature` and `top_p` are rejected on the current API.** With `anthropic-version: 2026-10-21`,
sending `temperature`, `top_p` or `top_k` returns 400 on **every** model. SDK 2.x has even removed the
argument. Our contract (C3) accepts `temperature` (0 to 1) and `top_p`.

| Option | Effect |
|---|---|
| A. Keep them in the contract; the gateway returns **400 `invalid_request`** when the route's model doesn't support them *(recommended)* | Honest (C1: never pretend a parameter worked). The contract stays OpenAI-compatible, and a future provider (M2 in-region model) can still honour them. |
| B. Remove them from the contract | Simplest, but OpenAI-style clients that always send `temperature` would get 400 from schema validation |
| C. Accept and silently drop them | Breaks C1. Not recommended. |

**F2. Forced tool choice is rejected on Opus 5.5 and Sonnet 5.5.** Our contract allows
`tool_choice: "required"` or a named tool, which maps to Anthropic `any` or `tool`. Those return 400 on
the two larger current models (Haiku 5.5 still accepts them).

| Option | Effect |
|---|---|
| A. Gateway returns **400 `invalid_request`** naming the parameter, when the route's model can't force tools *(recommended)* | Honest and simple. Agents that need a forced call use a route on a model that supports it. |
| B. Downgrade to `auto` silently | Breaks C1: the agent believes a tool call is guaranteed when it isn't |

Both recommendations need one small addition: a **per-route capability flag** in the catalog
(`supports_sampling`, `supports_forced_tool_choice`). It costs little and fits the catalog in step 4.

### Decision record (CN-002)

| # | Question | Recommendation | Decision |
|---|---|---|---|
| F1 | `temperature` / `top_p` when the route's model can't honour them | Option A: keep in contract, `400 invalid_request` per route | **Agreed** 2026-12-11 (owner: "I accept both recommendations") |
| F2 | Forced `tool_choice` when the route's model can't honour it | Option A: `400 invalid_request`, never downgrade to `auto` | **Agreed** 2026-12-11 |

Recorded as [ADR-0027](../adr/0027-reject-parameters-a-routes-model-cannot-honour.md). CN-002 was applied to
these frozen documents (no other change):

| Document | Change |
|---|---|
| [002 APIs](002-apis.md) | `routes` gain `supports_sampling` and `supports_forced_tool_choice`; decision row CN-002 |
| [UC-1](../hld/uc-01-chat-completion.md) | Translation rows for sampling and forced `tool_choice`; failure row for route limits; `stream: true` corrected from `unsupported_parameter` to `invalid_request` (C4) |
| [Consumer contract](../../api/openapi/consumer-v1.yaml) | Field descriptions, check-order step 6, `InvalidRequest` description; `temperature` removed from the minimal example, because it would now fail on the default route |
| [006](006-consumer-contract.md) | C3 marked as amended |
| [Check-order diagram](../diagrams/svg/dev-consumer-check-order.svg) | Step 6 reads "within route limits: max_tokens, sampling, forced tool_choice" |

The check order and the error codes are unchanged. Step 6 now covers capabilities as well as `max_tokens`.

## 4. Errors found and fixed while building

- The first test run failed because SDK 2.20 no longer accepts `temperature`. I changed the test to
  send it raw (`extra_body`), so the mock's 400 is still tested. This finding became F1.
- mypy couldn't resolve the shared test helpers. I made `tests/` a package.
- Long replies were cut mid-word, and the rate-limit reset time had microseconds. I fixed both to
  match the real API's style.

## 5. Learning

- **Why a separate mock service, not a fake inside the gateway?** The gateway runs exactly the code
  it runs in production. Only the URL changes (ADR-0009).
- **Contract tests with the vendor SDK:** if the official SDK parses your mock's replies into its
  typed models, your mock has the right shape. This is cheap, and it catches drift when the SDK updates.
- **Deterministic fault injection** (seeded randomness, directives) turns "it failed once in the demo"
  into a test you can repeat.

More reading:
- [Anthropic Messages API reference](https://docs.anthropic.com/en/api/messages)
- [Anthropic API errors](https://docs.anthropic.com/en/api/errors)
- [Martin Fowler, "Mocks Aren't Stubs"](https://martinfowler.com/articles/mocksArentStubs.html)
- [Principles of Chaos Engineering](https://principlesofchaos.org/)

## 6. What changed elsewhere

- `pyproject.toml`: `anthropic>=2.20` in the dev dependency group; `uv.lock` updated.
- `deploy/compose/docker-compose.yml`: mock latency settings.
- `docs/development-log.md`, `docs/README.md`, `README.md`: step 2 marked done.
