# 7. Seeing what happens: telemetry

A control plane you can't observe is a control plane you can't trust. When a bank's application team
says "our AI call was slow at 10:42", or the risk team asks "how much did the dispute assistant
spend today, and on which model?", the answer has to be minutes away, not a log-grepping project.
This chapter explains what the platform records about every call, how the three kinds of record —
**traces**, **metrics** and **logs** — are collected, and how an engineer moves from one to the next.

## Three records, one ID

Each kind of record answers a different question:

- A **metric** answers *how much and how often*: requests per second, the 95th percentile latency,
  tokens per consumer, spend against a cap. Metrics are cheap numbers, kept for every request, ideal
  for dashboards and alerts — but they can't tell you about one particular request.
- A **trace** answers *where the time went in one request*: how long the gateway took, how long the
  provider took, which route and model served it.
- A **log line** answers *what exactly happened*: the decision, the error code, the policy version,
  the token counts.

What makes the three useful together is the **trace ID**. Every request gets one (continuing the
caller's, if it sends a W3C `traceparent` header). That ID is on the request's spans, on its log
line, on its usage event, and attached to latency metrics as an **exemplar**. So an engineer can start
from any of the three and land on the other two.

**Never content.** None of the three ever contains a prompt or a reply — only sizes, counts, IDs and
decisions. For a bank, prompts can contain customer data; the telemetry pipeline is not a place it
should leak to. Tests send a prompt containing a card number and check that it appears on no span and
in no log line.

## How the records are collected

![Telemetry](../diagrams/svg/hld-uc05-telemetry.svg)

**(1) A request arrives**, perhaps with a `traceparent` header from the bank application's own
tracing. The gateway continues that trace or starts a new one (a malformed `traceparent` is refused
with `400`, so a caller can't inject junk into the trace store). The response carries the request's
`X-Request-Id`, which is also on the server span and the log line.

**(2) Spans go to the OpenTelemetry Collector.** The gateway and the Control Tower both send their
spans over OTLP (the OpenTelemetry protocol) to the **Collector**, a separate container. Services
don't talk to storage directly: the Collector batches, limits memory, and decides where data goes, so
changing the back end later means changing one config file, not the services.

**(3) Logs go to standard output, as JSON.** Each service writes one JSON object per line to stdout —
the standard container practice — and Docker stores those lines on the host. Every line carries
`service`, a timestamp, a level, an `event` name, and the `trace_id` when there is one.

**(4) The Collector reads the container logs.** Its *filelog* receiver reads Docker's log files,
unwraps Docker's own envelope, parses our JSON, sets the service name, and lifts out the trace ID so
the log line is linked to its trace. Lines that aren't JSON (PostgreSQL's, for example) are kept as
plain text. To read Docker's files the Collector container runs as root, with the log directory
mounted read-only; that is the one exception to "no container runs as root" and is recorded in
ADR-0029.

**(5) The Collector stores traces in Tempo and logs in Loki.**

**(6) Prometheus scrapes metrics.** Every 5 seconds it reads `/metrics` from the gateway (on an
internal port, 9464, that is never published outside the Docker network) and from the Control Tower.

**(7) An engineer uses Grafana** to see all three, with data sources linked so that a click on a
metric exemplar opens the trace, and a click on a trace opens its logs.

## What a trace looks like

A successful chat request produces three nested spans in the gateway:

```text
POST /v1/chat/completions          server span: the whole request, status code, request ID
└─ chat bank-chat-standard         the governed operation: alias, route version, consumer, team, max_tokens
   └─ POST /v1/messages            the provider call: provider, model, tokens in/out, cost in USD
```

The names and attributes follow the OpenTelemetry **GenAI semantic conventions**
(`gen_ai.operation.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, …), so any tool that
understands those conventions understands these traces. The platform's own facts — route version,
consumer, cost — use an `act.` prefix. The gateway passes the trace on to the provider in a
`traceparent` header too.

A request refused by a check has only the server span, with the error code. In the Control Tower,
every API request and every database query is a span — except health checks, metrics and the gateway's
bundle polls, which happen every 15 seconds per gateway and would bury everything else.

The demo keeps every trace (sampling ratio 1.0). In production the ratio would be lowered with
`GATEWAY_TRACE_SAMPLE_RATIO`; a caller's own sampling decision is always respected.

## The metrics, and why their labels are limited

The gateway publishes:

- `act_gateway_requests_total` — requests by consumer, alias, provider, status and error code;
- `act_gateway_request_duration_seconds` — total time, by alias and status;
- `act_gateway_overhead_seconds` — the gateway's own time, *excluding* the provider call. This is the
  number behind the target "the gateway adds less than 10 ms at p95";
- `act_gateway_provider_duration_seconds` — provider time, by provider, model and outcome;
- `act_gateway_tokens_total` and `act_gateway_cost_usd_total` — by consumer and provider;
- `act_policy_bundle_age_seconds` — how old the gateway's proof of freshness is (chapter 3). Its
  description sets 120 seconds as the warning level, well before the 300-second fail-closed limit
  (alert rules themselves are not configured yet);
- `act_policy_bundle_version` and `act_usage_backlog_events` — which policy is installed, and how
  many usage events are waiting to reach the Control Tower.

The Control Tower publishes request counts and latency per API route, bundle polls by answer (200 or
304), usage events received (accepted or duplicate), and — read live from the database at scrape time
— today's spend and cap per provider.

Labels are deliberately limited to things with a small, known set of values: consumer, alias,
provider, model, status, error code. **Never** a request ID, trace ID or user input. Every distinct
label combination is a separate time series in Prometheus; one label with unbounded values (such as a
request ID) would create a new series for every request and eventually take the monitoring down.
The subtle case is a value the *caller* controls: an alias that doesn't exist is recorded as `-`, not
as whatever the caller typed, and a test checks that a made-up alias never becomes a label.

Trace IDs still reach the metrics, as **exemplars**: a histogram observation can carry one sample
trace ID without making it a label. Grafana shows exemplars as dots on the latency chart; click one
and you are in that request's trace.

## Two smaller details

**`Server-Timing` header.** Every gateway response carries, for example,
`Server-Timing: gw;dur=412.30, provider;dur=405.10`. Browser developer tools and many HTTP clients show
this, so an application team can see at once whether the time went to the gateway or to the model —
without access to Grafana.

**Dashboards as code.** The three Grafana dashboards are generated by a Python script
(`tools/grafana/build_dashboards.py`) into JSON files that Grafana loads at start-up. They are reviewed
like code, the same on every machine, and a unit test checks that every query refers to a metric the
services really publish. They are:

- **Gateway overview** — request rate, refusals, overhead p95 against the 10 ms target, bundle age,
  latency percentiles with exemplars, tokens, usage backlog;
- **Providers** — provider latency, outcomes, tokens, and the Control Tower API's p95 against its
  300 ms target;
- **Consumers and spend** — spend today against each cap, and requests, refusals, tokens and cost per
  consumer.

## Investigating a slow request

The walk the design is built for:

1. Open **Gateway overview**. The latency chart shows a spike at 10:42.
2. Hover over an exemplar dot in the spike and open its trace in Tempo.
3. The trace shows the gateway's own span took 2 ms and `POST /v1/messages` took 9.8 s: the provider
   was slow, not the platform. The span also shows which route version and model served it.
4. From the trace, open its logs in Loki: the gateway's completion line, with the policy version,
   consumer and token counts, and any warning written in that request.

The integration suite runs this path against the real stack in CI: it sends a request with a known
`traceparent`, then finds the trace in Tempo (about 3 seconds later) and the gateway's log line with
the same trace ID in Loki (about 2 seconds later).

## What it looks like

These are real screenshots from a local run of the full observability stack (the same pinned images
as in Compose) with seven minutes of synthetic traffic: normal calls, every kind of refusal, provider
errors, a kill-switch drill and spend-cap refusals.

![How Prometheus, Loki and Tempo fit into Grafana](images/grafana/00-how-it-fits-together.jpg)

The picture above is the whole idea: **Prometheus** answers "how much and how often" and feeds the
dashboards; **Tempo** shows one request's timeline; **Loki** holds the exact log lines. Grafana stores
nothing itself; it links the three by trace ID, so you zoom from all traffic to one request and back.

**The dashboards (Prometheus).** The *Gateway overview* shows request rate, the share refused or failed
(high here because the synthetic traffic deliberately includes refusals and a kill-switch drill),
overhead against the 10 ms target, bundle age, outcomes by error code, latency with exemplars, tokens
and the usage backlog. The overhead panel reads about 0.95 ms because the histogram's smallest bucket is
1 ms; the k6 gate measured 0.23 ms from `Server-Timing`, and finer buckets are a recorded
recommendation. *Consumers and spend* shows the paid provider's spend reaching its USD 0.05 cap and the
refusals by consumer and reason; *Providers* shows provider latency and outcomes.

![Gateway overview](images/grafana/01-dashboard-gateway-overview.jpg)

![Consumers and spend](images/grafana/02-dashboard-consumers-and-spend.jpg)

**From a point on a chart to its trace.** Each diamond on a latency chart is an exemplar: hover it and
Grafana shows the request's trace ID with a *Query with Tempo* button.

![Exemplar](images/grafana/04-prometheus-p95-with-trace-exemplars.jpg)

**The trace, expanded and collapsed (Tempo).** Three spans: the gateway's request, `chat <alias>`, and
the provider call. The gateway's own time is the thin difference between the outer and inner spans
(528.79 ms against 528.71 ms here). Clicking a span expands its attributes: provider, model, tokens,
cost. *Collapse all* folds the tree to one line.

![Trace expanded](images/grafana/06-tempo-span-details-expanded.jpg)

![Trace collapsed](images/grafana/07-tempo-trace-collapsed.jpg)

**The log line, expanded (Loki).** Every field of the gateway's decision, with a *Tempo* link on
`trace_id` that goes back to the trace; and the trace with its logs side by side.

![Log line expanded](images/grafana/09-loki-log-line-expanded-with-trace-link.jpg)

![Trace and logs](images/grafana/10-trace-and-its-logs-side-by-side.jpg)

## Reading the code

1. [`gateway/internal/telemetry/telemetry.go`](../../gateway/internal/telemetry/telemetry.go) —
   `SetupTracing()`, `NewMetrics()`, `ObserveWithExemplar()`.
2. [`gateway/internal/httpapi/handler.go`](../../gateway/internal/httpapi/handler.go) — the server
   span in `governed()`, the chat and provider spans in `chatCompletions()`, `record()`,
   `recordProvider()`, `setTiming()`, and the completion log line.
3. [`services/control-tower/src/act_control_tower/telemetry.py`](../../services/control-tower/src/act_control_tower/telemetry.py)
   — tracing set-up, the JSON log format, metrics, and the access-log middleware.
4. [`deploy/compose/observability/otel-collector.yaml`](../../deploy/compose/observability/otel-collector.yaml)
   — receivers, the log parsing steps, exporters.
5. [`tools/grafana/build_dashboards.py`](../../tools/grafana/build_dashboards.py) — the dashboards.
6. Tests: [`gateway/internal/httpapi/telemetry_test.go`](../../gateway/internal/httpapi/telemetry_test.go),
   [`tests/integration/test_2_telemetry.py`](../../tests/integration/test_2_telemetry.py).

## Design records

[UC-5](../hld/uc-05-telemetry.md) · [ADR-0014](../adr/0014-self-hosted-grafana-oss-observability-stack.md)
· [ADR-0020](../adr/0020-logs-as-json-on-stdout-collected-into-loki.md)
· [ADR-0029](../adr/0029-telemetry-libraries-and-collection.md) · [011 Telemetry](../discussions/011-telemetry.md)
