# AI Control Tower, end to end: a study guide

This guide takes you from "what problem does this solve?" to "I can explain the code" in **seven
sessions of about 45 minutes**. Each session has the same shape:

1. **The idea in plain words**: what this part does and why it was designed this way.
2. **The picture**: one diagram to keep in your head.
3. **Where it lives in the code**: the files and functions to open, in order.
4. **Try it**: one thing to run or look at.
5. **Check yourself**: questions with hidden answers. Answer out loud first, then click to compare.

It doesn't repeat the detailed documents; it tells you which one to read when. If you only have one
evening, do sessions 1, 2 and 3: they carry 80% of the design.

| Session | Topic | You will be able to explain |
|---|---|---|
| 1 | The problem and the architecture | Why a bank needs this, the four layers, the two separate paths |
| 2 | One request through the gateway | Every check, in order, and the code that does it |
| 3 | Policy: catalog, signed bundle, fail closed | How a change in the Control Tower reaches every gateway safely |
| 4 | Controls: kill switch and spend cap | How to stop traffic in seconds and keep a hard daily budget |
| 5 | Observability | Traces, metrics and logs, and how to investigate one request |
| 6 | Edge, deployment, security, availability | How it runs in AWS, what protects it, how it scales |
| 7 | Quality and delivery | How every claim above is proven, on every push |

---

## Session 1 — The problem and the architecture

### The idea in plain words

A bank wants to use AI models and agents, but it cannot accept unknown data flows, unowned models,
surprise bills, or agents acting with nobody able to stop them. AI Control Tower puts **one governed
front door** in front of every AI call:

- the **AI Gateway** (Go) sits on the request path and enforces policy on every call;
- the **Control Tower** (Python, PostgreSQL) owns the catalog of AI assets, API keys, the kill switch,
  spend caps and the audit trail, and turns them into policy;
- an **observability stack** (OpenTelemetry, Prometheus, Tempo, Loki, Grafana) shows what happened.

It follows IBM's four-layer model for an AI agent control tower: **agents and apps** → **Control
Tower** (decides and observes) → **runtime control plane** (the gateway; enforces) → **enterprise
systems** (model providers, tools), reached only through the gateway.

The one idea that shapes everything: **two separate paths.**

- **Request path:** the gateway decides every request *in its own memory*. It never calls the Control
  Tower while a request waits. So governance adds almost no time (0.23 ms at p95 in the load test), and a
  Control Tower restart doesn't stop traffic.
- **Policy path:** in the background, every 15 seconds, each gateway fetches the latest **signed policy
  bundle** from the Control Tower. If it can't get fresh, verified policy for 5 minutes, it refuses all
  traffic (**fail closed**, decision D-001).

### The picture

![Two paths](diagrams/svg/guide-two-loops.svg)

Then look at the containers: [container view](diagrams/svg/hld-00-container-view.svg) and the
[four layers](diagrams/svg/align-ibm-four-layers.svg).

### Read

[Guide chapter 1, the big picture](guide/01-big-picture.md) (20 minutes). It walks through every box.

### Where it lives in the code

| Part | Folder | Language |
|---|---|---|
| AI Gateway | `gateway/` (`cmd/gateway/main.go` starts it) | Go |
| Control Tower API | `services/control-tower/` | Python, FastAPI, PostgreSQL |
| Control Tower UI | `services/ui/` | Python, FastAPI, Jinja2, HTMX |
| Mock model provider | `services/mock-provider/` | Python (speaks the Anthropic API) |
| Local stack and observability | `deploy/compose/` | Docker Compose, YAML |
| Cloud | `infra/terraform/`, `deploy/compose/caddy/` | Terraform, Caddy |
| Tests | `*_test.go`, `services/*/tests/`, `tests/integration/`, `tests/perf/`, `tests/policy/` | Go, Python, k6 |

### Try it

Open `gateway/cmd/gateway/main.go` and read `run()` top to bottom. You will see the two paths being
started: `go store.Run(...)` (the policy loop) and `srv.ListenAndServe()` (the request path).

### Check yourself

<details><summary>1. Why doesn't the gateway ask the Control Tower about each request?</summary>

Latency and resilience. A call per request would add network time to every AI call and make the
Control Tower a single point of failure for all AI traffic. With the bundle in memory, a decision takes
microseconds and the Control Tower can restart without anyone noticing.
</details>

