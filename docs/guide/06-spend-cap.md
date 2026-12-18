# 6. The hard daily spend cap

A bank can't let a looping agent or a misbehaving application run up an unlimited bill with a model
provider overnight. Every provider that charges money has a **daily cap** in US dollars, and the
gateway guarantees that the day's spend stays under it. This is a **hard** cap: the request that
would cross the line is refused *before* it is sent, rather than noticed afterwards on an invoice.

This chapter explains how that guarantee is kept on a busy gateway with many requests in flight, and
how several gateways share one budget.

## The idea in one sentence

Before each paid call, the gateway **reserves the most the call could possibly cost**; after the call,
it replaces the reservation with **what the call actually cost**. A request is allowed only if
everything already spent, everything reserved, and this request's worst case together fit under the cap.

Because the worst case is reserved first, no combination of concurrent requests can push the total
over the cap, however long the provider takes to answer. The price of this guarantee is that the
last few cents of the budget may go unused, because a request is refused when its *worst* case
doesn't fit, even if its real cost would have.

## How money flows

![Spend cap](../diagrams/svg/hld-uc04-spend-cap.svg)

**(1) A request arrives** for a paid alias. By the time the spend check runs, the gateway has already
done the other checks from chapter 2: the key is valid, nothing is suspended, the request is
well-formed, the caller is entitled, and the route limits have fixed `max_tokens`.

**(2) The gateway works out the worst case and tries to reserve it.** The worst case is:

```text
estimated input tokens × input price  +  max_tokens × output price
```

The real number of input tokens is only known after the provider replies, so the gateway
**overestimates** it from the request's size: one token for every 3.5 bytes of the request body.
Real tokenizers average about four characters per token, and JSON punctuation adds bytes but not
tokens, so the estimate is always on the high side. The output can never be more than `max_tokens`,
which the route limits already enforce.

If the reservation doesn't fit, the answer is **(2a)** `429 spend_cap_exceeded` with a `Retry-After`
header counting the seconds to midnight in Dubai, when the cap resets. Free aliases (models with no
price) are never affected: their worst case is zero.

If it fits, **(2b)** the reservation is held and the provider is called.

**(3)–(4) The call is settled.** The provider's reply carries the real token counts. The gateway
computes the real cost, removes the reservation, and records a **usage event**: who called, which
alias and model, tokens in and out, cost, status, latency and trace ID — never the prompt or the
reply. The same cost is written to the request's trace (`act.cost_usd`), to its completion log line
and to the `act_gateway_cost_usd_total` metric (chapter 7).

**(5)–(6) Usage reaches the Control Tower.** In the background, about every 5 seconds, the gateway
sends its new usage events to the Control Tower, which stores them in PostgreSQL. Each event carries
the gateway's instance name and a sequence number, and the database ignores a pair it has already
seen. So if a delivery fails half-way and is sent again, nothing is counted twice.

**(7) The authoritative total comes back in the bundle.** When priced usage arrives, the Control
Tower raises the bundle version. At their next poll, every gateway receives a signed `spend` section
with, for each capped provider: the cap, the total spent today, and — per gateway instance — the last
sequence number that total already includes (the **ack**).

## The ledger: counting without double counting

Each gateway keeps a small in-memory **ledger**. When it decides whether a reservation fits, it adds
up four things for that provider and that day:

1. **what the Control Tower has counted** — `spent` from the latest bundle;
2. **this gateway's own events the Control Tower hasn't counted yet** — those with a sequence number
   after this gateway's ack, plus any event not yet delivered at all;
3. **open reservations** — calls in flight right now;
4. **this request's worst case.**

The total must be no more than the cap.

The ack is what prevents double counting. Without it, an event would be counted once by the Control
Tower (in `spent`) and again by the gateway (as its own recent event). With it, the gateway drops
events from its own count exactly when the bundle says they are included in `spent`. An event the
gateway hasn't delivered is **always** counted locally, whatever the ack says: an earlier bug review
found that a wrong ack could otherwise make the gateway forget spend it had never reported.

All of this sits behind one lock, so two concurrent requests can't both see room for the last
reservation. The Go race detector and a concurrency test with many parallel requests check exactly
that.

## Several gateways, one budget

