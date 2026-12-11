# 009 — Control Tower service and signed policy bundles (Phase 5, step 4)

| | |
|---|---|
| Status | **Done** 2026-12-11 (owner: "yes to both, go ahead with step 4") |
| Output | [`services/control-tower`](../../services/control-tower/README.md) (Python, FastAPI, PostgreSQL); the gateway now reads **only** verified, signed bundles |
| Requirements | A1, A2, A5, B3, L1, M1; D-001; ADR-0005, 0006, 0007, 0008, 0010, 0011, 0022; UC-2, UC-3, UC-6 |

## 1. What was built

**Control Tower API** (`/api/v1`, code-first FastAPI with OpenAPI at `/docs`):

| Area | Endpoints | Notes |
|---|---|---|
| Catalog (A1) | `teams`, `providers`, `models`, `routes`, `consumers`, `agents`, `mcp-servers`: create, list, get, `approve`, `retire` | Typed resources (ADR-0005). Every asset needs an owner, a team and a risk tier. Lifecycle is `draft → approved → retired`. |
| Routes | `PUT /routes/{id}` | New limits or targets create a **new route version**, which callers see in `X-ACT-Route` |
| Consumer keys (B3) | `POST/GET /consumers/{id}/keys`, `DELETE …/keys/{key_id}` | 256-bit `act_live_…` key, **shown once**; only its SHA-256 hash is stored |
| Kill switch (A5) | `POST/GET /suspensions`, `DELETE /suspensions/{id}` | consumer, alias, route or global; duplicates → 409 |
| Audit | `GET /audit-events` | Who, what, when and why, for every change |
| System | `GET /system` | Profile, catalog version, signing key ID, **each gateway's last poll** |
| Bundle (UC-3) | `GET /gateway/bundle` | Ed25519-signed; `If-None-Match` → `304` with a **signed heartbeat** |

**Gateway:** the file stand-in from step 3 is gone. The gateway polls the Control Tower, verifies every
bundle and heartbeat, and only then installs it.

**Operations:** `python -m act_control_tower migrate | dev-secrets | seed-demo`. Docker Compose adds
PostgreSQL. `make dev-secrets` writes a git-ignored `.env`, and `make seed` loads the synthetic demo catalog.

![Signed bundle flow](../diagrams/svg/dev-signed-bundle-flow.svg)

## 2. Evidence

- **60 Control Tower tests against real PostgreSQL.** The schema is built by the Alembic migration, so
  the migration and the models can't drift apart. CI now runs a PostgreSQL service container.
- **Cross-language contract test:** Python signs a bundle and a heartbeat with a test-only key
  (`gateway/internal/bundle/testdata/contract.json`), and the Go tests verify and decode exactly those
  bytes. Tampered payloads, foreign keys, wrong key IDs and a heartbeat passed off as a bundle are all rejected.
- **Live end-to-end run** (Control Tower + PostgreSQL + mock + gateway, OpenAI SDK as the client,
  refresh interval 3 s for the test):

| Action through the Control Tower API | Effect at the gateway |
|---|---|
| Suspend alias `bank-chat-standard` | `403 asset_suspended` after **2.1 s**; `bank-chat-fast` still served |
| Resume it | `200` after 3.0 s |
| Global stop, then resume | `403` after 3.1 s, then `200` after 3.0 s |
| Revoke the FAQ bot's key | `401 invalid_api_key` after 2.6 s |
| Stop the Control Tower (staleness limit 20 s) | Still served at 10 s on the last signed bundle; **`503` at 18 s**; recovered **1 s** after restart |
| Start a gateway with the wrong public key | Never ready (`503`); `security.bundle_signature_invalid` logged on every poll |

The audit log recorded every action with the acting user. With the default 15 s refresh, changes take
effect within 15 s (UC-6).

## 3. Decisions made while building

