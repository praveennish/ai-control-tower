# 010 — Hard daily spend cap (Phase 5, step 5)

| | |
|---|---|
| Status | **Done** 2026-12-18 (owner: "Go ahead with step 5"); CN-005 **agreed** 2026-12-18 |
| Output | `gateway/internal/spend` (ledger, usage flusher); Control Tower usage ingestion, caps, spend view; migration 0003 |
| Requirements | L4, N17, H1 (foundation), H2 (foundation); UC-4; ADR-0018 |

## 1. What was built

![UC-4 spend cap](../diagrams/svg/hld-uc04-spend-cap.svg)

**Gateway:**
- Before a paid call it **reserves the worst case**: (estimated input tokens × input price) +
  (`max_tokens` × output price).
- It refuses with **`429 spend_cap_exceeded`** when this would cross the cap. The cap check is:

  ```text
  spent counted by the Control Tower (signed bundle)
  + this gateway's costs the Control Tower hasn't counted yet
  + open reservations
  + this request's worst case   <=   the provider's daily cap
  ```

- `Retry-After` is the number of seconds until midnight in Asia/Dubai.
- After the call it **settles the actual cost** from the provider's reported usage. Every call is
  metered as a usage event (no prompt text), and the events are delivered to the Control Tower every
  5 s, in order and safe to resend.

**Control Tower:**
- `POST /api/v1/gateway/usage-events`: idempotent per gateway instance and sequence number.
- Per-provider `daily_cap_usd`, changed through `PUT /providers/{id}/cap` (audited).
- The signed bundle carries a **spend section**: today's cap and counted spend per provider, plus each
  gateway instance's last counted event.
- `GET /api/v1/spend`: per provider against its cap, and per consumer, for any Asia/Dubai day.

**Demo:** `make seed` adds `bank-chat-premium`. It is a mock that charges Opus-like prices (USD 4/20
per million tokens) with a USD 0.05 cap, so the cap can be demonstrated at zero real cost.

## 2. Evidence

- **Gateway:** ledger tests cover the cap boundaries, fail-closed with no cap, settlement, release,
  acknowledgement, other gateways' acks, undelivered events, Dubai midnight and calls across midnight.
  The key test sends **200 concurrent reservations** and checks they **never exceed the cap**. Handler
  tests cover 429 with `Retry-After` (43200 s at noon in Dubai), check order, each outcome's charge,
  40 concurrent paid requests staying under the cap, and no leaked reservations. Usage-flusher tests
  cover order, retry, shutdown flush and an unreachable Control Tower.
- **Control Tower:** 36 new tests on real PostgreSQL. They cover money conversion and day boundaries,
  idempotent ingestion, version bumps only for priced usage, validation (including rejecting a
  `prompt` field), cap rules, the bundle's spend section, and the spend view.
- **Integration** (real stack, 3 new tests): a USD 0.002 cap allowed **4 paid requests, then 429**. The
  Control Tower counted **USD 0.001528 of 0.002**, which matches the arithmetic. Free aliases kept working.
  Raising the cap through the API took effect within one poll. Every call was metered.
- Totals: Go 292 cases (92.6%), Python 217 tests (99%), integration 28; all green.

## 3. Decisions made while building

| # | Decision | Why |
|---|---|---|
| P1 | Money is whole **nano-USD integers** (10⁻⁹ USD); prices are converted once and **rounded up** | Exact cap checks; no floating-point drift. USD 0.10 per million tokens = 100 nano-USD per token. |
| P2 | Asia/Dubai is a **fixed UTC+4** | Dubai has no daylight saving, and the gateway's minimal image has no time-zone database |
| P3 | The cap is **per provider** (`daily_cap_usd`). A priced model can't be approved unless its provider has a cap, and the gateway treats a priced target with no cap as cap 0. | "No cap, no paid traffic", enforced twice (fail closed) |
| P4 | Input tokens are estimated from the **request size** (bytes ÷ 3.5) | Always an overestimate (JSON punctuation adds bytes, not tokens), so the reservation is safe |
| P5 | Charges per outcome: success → actual usage; **timeout → the worst case**; provider error → 0; request never sent → released | A timed-out call may still have been billed, so assume it was (fail closed) |
| P6 | **No double counting:** the bundle says which of each gateway's events it already counts (`acks`); the gateway adds only newer ones, and events it never delivered always count | The cap stays exact on one gateway even while totals are in flight |
| P7 | Gateway instance = `GATEWAY_ID` + a per-start random suffix; the Control Tower ignores a repeated (instance, sequence) | Safe resends; no collisions after a restart |
| P8 | Only **priced** usage raises the bundle version | Free traffic doesn't force bundle downloads |
| P9 | Every provider call is metered (free, failed and timed-out ones too); refused requests aren't (logs cover them) | H1 metering per request, without prompt text (C7) |
| P10 | A call that crosses midnight is charged to the **day it started** | Its reservation was made against that day's cap |
| P11 | Cap changes are audited; a cap can't be removed while a priced model is approved | No route is ever left priced but uncapped |
| P12 | Pending usage is flushed on shutdown; a crash can lose up to one flush interval (5 s) of events | A known, bounded gap. The gateway's own reservations still protect the cap while it runs. |

**Across several gateways** (not in the demo), overshoot is bounded by one bundle interval, as UC-4 says.
Each gateway's own share is exact.

## 4. Change note CN-005 (**Agreed** 2026-12-18, owner: "Approve and start step 6")

Applied to 002 §4 and §7 and to the UC-3 bundle-contents table. `trace_id` was added to usage events
in step 6. The frozen API description (002) was updated to match what was built:

| Where | Frozen text | Built | Why |
|---|---|---|---|
| §7 usage event fields | `cost_usd`, `ts`, `trace_id` | `cost_nano_usd` (integer), `day`, `at`, plus `gateway_instance`, `seq`, `route_version`; `trace_id` arrives with telemetry (step 6) | Exact money (P1), idempotent resends (P7), the business day (P10) |
| §4 providers | no cap field | `daily_cap_usd` | L4 per provider (P3) |
| new | — | `PUT /api/v1/providers/{id}/cap`, `GET /api/v1/spend` | Operators change caps without a deploy; L4 and H1 need a spend view |
| UC-3 bundle contents | Spend: `spent_today`, `cap`, `day` | `spend.day`, `spend.providers.{id}.cap_nano_usd / spent_nano_usd`, `spend.acks` | Same meaning, exact units, plus acks (P6) |

## 5. Learning

- **Why reserve before the call?** Checking after the call lets 20 parallel requests all see "USD 4.99
  spent" and all go ahead. Reserving the worst case first makes the cap hard. The tests prove it with
  200 concurrent requests.
- **Why integers for money?** `0.1 + 0.2 != 0.3` in floating point. A cap that is "almost" hard isn't
  hard.
- **Exactly-once delivery is a myth; idempotence makes it safe.** The gateway may send a batch twice,
  and the Control Tower ignores what it already has.

More reading:
- [Anthropic pricing and token usage](https://docs.anthropic.com/en/docs/about-claude/pricing)
- [Idempotency keys (Stripe engineering)](https://stripe.com/blog/idempotency)
- [What every programmer should know about floating-point](https://floating-point-gui.de/)
- [PostgreSQL `INSERT … ON CONFLICT`](https://www.postgresql.org/docs/16/sql-insert.html#SQL-ON-CONFLICT)
