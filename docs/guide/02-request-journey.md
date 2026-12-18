# 2. The journey of one request

This chapter follows a single request — the card-dispute assistant asking a question — from the moment
it leaves the application until the answer comes back and the platform has recorded what happened. By
the end you will know what the gateway checks, in what order, why that order, and what the caller sees
at each possible stop.

## The request

The dispute assistant has been onboarded (chapter 4) and holds a platform key. It sends:

```http
POST /v1/chat/completions
Authorization: Bearer act_live_Xg8…
traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01
Content-Type: application/json

{
  "model": "bank-chat-standard",
  "messages": [
    {"role": "system", "content": "You help bank staff with card disputes."},
    {"role": "user", "content": "Summarise the dispute process in three bullets."}
  ],
  "max_tokens": 300
}
```

Three things to notice. The `model` is an **alias**, not a real model name: the app does not know or
care which provider serves it. The key is a **platform key**, not a provider key: the app never sees
the provider's credentials. And the optional `traceparent` header (the W3C standard for tracing) lets
the app's own trace continue through the platform.

## The path, arrow by arrow

![UC-1 components](../diagrams/svg/hld-uc01-chat-completion.svg)

**(1) App → Edge.** The request reaches the platform's single public address over TLS. In the cloud
this is Caddy; in development the app calls the gateway directly.

**(2) Edge → Gateway.** The edge forwards anything under `/v1/` to the AI Gateway on the internal
network. The edge makes no decisions; all governance happens in the gateway.

**(3) Inside the gateway — the checks.** This is where the work is, and the next section walks through
it. The important point for the diagram: these checks use only what the gateway already holds in memory
(the signed policy bundle and its own spend ledger). There is **no arrow to the Control Tower here** —
that is the request path from chapter 1, kept fast and independent.

**(4) Gateway → Provider.** If every check passes, the gateway translates the request into the
provider's own format (the Anthropic Messages API) and sends it with the platform's provider key, which
it holds in memory and the app never sees.

**(5) Provider → Gateway.** The provider answers with the generated text, or a request to call a tool,
plus how many tokens it read and wrote.

**(6)–(7) Gateway → App.** The gateway settles the cost, translates the answer back into the OpenAI
format, adds headers that say how the request was governed, and returns it.

**(8) Gateway → Control Tower: usage events.** Shortly after (every five seconds, in batches) the
gateway reports what happened — who called, which alias and model, tokens, cost, status, latency and
trace ID. **Never the prompt or the answer.** This is how the Control Tower knows the authoritative
spend and how cost is attributed to teams.

**(9) Gateway → OTel Collector: telemetry.** The request's trace spans are exported for Tempo, and its
metrics are scraped by Prometheus. Chapter 7 covers this.

## Inside the gateway: the checks, in order

![Check order](../diagrams/svg/dev-consumer-check-order.svg)

The gateway runs eight checks, top to bottom, and stops at the first that fails. Each failure has
exactly one error code, so a developer always knows what went wrong. The **order** is a design decision,
not an accident; the reasons follow each step.

**(1) Is the policy fresh?** Before anything else the gateway asks its policy store: "do I hold a
verified bundle received less than five minutes ago?" If not, it answers
`503 governance_unavailable` with a `Retry-After` header and stops. This comes first because every
later check depends on the policy: if the policy may be out of date, no other answer can be trusted.
This is D-001, "governed or not served".

**(2) Who is calling?** The gateway takes the bearer key, computes its SHA-256 hash and looks the hash
up in the bundle. The bundle never contains keys, only hashes, so even a leaked bundle reveals no key.
An unknown, revoked or missing key gets `401 invalid_api_key`. Identity comes before reading the body
so that an unauthenticated stranger cannot probe the API's validation rules.

**(3) Is anything suspended?** The kill switch (chapter 5). The gateway checks, in turn, a global stop
("all AI traffic"), a suspension of this consumer, of the alias it asked for, and of the route behind
that alias. Any of them gives `403 asset_suspended`. This comes before body validation so that a
suspended application is refused immediately, whatever it sends. One subtlety: an alias or route
suspension is only revealed to callers **entitled** to that alias; anyone else gets the same `404` as
for an alias that doesn't exist, so the platform never leaks what is in its catalog.