<details><summary>2. Then what stops a gateway from using old policy forever?</summary>

Bounded staleness (D-001). Policy older than 5 minutes, measured from when the gateway last received a
*verified* bundle or heartbeat, means every request gets `503 governance_unavailable`. A bank shouldn't
serve AI traffic it can't prove is governed.
</details>

<details><summary>3. Which IBM layer is the gateway, and which is the Control Tower?</summary>

The gateway is layer 3, the runtime control plane (enforces). The Control Tower is layer 2 (decides and
observes). Applications and agents are layer 1; model providers and tools are layer 4.
</details>

---

## Session 2 — One request through the gateway

### The idea in plain words

A bank application sends an OpenAI-style request:

```http
POST /v1/chat/completions
Authorization: Bearer act_live_...
{"model": "bank-chat-standard", "messages": [{"role": "user", "content": "Hello"}]}
```

`bank-chat-standard` is an **alias**, a logical model name. The application never names a real
provider model; the platform decides what sits behind the alias, through a versioned **route**.

The gateway runs a fixed sequence of checks. Each check has one job and one error code, and the order is
deliberate: cheap checks first, and nothing reveals more than the caller is allowed to know.

| # | Check | Refusal |
|---|---|---|
| 1 | Is my policy fresh? | `503 governance_unavailable` |
| 2 | Is the API key known? (its SHA-256 hash is looked up) | `401 invalid_api_key` |
| 3 | Is anything suspended? (global, this consumer, this model, this route) | `403 asset_suspended` |
| 4 | Is the request valid against the contract? (unknown fields refused) | `400 invalid_request` naming the field |
| 5 | Is this consumer entitled to this alias? | `404 model_not_found` (unknown and unentitled look the same) |
| 6 | Does the request fit the route? (`max_tokens`, sampling, forced tool calls) | `400` |
| 7 | Does today's spend cap have room for the worst case? | `429 spend_cap_exceeded` |
| 8 | Call the provider | `502` / `504` |

Then the gateway translates the request to the Anthropic Messages API, calls the provider, settles the
real cost, and answers with the alias (never the physical model) and three headers:
`X-ACT-Route: bank-chat-standard@v2`, `X-ACT-Policy-Version`, and
`Server-Timing: gw;dur=…, provider;dur=…`.

### The picture

![Request sequence](diagrams/svg/hld-uc01-chat-completion-seq.svg)

### Read

[Guide chapter 2, the journey of one request](guide/02-request-journey.md), then
[code walkthrough, Part 2](milestone1/code-walkthrough.md#part-2--control-plane-the-ai-gateway-go).

### Where it lives in the code

Open these in order:

1. `gateway/internal/httpapi/handler.go`, `Routes()`: the two consumer routes are wrapped in `governed`.
2. `governed()`: checks 1–3 (`Store.Current`, `auth.HashKey`, `Suspended`), the request ID, the server
   span, and one access-log line per request.
3. `chatCompletions()`: checks 3 (alias and route), 4 (`openai.DecodeChatRequest`), 5
   (`router.Resolve`), 6 (`router.CheckLimits`), 7 (`Spend.Reserve`), 8 (`client.Complete`), then
   `Spend.Settle` and the response.
4. `gateway/internal/httpapi/errors.go`, `writeError`: every refusal has the same envelope.
5. `gateway/internal/provider/anthropic/anthropic.go`, `translateRequest` and `translateResponse`.

### Try it

```bash
cd gateway && go test ./internal/httpapi/ -run TestCheckOrder -v
```

The test sends requests that fail at each check and asserts the order.

### Check yourself

<details><summary>1. Why does an unknown model and a model you're not entitled to both return 404?</summary>

So the error doesn't reveal the catalog. If "not entitled" returned 403, a caller could discover which
models exist by trying names.
</details>

<details><summary>2. Why are suspended aliases shown as 403 only to entitled callers?</summary>

Same reason: an unentitled caller gets 404 as if the alias didn't exist. A suspension shouldn't become a
way to learn what's in the catalog.
</details>

<details><summary>3. Why reject `temperature` instead of silently dropping it?</summary>

ADR-0027: if a route's model can't honour a parameter, the caller must know. Silently dropping it would
make the caller believe it took effect.
</details>

<details><summary>4. How does the gateway store API keys?</summary>

It doesn't. The bundle holds SHA-256 hashes; the gateway hashes the presented key and looks the hash up
in a map. The keys are 256-bit random values, so a fast hash is enough (a slow password hash would only
add latency).
</details>

---

## Session 3 — Policy: catalog, signed bundle, fail closed

### The idea in plain words

**The catalog.** The Control Tower keeps typed records: teams, providers, models, routes, consumers
(applications), agents and MCP servers. Each has an owner, a team, a risk tier and a lifecycle state:
`draft`, `approved` or `retired`. There's an approval chain: provider → model (a paid model needs a
provider with a daily cap) → route (all its models approved) → consumer (entitled only to approved
routes) → API key. **No owner, no approval, no service.**

