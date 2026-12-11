# ADR-0027: Reject parameters a route's model cannot honour (per-route capability flags)

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-11 | gateway, contract | [007 Mock provider, findings F1/F2](../discussions/007-mock-provider.md), CN-002 |

## Context

The consumer contract (006) is OpenAI-compatible. It accepts `temperature`, `top_p`, and
`tool_choice: "required"` or a named tool. Building the mock provider against the current Anthropic API
showed two rules that clash with this:

- **F1:** on `anthropic-version: 2026-10-21`, `temperature`, `top_p` and `top_k` return 400 on every
  model.
- **F2:** forced tool choice (Anthropic `any` / `tool`) returns 400 on Opus 5.5 and Sonnet 5.5.
  Haiku 5.5 still accepts it.

Other providers behind the gateway (the in-region model in M2) may support these parameters. Contract
decision C1 says a client must never believe a parameter took effect when it didn't.

## Decision

1. Each catalog **route target** carries capability flags: `supports_sampling` (temperature, top_p)
   and `supports_forced_tool_choice`. They travel to the gateway in the signed policy bundle.
2. The contract **keeps** the parameters. When the resolved route's model doesn't support one, the
   gateway returns **`400 invalid_request`** with `param` naming the field (for example
   `temperature` or `tool_choice`), **before** the spend reservation and the provider call.
3. The gateway **never** drops or rewrites such a parameter silently (for example `required` →
   `auto`).
4. For an alias with several targets (failover in M3), a parameter is accepted only if **every**
   target supports it. A failover can then never change what the request means.

## Consequences

- Honest behaviour: OpenAI-style clients get a clear, named 400 instead of a silently ignored setting.
- The check runs as part of step 6 in the check order ("request within the route's limits"),
  alongside the `max_tokens` check, so the order and the error codes stay the same.
- The catalog `routes` resource gains two booleans. The bundle schema gains them too.
- Clients that always send `temperature` must stop sending it for routes on current Anthropic models.
  The contract text and examples say so.

## Alternatives considered

- **Remove the parameters from the contract.** Simplest, but OpenAI-style clients that always send
  `temperature` would fail schema validation for every route, including future ones that support it.
- **Accept and silently drop them.** Breaks C1: the client believes the setting worked.
- **Downgrade forced tool choice to `auto`.** Breaks C1: an agent would believe a tool call was
  guaranteed when it wasn't.