**(4) Does the body match the contract?** The JSON is decoded strictly against the published OpenAPI
contract: unknown fields such as `logprobs`, values out of range, wrong types, malformed messages or
tool definitions are rejected with `400 invalid_request`, and the error names the offending field:

```json
{"error": {"message": "Unknown field 'logprobs'. This API accepts only the fields listed in the consumer contract.",
           "type": "invalid_request_error", "code": "invalid_request", "param": "logprobs",
           "request_id": "01MA4D286YQST0JBG66Y3EZDP3"}}
```

Why reject unknown fields instead of ignoring them? Because silently ignoring them would let an
application believe a setting took effect when it did not — a quiet source of wrong behaviour in
production.

**(5) Is the alias real, and is this consumer entitled to it?** The gateway looks up the route for
`bank-chat-standard` and checks that the dispute assistant's entitlements include it. An alias that
doesn't exist and an alias the caller isn't entitled to give the **same** answer,
`404 model_not_found`, for the same reason as above: no catalog leaks.

**(6) Does the request fit the route?** Each route sets limits, and each model behind it declares what
it can honour. A `max_tokens` above the route's maximum, a `temperature` sent to a model that doesn't
accept it, or a forced tool call on a model that can't force one, all give `400 invalid_request` naming
the field. Again the principle is honesty: the gateway never quietly drops a parameter the caller
asked for (ADR-0027).

**(7) Does it fit the budget?** If the model behind the route is priced, the gateway reserves the
**worst-case cost** of this request against today's cap for that provider: the estimated input tokens
times the input price, plus `max_tokens` times the output price. If that would push the day's total over
the cap, the answer is `429 spend_cap_exceeded` with a `Retry-After` counting the seconds to midnight in
Dubai, when the cap resets. Reserving the worst case *before* the call is what makes the cap hard even
when many requests arrive at once; chapter 6 explains it fully. Free models (like the mock) skip this.

**(8) Call the provider.** Only now does anything leave the gateway. The provider call has a deadline;
if the provider fails the caller gets `502 upstream_error`, and if it is too slow, `504 upstream_timeout`.
Neither exposes the provider's own error text — that goes to the gateway's logs, not to the caller.

Checks 1 to 7 are pure, in-memory work. Together they take well under a millisecond; the gateway reports
its own time separately from the provider's in the `Server-Timing` header, so this can be measured from
outside (requirement N1: under 10 ms at the 95th percentile).

## Translation: one API in, another out

Applications speak OpenAI's format; the provider speaks Anthropic's. The gateway's adapter translates in
both directions, so neither side needs to know about the other. For our request, the provider receives:

```http
POST /v1/messages
x-api-key: <platform's provider key>
anthropic-version: 2026-10-21
traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-<gateway span>-01

{
  "model": "claude-sonnet-5-5",
  "max_tokens": 300,
  "system": "You help bank staff with card disputes.",
  "messages": [{"role": "user", "content": [{"type": "text", "text": "Summarise the dispute process in three bullets."}]}]
}
```

The alias became a real model chosen by the route. The OpenAI `system` message moved to Anthropic's
top-level `system` field. Tool definitions, tool calls and tool results (used by agents) are mapped the
same way; several tool results in a row become one user turn, as the Anthropic API expects. The
`traceparent` header carries the trace on to the provider.

The answer is translated back: text blocks become the message content, tool calls become OpenAI
`tool_calls`, Anthropic's `stop_reason` becomes OpenAI's `finish_reason` (`end_turn` → `stop`,
`max_tokens` → `length`, `tool_use` → `tool_calls`), and token usage becomes `usage`. Internal blocks the
contract doesn't define, such as the model's thinking, are dropped.

## The answer the app receives

```http
HTTP/1.1 200 OK
X-Request-Id: 01MA4D286YQST0JBG66Y3EZDP3
X-ACT-Route: bank-chat-standard@v1
X-ACT-Profile: dev
X-ACT-Policy-Version: 42
Server-Timing: gw;dur=15.30, provider;dur=14.10

{"id": "chatcmpl-01MA4D286YQST0JBG66Y3EZDP3", "object": "chat.completion",
 "model": "bank-chat-standard",
 "choices": [{"index": 0, "message": {"role": "assistant", "content": "…"}, "finish_reason": "stop"}],
 "usage": {"prompt_tokens": 41, "completion_tokens": 38, "total_tokens": 79}}
```

