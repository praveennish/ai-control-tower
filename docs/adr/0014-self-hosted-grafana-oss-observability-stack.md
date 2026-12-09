# ADR-0014: Self-hosted Grafana OSS observability stack

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | observability | [003 HLD H3](../discussions/003-hld.md) |

## Context

Traces, metrics and logs are needed (E1–E3) at minimum cost, without vendor lock-in.

## Decision

**OTel Collector, Tempo, Loki, Prometheus and Grafana** run on the demo instance. Dashboards are provisioned as code.

## Consequences

USD 0 extra; vendor-neutral OpenTelemetry; data stays in-region. More containers on one host.

## Alternatives considered

CloudWatch, X-Ray, Amazon Managed Prometheus and Grafana (per-use cost).
