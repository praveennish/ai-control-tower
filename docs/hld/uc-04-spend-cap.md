# UC-4 — Daily spend cap (hard)

**Goal:** paid-provider spend can never exceed the daily cap (default USD 5), even with many
concurrent requests and more than one gateway. **Actors:** Bank app, gateway, control plane.
**Requirements:** L4, N17, H1 (foundation).

![UC-4](../diagrams/png/hld-uc04-spend-cap.png)

## Steps

| Step | What happens |
|---|---|
| 1 | Request arrives for an alias routed to a **paid** provider (the mock costs 0 and is never capped) |
| 2 | **Reserve the worst-case cost:** (estimated input tokens + `max_tokens`) × price from the catalog. Check `spent_today + local_settled + open_reservations + this ≤ cap`. |
| 3a | Over the cap → 429 `spend_cap_exceeded`, `Retry-After` = seconds until 00:00 Asia/Dubai |
| 3b | Within the cap → call the provider |
| 4–5 | Settle the **actual** cost from the provider's usage and release the unused reservation |
| 6 | Response to the client |
| 7–8 | Usage events are batched to the control plane every 5 s, which aggregates per provider per Dubai day |
| 9 | The next bundle carries the authoritative `spent_today`. The gateway resets its local delta. |

## Why reservation

Checking only *after* the call lets N concurrent requests all pass at USD 4.99 and overshoot. Reserving
the worst case first makes the cap **hard on a single gateway**. Across several gateways, overshoot is
bounded by one bundle interval, and each gateway can be given a share of the cap if that must be
eliminated as well (documented, not needed for the demo).

## Notes

- Input tokens are estimated before the call (characters ÷ 3.5 as a conservative heuristic) and
  corrected at settlement with the provider-reported usage.
- **Cap state survives restarts** because the authoritative total lives in PostgreSQL.
- This is separate from the **AWS Budgets** alarm (L6), which guards infrastructure spend.
