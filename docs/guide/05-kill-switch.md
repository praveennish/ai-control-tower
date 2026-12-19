# 5. The kill switch

Something has gone wrong: an application's key has leaked, a model has started giving dangerous answers,
a provider is having an incident, or the bank's incident commander wants all AI traffic stopped while
they find out what is happening. The kill switch lets an operator stop exactly the affected thing —
without a deployment, without touching the application, and with a record of who did it and why.

## What can be stopped

There are four kinds of suspension, from narrow to wide:

- a **consumer** — one application stops, every other keeps working;
- an **alias** — one logical model stops for everyone, other aliases keep working;
- a **route** — the route behind an alias stops (when failover arrives in Milestone 3, a suspended route
  will fall back to another; until then the alias returns `403`);
- **global** — all AI traffic through the platform stops.

Suspending an individual **agent** arrives in Milestone 2, when agents get their own identity. Until
then an agent is identified only by a header it sends itself, which anyone could change, so suspending
"an agent" would be a promise the platform couldn't keep.

## How a suspension reaches the gateway

![Kill switch components](../diagrams/svg/hld-uc06-kill-switch.svg)

![The kill switch page](images/ui-kill-switch.png)

**(1)–(2) The operator acts.** On the UI's **Kill switch** page (or directly through the API) the
operator chooses what to suspend and must give a **reason**. Only the `operator` and `admin` logins
see the form; a `viewer` sees the list of suspensions only. A global stop needs an extra tick box
("I understand a global suspension stops all AI traffic"), so it can't happen by a slip. The call is
`POST /api/v1/suspensions` with, for example,
`{"asset_kind": "consumer", "asset_id": "dispute-assistant", "reason": "key exposed in a ticket"}`,
and the UI sends the signed-in person as `X-Acting-User: ui:operator`.

**(3) The Control Tower records it.** In one transaction it stores the suspension, writes an audit event
with the operator's name and the reason, and raises the bundle version. If the asset doesn't exist the
call fails with `404`; if it is already suspended, with `409`. A unique index in the database guarantees
there is only ever **one active suspension per asset**, even if two operators press the button at the
same moment.

**(4)–(5) The gateways pick it up.** At each gateway's next poll — at most 15 seconds later — the signed
bundle contains the suspension. There is no separate "push" channel; the kill switch uses the same
verified path as every other policy change, so it inherits its signature checks and its fail-closed
behaviour.

**(6)–(7) Requests are refused.** From then on, matching requests get `403 asset_suspended`, before the
gateway even reads the request body.

## The timeline of a suspension

![Kill switch over time](../diagrams/svg/hld-uc06-kill-switch-seq.svg)

The application is working under bundle v7 (1–2). The operator suspends it; the Control Tower stores
and audits the suspension and produces v8 (3). The gateway's next poll asks "newer than v7?" and receives
v8 with the suspension (4–5). The application's next request is refused with `403` (6–7). Later the
operator **resumes** it (`DELETE /api/v1/suspensions/{id}`), which is audited too and produces v9 (8);
after the next poll (9–10) requests succeed again (11–12). In the integration tests, with a two-second
poll, a suspension takes effect in about one second; with the default 15-second poll, the bound is 15
seconds.

## Details that matter

**Who sees what.** The gateway checks suspensions in a fixed order: global first, then the consumer,
then the alias and route. An alias or route suspension is only revealed to callers *entitled* to that
alias; anyone else gets the same `404 model_not_found` as for an alias that doesn't exist. A suspension
should not become a way to discover what is in the catalog.

**What the caller is told.** The error says what kind of thing is suspended ("This model is suspended by
the platform operator"), never the reason. Reasons can contain incident details and belong in the audit
log, not in an application's error message.

**Isolation.** Suspending one consumer changes nothing for others; suspending one alias leaves the
consumer's other aliases working. The integration suite checks each of these.

**If the Control Tower is down.** Suspensions already in the gateway's bundle stay enforced. A *new*
suspension cannot be made until the Control Tower returns — and if it stays away for more than five
minutes, the gateway stops all traffic anyway (chapter 3), which is the strongest stop of all.

## Reading the code

1. [`services/control-tower/src/act_control_tower/api.py`](../../services/control-tower/src/act_control_tower/api.py)
   — `suspend()`, `resume()`, `list_suspensions()`.
2. [`.../db.py`](../../services/control-tower/src/act_control_tower/db.py) — the `Suspension` table and
   its unique index.
3. [`gateway/internal/httpapi/handler.go`](../../gateway/internal/httpapi/handler.go) — `governed()`
   (global and consumer) and the start of `chatCompletions()` (alias and route).
4. [`gateway/internal/bundle/store.go`](../../gateway/internal/bundle/store.go) — `Snapshot.Suspended()`.
5. Tests: [`tests/integration/test_2_governance.py`](../../tests/integration/test_2_governance.py) —
   every kind of suspension against the real stack, including resume and isolation.

## Design records

[UC-6](../hld/uc-06-kill-switch.md) · [005 (why a kill switch, CN-001)](../discussions/005-ibm-control-tower-alignment.md)
· H10–H12 in the [decision log](../decision-log.md)
