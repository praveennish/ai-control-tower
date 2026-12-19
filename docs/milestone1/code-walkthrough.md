# Milestone 1 code walkthrough

> Written on 2026-12-19 at the owner's request, before the first cloud run (step 7b). The Milestone 1
> test report and the "Milestone 1 shipped" material follow that run, as the definition of done requires.

This document walks through the code of Milestone 1 layer by layer, in the order a request and a policy
change travel through it. It assumes you have read the [explained guide](../guide/README.md), which
explains *what* each flow does and *why*; this walkthrough shows *where* and *how* in the code.

| Layer (this walkthrough) | What it is | Code | IBM four-layer model |
|---|---|---|---|
| **1. Edge** | How traffic and the machine itself are exposed: TLS, routing, network, instance, secrets | `deploy/compose/caddy/`, `deploy/compose/docker-compose.cloud.yml`, `infra/terraform/`, `scripts/` | The boundary around layers 2 and 3 |
| **2. Control plane** | The AI Gateway: enforces policy on every model call | `gateway/` (Go) | Layer 3, runtime control plane |
| **3. Control Tower** | Catalog, keys, kill switch, spend, audit, the signed bundle, and the UI | `services/control-tower/`, `services/ui/` (Python) | Layer 2, control tower |
| **4. Observability** | Traces, metrics, logs and dashboards across all of it | `gateway/internal/telemetry/`, `services/control-tower/.../telemetry.py`, `deploy/compose/observability/`, `tools/grafana/` | Part of layer 2 (the control tower *observes*) |

The mock provider (`services/mock-provider/`) stands in for layer 4 of the IBM model, the enterprise
systems and model providers; it is covered in the appendix.

![Container view](../diagrams/svg/hld-00-container-view.svg)

**One request, end to end, in one paragraph.** A bank application sends
`POST https://<host>/v1/chat/completions` with its API key. **Caddy** (edge) terminates TLS and forwards
`/v1/*` to the **gateway** (control plane). The gateway checks, in memory, that its signed policy is
fresh, that the key's hash belongs to an approved consumer, that nothing is suspended, that the request
is valid and the model is entitled and within limits, and that the day's spend cap has room for the
worst case. It translates the request to the Anthropic Messages API, calls the provider, settles the real
cost, and replies with `X-ACT-Route`, `X-ACT-Policy-Version` and `Server-Timing` headers. Meanwhile the
gateway's background loops keep its policy fresh from the **Control Tower** and deliver usage events to
it, and every step leaves a span, a metric and a log line in the **observability** stack.

---

## Part 1 — Edge

![Deployment](../diagrams/svg/hld-01-deployment.svg)

The edge decides what the outside world can reach and how the machine is built. In local development
the "edge" is just the ports Compose publishes on `localhost`; in the cloud (written in step 7a, first
run in 7b) it is a small, closed design.

### 1.1 The path of a request from the internet

