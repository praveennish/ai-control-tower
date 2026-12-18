# UC-3 — Policy bundle sync and fail-closed (D-001)

**Goal:** the gateway is always governed by a verifiable, recent policy, and refuses traffic when it
is not. **Actors:** Gateway, Control Tower (system to system), Bank app.
**Requirements:** P2, N5, A2, B3.

## Component view

![UC-3 components](../diagrams/svg/hld-uc03-bundle-sync.svg)

## Sequence: start-up, steady state, outage, recovery

![UC-3 sequence](../diagrams/svg/hld-uc03-bundle-sync-seq.svg)

## Bundle contents

| Section | Content |
|---|---|
| Header | `kind` (`bundle`), `version`, `issued_at`, `profile`, `schema_version`. No `expires_at`: the gateway measures age from its own receipt time (CN-004, see key design points). |
| Catalog | approved providers (region, resident flag), models (price, max data class), routes (alias → targets, version) |
| Identity | consumer key hashes → consumer, team, entitled aliases, quotas |
| Spend | `spend.day` (Asia/Dubai); per capped provider `cap_nano_usd`, `spent_nano_usd`; `acks`: the last usage event counted per gateway instance (CN-005, [010](../discussions/010-spend-cap.md)) |
| Suspensions | active kill-switch entries `{asset_kind, asset_id, since}` (A5, CN-001, [UC-6](uc-06-kill-switch.md)) |
| Signature | Ed25519 over the canonical JSON of everything above |

## Key design points

- **Age is measured from the last signed proof of freshness, not from the last change.** On `304 Not
  Modified`, the Control Tower also returns a small **signed heartbeat** (`version`, `issued_at`).
  Without it, an unchanged catalog would look stale and the gateway would wrongly fail closed.
- **Atomic swap:** the gateway builds the new in-memory indexes and then swaps a single pointer.
  Requests never see half a bundle.
- **Bad signature** → reject, keep the last good bundle, and emit a security log event (Milestone 2
  routes it to the SIEM).
- **Start-up** → not ready, and all requests get 503, until the first valid bundle arrives.
- **Alerting** → `act_policy_bundle_age_seconds` raises a warning at 2 min, well before the 5 min hard
  stop.
- **Clock skew** → the age is computed with the gateway's monotonic clock from the time it received the
  bundle, not by comparing two hosts' wall clocks.