**Every change is audited and versioned.** Each change writes an audit event (who, what, why) and
raises the catalog version **in the same database transaction**. So there is never a change without
its audit record, and every change produces a new policy version.

**The bundle.** One JSON document with everything a gateway needs: approved providers (secret *names*,
not keys), routes, consumers (key *hashes*), active suspensions, today's spend. It's signed with
**Ed25519**: only the Control Tower holds the private key; gateways hold the public key.

**Delivery.** Every 15 seconds the gateway asks "anything newer than version 41?" (`If-None-Match`).
Either a new signed bundle comes back, or a `304` with a small **signed heartbeat** that proves
"version 41 is still current". The gateway verifies the signature, the key ID, the `kind` (a heartbeat
can't pass as a bundle) and that the issue time is **newer than the last one** (so an old bundle can't be
replayed). Then it swaps the new policy in with one atomic pointer update.

**Fail closed.** The age clock runs on the gateway's own clock, from the last verified receipt. Past
5 minutes: `503` for everything.

### The picture

![Signed bundle flow](diagrams/svg/dev-signed-bundle-flow.svg)

and over time: [bundle sync sequence](diagrams/svg/hld-uc03-bundle-sync-seq.svg).

### Read

[Guide chapter 3, signed policy](guide/03-signed-policy.md) and
[chapter 4, onboarding and the catalog](guide/04-onboarding-and-catalog.md).

### Where it lives in the code

Control Tower side (`services/control-tower/src/act_control_tower/`):

1. `api.py`, `record()`: the audit event plus version bump, in the caller's transaction.
2. `api.py`, `asset_routes()`, `_approve_model()`, `approve_route()`, `issue_key()`: the approval chain.
3. `bundle.py`, `build_payload()`: what goes into a bundle (only approved, complete assets).
4. `signing.py`, `Signer.sign()`: canonical JSON, Ed25519, the envelope.
5. `api.py`, `get_bundle()`: one consistent snapshot, `304` plus heartbeat or `200` plus bundle.

Gateway side (`gateway/internal/bundle/`):

6. `http.go`, `HTTPSource.Poll()`: the request with `If-None-Match`.
7. `signed.go`, `Verifier`: key ID, signature, strict decoding, `kind`.
8. `bundle.go`, `Validate()`: internal consistency.
9. `store.go`, `Install()`, `Touch()`, `Current()`: replay checks, the atomic swap, the age clock.

### Try it

```bash
cd gateway && go test ./internal/bundle/ -v -run 'ControlTowerBundle|Tampered|Replays|AgeIsMeasured'
```

