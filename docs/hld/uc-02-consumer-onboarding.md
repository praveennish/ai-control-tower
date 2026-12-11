# UC-2 — Onboard a consumer application

**Goal:** a new bank application becomes a known, owned, entitled consumer with its own key, and can
call the gateway within one bundle refresh. **Actors:** Platform admin, App team.
**Requirements:** A1, A2, B3, M1.

![UC-2](../diagrams/svg/hld-uc02-onboarding.svg)

## Steps

| Step | From → To | What happens |
|---|---|---|
| 1 | Admin → UI | Demo login (local accounts per role; OIDC is backlog B3b). Opens the onboarding form. |
| 2 | UI → Control Tower | `POST /api/v1/teams` (if new), `POST /api/v1/consumers` with owner, team, risk tier, entitled aliases, quotas. The UI sends its service token plus the acting user identity. |
| 3 | Control Tower → DB | Validation: an owner is mandatory; entitled aliases must exist and be approved. Rows carry `created_by` and timestamps. The catalog version is bumped. |
| 4–5 | UI → Control Tower → DB | `POST /api/v1/consumers/{id}/keys`. A 256-bit random key with prefix `act_live_`; **only the SHA-256 hash is stored.** |
| 6–7 | Control Tower → UI → Admin | The secret is shown once and is never retrievable again |
| 8–9 | Gateway ↔ Control Tower | The next poll returns bundle vN+1 containing the new key hash and entitlements |
| 10 | Admin → App team | Key handed over through an approved channel (out of band) |
| 11–12 | App → Gateway | The first call succeeds and is attributed to the consumer and team |

## Rules

- **No owner, no service:** a consumer or asset without an owner cannot be activated.
- **Revocation:** `DELETE .../keys/{key_id}` takes effect at the next bundle (at most 15 s). The
  demo can show this live.
- **Why SHA-256 and not bcrypt or argon2:** the keys are 256-bit random values, not human passwords, so
  slow hashing adds latency without adding security. The gateway does a constant-time lookup.
