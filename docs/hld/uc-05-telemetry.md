# UC-5 — End-to-end telemetry

**Goal:** any request can be followed from the client, through the gateway, to the provider, and
correlated with logs and metrics in one place. **Actors:** Engineer or panel, all services.
**Requirements:** E1, E2, E3, M3, N12.

![UC-5](../diagrams/svg/hld-uc05-telemetry.svg)

## Signals

| Signal | Producer | Path | Store |
|---|---|---|---|
| Traces | Gateway, control plane (OTel SDKs) | OTLP → Collector | Tempo |
| Metrics | Gateway, control plane `/metrics` | Prometheus scrape (exemplars carry `trace_id`) | Prometheus |
| Logs | All services, JSON to stdout | Collector `filelog` receiver | Loki |

## Span model (OpenTelemetry GenAI semantic conventions, version pinned at scaffold)

```
HTTP POST /v1/chat/completions                    (server span, gateway)
 └─ chat bank-chat-standard                        (gen_ai.operation.name=chat)
     │  gen_ai.request.model=bank-chat-standard, act.route.version=3, act.consumer.id, act.team
     └─ HTTP POST api.anthropic.com/v1/messages    (client span)
          gen_ai.provider.name=anthropic, gen_ai.response.model,
          gen_ai.usage.input_tokens, gen_ai.usage.output_tokens, act.cost_usd
```

- **No prompt or response content** on spans (the semantic conventions make content capture opt-in;
  we keep it off, C7).
- Metric labels are **bounded**: consumer, team, alias, provider, status class. There is never a
  `request_id` label (cardinality).

## Grafana dashboards (Milestone 1, provisioned as code)

1. **Gateway overview:** request rate, error rate, p50/p95/p99 latency, **gateway overhead**, tokens/s,
   bundle age.
2. **Consumer view:** per consumer and team: calls, tokens, cost today versus cap.
3. **Provider view:** per provider: latency, errors, tokens.