Each gateway knows its own spend immediately, and the others' spend only through the bundle. So two
gateways could each fill the remaining budget in the same 15-second window before either hears about
the other. The overshoot is bounded: at most what the *other* gateways can reserve in one poll
interval. For Milestone 1 there is one gateway on one server, and the cap is exact. If the bank needs
an exact cap across many gateways, the next step is a shared counter (for example in Redis); that
trade-off is recorded in ADR-0018.

## What each outcome costs

What is charged depends on how the call ends, and each choice errs on the side of the cap:

- **Success** — the real cost, from the provider's token counts.
- **The provider times out** — the **full worst case**. The provider may have done, and billed, the
  work even though no answer arrived, so the gateway assumes it did.
- **The provider returns an error** — nothing: providers don't bill failed requests.
- **The request can't be translated for the provider** (found before anything is sent) — the
  reservation is simply released; no event is recorded.

## Details that keep the numbers exact

**Whole nano-dollars, never floating point.** All money is an integer number of nano-USD
(one-billionth of a dollar). A price of USD 1 per million tokens is 1,000 nano-USD per token. Prices
and caps are converted with rounding **up**, so any rounding error tightens the cap rather than
loosening it. Floating-point totals would drift by tiny amounts that make "exactly at the cap" an
unreliable test.

**The Dubai business day.** The day runs midnight to midnight in Dubai (UTC+4; the UAE has no
daylight saving). Both services use a fixed +4 offset, partly because the gateway's minimal container
image carries no time-zone database. A call that starts before midnight and finishes after it is
charged to the day it started.

**No cap, no paid model.** A provider with prices must have a cap before its models can be approved
(chapter 4). And if a gateway ever sees a priced call to a provider with no cap in its bundle, it
refuses the call: the cap fails closed.

**Changing the cap.** `PUT /api/v1/providers/{id}/cap` is audited, raises the bundle version, and
takes effect at every gateway at the next poll — tested both ways, raising and lowering.

## A worked example

The integration suite gives the mock provider a price of USD 1 per million input tokens and USD 10
per million output tokens, and a cap of USD 0.002 (2,000,000 nano-USD). Each test request's worst
case comes to about 678,000 nano-USD, and its real cost to about 382,000.

| Request | Counted so far + this worst case | Decision | Counted after settling |
|---|---|---|---|
| 1 | 0 + 678k = 678k | allowed | 382k |
| 2 | 382k + 678k = 1.06M | allowed | 764k |
| 3 | 764k + 678k = 1.44M | allowed | 1.146M |
| 4 | 1.146M + 678k = 1.82M | allowed | 1.528M |
| 5 | 1.528M + 678k = 2.21M | **429** | 1.528M |

The fifth request would *probably* have fitted (1.528M + 382k = 1.91M), but its worst case
doesn't, so it is refused. That unused 472k nano-USD is the price of a hard guarantee. In CI, against
the real stack, the result is exactly this: four paid requests, then `429`, with the Control Tower
reporting USD 0.001528 spent of the 0.002 cap, and free aliases still answering.

## Reading the code

1. [`gateway/internal/httpapi/handler.go`](../../gateway/internal/httpapi/handler.go) —
   `estimateInputTokens()` and the reserve / settle / release block in `chatCompletions()`.
2. [`gateway/internal/spend/ledger.go`](../../gateway/internal/spend/ledger.go) — `Reserve()`,
   `uncounted()`, `Settle()`, `Release()`, and the Dubai day.
3. [`gateway/internal/spend/flush.go`](../../gateway/internal/spend/flush.go) — delivering events in
   order, with retries.
4. [`services/control-tower/src/act_control_tower/api.py`](../../services/control-tower/src/act_control_tower/api.py)
   — `ingest_usage()` (idempotent insert, version bump) and `spend()` (the report).
5. [`.../bundle.py`](../../services/control-tower/src/act_control_tower/bundle.py) — `spend_section()`:
   caps, totals and acks.
6. [`.../money.py`](../../services/control-tower/src/act_control_tower/money.py) — nano-USD and the
   Dubai day on the Python side.
7. Tests: [`gateway/internal/spend/ledger_test.go`](../../gateway/internal/spend/ledger_test.go),
   [`tests/integration/test_2_spend.py`](../../tests/integration/test_2_spend.py).

## Design records

[UC-4](../hld/uc-04-spend-cap.md) · [ADR-0018](../adr/0018-hard-daily-spend-cap-through-cost-reservation.md)
· [010 Spend cap](../discussions/010-spend-cap.md)
