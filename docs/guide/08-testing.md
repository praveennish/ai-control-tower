# 8. How we know it works: testing

The earlier chapters each make promises: a revoked key stops working within one poll; the gateway
refuses everything after five minutes without the Control Tower; the spend cap is never exceeded;
no prompt text reaches the telemetry. This chapter explains how each kind of promise is tested, and
why a milestone is called done only when every level passes.

## The definition of done

A milestone is finished only when all of these pass, together, on the same commit:

- unit and component tests, including edge cases and negative tests;
- contract tests between the pieces;
- fuzz and concurrency tests;
- integration tests on the real running stack;
- performance tests against the latency targets;
- code coverage of at least 80% for Go and for Python, plus clean lint and type checks.

"Mostly passing" is not a state a milestone can be in. The reason is practical: a governance platform
is judged by its failures — the refused request, the outage, the race — so those paths need at least as
much testing as the happy path.

## The levels, and what each one catches

![Test levels](../diagrams/svg/guide-test-levels.svg)

Read the diagram top to bottom: the first five boxes run on every push to GitHub (about seven minutes
in CI); the performance suite runs at the milestone gate; and only when everything has passed is the
milestone done.

### Unit and component tests

These test one package or one service at a time, in memory, in milliseconds: 308 Go test cases and
357 Python tests today (109 for the UI, 9 deployment policy tests). Most of them are not happy-path tests.
They test the **boundaries**
(`max_tokens` at the limit and one over it; a bundle exactly five minutes old and one second older;
a spend reservation that exactly fills the cap and one nano-dollar more), **bad input** (unknown
fields, wrong types, `null` where an object should be, an empty body), and **failure inside a
transaction** (a failed write leaves no change and no audit event behind).

Component tests run a whole service with its real dependencies: the Control Tower's tests use a real
PostgreSQL database, migrations included, because a mocked database can't catch a missing index or a
transaction that doesn't hold a lock.

### Contract tests

These check that two pieces agree on a shared format, without starting both:

- **The public API.** The OpenAPI contract is linted, and every example in it is validated against its
  own schema.
- **The signed bundle across two languages.** Python signs a bundle with a test-only key and saves it
  in the Go package's test data; the Go tests verify it, and reject tampered, wrongly keyed and
  kind-swapped versions (chapter 3). Change the format on one side and the other side's tests fail.
- **SDK fidelity.** The mock provider is tested with the official Anthropic Python SDK, and the
  integration suite drives the gateway with the official OpenAI Python SDK — including a full
  tool-calling loop. If the gateway or the mock drifts from what real client libraries expect, these
  fail.

### Fuzz and concurrency tests

**Fuzzing** feeds the two parsers that accept untrusted input — the chat request decoder and the
bundle reader — millions of random and mutated inputs, looking for a crash or an input that is
accepted when it shouldn't be. CI runs each target briefly on every push; `make fuzz` runs two minutes
per target before a milestone gate.

**Concurrency** tests run the Go tests under the **race detector**, and hammer the places where
timing matters: 200 parallel reservations against one spend cap (the total must never exceed it), two operators suspending the same asset at the same moment (exactly one must win), bundle
swaps while requests are in flight.

### Integration tests on the real stack

The integration suite starts the actual containers with Docker Compose — gateway, Control Tower,
PostgreSQL, mock provider, UI and the full observability stack — and tests them the way a client would,
over HTTP. Its settings are shortened so it runs in a few minutes (two-second polls, a 12-second
staleness limit). Its 39 tests cover five groups:

- **requests** — chat and tool calls through the OpenAI SDK, governance headers, every refusal code,
  entitlement, provider failures mapped to the right errors;
- **governance** — onboarding, key revocation, every kind of suspension and resume, isolation between
  consumers;
- **spend** — the cap reached and enforced, raising the cap, per-consumer reporting (chapter 6);
- **telemetry and outages** — a trace in Tempo and its log line in Loki; the Control Tower stopped
  (fail closed at the limit, recover after); the database stopped (the gateway stays governed); the
  provider stopped (a fast `502`, not a hang); a gateway with the wrong public key (never serves);
- **the UI** — a consumer onboarded in the UI calls the gateway with its key; a suspension made in the
  UI stops it at the gateway; a viewer can't use the kill switch; and one test drives the UI in a real
  Chromium browser, checking that the auto-refresh works under the strict security policy.

These tests use real timings, so they prove the promises in the numbers. From the last CI run: a
suspension took effect in about one second; fail-closed came 11.8 seconds into a 12-second limit; a
trace reached Tempo in 3 seconds.

### Performance tests

A k6 script (`tests/perf/m1.js`) checks the latency targets under load on the real Compose stack. It
creates its own catalog, then runs three phases one after another, so they don't compete for the same
machine:

- **Gateway (N1):** 20 virtual users send chat requests for a minute. What counts is the gateway's
  *own* time, without the provider: every response's `Server-Timing` header carries the gateway's
  total and the provider call (`gw;dur=…, provider;dur=…`), and the difference is the overhead. This is
  the gateway's own measurement, so a slow or busy load generator can't distort it. Target: p95 under
  10 ms.
- **Control Tower API (N3):** 5 users read the catalog, spend, suspensions and audit log, with an
  occasional audited write. Target: p95 under 300 ms.
