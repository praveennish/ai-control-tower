# ADR-0026: Adopt IBM four-layer terminology (Control Tower vs runtime control plane)

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-11 | architecture | [005 IBM control tower alignment](../discussions/005-ibm-control-tower-alignment.md) |

## Context

Our docs called the Python governance service the "control plane". IBM's reference model for an AI agent control tower
uses four layers: (1) AI agents, (2) **control tower** (visibility, governance, oversight), (3) **control plane**
(runtime enforcement: identity, permissions, tool access, policy), (4) enterprise systems and data. In IBM's terms,
our Python service is the *control tower*, and our gateway is the *control plane*. An AI-literate interview panel
will notice the mismatch.

## Decision

- The Python governance service is the **Control Tower service** (`services/control-tower`, package `act_control_tower`,
  compose service `control-tower`). Its APIs are the **Control Tower API**.
- The AI Gateway and the MCP Gateway are the **runtime control plane**: they enforce the signed policy bundle.
  "Data plane" stays acceptable shorthand for the gateway's request path.
- Accepted ADRs get an editorial terminology note. Their decisions do not change.

## Consequences

The vocabulary matches the reference model, so the layer diagram (`align-ibm-four-layers`) can be shown as is.
This was a one-off rename while the service was only scaffolding, verified by CI.
"Control Tower" now names both the product and the governance layer. Where it matters, docs say "Control Tower service".

## Alternatives considered

Keep "control plane" and explain the difference verbally (a constant source of confusion). Rename only the docs and
not the code (the two would drift).
