# 3. Signed policy and failing closed

Chapter 1 introduced the two paths: requests are decided in the gateway's memory, and policy reaches
the gateway in the background. This chapter opens up the background path. It answers three questions:
how does a change made in the Control Tower reach every gateway; how does the gateway know the policy
really came from the Control Tower and is current; and what happens when the Control Tower can't be
reached?

## What the policy bundle is

The **policy bundle** is a single JSON document that contains everything a gateway needs to decide any
request on its own:

- the approved **providers** (where to send calls, which secret to use, region);
- the approved **routes**: each alias, its version, its limits, and the models behind it with their
  prices and capabilities;
- the approved **consumers**: their key *hashes* (never keys) and the aliases each may use;
- the active **suspensions** (the kill switch);
- today's **spend** per capped provider (chapter 6);
- a header: a version number, the time it was issued, and the run profile.

Only **approved, owned, complete** things go in. Anything missing from the bundle is refused by the
gateway, so the safe default — "not in the bundle" — is also the default for anything new, draft or
retired. A route is left out entirely if any of its models is not approved, because a partly approved
route could change meaning when failover arrives later.

## How a bundle gets to the gateway

![Bundle sync components](../diagrams/svg/hld-uc03-bundle-sync.svg)

**(0) The Control Tower loads its signing key.** At start-up the Control Tower reads a private Ed25519
key. In development it comes from a git-ignored `.env` file made by `make dev-secrets`; in the cloud it
will come from AWS SSM. The matching **public** key is given to every gateway as configuration. Only the
Control Tower can sign; anyone with the public key can verify.

**(1) The gateway polls every 15 seconds.** It sends `GET /api/v1/gateway/bundle` with its own service
token (a gateway token can fetch bundles and send usage, nothing else) and, after the first time, an
`If-None-Match` header saying "I already have version 42".

**(2) The Control Tower takes a consistent snapshot.** It reads the current version number and the
catalog in a single database transaction (`REPEATABLE READ`), so the version always matches the content.
Every change in the Control Tower — an approval, a suspension, a key revocation, a cap change, and each
batch of priced usage — raises the version **in the same transaction as the change itself**. That is
what makes "version 42" mean one exact state.

**(3) The Control Tower answers in one of two ways.** If the gateway already has the latest version, the
answer is `304 Not Modified` with a small **signed heartbeat** in its headers: "version 42 is still
current, as of this time". Otherwise the answer is the full bundle, signed. Both are explained below.

**(4)–(5) Requests are judged by bundle age.** While the gateway's proof of freshness is under five
minutes old, requests are decided normally (5a). Beyond that, every request gets
`503 governance_unavailable` (5b).

## Signing: what is signed, and why this way

![Signed bundle flow](../diagrams/svg/dev-signed-bundle-flow.svg)

Follow the numbers. An operator suspends something (1); the Control Tower stores it with an audit record
and raises the version from 6 to 7 in one transaction (2) and confirms (3). At its next poll the gateway
asks "anything newer than 6?" (4). Because the catalog changed, the Control Tower reads the approved
state (5) and sends back a signed envelope (6):

```json
{"format": "act.signed.v1",
 "key_id": "94a607116506b996",
 "payload": "eyJjb25zdW1lcnMiOlt7...",
 "signature": "u7Qk...=="}
```

The `payload` is the bundle itself: canonical JSON (keys sorted, no spaces), base64-encoded. The
signature covers exactly those bytes. The gateway (7) checks the key ID is the one it trusts, verifies
the Ed25519 signature over the payload bytes, decodes the JSON **strictly** (an unknown field is
rejected: the gateway never enforces a policy it can only partly understand), checks that the payload
says `"kind": "bundle"`, checks that it was issued **after** the bundle it already holds, validates its
contents, and only then swaps it in with one atomic pointer update. Requests in flight keep using the
old snapshot; new requests see the new one; nothing ever sees half a bundle.

When nothing changed, the answer is (8): `304` with three headers — a key ID, a base64 heartbeat
payload `{"kind": "heartbeat", "version": "7", "issued_at": "…"}` and its signature. A 304 response may
not carry a body, which is why the heartbeat travels in headers. The gateway verifies it the same way
and (9) renews its freshness without downloading anything.

Three details in this design each close a specific hole:

