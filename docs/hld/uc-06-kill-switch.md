# UC-6 — Kill switch: suspend and resume (A5, CN-001)

**Status:** **PROPOSED** (2026-12-11). Added by CN-001; freeze it before Milestone 1 build reaches the bundle work.

**Goal:** an operator can stop a consumer, alias or route **now** (within one bundle interval, ≤ 15 s) without a
deploy, and every stop and resume is audited. **Actors:** Platform operator, Control Tower UI, Control Tower service,
AI Gateway, Bank app. **Requirements:** A5, A1, F1 (audit, from M2), N5.

## Component view

![UC-6 components](../diagrams/svg/hld-uc06-kill-switch.svg)

## Sequence: suspend, enforce, resume

![UC-6 sequence](../diagrams/svg/hld-uc06-kill-switch-seq.svg)

## Steps

| # | Hop | What happens |
|---|---|---|
| 1–2 | Operator → UI → Control Tower | `POST /api/v1/suspensions` `{asset_kind, asset_id, reason}`, sent with the UI service token and the acting user |
| 3 | Control Tower → DB | Suspension row (`who`, `when`, `reason`), audit record, bundle version bumped |
| 4–5 | Gateway ↔ Control Tower | The next poll returns the signed bundle v+1 with a `suspensions` section. Atomic swap, as in UC-3. |
| 6–7 | Bank app → Gateway | Check order: key → **suspension** → entitlement → spend cap. A suspended asset gets `403 asset_suspended`; the body names the asset kind only. |
| — | Resume | `DELETE /api/v1/suspensions/{id}`: same path, audited, effective on the next poll |

## Key design points

- **No new path between tower and gateway.** The kill switch rides the existing signed bundle (ADR-0006), so D-001
  and its fail-closed behaviour are unchanged. Worst-case effect time = poll interval (15 s) + one in-flight request.
- **Unknown key first, then suspension.** An unknown key still gets `401`, so a suspended consumer learns nothing
  more than a revoked one does.
- **Fail closed on doubt.** A bundle whose `suspensions` section fails validation is rejected as a whole (bad bundle,
  as in UC-3); the gateway never "forgets" a suspension.
- **Metrics:** `act_requests_total{code="asset_suspended"}`, plus the active suspension count on the overview page.

## Open questions (for the freeze)

| # | Question | Recommendation |
|---|---|---|
| H10 | Agent suspension in Milestone 1? Agent IDs are only a client header until B13 (Milestone 2), so anyone could dodge it. | M1 suspends **consumer, alias, route**. Agent suspension switches on with B13 in M2. Say so openly in the demo. |
| H11 | Add a **global** suspension ("stop all AI traffic") for a bank-wide incident? | Yes. It's one more `asset_kind`, and it's a strong "big red button" story for the panel. |
| H12 | When a route is suspended, fall back to the alias's other targets? | Not in M1: the alias returns `403`. Fallback arrives with failover (B7, M3). |
