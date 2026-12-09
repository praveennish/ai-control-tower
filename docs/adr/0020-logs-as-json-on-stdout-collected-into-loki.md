# ADR-0020: Logs as JSON on stdout, collected into Loki

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | observability | [003 HLD H9](../discussions/003-hld.md) |

## Context

Logs must correlate with traces (E3) without coupling every service to a logging backend.

## Decision

Every service writes **structured JSON to stdout** including `trace_id`. The OTel Collector's `filelog` receiver ships container logs to **Loki**.

## Consequences

Twelve-factor apps; swapping the backend needs no code change. The collector needs read access to container logs.

## Alternatives considered

OTLP log export from each SDK (immature in some SDKs, more coupling).