- **The signed bytes travel inside the envelope.** The gateway verifies exactly what was signed. The
  alternative — re-creating "canonical JSON" in Go to check a signature made in Python — is a classic
  source of bugs where two languages disagree about one character.
- **Every signed payload names its kind.** Without that, a valid heartbeat signature could be replayed
  as if it were a bundle.
- **Issue times must always increase.** The gateway refuses any bundle or heartbeat not issued after the
  last one it accepted. So an attacker who recorded yesterday's bundle cannot replay it to keep a
  gateway "fresh" or to undo a suspension.

If any check fails, the gateway keeps its last good bundle, writes a log event marked
`security.bundle_signature_invalid`, and tries again at the next poll.

## Failing closed: the age clock

![Bundle sync over time](../diagrams/svg/hld-uc03-bundle-sync-seq.svg)

Read this sequence from the top.

**Start-up (1–3).** A new gateway holds no policy, so it refuses every request with a `503` and reports
"not ready" on `/readyz`. Its first poll fetches the bundle, it verifies and installs it, and it becomes
ready. It never serves with an empty or default policy.

**Steady state (4–5, in the loop).** Every 15 seconds: "I have v1" → "`304`, still current" with a signed
heartbeat. Each verified heartbeat resets the gateway's age clock.

**The Control Tower goes down (6).** Polls fail. The gateway keeps the last verified bundle and its age
clock keeps running. A request three minutes in (7–8) is still allowed — **and still fully governed**:
every suspension, revocation and entitlement in that bundle is enforced. Only new changes are impossible
while the Control Tower is away.

**The limit passes (9–10).** At five minutes and one second, the same request gets
`503 governance_unavailable` with a `Retry-After` header. The gateway would rather refuse than serve on
a policy that might no longer reflect reality — for example, a key revoked in the last five minutes.

**Recovery (11–14).** The Control Tower returns; the next poll gets a signed heartbeat (or a new bundle
if something changed); the age clock resets and requests succeed again, within seconds.

The clock measures time **since the gateway last received a verified bundle or heartbeat**, using the
gateway's own clock. It does not compare the Control Tower's timestamp with the gateway's time, because
two servers' clocks are never quite in agreement; comparing them would make the gateway fail early or
late depending on clock drift.

Why five minutes? Short enough that a change made during an outage can't be bypassed for long; long
enough that a Control Tower restart or a brief network problem is invisible to applications. It is a
setting (`POLICY_MAX_STALENESS`); the integration tests use 12 seconds to run quickly.

## How we know it works

The cross-language **contract test** signs a bundle in Python with a test-only key and stores it in
`gateway/internal/bundle/testdata/contract.json`; the Go tests verify and decode exactly those bytes, and
reject tampered, foreign-key, wrong-key-ID and kind-swapped versions. If either side changes the format,
one side's tests fail. The **integration suite** stops the real Control Tower container: requests keep
succeeding at a third of the limit, fail with `503` just before the limit passes (11.8 s into a 12 s
limit in CI), and recover seconds after the Control Tower restarts. A second gateway configured with the
wrong public key never becomes ready and never serves a request.

## Reading the code

1. [`services/control-tower/src/act_control_tower/bundle.py`](../../services/control-tower/src/act_control_tower/bundle.py)
   — `build_payload()` decides what goes into a bundle.
2. [`.../signing.py`](../../services/control-tower/src/act_control_tower/signing.py) — canonical JSON and
   the envelope.
3. [`.../api.py`](../../services/control-tower/src/act_control_tower/api.py) — `get_bundle()`: the
   snapshot, `If-None-Match`, and the 304 heartbeat.
4. [`gateway/internal/bundle/http.go`](../../gateway/internal/bundle/http.go) — the poll.
5. [`gateway/internal/bundle/signed.go`](../../gateway/internal/bundle/signed.go) — verification.
6. [`gateway/internal/bundle/store.go`](../../gateway/internal/bundle/store.go) — `Install()`, `Touch()`,
   `Current()`: replay checks, the atomic swap and the age clock.

## Design records

[UC-3](../hld/uc-03-policy-bundle-sync.md) · [ADR-0006](../adr/0006-pull-based-signed-policy-bundle.md) ·
[ADR-0007 / D-001](../adr/0007-bounded-staleness-then-fail-closed-d-001.md) ·
[009 Control Tower and signed bundles](../discussions/009-control-tower-service.md)
