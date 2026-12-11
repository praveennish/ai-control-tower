# 008 — Gateway core (Phase 5, step 3)

| | |
|---|---|
| Status | **Done** 2026-12-11 (owner: "Should I go ahead with step 3? -> yes") |
| Output | [`gateway/`](../../gateway/README.md): Go 1.24, standard library only (ADR-0024); 39 tests, 120 cases with subtests |
| Requirements | B1, B2, B3, B6, A2, A5, L1, N5; D-001; ADR-0006, ADR-0007, ADR-0027 |

## 1. What was built

The AI Gateway now governs real requests end to end:

| Check order (contract) | Built in | Result |
|---|---|---|
| (1) Policy bundle fresh | `bundle.Store` | `503 governance_unavailable` + `Retry-After` |
| (2) API key | `auth` (SHA-256 hash lookup) | `401 invalid_api_key` |
| (3) Global, consumer, alias, route suspended | `httpapi` | `403 asset_suspended` |
| (4) Body and headers valid | `openai` (strict decode, unknown fields rejected) | `400 invalid_request` with `param` |
| (5) Alias exists and is entitled | `router` | `404 model_not_found` |
| (6) Route limits: `max_tokens`, sampling, forced `tool_choice` | `router` (ADR-0027) | `400 invalid_request` with `param` |
| (7) Spend reservation | *step 5* | `429 spend_cap_exceeded` |
| (8) Provider call | `provider/anthropic` | `502 upstream_error`, `504 upstream_timeout` |

- **Translation** OpenAI ↔ Anthropic Messages, including tool calls, tool results, stop sequences and
  usage. Dev, test and demo all run the same adapter: the mock speaks the Anthropic API (ADR-0009).
- **Headers** `X-Request-Id` (a ULID), `X-ACT-Route`, `X-ACT-Profile` and `X-ACT-Policy-Version`.
- **One access-log line per request** (JSON to stdout). It never contains prompt or response text (C7).
- **`/readyz`** is ready only with a fresh bundle. **`/v1/models`** lists only entitled, unsuspended aliases.
- **Policy bundle stand-in:** a local JSON file (`deploy/compose/dev-bundle.json`, removed in step 4 when signed bundles arrived, see [009](009-control-tower-service.md)),
  re-read every 15 s. Step 4 replaces it with the Control Tower's signed bundle. The Store and the
  checks stay the same.

![Gateway packages](../diagrams/svg/dev-gateway-packages.svg)

## 2. Evidence

- **Unit and handler tests:** every row of the check-order table, including order conflicts (for example,
  a global stop beats a malformed body, and an alias suspension beats an unknown field). Each refused
  request is checked to make sure it **never reaches the provider**.
- **Live run with the official OpenAI Python SDK** (2.54.0) → gateway → real mock provider:
  - text reply; tool loop (tool call → tool result → answer); forced tool choice on the Haiku route;
  - `temperature` → `BadRequestError` 400 (`param: temperature`); forced tool choice on the Sonnet
    route → 400 (`param: tool_choice`); unknown alias → 404; bad key → 401;
  - provider 529 → 502; provider too slow → 504;
  - appending the SDK's own message object to the history works (no unknown-field rejections).
- **Live D-001 test** with the staleness limit set to 20 s and refresh to 5 s: the bundle file was
  removed, and the gateway **failed closed after 21 s** (`503`, `Retry-After: 5`, `/readyz` stale). The
  file was restored, and the gateway **recovered within one refresh (5 s)**.

## 3. Decisions made while building

| # | Decision | Why |
|---|---|---|
| G1 | Bundle stand-in is a local file; `issued_at` is stamped at each successful read | The staleness clock then behaves exactly as with the real source: if the source fails, the bundle ages and the gateway fails closed |
| G2 | Alias and route suspensions are checked **before** body validation, by reading `model` leniently first | Follows the contract's check order (suspensions 403 before 400) |
| G3 | A suspended alias or route is revealed **only to entitled callers**; others get 404 | Same principle as C10: unentitled callers learn nothing about the catalog |
| G4 | `X-ACT-Route` is `alias@vN`, as the contract specifies; the physical model appears only in logs | The contract is the published source of truth (see open question Q1) |
| G5 | System messages are joined in order into Anthropic's top-level `system` | The Messages API takes system text at the top level |
| G6 | Consecutive `tool` messages become one user turn of `tool_result` blocks | That is how the Messages API expects parallel tool results |
| G7 | Thinking blocks are dropped; `refusal` → `content_filter`; `pause_turn` → `stop`; an unknown `stop_reason` → 502 | The contract has no thinking field; failing loudly beats guessing |
| G8 | Every non-200 provider answer → `502 upstream_error`; a timeout (or provider 504) → `504`. Provider details go to logs only. **No retries in M1.** | Callers never see provider internals. Retries and failover arrive together in M3 (B7). |
| G9 | `user` is accepted but **not forwarded** to the provider | Data minimisation: the provider doesn't need it |
| G10 | Bodies over 1 MiB → `400 invalid_request` | The contract has no 413 code. The size is configurable. |
| G11 | A provider's `secret_ref` names an environment variable in M1; a missing key → 502 and an error log | Keeps keys out of the bundle. Step 7 switches to SSM. |
| G12 | Cache-read and cache-write tokens count as `prompt_tokens` | Callers see total input; step 5 prices them separately |
| G13 | Agent headers are logged only when well-formed | A caller can't write arbitrary text into the logs |

## 4. Question resolved — CN-003 (**Agreed** 2026-12-11)

**Q1. `X-ACT-Route` format.** The contract (006) says `bank-chat-standard@v3`. The frozen UC-1 example says
`bank-chat-standard=claude-x@v3`, which includes the physical model. I built the contract's format (G4).
**Recommendation:** keep `alias@vN` and correct the UC-1 example through a small change note (CN-003).
The route version identifies the model through the catalog, and callers stay provider-neutral.

**Decision (owner, 2026-12-11): "yes".** CN-003 was applied to UC-1 step 6–7 and to 002 section 1 (the
`X-ACT-Route` description), plus a decision row in 002. No code change was needed.

## 5. Learning

- **Why "governed in memory"?** Every check reads one immutable snapshot (`atomic.Pointer`). There are
  no locks, and no network call to the Control Tower on the request path, so the Control Tower is not
  a single point of failure (D-001).
- **Strict decoding** (`DisallowUnknownFields`) is what makes contract decision C1 real. A client can't
  send `logprobs` and believe it worked.
- **The order of checks is a security property:** cheap checks that need no secrets come first, and
  nothing reveals catalog details to an unauthenticated or unentitled caller.

More reading:
- [Go `net/http` routing patterns (Go 1.22+)](https://go.dev/blog/routing-enhancements)
- [Go `log/slog`](https://go.dev/blog/slog)
- [Anthropic tool use](https://docs.anthropic.com/en/docs/agents-and-tools/tool-use/overview) and
  [OpenAI function calling](https://platform.openai.com/docs/guides/function-calling)
- [ULID specification](https://github.com/ulid/spec)

## 6. What changed elsewhere

- `deploy/compose/docker-compose.yml`: the gateway mounts the dev bundle and talks to the mock provider.
- `gateway/README.md`: how to run and call the gateway.
- Development log, decision log, docs index and README: step 3 marked done.
