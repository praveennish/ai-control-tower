# ADR-0028: Integration tests on the Compose stack; k6 for performance

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-11 | testing | [Test strategy](../testing/test-strategy.md) §4; owner decisions 2026-12-11 (2a, 3a, 4a) |

## Context

The definition of done (working agreement item 10) requires integration, performance and resilience
tests before a milestone closes. N5 asks for "a test that stops the Control Tower". N1 (gateway
overhead p95 < 10 ms) and N3 (Control Tower API p95 < 300 ms) are Milestone 1 targets. Until now the
end-to-end checks were run by hand (008 §2, 009 §2).

## Decision

1. **Integration tests** (`tests/integration/`, pytest) run against the **real Docker Compose stack**
   (the same images the demo uses) in a CI job. An override file shortens the poll interval and the
   staleness limit so outage tests finish in seconds. The tests drive the stack only through its public
   APIs (an OpenAI SDK for the gateway, the Control Tower API for changes) and stop or start containers
   to simulate outages.
2. **Performance and stress tests** use **k6** (a single binary with pass/fail thresholds on
   percentiles). N1 is measured exactly: the gateway reports its own time and the provider's time in a
   `Server-Timing` header. Built at the end of Milestone 1, after telemetry.
3. The integration suite is built **now**, before step 5, so steps 1–4 are locked down before more code
   is added.

## Consequences

- The CI run takes a few minutes longer; failures upload the services' logs.
- The tests also prove that the container images, Compose wiring and migrations work together.
- Backlog item D4 named Locust for full capacity testing; k6 replaces it. D4 stays in the backlog as
  the full capacity report.

## Alternatives considered

- Integration tests against plain processes (no Docker): faster, but they skip the images and wiring
  the demo really uses.
- Locust (Python, as D4 said) or a small Go load tool: Locust is heavier to run and to gate on
  percentiles; a home-made tool needs maintaining and is less credible to a reviewer.