The response names the **alias**, never the physical model; `X-ACT-Route` says which version of the
route served it. `X-ACT-Policy-Version` says exactly which policy governed the call — useful when
investigating "why was this allowed?". `X-Request-Id` appears in every log line and usage event for this
call. `Server-Timing` shows the gateway took 1.2 ms of its own (15.3 − 14.1).

## After the answer: what the platform remembers

Three records now exist for this one call, all carrying the same trace ID
`4bf92f3577b34da6a3ce929d0e0e4736`:

- a **usage event** in the gateway's queue, delivered to the Control Tower within five seconds: consumer,
  alias, route version, model, tokens, exact cost, status, latency, trace ID;
- a **trace** of three spans — the request, the governed "chat" operation, and the provider call — sent
  to Tempo, joined to the app's own trace because the app sent a `traceparent`;
- one **log line** in JSON, collected into Loki.

None of them contain the prompt or the answer. Chapter 7 shows how to move between them in Grafana.

## The whole journey on one page

![UC-1 sequence](../diagrams/svg/hld-uc01-chat-completion-seq.svg)

The sequence diagram puts everything above in time order. Read the large `alt` block as "exactly one of
these happens": each refusal returns straight to the app without the provider ever being called; only
the last branch reaches the provider, where either the provider fails (502/504) or succeeds (200). The
final arrow, the usage event to the Control Tower, happens whatever the outcome of a provider call,
because a failed or timed-out call is still recorded (a timeout is even charged at the worst case, since
the provider may have done the work).

## Reading the code

With the picture in mind, the code reads in this order:

1. [`gateway/internal/httpapi/handler.go`](../../gateway/internal/httpapi/handler.go) — `governed()` runs
   checks 1–3 for every endpoint and writes the access log; `chatCompletions()` runs checks 4–8, the
   provider call, settlement and the response. The comment at the top of the file lists the check order.
2. [`gateway/internal/bundle/store.go`](../../gateway/internal/bundle/store.go) — `Current()` is check 1
   (freshness); `Snapshot` holds the lookups used by checks 2, 3 and 5.
3. [`gateway/internal/auth/auth.go`](../../gateway/internal/auth/auth.go) — key extraction and hashing.
4. [`gateway/internal/openai/validate.go`](../../gateway/internal/openai/validate.go) — check 4, the strict
   contract decoder.
5. [`gateway/internal/router/router.go`](../../gateway/internal/router/router.go) — checks 5 and 6.
6. [`gateway/internal/spend/ledger.go`](../../gateway/internal/spend/ledger.go) — check 7, reservation and
   settlement.
7. [`gateway/internal/provider/anthropic/anthropic.go`](../../gateway/internal/provider/anthropic/anthropic.go)
   — translation both ways and the provider call.

The tests are the best executable documentation of the edge cases:
[`handler_test.go`](../../gateway/internal/httpapi/handler_test.go) has `TestCheckOrder`, one case per
refusal, each also asserting that the provider was never called.

## Try it yourself

With the stack running (`make dev-secrets`, `make up`, `make seed` — the seed prints a key):

```bash
curl -si localhost:8080/v1/chat/completions -H "Authorization: Bearer $ACT_KEY" \
  -d '{"model":"bank-chat-standard","messages":[{"role":"user","content":"Hello"}]}'
```

Then change one thing at a time and watch the answer change: a wrong key (401), an unknown alias (404),
`"logprobs": true` (400 naming `logprobs`), `"temperature": 0.2` (400: this route's model doesn't take
it), or `[mock:status=529]` inside the message (502, the mock pretending to be overloaded).

## Design records behind this chapter

[UC-1](../hld/uc-01-chat-completion.md) · [consumer contract](../../api/openapi/consumer-v1.yaml) and
[its decisions](../discussions/006-consumer-contract.md) · [gateway core](../discussions/008-gateway-core.md)
· [ADR-0027](../adr/0027-reject-parameters-a-routes-model-cannot-honour.md)
