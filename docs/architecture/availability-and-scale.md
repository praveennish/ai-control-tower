# Availability and scale-out (requirements N4 and N13)

| | |
|---|---|
| Requirements | **N4** Availability design: designed for 99.9%; the demo runs on a single instance and the scale-out path is documented. **N13** Stateless gateway, horizontally scalable by design. |
| Status | Written 2026-12-19, at the end of Milestone 1. The demo deployment is a single instance and **is not** a 99.9% deployment; this document explains what is, and how to get there. |

## 1. What 99.9% means here

99.9% availability allows **43.8 minutes of failure a month** (8.8 hours a year). "Available" means the
gateway answers a governed request correctly: a model reply, or the contract's error when policy says
no (`401`, `403`, `404`, `429`). Answers that count against the budget are `503 governance_unavailable`,
`502`/`504` caused by the platform, and no answer at all.

A provider's own outage is measured separately: the gateway reports it honestly (`502` or `504`, fast)
and Milestone 3 adds failover to another provider. Measuring this budget with SLOs and burn-rate alerts
is Milestone 3 (D1).

## 2. The design choices that make 99.9% reachable

**The request path doesn't depend on the Control Tower.** Every decision is made in the gateway's
memory from the signed bundle (chapter 3 of the guide). The Control Tower can restart, be redeployed or
lose its database without a single request failing, for up to five minutes.

**Bounded staleness, then fail closed (D-001).** Beyond five minutes without verified policy the gateway
refuses everything. This is a deliberate trade: for a bank, serving ungoverned traffic is worse than an
outage. It means the Control Tower's availability matters on a scale of minutes, not milliseconds, and
the scale-out path below gives it redundancy for that reason.

**The gateway is stateless.** All policy arrives in the bundle. The spend ledger's local state is a
short-lived view that is rebuilt from the bundle's authoritative totals; usage events are delivered with
retries and stored idempotently, so a restarted gateway neither loses nor double-counts spend (any events
not yet delivered when a gateway is killed are the one loss, bounded by the 5-second flush interval).
Any number of identical gateways can run side by side.

**Fail closed for controls, fail open for conveniences (ADR-0021).** If telemetry export, the trace
collector or log shipping fails, requests continue. If authentication, policy freshness or the spend
check can't be done, the request is refused.

**Bounded waiting.** A provider call has a timeout (60 s), bodies have size limits, servers have header
and read timeouts, and a slow provider produces a fast, honest `504` rather than piling up work.

## 3. Failure modes today (Milestone 1)

| What fails | Effect on requests | Recovery | Proven by |
|---|---|---|---|
| Control Tower down | None for up to 5 minutes; then `503` with `Retry-After` | Automatic, seconds after it returns | `test_control_tower_outage_fails_closed_then_recovers` (fail-closed at 11.8 s of a 12 s test limit) |
| PostgreSQL down | None: the gateway keeps its bundle; the Control Tower's readiness reports not ready; policy changes wait | Automatic | `test_database_outage_keeps_the_gateway_governed` |
| Provider down or slow | That model returns a fast `502` or `504`; other models unaffected | Automatic when it recovers; failover is M3 | `test_provider_outage_is_an_upstream_error_not_a_hang` |
| A bad or forged bundle | Rejected; the last good bundle stays; a security event is logged | Publish a correct bundle | `test_gateway_with_the_wrong_signing_key_never_serves`, bundle edge tests |
| Gateway process crash | Requests to it fail until restart (Compose restarts it in the cloud) | Seconds; it serves again after its first verified bundle | `readyz` reports not ready until then |
| Observability stack down | None (fail open) | Automatic | Telemetry export errors are logged, not raised |
| The demo instance or its availability zone | **Everything stops** | Start the instance again, or re-apply Terraform | n/a: single instance by design (ADR-0016) |

The last row is why the demo is not a 99.9% deployment: one instance in one availability zone is a single
point of failure, chosen for cost (about USD 0.45 per session, ADR-0016).

## 4. The scale-out path

Each step removes one single point of failure. Nothing in the code has to change for steps 1–3; they
are deployment decisions.

**Step 1: several gateways behind a load balancer.** Run three or more identical gateways across at
least two availability zones (for example ECS on Fargate or EKS), behind a load balancer or the bank's
ingress. The load balancer uses `/readyz`, which is ready only with fresh, verified policy, so a gateway
that can't prove its policy is current is taken out of rotation on its own. Scale on CPU or request rate.
One gateway handled about 1,100 requests a second in the CI load test at 0.23 ms overhead (p95), so the
gateway itself is unlikely to be the limit.

**Step 2: a redundant Control Tower.** Run two or more Control Tower replicas (the API is stateless)
behind an internal load balancer, on PostgreSQL with Multi-AZ failover (for example Amazon RDS). Keep the
signing key in a KMS or HSM so every replica signs with the same key without holding it. Because the
bundle is **signed**, it can also be published to object storage or a CDN and fetched from there: its
integrity doesn't depend on the transport, so the Control Tower stops being on the gateways' poll path
at all.

**Step 3: shared state for an exact spend cap.** With many gateways, each learns about the others' spend
only through the bundle, so the cap can be overshot by at most one poll interval of the others' spend
(ADR-0018). If the bank needs an exact cap across gateways, move reservations to a shared counter (for
example Redis with atomic scripts) and keep the bundle total as the reconciliation source.

**Step 4: observability at scale.** Tempo and Loki on object storage, Prometheus remote-writing to a
long-term store, the collector as a scaled agent. Telemetry stays fail-open, so its failures never stop
traffic.

**Step 5: provider resilience (Milestone 3).** Routes with several targets, failover on errors and
timeouts that **never breaks data residency** (B7), health checks and circuit breakers (D2).

**Step 6: regions and recovery.** Gateways active in each region the bank uses; the Control Tower
active-passive across regions with database replication. Recovery objectives (RPO 15 minutes, RTO
1 hour, N14) need point-in-time backups and a rehearsed restore; both are backlog (D7).

## 5. What a correlated failure looks like, and why it's accepted

If the Control Tower is unavailable for more than five minutes, **every** gateway fails closed at about
the same time. That is a correlated outage by design: the bank decided that ungoverned AI traffic is not
acceptable (D-001). The mitigations are to make that rare (step 2), to make it visible early (the
`act_policy_bundle_age_seconds` gauge, with 120 seconds as the warning level, long before the 300-second
limit), and to make the limit a setting the bank can tune.

## 6. Records

[ADR-0006](../adr/0006-pull-based-signed-policy-bundle.md) ·
[ADR-0007 / D-001](../adr/0007-bounded-staleness-then-fail-closed-d-001.md) ·
[ADR-0016 single instance](../adr/0016-single-ec2-instance-with-docker-compose.md) ·
[ADR-0018 spend cap](../adr/0018-hard-daily-spend-cap-through-cost-reservation.md) ·
[ADR-0021](../adr/0021-fail-closed-for-controls-fail-open-for-conveniences.md) ·
[guide chapter 3](../guide/03-signed-policy.md) · [test strategy](../testing/test-strategy.md)