- **UI (N3):** 3 signed-in users load the overview, the status panel, catalog pages and the kill
  switch. Target: p95 under 2 seconds.

Any missed target fails the run. It is a separate workflow (`perf`), started by hand, at the milestone
gate, and whenever the suite changes, because load tests on shared CI machines are slower and noisier
than the rest. The first run on a CI runner, against the mock provider: gateway overhead p95
**0.23 ms** (median 0.05 ms) over 68,728 requests, Control Tower API p95 **64 ms**, UI pages p95
**78 ms**. These numbers will be measured again on the cloud instance in step 7.

### Supply chain and deployment policy

Tests prove the code is right; these checks prove that what we ship around it is safe. Trivy, pinned
to one version and verified against a checksum recorded in the repository, runs three checks on every
push:

- **dependencies and secrets**: every Go and Python dependency against the vulnerability database,
  and every committed file for credentials;
- **configuration**: the Dockerfiles (and the Terraform, when step 7 adds it) for risky settings;
- **images**: each built image, operating-system packages included, and a **CycloneDX SBOM** (the
  list of every component inside the image), kept with the CI run for 90 days.

The rule is to fail on any HIGH or CRITICAL vulnerability **that has a fix available**, and on any
secret. A finding with no fix yet can't be acted on, so it doesn't block. An accepted exception goes
in `.trivyignore.yaml` with a reason and an expiry date, so every exception is reviewed again.

Trivy can't read Docker Compose files, so a few **policy tests** hold the deployment rules instead:
every image names an explicit version (or a digest), our containers run as non-root users (with one
documented exception), credentials come from variables and never appear as literals, and the
gateway's metrics port is never published.

### Gates

Coverage must be at least 80% for Go and for Python (today 91.3% and 98.8%). Go code must pass
`gofmt` and `go vet`; Python must pass Ruff and `mypy --strict`; Python tests run with warnings
treated as errors, so a deprecation can't quietly turn into a failure later.

## Bugs these tests caught

The value of the levels shows in what each one found during Milestone 1:

- **A JSON `null` request body got the wrong error** — found by edge-case tests on the request
  decoder; it now gets the contract's `400` like any other malformed body.
- **Two simultaneous suspensions of one asset both succeeded** — found by a concurrency test; fixed
  with a partial unique index in the database (only one *active* suspension per asset).
- **The spend ledger could undercount** if an ack in the bundle covered events the gateway had not
  delivered — found in review and pinned by a unit test; undelivered events now always count.
- **A data race in a test helper** — found by the race detector.
- **The gateway would not have started with tracing on**, because two OpenTelemetry libraries
  declared different schema versions — found by a test that runs the real tracing set-up.
- **A Grafana health check that doesn't exist for Tempo** — found by the integration suite in CI;
  the test now checks Tempo through Grafana's data-source proxy.
- **Vulnerable and stale dependencies** — the first supply-chain run failed on two HIGH CVEs in
  `golang.org/x/net` (fixed by moving to v0.64.0) and on 11 HIGH CVEs in the Python base image's
  Debian packages (fixed by applying Debian security updates when the image is built). A policy test
  found the gateway's runtime image had no version at all; pinning it showed that line was no longer
  updated, so it moved to the maintained `distroless/static-debian13`, pinned by digest.
- **k6 clears cookies between iterations** — the first UI load test reported pages loading in 5 ms,
  which was too good to be true: every page was a redirect to the login page. The thresholds on
  checks caught it, and the script now keeps each user signed in.
- **The integration suite itself leaked connections** — OpenAI SDK clients were never closed. Because
  warnings are errors, one CI run failed *after* all 33 tests had passed, when Python found the open
  socket. The suite now closes every client it creates.

## Running the tests

Each command can be run on its own:

```bash
make test
```

```bash
make coverage
```

```bash
make lint
```

```bash
make fuzz
```

```bash
make scan
```

```bash
make perf
```

```bash
make integration
```

`make test` runs the Go tests (with the race detector) and the Python tests; `make coverage` enforces
the 80% gate; `make integration` starts the stack with test settings and runs the integration suite,
including the observability checks; `make scan` runs the supply-chain checks (install Trivy once with
`make trivy`); `make perf` runs the performance gate against the stack that `make integration` started
(install k6 once with `make k6`). All of them run in CI on every push.

## Reading the code

1. [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) — what runs on every push.
2. [`gateway/internal/openai/edge_test.go`](../../gateway/internal/openai/edge_test.go) and
   [`gateway/internal/bundle/edge_test.go`](../../gateway/internal/bundle/edge_test.go) — edge cases
   and the two fuzz targets.
3. [`services/control-tower/tests/test_bundle_contract.py`](../../services/control-tower/tests/test_bundle_contract.py)
   — the Python side of the bundle contract.
4. [`services/mock-provider/tests/test_sdk_fidelity.py`](../../services/mock-provider/tests/test_sdk_fidelity.py)
   — the Anthropic SDK against the mock.
5. [`tests/integration/`](../../tests/integration/) — the real-stack suite; `itkit.py` holds the helpers.

## Design records

[Test strategy](../testing/test-strategy.md) ·
[ADR-0028](../adr/0028-integration-tests-on-the-compose-stack-and-k6-for-performance.md) ·
[000 Working agreement, item 10](../discussions/000-working-agreement.md)
