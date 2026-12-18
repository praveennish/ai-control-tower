# ADR-0029: Telemetry libraries and collection (OpenTelemetry SDKs, Prometheus clients)

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-18 | observability | [011 Telemetry](../discussions/011-telemetry.md); owner go-ahead "Approve and start step 6" |

## Context

UC-5 needs traces with GenAI semantic conventions (E1), metrics by consumer, model and provider (E2),
and JSON logs correlated by `trace_id` (E3), collected into Tempo, Prometheus and Loki (ADR-0014,
ADR-0020). ADR-0024 says "standard library first" for the gateway, but Go's standard library has no
OTLP exporter or Prometheus exposition.

## Decision

1. **Gateway:** the official OpenTelemetry Go SDK (OTLP over HTTP) and `prometheus/client_golang`.
   This is the first deliberate exception to "standard library first". The versions are the newest
   that support Go 1.24: OpenTelemetry **v1.41.0**, client_golang **v1.23.2**. Newer releases need
   Go 1.25 or later. *(Updated 2026-12-18: with the move to Go 1.27, OpenTelemetry v1.48.0 and
   client_golang v1.25.0; see the ADR-0024 amendment.)*
2. **Control Tower:** the OpenTelemetry Python SDK with the FastAPI and SQLAlchemy instrumentations,
   and `prometheus-client`. JSON logs come from the standard `logging` module with a small formatter.
3. **Gateway metrics on a separate, unpublished port** (9464), so `/metrics` is never reachable by
   consumers. The Control Tower is internal-only, so its `/metrics` shares its API port.
4. **Container logs** reach Loki through the OTel Collector's `filelog` receiver, which reads Docker's
   log files read-only. The collector runs as root for that, which works on a Linux Docker host (the
   demo instance, ADR-0016, and CI), not on Docker Desktop.
5. **Pinned images:** Collector contrib 0.128.0, Tempo 2.8.1, Loki 3.5.1, Prometheus v3.4.1,
   Grafana 12.0.2. Each was checked against the registry, and the collector and Prometheus configs
   were validated with the same released binaries.

## Consequences

- Vendor-neutral: switching the trace or log backend is a collector change, not a code change.
- The gateway gains about 30 module dependencies (transitively). They are pinned in `go.sum` and
  built by CI.
- **Go 1.24 is out of upstream security support.** Moving to a supported Go release (and newer
  OpenTelemetry) is a separate decision for the owner (raised in 011). *Decided: Go 1.27, step 6a
  (ADR-0024 amendment).*

## Alternatives considered

- **OpenTelemetry metrics with a Prometheus exporter** instead of client_golang: one fewer library,
  but exemplar support is less mature for this use.
- **Sending logs as OTLP from each service** instead of file collection: no root collector, but it
  changes ADR-0020 and couples every service to the logging pipeline.
- **Grafana Alloy or Promtail** for logs: fine tools, but one more agent beside the collector we
  already run.