1. **DNS.** The demo has no domain of its own. `sslip.io` resolves `3-29-1-10.sslip.io` to `3.29.1.10`,
   so the instance's Elastic IP *is* its hostname. `infra/terraform/environment/main.tf` builds it:

   ```hcl
   hostname = "${replace(aws_eip.instance.public_ip, ".", "-")}.sslip.io"
   ```

   The Elastic IP (not the instance's own public IP) keeps the name, and so the TLS certificate,
   stable when the instance stops and starts again.

2. **The security group** (`network.tf`) admits only TCP 443 and 80, from `var.public_cidrs` (the
   whole internet by default, because the demo URL is public, N18). There is no rule for 22: there is
   no SSH (ADR-0019). Outbound is HTTPS only.

3. **Caddy** (`deploy/compose/caddy/Caddyfile`) is the only process listening publicly. It obtains a
   certificate automatically, redirects HTTP to HTTPS, adds HSTS, and routes by path:

   ```caddyfile
   {$ACT_HOSTNAME} {
   	handle /v1/* {
   		reverse_proxy gateway:8080
   	}
   	handle /grafana* {
   		reverse_proxy grafana:3000
   	}
   	handle {
   		reverse_proxy ui:8001
   	}
   	header Strict-Transport-Security "max-age=31536000"
   }
   ```

   The Control Tower API is deliberately **not** routed: only the UI and the gateways talk to it, on
   the private Docker network (ADR-0010). `admin off` disables Caddy's own admin API.

4. **The cloud Compose overlay** (`deploy/compose/docker-compose.cloud.yml`) removes every port the
   development file publishes, with Compose's `!reset` tag, and publishes only Caddy's 80 and 443. So
   even if the security group were opened by mistake, nothing else would be listening.
   `tests/policy/test_deployment_policy.py::test_in_the_cloud_only_caddy_is_public` enforces this.

### 1.2 The machine

`infra/terraform/environment/main.tf` creates one instance (ADR-0016) with these properties, each a
security or cost decision:

```hcl
instance_initiated_shutdown_behavior = "stop"     # auto-stop stops, never terminates

metadata_options {
  http_tokens                 = "required"         # IMDSv2 only
  http_put_response_hop_limit = 1                  # containers can't reach the instance's credentials
}

root_block_device {
  volume_type = "gp3"
  encrypted   = true
}
```

`iam.tf` gives the instance two permissions: Session Manager (instead of SSH), and reading SSM
parameters under `/act/runtime/` only. The UI demo passwords live under `/act/demo/`, which the instance
cannot read. A precondition refuses to deploy the `test` or `demo` profile (real Anthropic calls)
anywhere but me-central-1 (N8).

The **state** of this stack lives in the S3 bucket that `infra/terraform/bootstrap` creates once:
versioned, KMS-encrypted, TLS-only, public access blocked, and `prevent_destroy` so it can't be deleted
by accident. Locking uses S3's native lock file (Terraform 1.10+, no DynamoDB, ADR-0017).

### 1.3 First boot

`infra/terraform/environment/cloud-init.sh.tftpl` is rendered by Terraform and runs once:

1. Waits until the internet is reachable (the Elastic IP is attached a few seconds after start).
2. Installs Docker, and the Compose plugin **verified against a pinned SHA-256**.
3. Fetches exactly the release commit of this repository (`git fetch --depth 1 <url> <sha>`), so the
   Compose files match the images.
4. Installs `act-start`, which runs on every boot, and `act-compose`, an operator helper.
5. Optionally installs a systemd timer that shuts the machine down `auto_stop_hours` after boot (L6).

`act-start` is where secrets enter, and it never writes them to disk:

```bash
umask 077
mkdir -p /run/act                                   # /run is a tmpfs (memory)
aws ssm get-parameters-by-path --path /act/runtime/ --with-decryption ... > /run/act/env
...
docker compose --env-file /run/act/env -f docker-compose.yml -f docker-compose.cloud.yml up -d --no-build
```

`--no-build` and the overlay's `image: ${ACT_IMAGE_REGISTRY}/act-gateway:${ACT_IMAGE_TAG}` mean the
instance runs exactly the images CI built and scanned for that commit (ADR-0015).

### 1.4 Secrets

`scripts/secrets.sh` runs on the owner's machine. It calls the same generators as `make dev-secrets`
(`python -m act_control_tower dev-secrets` and `python -m act_ui dev-secrets`) and writes each line to
SSM as a SecureString: runtime secrets to `/act/runtime/`, the people-facing UI passwords to
`/act/demo/`. Terraform never sees a secret, so none reaches its state (ADR-0022).

### 1.5 Reading order and checks

`infra/terraform/environment/network.tf` → `main.tf` → `iam.tf` → `cloud-init.sh.tftpl` →
`deploy/compose/docker-compose.cloud.yml` → `deploy/compose/caddy/Caddyfile` → `scripts/secrets.sh`.
CI runs `terraform fmt` and `terraform validate` on both stacks, Trivy scans the Terraform for
misconfiguration, and the policy tests check the Compose files.

---

## Part 2 — Control plane: the AI Gateway (Go)

![Gateway packages](../diagrams/svg/dev-gateway-packages.svg)

### 2.1 Package map

| Package | Responsibility | Key functions |
|---|---|---|
| `cmd/gateway` | Wiring and lifecycle | `run`, `newProviderFactory` |
| `internal/config` | Settings from the environment, validated at start-up | `Load` |
| `internal/httpapi` | HTTP routes, the check order, error envelope, access log | `Routes`, `governed`, `chatCompletions`, `writeError` |
| `internal/auth` | API key extraction and hashing | `BearerKey`, `HashKey` |
| `internal/openai` | The consumer contract: types and strict validation | `DecodeChatRequest`, `PeekModel` |
| `internal/router` | Alias → versioned route; entitlement and route limits | `Resolve`, `CheckLimits` |
| `internal/bundle` | Signed policy: verify, validate, store, refresh | `Verifier`, `Store`, `HTTPSource`, `Bundle.Validate` |
| `internal/spend` | The hard daily cap and usage delivery | `Ledger.Reserve`, `Settle`, `Release`, `Flusher` |
| `internal/provider` + `anthropic` | Provider interface and the Anthropic adapter | `Client.Complete`, `translateRequest`, `translateResponse` |
| `internal/telemetry` | Tracing, metrics, exemplars | `SetupTracing`, `NewMetrics`, `ObserveWithExemplar` |

The gateway uses the Go standard library plus OpenTelemetry and the Prometheus client (ADR-0024,
ADR-0029). Comments marked `GO:` explain Go idioms for Python readers.

### 2.2 Start-up: `cmd/gateway/main.go`, `run()`

The order matters, and each step has a reason:

1. **`config.Load`** reads every setting and fails fast on any invalid value (`GATEWAY_BUNDLE_REFRESH`
   15 s, `POLICY_MAX_STALENESS` 5 min, `GATEWAY_PROVIDER_TIMEOUT` 60 s, `GATEWAY_MAX_BODY_BYTES`
   1 MiB, `GATEWAY_USAGE_FLUSH` 5 s, metrics on port 9464).
2. **`bundle.NewVerifier`** loads the Control Tower's *public* key. A wrong key stops start-up.
3. **`telemetry.SetupTracing`** before anything that could create a span.
4. **`bundle.NewStore`** starts empty, so the gateway refuses everything until its first verified
   bundle. `go store.Run(ctx, source, cfg.BundleRefresh, logger)` starts the policy loop.
5. **`spend.NewLedger`** with an instance name of `GATEWAY_ID` plus a random per-start suffix, so
   usage-event sequence numbers never collide after a restart. `flusher.Run` delivers usage in the
   background.
6. **Metrics** on a separate, internal-only server (`metricsMux`), so `/metrics` is never reachable
   by consumers.
7. **The API server**, with header, read, write and idle timeouts (slowloris protection).
8. On SIGTERM: graceful shutdown with a 30-second limit, then a last usage flush.

`newProviderFactory` resolves a provider's `secret_ref` (the *name* of an environment variable) to the
key at call time. The bundle never contains the key; in the cloud, the variable is filled from SSM at
boot (Part 1.3).

### 2.3 One request: `internal/httpapi/handler.go`

`Routes()` registers four routes. The two consumer routes are wrapped in `governed`:

```go
mux.HandleFunc("POST /v1/chat/completions", h.governed(h.chatCompletions))
mux.HandleFunc("GET /v1/models", h.governed(h.listModels))
```

**`governed`** runs the checks every consumer endpoint shares, in this order:

```go
snap, err := h.Store.Current()                 // 1. fresh policy, or 503 governance_unavailable
...
key := auth.BearerKey(r)
consumer := snap.ConsumerByKeyHash(auth.HashKey(key))
if key == "" || consumer == nil { ... }        // 2. a known key, or 401 invalid_api_key
if snap.Suspended(bundle.KindGlobal, "") {...} // 3a. global kill switch, 403
if snap.Suspended(bundle.KindConsumer, consumer.ID) {...} // 3b. this consumer, 403
w.Header().Set("X-ACT-Profile", snap.Bundle.Profile)
w.Header().Set("X-ACT-Policy-Version", snap.Bundle.Version)
```

It also assigns the request ID, starts the server span (continuing the caller's `traceparent`), and in
a deferred function records metrics and writes exactly one access-log line, whatever the outcome.

**`chatCompletions`** continues:

| Step | Code | Refusal |
|---|---|---|
| Read the body, at most 1 MiB | `http.MaxBytesReader` | `400` |
| Alias and route suspensions, **only for entitled callers** | `openai.PeekModel`, `snap.Suspended(KindAlias/KindRoute)` | `403` (others get `404` later, so suspensions don't reveal the catalog) |
| Optional headers well-formed | `validateHeaders` (`traceparent`, `X-Data-Classification`, agent IDs) | `400` naming the header |
| Strict contract validation | `openai.DecodeChatRequest` | `400` naming the field (`messages[0].content`) |
| Entitled alias → versioned route | `router.Resolve` | `404 model_not_found` (unknown and unentitled look the same) |
| Route limits and capabilities | `router.CheckLimits` | `400` (`max_tokens`, sampling, forced `tool_choice`; ADR-0027) |
| Reserve the worst-case cost | `h.Spend.Reserve` | `429 spend_cap_exceeded` with `Retry-After` to Dubai midnight |
| Call the provider (with timeout) | `client.Complete` | `502 upstream_error` / `504 upstream_timeout` |
| Settle the real cost, reply | `h.Spend.Settle`, `writeJSON` | — |

Every refusal goes through **`writeError`** (`errors.go`), which sets the status, the contract's error
`type` and `code`, the `param` when there is one, the request ID, and `Retry-After` where the contract
requires it. Messages never contain secrets or prompt text. Provider details go only to the log, in
`writeProviderError`.

The success response always names the **alias**, never the physical model
(`Model: req.Model // the alias, never the physical model`), and carries `X-ACT-Route: alias@vN` and
`Server-Timing: gw;dur=…, provider;dur=…`.

### 2.4 Policy: `internal/bundle`

This package is the gateway's half of the signed-policy design (guide chapter 3).

**`HTTPSource.Poll`** (`http.go`) asks `GET /api/v1/gateway/bundle` with the gateway token, its
`X-Gateway-Id`, and `If-None-Match: "<version>"`. A `200` carries a signed envelope (read with a 16 MiB
limit); a `304` carries a signed heartbeat in three headers.

**`Verifier`** (`signed.go`) checks, in order: the envelope format, the **key ID** matches the
configured public key, the **Ed25519 signature** over the exact payload bytes, **strict decoding**
(unknown fields are rejected, so the gateway never enforces a policy it only partly understands), and
the payload's **`kind`** (a heartbeat can't pass as a bundle):

```go
if !ed25519.Verify(v.key, payload, sig) {
	return nil, &SignatureError{Reason: "signature does not match the payload"}
}
...
if b.Kind != "bundle" {
	return nil, &SignatureError{Reason: fmt.Sprintf("signed payload is a %q, not a bundle", b.Kind)}
}
```

**`Bundle.Validate`** (`bundle.go`) then checks internal consistency: unique IDs, every route target
names a known provider, token limits sane, key hashes are 64 lowercase hex characters and unique across
consumers, prices and caps non-negative, suspension kinds known. A bundle that fails is never installed.

**`Store`** (`store.go`) holds the current policy and decides freshness:

```go
type state struct {
	snap       *Snapshot
	receivedAt time.Time // when this gateway last received a verified bundle or heartbeat
	issuedAt   time.Time // the Control Tower's time on it; each new one must be later
}
current atomic.Pointer[state]
```

- `Install` and `Touch` refuse anything **not issued after** the current one (replay protection), then
  swap a new `state` in with one atomic store. Requests in flight keep the old snapshot; new requests
  see the new one; nothing ever sees half a bundle. A mutex serialises the writers only.
- `Current` returns `ErrStale` when `now - receivedAt` passes the maximum staleness. Age is measured on
  the gateway's own clock from receipt, so clock skew between hosts doesn't matter (D-001).
- `newSnapshot` indexes the bundle into maps (`consumersByHash`, `routesByAlias`, `suspended`), so every
  lookup on the request path is one map access, whatever the bundle's size.
- `Run` and `refresh` poll on a ticker. A failed or rejected update leaves the old snapshot in place
  (its age keeps growing, so the gateway eventually fails closed) and logs either `bundle.refresh_failed`
  or, for signature problems, the security event `security.bundle_signature_invalid`.

### 2.5 Spend: `internal/spend`

`Ledger` keeps this gateway's view of today's spend (guide chapter 6). Money is `int64` nano-USD.

- **`Reserve`** checks, under one mutex: counted spend from the bundle + this gateway's events the
  bundle doesn't count yet (`uncounted`) + open reservations + this request's worst case ≤ cap. A priced
  call to a provider with no cap in the bundle is refused (fail closed).
- **`uncounted`** uses the bundle's per-instance **ack** to avoid double counting, and always counts
  events that were never delivered, whatever the ack says (a bug the tests found earlier).
- **`Settle`** replaces the reservation with the real cost and appends a usage event with a sequence
  number; **`Release`** drops a reservation when nothing was sent. The handler charges a timeout the
  full worst case (the provider may have billed it) and a provider error nothing.
- **`Flusher`** (`flush.go`) sends unsent events in order, in batches of 500, every 5 seconds, and
  retries failed batches. The Control Tower ignores events it already has, so resending is safe.

### 2.6 Translation: `internal/provider/anthropic`

`Client.Complete` translates the request, calls `POST /v1/messages` with `x-api-key` and the pinned
`anthropic-version`, injects the W3C `traceparent` so the provider can join the trace, reads at most
10 MiB, and maps errors: a context deadline or `timeout_error` becomes `provider.ErrTimeout` (`504`);
anything else becomes a `provider.Error` with the provider's request ID for the logs (`502`).

`translateRequest` implements the UC-1 translation table: system messages move to the top-level
`system` field (several are joined in order), assistant `tool_calls` become `tool_use` blocks,
consecutive `tool` messages are merged into one user turn of `tool_result` blocks, and `tool_choice`
maps to Anthropic's form. `translateResponse` drops thinking blocks (not part of the consumer contract)
and counts cached input tokens as prompt tokens, so cost is never underestimated.

### 2.7 Validation: `internal/openai`

`DecodeChatRequest` decodes with unknown fields disallowed and then validates the rules of the
contract: roles, which fields each role may carry, content shapes, tool definitions, `tool_choice`,
`stop`, numeric ranges. Errors name the exact field in the contract's style (`messages[1].tool_calls[0].id`);
`contractPath` converts Go's JSON decoder paths (`messages.1`) into that style. `PeekModel` reads only
the `model` field leniently, so alias suspensions can be checked before full validation (contract
check order). Both decoders are fuzzed in CI.

### 2.8 Tests to read

`internal/httpapi/handler_test.go` (check order, every error code), `edge_test.go` (bundle swaps under
concurrent requests), `spend_test.go` (200 concurrent requests never exceed the cap),
`internal/bundle/signed_test.go` and `testdata/contract.json` (a bundle signed by Python, verified by Go),
`internal/openai/edge_test.go` (bad input and the fuzz target), `internal/telemetry/telemetry_test.go`.

---

## Part 3 — Control Tower (Python) and its UI

### 3.1 Module map (`services/control-tower/src/act_control_tower/`)

| Module | Responsibility |
|---|---|
| `app.py` | `create_app`: settings, database, signer, metrics, routes, middleware, health endpoints |
| `settings.py` | Environment settings, validated at start-up (token lengths, distinct tokens, profile) |
| `security.py` | The two service tokens and the mandatory acting user |
| `db.py` | SQLAlchemy tables; `migrations/` (Alembic) builds the schema |
| `schemas.py` | Pydantic request and response models (`extra="forbid"`) |
| `api.py` | Every endpoint: catalog, approvals, keys, suspensions, audit, system, bundle, usage, spend |
| `bundle.py` | `build_payload` and `spend_section`: what goes into a bundle |
| `signing.py` | Canonical JSON, Ed25519 signing, the envelope |
| `money.py` | Nano-USD and the Asia/Dubai day |
| `telemetry.py` | Tracing, JSON logs, Prometheus metrics (Part 4) |
| `cli.py` | `migrate`, `dev-secrets`, `seed-demo` |

### 3.2 Wiring: `app.py`

`create_app` builds everything once and keeps it on `app.state`: the settings, the database engine and
session factory, the `Signer` (from `CT_SIGNING_KEY`), and the metrics. `/readyz` checks the database;
`/healthz` only the process. Tests call `create_app(settings, engine)` with a real PostgreSQL.

### 3.3 Who may call: `security.py`

Two bearer tokens with different powers, compared in constant time (`hmac.compare_digest`):

- **admin** (`Admin` dependency): the UI and admin scripts; reads and changes the catalog;
- **gateway** (`GatewayCaller`): fetch bundles and send usage events, nothing else.

Every change also needs **`Actor`**: the `X-Acting-User` header, validated against
`^[A-Za-z0-9._@:-]{1,128}$`. The UI sends `ui:<role>`; scripts send their own name.

### 3.4 Data: `db.py` and `migrations/`

Tables: `teams`, `providers`, `models`, `routes` with ordered `route_targets`, `consumers` with
`consumer_keys` (hash and a short prefix, never the key), `agents`, `mcp_servers`, `suspensions`,
`audit_events`, `usage_events`, `catalog_state` (one row: the version) and `gateway_polls`. Two
constraints carry business rules:

- a **partial unique index** on active suspensions (`WHERE resumed_at IS NULL`): one active suspension
  per asset, even when two operators press the button at once (migration 0002, found by a concurrency test);
- **`UNIQUE (gateway_instance, seq)`** on usage events: ingestion is idempotent.

### 3.5 Changes, approvals and the audit trail: `api.py`

Every change follows one pattern: validate, change rows, call **`record()`**, commit. `record` writes
the audit event and raises the catalog version **in the same transaction**, so there is never a change
without its audit event, and every change produces a new bundle version:

```python
def record(session, actor, action, kind, asset_id, **detail):
    """Write an audit event and raise the catalog version, in the caller's transaction."""
    session.add(
        AuditEvent(actor=actor, action=action, asset_kind=kind, asset_id=asset_id, detail=detail)
    )
    session.execute(
        update(CatalogState).where(CatalogState.id == 1).values(version=CatalogState.version + 1)
    )
```

`asset_routes(...)` registers create, list, get, approve and retire for each typed asset kind
(providers, models, agents, MCP servers, consumers) in one place (ADR-0005). New assets start as
`draft`. The **approval chain** lives in small checks:

```python
def _approve_model(session, model):
    if model.provider.lifecycle_state != APPROVED:
        raise unprocessable(f"provider '{model.provider_id}' must be approved first")
    priced = model.price_in_per_mtok_usd > 0 or model.price_out_per_mtok_usd > 0
    if priced and model.provider.daily_cap_usd is None:
        raise unprocessable(...)  # no cap, no paid traffic (L4)
```

`approve_route` requires every target model to be approved; route updates create a new route version.

**Keys** (`issue_key`): `act_live_` + `secrets.token_urlsafe(32)`; only `sha256(secret)` and a short
prefix are stored; the secret is returned once. `revoke_key` sets `revoked_at`, and the hash leaves the
next bundle.

**Suspensions** (`suspend`, `resume`): the asset must exist (`404`), must not already be suspended
(`409`), and a race is caught by the partial unique index (`IntegrityError` → `409`). Each is audited
with the reason.

### 3.6 Building and signing the bundle: `bundle.py`, `signing.py`, `get_bundle`

`build_payload` assembles only **approved** assets: providers; routes whose every target model is
approved (a partly approved route is left out entirely); consumers with at least one unrevoked key,
listing only key hashes and entitlements to served aliases; active suspensions; and `spend_section`
(today's caps, totals and per-instance acks). Prices are converted to nano-USD per token, rounded up.

`Signer.sign` serialises the payload as canonical JSON (sorted keys, no spaces), signs those bytes with
Ed25519 and returns the envelope with the bytes inside it, base64-encoded, so the gateway verifies
exactly what was signed.

`get_bundle` reads the version and the contents in **one `REPEATABLE READ` transaction**, so they
always match. If the gateway's `If-None-Match` equals the current version, it answers `304` with a
signed heartbeat in headers; otherwise `200` with the signed bundle. Either way it records the poll in
`gateway_polls` (the UI's gateway-freshness view).

### 3.7 Usage and spend: `ingest_usage`, `spend`

`ingest_usage` inserts a batch with `ON CONFLICT (gateway_instance, seq) DO NOTHING` and raises the
catalog version only if a *priced* event arrived (so free traffic doesn't churn bundles). `spend` reports
one Dubai day per provider and per consumer for the UI and dashboards.

### 3.8 Command line: `cli.py`

`migrate` (Alembic upgrade, run by the container at start), `dev-secrets` (signing key, tokens and
passwords as `.env` lines), and `seed-demo` (the synthetic demo catalog, created and approved, with one
key per consumer printed once).

### 3.9 The UI: `services/ui/src/act_ui/`

The UI is part of the Control Tower layer but a separate service with no database: it calls the Control
Tower API only (ADR-0010), with the admin token, and sends the signed-in person as
`X-Acting-User: ui:<role>`.

| Module | Responsibility |
|---|---|
| `app.py` | `create_app`: routes, security headers, session middleware, error pages |
| `auth.py` | The three roles and their permissions, login, CSRF tokens |
| `passwords.py` | scrypt hashing (standard library), constant-time verification |
| `ctclient.py` | The Control Tower client and its error translation |
| `settings.py` | Settings; the UI receives password **hashes** only |
| `templates/`, `static/` | Jinja2 pages, CSS, vendored htmx 2.0.11 |

Every page calls `require(request, action)`: `view` (viewer), `suspend` (operator) or `onboard`
(admin). Every form carries a CSRF token checked by `check_csrf`; login clears the session and issues a
new token. A middleware adds the Content-Security-Policy (no inline script or style), `X-Frame-Options`,
`nosniff`, `Referrer-Policy` and `Cache-Control: no-store`. Onboarding makes three API calls (create,
approve, issue key) and shows the key once; the kill switch validates suspension IDs before building
an API path, and needs a tick box for a global stop.

### 3.10 Tests to read

`services/control-tower/tests/test_catalog.py` (approval chain), `test_keys_and_suspensions.py`,
`test_edges.py` (races, rollbacks), `test_bundle.py` and `test_bundle_contract.py` (the Python half of
the cross-language contract), `test_spend.py`; `services/ui/tests/` (roles, CSRF, headers, a fake
Control Tower in `uikit.py`); `tests/integration/test_2_ui.py` (the UI on the real stack, and in
Chromium).

---

## Part 4 — Observability

![Telemetry](../diagrams/svg/hld-uc05-telemetry.svg)

### 4.1 Gateway: `internal/telemetry/telemetry.go` and the handler

**Traces.** `SetupTracing` creates the tracer provider with the service name and version, a
`ParentBased(TraceIDRatioBased)` sampler (a caller's sampling decision is respected), an OTLP/HTTP
exporter with batching when an endpoint is set, and W3C Trace Context propagation. The handler creates
three nested spans per successful chat request, following the OpenTelemetry GenAI conventions:

```text
POST /v1/chat/completions   (server span in governed: request ID, status, error code)
└─ chat <alias>             (gen_ai.operation.name, gen_ai.request.model, route version, consumer, team)
   └─ POST /v1/messages     (client span: provider, model, input/output tokens, cost in USD)
```

**Metrics.** `NewMetrics` registers request counts, total duration, gateway overhead (provider time
excluded), provider duration, tokens, cost, and three gauges read at scrape time: bundle age, bundle
version and usage backlog. Labels are bounded (consumer, alias from the *resolved* route, provider,
model, status, error code), never request or trace IDs. `ObserveWithExemplar` attaches the trace ID to
latency observations as a Prometheus **exemplar**, which links a point on a chart to its trace.

**Logs.** `slog` JSON on stdout, one `request.completed` line per request with request ID, trace and
span IDs, policy version, consumer, alias, route, tokens and cost, never content. `Server-Timing` gives
the same split of gateway and provider time to the caller.

### 4.2 Control Tower: `telemetry.py`

`tracer_provider` mirrors the gateway's sampler and exporter. `instrument` adds FastAPI and SQLAlchemy
instrumentation, excluding noisy endpoints (`healthz`, `readyz`, `metrics`, and the 15-second bundle
polls). `JsonFormatter` writes one JSON object per log line with the current trace IDs; uvicorn's own
access log is replaced by `access_log_middleware`, which records the route template (bounded labels),
status, latency, the acting user and the gateway ID. `Metrics.watch_spend` adds a collector that reads
today's spend and caps from the database at scrape time.

### 4.3 Collection: `deploy/compose/observability/`

- **`otel-collector.yaml`**: two pipelines. *Traces*: OTLP receiver → memory limiter → batch → Tempo.
  *Logs*: the `filelog` receiver reads Docker's JSON log files, unwraps Docker's envelope, parses our
  JSON lines, moves `service` to `service.name`, lifts `trace_id` and `span_id` into the log record's
  trace context, then → Loki. Non-JSON lines (such as PostgreSQL's) are kept as text. The collector runs
  as root with the log directory mounted read-only, the one documented exception (ADR-0029).
- **`prometheus.yml`**: scrapes the gateway's internal port 9464, the Control Tower and the collector
  every 5 seconds; exemplar storage is enabled on the command line.
- **`tempo.yaml`**: local trace storage for the demo.
- **`grafana/provisioning/datasources/datasources.yaml`**: the three data sources linked both ways:
  Prometheus exemplars → Tempo, Tempo traces → Loki logs (by trace ID), Loki log lines → Tempo.

### 4.4 Dashboards as code: `tools/grafana/build_dashboards.py`

Small functions (`panel`, `dashboard`, `p95`) generate the three dashboards (Gateway overview, Providers,
Consumers and spend) as JSON into `deploy/compose/observability/grafana/dashboards/`. A test checks the
JSON files match the generator and that every query uses a metric the services really publish.

### 4.5 Tests to read

`gateway/internal/httpapi/telemetry_test.go` (span tree, no content on spans, bounded labels,
Server-Timing), `services/control-tower/tests/test_telemetry.py` and `test_dashboards.py`, and
`tests/integration/test_2_telemetry.py` (a trace reaches Tempo and its log line reaches Loki on the real
stack).

---

## Appendix A — The mock provider (stand-in for layer 4)

`services/mock-provider/` speaks the subset of the Anthropic Messages API the gateway uses, so the same
adapter code runs in every profile (ADR-0009). `engine.py` produces deterministic replies (including
tool calls); `faults.py` injects latency, errors and rate limits from settings or from directives in the
message text (`[mock:status=529]`, `[mock:latency=5000]`), which the integration tests use to prove the
gateway's error mapping. The official Anthropic SDK is run against it in `test_sdk_fidelity.py`.

## Appendix B — CI, in the order it guards the code

| Job | What it proves |
|---|---|
| `gateway (Go)` | gofmt, vet, race-detector tests, coverage ≥ 80% (91%), short fuzz runs |
| `services (Python)` | Ruff, mypy strict per service, pytest with warnings as errors, coverage ≥ 80% (99%), deployment policy tests |
| `API contract (OpenAPI)` | The consumer contract lints and its examples match its schemas |
| `supply chain (Trivy)` | No fixable HIGH/CRITICAL dependency CVE, no committed secret, no HIGH Dockerfile or Terraform misconfiguration |
| `infrastructure (Terraform)` | fmt and validate for both stacks |
| `container images` | Each image builds, passes the vulnerability gate and gets an SBOM; optional publish to GHCR |
| `integration (Compose stack)` | 39 tests on the real stack: requests, governance, spend, telemetry, outages, UI and a browser |
| `perf` (separate workflow) | k6: gateway overhead p95 < 10 ms, Control Tower API p95 < 300 ms, UI pages p95 < 2 s |