`testdata/contract.json` was signed by the Python code; the Go tests verify it and reject tampered,
wrong-key and kind-swapped versions (that's how two languages are kept in agreement), reject
replays, and measure age from receipt rather than the Control Tower's clock.

### Check yourself

<details><summary>1. Why do the signed bytes travel inside the envelope?</summary>

So the gateway verifies exactly what was signed. Re-creating "canonical JSON" in Go to check a signature
made in Python is a classic source of mismatch bugs.
</details>

<details><summary>2. Why measure freshness on the gateway's clock and not compare timestamps?</summary>

Two servers' clocks never agree exactly. Comparing them would make the gateway fail early or late
depending on clock drift. Time since verified receipt, on one clock, has no such problem.
</details>

<details><summary>3. What does a stolen copy of the bundle give an attacker?</summary>

A map of the setup, not access: key hashes can't be used to call the gateway, and provider keys aren't in
it. What matters is that nobody can *change* policy, and the signature protects that.
</details>

<details><summary>4. Why is the bundle the same for every user? Isn't it huge?</summary>

Consumers are applications and agents, not people, so a large bank has dozens to thousands of entries,
about 300 bytes each: roughly 400 KB at 1,000 applications. Lookups are map accesses, so size doesn't
slow requests. At much larger scale: split out spend data, delta updates, or shard per business unit.
</details>

---

## Session 4 — Controls: kill switch and spend cap

### The idea in plain words

**Kill switch.** An operator suspends a consumer, an alias, a route, or **all AI traffic**, with a
reason. The Control Tower stores it (one active suspension per asset, guaranteed by a partial unique
index even if two operators press at once), audits it, and bumps the version. At the next poll, at most
15 seconds later, every gateway refuses matching requests with `403 asset_suspended`. There's no
separate push channel: the kill switch rides on the same signed, fail-closed path as everything else.

**Spend cap.** Each paid provider has a daily cap in USD, for the Dubai day. Before a paid call the
gateway **reserves the worst case** (estimated input × price + `max_tokens` × price) and refuses if it
won't fit; after the call it **settles the real cost**. Because the worst case is reserved first, no
number of concurrent requests can overshoot. The gateway's ledger adds: spend the Control Tower has
counted + its own events not counted yet + open reservations + this request. Money is integer
nano-dollars, never floating point. A timeout is charged the worst case (the provider may have billed);
an error costs nothing.

### The picture

![Kill switch sequence](diagrams/svg/hld-uc06-kill-switch-seq.svg)

![Spend cap](diagrams/svg/hld-uc04-spend-cap.svg)

### Read

[Guide chapter 5, kill switch](guide/05-kill-switch.md) and
[chapter 6, spend cap](guide/06-spend-cap.md) (with a worked example: four paid requests, then `429`).

### Where it lives in the code

1. `services/control-tower/.../api.py`, `suspend()` and `resume()`; `db.py`, the `Suspension` table and
   its partial unique index.
2. `gateway/internal/bundle/store.go`, `Snapshot.Suspended()`; checked in `governed()` and
   `chatCompletions()`.
3. `gateway/internal/spend/ledger.go`, `Reserve()`, `uncounted()`, `Settle()`, `Release()`.
4. `gateway/internal/spend/flush.go`, `Flusher`: usage events to the Control Tower, with retries.
5. `services/control-tower/.../api.py`, `ingest_usage()` (idempotent on gateway instance and sequence
   number); `bundle.py`, `spend_section()` (totals and acks).
6. The UI: `services/ui/src/act_ui/app.py`, `suspend()` and the `kill_switch.html` template.

### Try it

```bash
cd gateway && go test ./internal/spend/ -run TestConcurrentRequestsNeverExceedTheCap -v -race
```

### Check yourself

<details><summary>1. Why reserve the worst case instead of checking the actual cost after?</summary>

Concurrency. Fifty requests in flight at once would all pass an "after" check and overshoot together.
Reserving first makes the cap hard. The cost is that the last few cents may go unused.
</details>

<details><summary>2. How does the gateway avoid counting the same spend twice?</summary>

The bundle includes, per gateway instance, the last usage-event sequence number the Control Tower's
total already includes (the ack). The gateway adds only its newer events, and always counts events it
never delivered.
</details>

<details><summary>3. With many gateways, can the cap be exceeded?</summary>

By at most what the other gateways reserve in one poll interval, because each learns about the others
only through the bundle. For an exact cap across gateways, move reservations to a shared counter (for
example Redis). Milestone 1 has one gateway, so the cap is exact.
</details>

---

## Session 5 — Observability

### The idea in plain words

Three kinds of record, linked by one **trace ID**:

- **Prometheus, metrics:** how much and how often. Request rate, refusals by reason, latency, tokens,
  cost, spend against caps, bundle age. Feeds the dashboards. Labels are bounded (never request IDs), and
  latency points carry an **exemplar**, a sample trace ID.
- **Tempo, traces:** where the time went in one request. The gateway's request → `chat <alias>` → the
  provider call, following the OpenTelemetry GenAI conventions.
- **Loki, logs:** what exactly was decided. One JSON line per request with consumer, route, policy
  version, tokens, cost and trace ID, never the prompt.

The services send traces to the **OpenTelemetry Collector**, which forwards them to Tempo; the
Collector also reads the services' log output and sends it to Loki; Prometheus scrapes metrics every 5
seconds. **Grafana** stores nothing; it reads all three and links them.

Investigating "AI was slow at 10:42": dashboard spike → hover an exemplar → *Query with Tempo* → the
trace shows the provider took 9.8 s and the gateway 2 ms → *Logs for this span* → the exact log line.

### The picture

![How they fit](guide/images/grafana/00-how-it-fits-together.jpg)

### Read

[Guide chapter 7, telemetry](guide/07-telemetry.md), which includes real Grafana screenshots.

### Where it lives in the code

1. `gateway/internal/telemetry/telemetry.go`: `SetupTracing`, `NewMetrics`, `ObserveWithExemplar`.
2. `gateway/internal/httpapi/handler.go`: the three spans, `record()`, `recordProvider()`,
   `accessLog()`, `setTiming()`.
3. `services/control-tower/.../telemetry.py`: tracing, `JsonFormatter`, metrics, the spend collector.
4. `deploy/compose/observability/`: `otel-collector.yaml`, `prometheus.yml`, `tempo.yaml`,
   `grafana/provisioning/datasources/datasources.yaml` (the links between the three).
5. `tools/grafana/build_dashboards.py`: the dashboards, generated as code.

### Try it

Open `deploy/compose/observability/grafana/provisioning/datasources/datasources.yaml` and find the three
links: Prometheus exemplars → Tempo, Tempo traces → Loki, Loki `trace_id` → Tempo.

### Check yourself

<details><summary>1. Why are trace IDs exemplars and not metric labels?</summary>

Every distinct label value creates a new time series. A label per request would create millions and
take Prometheus down. An exemplar attaches one sample trace ID to a point without creating a series.
</details>

<details><summary>2. If the observability stack is down, does AI traffic stop?</summary>

No. Telemetry is a convenience, so it fails open (ADR-0021). Controls such as authentication and policy
freshness fail closed.
</details>

<details><summary>3. Why does the overhead panel show about 0.95 ms when k6 measured 0.23 ms?</summary>

The histogram's smallest bucket is 1 ms, so it can only say "under 1 ms". The k6 gate reads the
gateway's own `Server-Timing` per request. Finer buckets are a recorded recommendation.
</details>

---

## Session 6 — Edge, deployment, security, availability

### The idea in plain words

**In the cloud** (Terraform written, first run pending): one instance in AWS me-central-1 (UAE).
- **Network:** port 443 and 80 in, no SSH, outbound HTTPS only.
- **Caddy** is the only public listener: TLS with an automatic certificate for `<ip>.sslip.io`; `/v1`
  goes to the gateway, `/grafana` to Grafana, everything else to the UI. The Control Tower API is not
  public.
- **Secrets** are written by a script straight into SSM; at boot the instance reads them into memory
  only. Terraform never sees a secret.
- **Cost guardrails:** auto-stop after 4 hours, a budget alarm, and the spend cap. About USD 0.45 per
  4-hour session.

**Security, in one breath:** signed policy; hashed keys; secrets never in git, images or state; non-root
containers on minimal images; strict request validation; strict UI security headers and CSRF tokens;
every image scanned and inventoried (SBOM). The known gaps are named, in priority order, in the
security baseline: internal traffic not yet encrypted (mTLS planned), a shared gateway token, no login
rate limit or MFA, and more.

**Availability:** designed for 99.9% (43.8 minutes a month) because the request path doesn't depend on
the Control Tower, gateways are stateless, and telemetry fails open. The demo's single instance is not a
99.9% deployment; the scale-out path is several gateways behind a load balancer that uses `/readyz`, a
redundant Control Tower on Multi-AZ PostgreSQL, and a shared counter for an exact cap.

### The picture

![Deployment](diagrams/svg/hld-01-deployment.svg)

### Read

[Code walkthrough, Part 1](milestone1/code-walkthrough.md#part-1--edge),
[security baseline](security/security-baseline.md),
[availability and scale-out](architecture/availability-and-scale.md),
[013 cloud deployment](discussions/013-cloud-deployment.md) (decisions and costs), and the runbook in
[`infra/terraform/README.md`](../infra/terraform/README.md).

### Where it lives in the code

1. `infra/terraform/environment/network.tf`, `main.tf`, `iam.tf`: the network, the instance, least
   privilege.
2. `infra/terraform/environment/cloud-init.sh.tftpl`: first boot; `act-start` reads secrets into
   `/run` (memory).
3. `deploy/compose/docker-compose.cloud.yml` and `deploy/compose/caddy/Caddyfile`: only Caddy public.
4. `scripts/secrets.sh`: secrets into SSM.
5. `services/ui/src/act_ui/auth.py`, `passwords.py`: UI roles, CSRF, scrypt.

### Check yourself

<details><summary>1. If the Control Tower is down for 3 minutes, what happens to traffic?</summary>

Nothing visible: gateways keep enforcing the last signed policy, kill switch included. Only *new*
changes wait. After 5 minutes they fail closed.
</details>

<details><summary>2. Why is the most sensitive secret on the gateway not the bundle?</summary>

The bundle holds no secrets. The provider API key is the sensitive item: the gateway must hold it to
call the model. It comes from SSM into memory, never into images, git or state, and the spend cap
limits what a stolen key could run up through the gateway.
</details>

<details><summary>3. Why can the bundle be served from a CDN in a scaled-out design?</summary>

Because it's signed. Its integrity doesn't depend on how it travels, so the Control Tower can drop off
the gateways' poll path entirely.
</details>

---

## Session 7 — Quality and delivery

### The idea in plain words

**Definition of done:** a milestone is done only when every test level passes and coverage is at least
80%.
- **Every push (CI, about 7 minutes):**
  - unit and component tests (308 Go cases, 357 Python tests; coverage 91% and 99%);
  - contract tests (OpenAPI lint; Python-signed bundle verified in Go; official SDKs against the mock);
  - fuzzing and the race detector;
  - 39 integration tests on the real Compose stack, including outages and a real-browser UI test;
  - Trivy supply-chain checks with an SBOM per image;
  - Terraform validation.
- **At the milestone gate:** the k6 performance gate. Gateway overhead p95 0.23 ms against 10 ms,
  Control Tower API 64 ms against 300 ms, UI pages 78 ms against 2 s.

The tests found real bugs before release: a suspension race, a spend-ledger undercount, an OpenTelemetry
schema clash that would have stopped start-up, a Go JSON behaviour change, vulnerable dependencies, an
unmaintained base image, and a leaked connection in the test suite itself.

### The picture

![Test levels](diagrams/svg/guide-test-levels.svg)

### Read

[Guide chapter 8, testing](guide/08-testing.md) and the [test strategy](testing/test-strategy.md).

### Try it

```bash
make test
```

```bash
make lint
```

### Check yourself

<details><summary>1. How do you know the gateway really fails closed?</summary>

An integration test stops the real Control Tower container: requests keep working, then fail with `503`
just before the limit (11.8 s into a 12 s test limit), and recover seconds after it restarts.
</details>

<details><summary>2. Why is the k6 suite not run on every push?</summary>

It's slower, and shared CI machines give noisy client-side timings. It runs as its own workflow at the
milestone gate and whenever the suite changes. The gateway's overhead comes from its own Server-Timing
measurement, so runner noise can't distort it.
</details>

---

## Afterwards: the 2-minute explanation

Say this out loud until it flows:

> "AI Control Tower is a governed front door for every AI call in a bank. A Go gateway sits on the
> request path and enforces policy in memory: key, kill switch, contract validation, entitlement,
> route limits and a hard daily spend cap, then it translates to the model provider. The policy comes
> from a Python Control Tower that owns the catalog, keys, approvals and audit, and publishes everything
> as an Ed25519-signed bundle the gateways pull every 15 seconds. If a gateway can't prove its policy is
> current within 5 minutes, it fails closed. Every request is traced, measured and logged with one trace
> ID, so you can drill from a dashboard to a single request. It's tested at every level on every push,
> including outages and a real browser, and the gateway adds about a quarter of a millisecond."

## Where everything is

| If you want… | Read |
|---|---|
| The explanation, flow by flow | [The explained guide](guide/README.md) |
| The code, layer by layer | [Code walkthrough](milestone1/code-walkthrough.md) |
| Why each decision was taken | [Decision log](decision-log.md), [ADRs](adr/README.md) |
| What the system must do | [Requirements](requirements/requirements.md) |
| Per use case, the design | [HLD](hld/README.md) (UC-0 to UC-6) |
| Security and its gaps | [Security baseline](security/security-baseline.md) |
| Failure and scale | [Availability and scale-out](architecture/availability-and-scale.md) |
| Every test and scenario | [Test strategy](testing/test-strategy.md) |
| The story so far | [Development log](development-log.md) |
| Outside reading | [Reading list](learning/reading-list.md) |
