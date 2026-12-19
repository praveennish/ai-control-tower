# 1. The big picture

## The problem

Picture a bank eighteen months into "using AI". The cards team has a dispute assistant calling one model
provider directly. Retail has a branch FAQ bot calling another. A data-science team is experimenting
with agents that call tools. Each team holds its own provider API key, often in a config file. Nobody
can answer simple questions that a regulator, an auditor or the bank's own risk committee will ask:

- *Which applications use AI, which models do they call, and who owns each one?*
- *Can we stop one of them — or all of them — right now, if something goes wrong?*
- *How much are we spending today, and what stops a runaway loop from spending a month's budget in an
  hour?*
- *When a customer complains about an answer, can we find that exact call, its cost and its route?*

AI Control Tower answers those questions with one rule: **every AI call goes through a single gateway,
and that gateway enforces a policy that a separate Control Tower publishes.** Applications stop holding
provider keys. They get one key from the platform, call one OpenAI-compatible endpoint, and ask for a
logical model name. Everything else — which real model serves them, whether they are allowed, how much
they may spend — is decided centrally and enforced on every call.

## The architecture, box by box

![Container view](../diagrams/svg/hld-00-container-view.svg)

Read the diagram from the top: people and applications outside, the platform inside the AWS region in
the UAE, and two external dependencies on the right.

**Bank app / Agent (top left).** The *consumers*. They speak the OpenAI chat-completions format because
almost every SDK, framework and agent library already does; a bank should not have to rewrite its
applications to be governed. They send requests to `/v1/chat/completions` with a platform API key and
the alias they want, for example `bank-chat-standard`.

**Platform admin (top).** The people who run the platform: they onboard applications, approve models,
suspend things in an incident, and watch dashboards. They never call models; they change *policy*.

**Edge proxy — Caddy (planned, step 7).** The single public entry point. It terminates TLS and sends
`/v1/*` to the gateway, `/` to the Control Tower UI and `/grafana` to Grafana. Nothing else is reachable
from outside. In development you call the services directly; Caddy arrives with the cloud deployment.

**AI Gateway — the "control plane" box (built).** The heart of runtime enforcement, written in Go
because it sits on the path of every AI call and must add almost no latency. For each request it checks
identity, the kill switch, the request's shape, entitlement, limits and budget, then translates the call
to the provider's own API, sends it, translates the answer back and records what happened. In IBM's
four-layer model of an AI agent control tower, this is the *runtime control plane*: the layer that
enforces.

**Mock LLM provider (built).** A stand-in that speaks the Anthropic Messages API exactly, so the gateway
runs its real provider code in development at zero cost. It can be told to be slow, to fail, or to
rate-limit, which is how failure behaviour is tested and demonstrated.

**Control Tower — the green box.** The *governance* layer, in
Python. The **Control Tower service** keeps the catalog of every AI asset (providers, models, routes,
applications, agents, tool servers), each with an owner and an approval state; it issues API keys,
holds the kill switch, records an audit trail of every change, and turns all of that into a **signed
policy bundle** for the gateways. **PostgreSQL** is where that state lives. The **UI** is the screens
through which people do this: an overview of the live system, the catalog, onboarding and the kill
switch. It holds no data of its own and calls the Control Tower's API like any other client, passing
the signed-in person's name so the audit trail says who acted. In IBM's terms this is the *control
tower*: the layer that decides and observes.

![The Control Tower UI overview](images/ui-overview.png)

The overview above shows, top to bottom: the policy version and its signing key; each gateway with how
long ago it last fetched policy (green "fresh" within 45 seconds, amber "late" up to the five-minute
fail-closed limit, red "silent" beyond it); whether anything is suspended; today's spend against each
provider's cap; and the most recent audited changes, here made through the UI by `ui:admin` and
`ui:operator`. The status panel refreshes itself every 10 seconds. The run profile (`dev`, `test` or
`demo`) is always visible in the header.

**Observability — the purple box (built).** The gateway and the Control Tower send traces to the
**OpenTelemetry Collector**, which forwards them to **Tempo**; they expose metrics that **Prometheus**
collects; their logs are gathered into **Loki**. **Grafana** shows all three together, linked, so you
can go from a slow request on a graph to its trace and its log lines.

**Anthropic API (right, outside the UAE).** The real model provider used in the `test` and `demo`
profiles. It is drawn outside the region boundary on purpose: it is the one component where data leaves
the UAE, and the design keeps that visible (data residency enforcement comes in Milestone 2).

**AWS SSM (right, planned, step 7).** Where secrets will live in the cloud: the provider API key, the
Control Tower's signing key, the service tokens. The dotted lines mean the services read them at start;
secrets never sit in code, images or Terraform state.