| # | Decision | Why |
|---|---|---|
| T1 | The **signed bytes travel inside the envelope** (base64), next to the signature | The gateway verifies exactly what was signed. Re-creating "canonical JSON" in a second language is a classic source of signature bugs. |
| T2 | Every signed payload names its `kind` (`bundle` or `heartbeat`) | A valid heartbeat signature can never be replayed as a bundle (domain separation) |
| T3 | The heartbeat travels in **headers** of the `304` | A 304 response must not have a body (RFC 9110) |
| T4 | Freshness = time since the last **verified receipt**, on the gateway's own clock; each bundle or heartbeat must carry a **later `issued_at`** than the last one | Clock skew between hosts doesn't matter (UC-3), and an old signed message can't be replayed to fake freshness |
| T5 | The bundle version is a counter raised **in the same transaction** as every change; the bundle is read in one `REPEATABLE READ` snapshot | The version and the contents always match. No half-applied change is ever signed. |
| T6 | Only **approved** assets and **active** keys go in. A route with any unapproved target is left out **entirely**. Entitlements are trimmed to served aliases. | Fail closed (A2). A partly approved route could change meaning on failover (ADR-0027). |
| T7 | Approval order is enforced: provider → model → route; entitlements only to approved routes | No owner, no approval, no service (UC-2) |
| T8 | Two service tokens with different powers (admin vs gateway), compared in constant time; **`X-Acting-User` is required for every change** | ADR-0008 and ADR-0010. The audit log always names a person. |
| T9 | Agents and MCP servers are registered now and are **not** in the bundle | A1 in M1; enforcement comes in M2 (B13, MCP gateway) |
| T10 | Tests use real PostgreSQL, not SQLite; the migrations build the test schema | Tests exercise the same database and the same migration as production |
| T11 | `make dev-secrets` writes a git-ignored `.env`; demo keys are printed once by `seed-demo` | No secrets in git or images (ADR-0022), even in dev |
| T12 | The unsigned file source was **removed** from the gateway | No back door: the only way to govern traffic is a verified bundle |
| T13 | Audit events are written in the same transaction as the change | No change without its audit record. Hash-chaining comes in M2 (F1). |
| T14 | Control Tower API errors use FastAPI's standard format (`detail`; 422 for validation) | It's an internal API (ADR-0011); the consumer API keeps its own error envelope |

## 4. Question resolved — CN-004 (**Agreed** 2026-12-11)

**Q1. `expires_at` in the bundle header.** UC-3 lists `expires_at` (= issued_at + max staleness) in the
bundle header. I left it out, because the gateway measures age from **its own receipt time** (T4, and UC-3's
own clock-skew rule). A Control Tower–computed expiry would invite exactly the cross-host clock comparison
UC-3 rejects, and the Control Tower doesn't know each gateway's staleness setting.
**Recommendation:** remove `expires_at` from UC-3 through a small change note (CN-004). The `Spend` section
and quotas arrive with step 5, as planned.

**Decision (owner, 2026-12-11): "Yes".** CN-004 was applied to the UC-3 bundle-contents table. No code
change was needed: the bundle never contained `expires_at`.

## 5. Learning

- **Why sign at all, if the channel is internal?** Signing proves *who* made the policy, wherever the
  bytes travelled: a proxy, a cache or a compromised host can't forge it. This is also an audit talking point.
- **Why can't an attacker just replay yesterday's bundle?** Each bundle and heartbeat must be newer than the
  last one accepted (T4), so old signed messages are useless.
- **Why the `304` heartbeat?** Without it, a quiet catalog would look stale and the gateway would wrongly
  fail closed. It's cheap: three headers, no body.

More reading:
- [Ed25519 (RFC 8032)](https://www.rfc-editor.org/rfc/rfc8032) and [Go `crypto/ed25519`](https://pkg.go.dev/crypto/ed25519)
- [HTTP conditional requests: ETag, If-None-Match, 304 (RFC 9110 §13)](https://www.rfc-editor.org/rfc/rfc9110#name-conditional-requests)
- [The Update Framework (TUF)](https://theupdateframework.io/): the industry reference for signed, fresh, replay-safe metadata
- [SQLAlchemy 2.0 ORM](https://docs.sqlalchemy.org/en/20/orm/) and [Alembic tutorial](https://alembic.sqlalchemy.org/en/latest/tutorial.html)
- [PostgreSQL transaction isolation](https://www.postgresql.org/docs/16/transaction-iso.html)

## 6. What changed elsewhere

- `gateway/`: `bundle/signed.go`, `bundle/http.go`; Store freshness by receipt, replay checks, heartbeats;
  new settings `GATEWAY_CT_URL`, `GATEWAY_CT_TOKEN`, `GATEWAY_BUNDLE_PUBLIC_KEY`, `GATEWAY_ID`.
- `deploy/compose/docker-compose.yml`: PostgreSQL, Control Tower settings, gateway → Control Tower. `dev-bundle.json` removed.
- `Makefile`: `dev-secrets`, `seed`. CI: PostgreSQL service for the Python job.
- Control Tower Dockerfile: migrates, then serves.
