# 4. Onboarding and the catalog

The gateway only ever serves what the catalog allows. This chapter explains how things get into the
catalog — a provider, a model, a route, an application and its key — and why each step exists. The
principle throughout is **no owner, no approval, no service**.

## What the catalog holds

The Control Tower keeps a typed catalog: one kind of record per kind of asset, each with its own
fields and rules.

- A **team** owns things and carries a cost centre, so spend can be attributed.
- A **provider** is a place models are served from: its type (the mock or Anthropic), its address, the
  *name* of the secret holding its API key (never the key), its region, whether it is resident in the
  UAE, and — if it charges money — a daily spending cap.
- A **model** is one provider model with its prices per million tokens, the highest data
  classification it may receive, and what it can honour (sampling parameters, forced tool calls).
- A **route** maps an alias such as `bank-chat-standard` to one or more models, with token limits, and a
  version number.
- A **consumer** is an application, with the aliases it is entitled to.
- **Agents** and **MCP servers** (tool servers) are registered too: who owns them, what they are for,
  which models and tools they use. They are recorded now and enforced from Milestone 2.

Every one of these carries an **owner**, a **team**, a **risk tier** and a **lifecycle state**: `draft`,
`approved` or `retired`. Records are created as drafts. Only approved things reach the gateway.

## The approval chain

![Catalog lifecycle](../diagrams/svg/guide-catalog-lifecycle.svg)

The diagram reads top to bottom, and each arrow is a rule the Control Tower enforces.

**Every asset names an owner and a team.** The API rejects a record without them. When something goes
wrong at 2 a.m., someone owns it.

**(1) The provider is approved first.** A model cannot be approved while its provider is still a draft
or has been retired. And if a model has a price, its provider must have a **daily cap** before the model
can be approved: there is no way to make a paid model available without a budget behind it (chapter 6).

**(2) Then the model.** Approving a model makes it eligible to sit behind a route.

**(3) Then the route.** A route can only be approved when every model behind it is approved. Changing a
route's models or limits later creates a **new version** (version 2, 3, …); callers see which version
served them in the `X-ACT-Route` header, which is how a change can be traced to the requests it
affected.

**(4) A consumer may only be entitled to approved routes.** Entitling an application to an alias that
doesn't exist, or isn't approved, is refused. Entitlements are the list of aliases an application may
call; everything else looks to it as if it doesn't exist (`404`).

**(5) The application gets a key.** Only the key's SHA-256 hash goes into the database and the bundle.

When all of this is approved, the next bundle carries it, and every gateway enforces it within one poll.
Retiring anything takes it out of the next bundle — retire a provider and every route on it disappears
from the gateways.

## Onboarding an application, step by step

![Onboarding](../diagrams/svg/hld-uc02-onboarding.svg)

This is the planned flow through the Control Tower UI (the UI arrives in step 6b; today the same calls
are made to the Control Tower API, or by `make seed` for the demo data).

**(1)–(3) Create the consumer.** The admin fills in the onboarding form: name, owning team, risk tier,
and the aliases the application needs. The UI calls `POST /api/v1/consumers`. The Control Tower checks
the owner, the team and that every alias is an approved route, then stores it as a draft. An approval
step (`POST …/approve`) makes it active.

**(4)–(7) Issue a key.** `POST /api/v1/consumers/{id}/keys`. The Control Tower generates a key with 256
bits of randomness and the prefix `act_live_`, stores its SHA-256 hash and the first few characters (so
an admin can recognise it in a list), and returns the full key **once**. It is never shown again and
cannot be retrieved: if it is lost, a new key is issued and the old one revoked.

**(8)–(9) The gateways learn about it.** Issuing the key raised the catalog version, so at the next poll
each gateway receives a bundle containing the new hash and the consumer's entitlements.

**(10)–(12) First call.** The admin hands the key to the application team through an approved channel.
The first call succeeds and is attributed to that consumer and team in usage, metrics and logs.

Revoking a key (`DELETE …/keys/{key_id}`) works the same way in reverse: the hash leaves the next bundle,
and the key stops working at every gateway within one poll.

**Why SHA-256 and not a password hash such as bcrypt?** Password hashes are deliberately slow to protect
weak, human-chosen passwords. These keys are 256-bit random values that nobody can guess, so slow
hashing would add latency to every request without adding security. A fast hash is the right tool, and
it lets the gateway look keys up in constant time.

## Who may change the catalog, and the audit trail

The Control Tower API has two kinds of caller, each with its own service token. The **admin token**
(held by the UI and admin scripts) can read and change the catalog. The **gateway token** can only fetch
bundles and report usage. Tokens are compared in constant time, so response timing reveals nothing about
a wrong token.

Every change must also name the **person** acting, in the `X-Acting-User` header — the UI passes the
logged-in user. The change and an **audit event** (who, what, which asset, when, and any reason given)
are written in the **same database transaction**, so there is never a change without its audit record.
`GET /api/v1/audit-events` lists them; Milestone 2 adds a hash chain so the log can be proven
untouched.

## Reading the code

1. [`services/control-tower/src/act_control_tower/db.py`](../../services/control-tower/src/act_control_tower/db.py)
   — the tables: what each asset holds.
2. [`.../schemas.py`](../../services/control-tower/src/act_control_tower/schemas.py) — what the API
   accepts (unknown fields are rejected).
3. [`.../api.py`](../../services/control-tower/src/act_control_tower/api.py) — `asset_routes()` (create,
   list, approve, retire for each kind), `_approve_model()` and `approve_route()` (the approval chain),
   `issue_key()`, `record()` (audit plus version bump).
4. [`.../security.py`](../../services/control-tower/src/act_control_tower/security.py) — the two tokens
   and the acting user.
5. [`.../cli.py`](../../services/control-tower/src/act_control_tower/cli.py) — `seed_demo()` builds the
   demo catalog in exactly this order.

## Design records

[UC-2](../hld/uc-02-consumer-onboarding.md) · [ADR-0005 typed catalog](../adr/0005-typed-catalog-resources.md) ·
[ADR-0008 service tokens](../adr/0008-service-token-for-gateway-to-control-tower-auth-mtls-deferred.md) ·
[009](../discussions/009-control-tower-service.md)