Notice what is *not* drawn: there is no arrow from the gateway to the Control Tower on each request. The
arrow labelled *signed bundle* is the gateway fetching policy in the background. That absence is the
most important design decision in the system, and the next section explains it.

## The one idea that shapes everything: two separate paths

![Two paths](../diagrams/svg/guide-two-loops.svg)

The system has two paths that run at completely different speeds, and they are deliberately kept apart.

**The request path (bottom, steps 1–4)** happens on every AI call and must be fast. A bank app sends a
request (1); the gateway decides, *entirely from what it already holds in memory*, whether to allow it;
if so it makes the governed call to the provider (2); the answer comes back (3) and is returned to the
app (4). No database query, no call to the Control Tower. The gateway's own work takes a few
milliseconds.

**The policy path (top, steps A–D)** happens in the background. An operator makes a change through the
Control Tower — suspends an alias, approves a model, revokes a key, raises a budget (A). The Control
Tower records it and produces a new, **signed** version of the policy bundle (B). Every 15 seconds each
gateway asks for the latest version, checks the signature, and swaps it into memory in one atomic step
(C). In the other direction, the gateway reports usage and cost back to the Control Tower every five
seconds (D), so the Control Tower always knows the authoritative spend.

Why keep them apart instead of letting the gateway ask the Control Tower about each request?

1. **Availability.** If every AI call depended on a live call to the Control Tower, the Control Tower
   would become a single point of failure for every AI application in the bank. A Control Tower
   deployment or database restart would be a bank-wide AI outage. With two paths, the Control Tower can
   be restarted and AI traffic keeps flowing, governed by the last policy.
2. **Latency.** A network round trip per request would add milliseconds to every call. Checking a
   snapshot in memory adds microseconds.
3. **Scale.** Ten gateways polling every 15 seconds is a trivial load. Ten gateways each asking about
   thousands of requests per second is not.

But "keeps flowing on the last policy" cannot mean "forever". If the Control Tower stayed down for an
hour, a suspension made in that hour would never take effect, and a revoked key would keep working.
So the gateway **fails closed**: it measures how long ago it last received a verified policy, and once
that passes five minutes it refuses every request with `503 governance_unavailable` until fresh policy
arrives. Short outages are invisible; long ones stop traffic rather than let it run ungoverned. The
project calls this decision **D-001**, and chapter 3 shows how it works and how it is tested.

Why **signed**? Because the policy decides who may spend the bank's money and reach its models. If
anything between the Control Tower and the gateway could alter the bundle — a proxy, a cache, a
compromised host — it could quietly re-enable a suspended application. The Control Tower signs each
bundle with a private key; the gateway accepts only bundles that verify against the matching public key,
and rejects anything older than what it already has.

## What happens when parts fail

Thinking about failure is the fastest way to understand a design, so here is each part in turn.

When **the Control Tower or its database is down**, nothing changes for applications at first: the
gateway keeps enforcing its last verified policy, including every suspension and key revocation made
before the outage. Admins cannot make *new* changes until it returns. After five minutes without fresh
policy, the gateway refuses traffic with a `503` and a `Retry-After` header, and its readiness check
reports "stale" so a load balancer can see it. When the Control Tower returns, the next poll restores
service within seconds.

When **the model provider fails or is slow**, the gateway answers `502 upstream_error` or
`504 upstream_timeout` without exposing the provider's internal error text. It does not retry in
Milestone 1; automatic failover to another provider arrives with Milestone 3.

When **a gateway restarts**, it holds no policy, so it refuses traffic until its first verified bundle
arrives — a few seconds. It never serves with an empty or default policy.

When **someone tampers with a bundle**, the signature check fails, the gateway keeps its last good
policy, and it writes a security log event.

## Where to go next

- Chapter 2 follows one request through the gateway in detail.
- The design records behind this chapter: [container view](../hld/README.md),
  [D-001](../adr/0007-bounded-staleness-then-fail-closed-d-001.md),
  [pull-based signed bundle](../adr/0006-pull-based-signed-policy-bundle.md),
  [IBM four-layer alignment](../discussions/005-ibm-control-tower-alignment.md).

**Code entry points**, if you want to look now: the gateway starts in
[`gateway/cmd/gateway/main.go`](../../gateway/cmd/gateway/main.go) — read it top to bottom and you see
the two paths being started (the background bundle poller and usage flusher, then the HTTP server). The
Control Tower starts in
[`services/control-tower/src/act_control_tower/app.py`](../../services/control-tower/src/act_control_tower/app.py).
