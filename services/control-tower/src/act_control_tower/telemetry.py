"""Telemetry for the Control Tower (UC-5): traces (OpenTelemetry), metrics (Prometheus), JSON logs.

- Logs are one JSON object per line on stdout (ADR-0020), with `service`, and `trace_id` and
  `span_id` when there is a current span, so Loki lines link to Tempo traces (E3).
- Metric labels are bounded: the route *template* (for example /api/v1/routes/{route_id}), never
  the raw path.
- No request or response bodies in logs or spans.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request, Response
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from prometheus_client.core import GaugeMetricFamily, Metric
from prometheus_client.registry import Collector
from sqlalchemy.engine import Engine

SERVICE = "control-tower"
# Health checks, scrapes and the gateways' 15-second bundle polls would drown the useful traces.
UNTRACED = "healthz,readyz,metrics,api/v1/gateway/bundle"

_provider: TracerProvider | None = None
_instrumented_engines: set[int] = set()


def tracer_provider(
    otlp_endpoint: str | None, sample_ratio: float, processor: SpanProcessor | None = None
) -> TracerProvider:
    """One tracer provider per process. Trace IDs always exist (for logs); spans are exported only
    when an endpoint is set. Tests pass their own in-memory processor."""
    global _provider
    if _provider is None:
        provider = TracerProvider(
            resource=Resource.create({"service.name": SERVICE}),
            sampler=ParentBased(TraceIdRatioBased(sample_ratio)),
        )
        if otlp_endpoint:
            provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint))
            )
        trace.set_tracer_provider(provider)
        _provider = provider
    if processor is not None:
        _provider.add_span_processor(processor)
    return _provider


def instrument(app: FastAPI, engine: Engine, provider: TracerProvider) -> None:
    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider, excluded_urls=UNTRACED)
    if id(engine) not in _instrumented_engines:
        SQLAlchemyInstrumentor().instrument(engine=engine, tracer_provider=provider)
        _instrumented_engines.add(id(engine))


class JsonFormatter(logging.Formatter):
    """One JSON object per line, with the current trace IDs (ADR-0020, E3)."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": SERVICE,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        span = trace.get_current_span().get_span_context()
        if span.is_valid:
            entry["trace_id"] = format(span.trace_id, "032x")
            entry["span_id"] = format(span.span_id, "016x")
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging() -> None:
    """Send every logger (ours and uvicorn's) to stdout as JSON; our own access log replaces
    uvicorn's, so each request line carries its trace ID."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True
    logging.getLogger("uvicorn.access").disabled = True


class Metrics:
    """The Control Tower's Prometheus metrics, on a registry of its own (no global state)."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.requests = Counter(
            "act_ct_http_requests_total",
            "Control Tower API requests.",
            ["method", "route", "status"],
            registry=self.registry,
        )
        self.duration = Histogram(
            "act_ct_http_request_duration_seconds",
            "Control Tower API latency (N3 target: p95 < 300 ms).",
            ["method", "route"],
            buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.3, 0.5, 1, 2.5, 5),
            registry=self.registry,
        )
        self.bundles = Counter(
            "act_ct_bundle_responses_total",
            "Bundle polls by answer: 200 (new bundle) or 304 (signed heartbeat).",
            ["status"],
            registry=self.registry,
        )
        self.usage = Counter(
            "act_ct_usage_events_total",
            "Usage events received from gateways.",
            ["result"],
            registry=self.registry,
        )

    def watch_spend(self, read: Callable[[], list[tuple[str, float | None, float]]]) -> None:
        """Report today's spend and caps per provider at scrape time (UC-5 consumer dashboard)."""
        self.registry.register(_SpendCollector(read))

    def exposition(self) -> Response:
        return Response(generate_latest(self.registry), media_type=CONTENT_TYPE_LATEST)


def access_log_middleware(
    metrics: Metrics,
) -> Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]:
    log = logging.getLogger("act_control_tower.access")

    async def middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        start = time.perf_counter()
        response = await call_next(request)
        elapsed = time.perf_counter() - start
        route = getattr(request.scope.get("route"), "path", "unmatched")
        if route not in ("/metrics", "/healthz", "/readyz"):
            metrics.requests.labels(request.method, route, str(response.status_code)).inc()
            metrics.duration.labels(request.method, route).observe(elapsed)
            log.info(
                "request completed",
                extra={
                    "fields": {
                        "event": "request.completed",
                        "method": request.method,
                        "route": route,
                        "status": response.status_code,
                        "latency_ms": round(elapsed * 1000, 1),
                        "actor": request.headers.get("x-acting-user", "")[:128],
                        "gateway_id": request.headers.get("x-gateway-id", "")[:128],
                    }
                },
            )
        return response

    return middleware


class _SpendCollector(Collector):
    """Reads (provider, cap_usd, spent_usd) rows at scrape time. Bounded by the provider count."""

    def __init__(self, read: Callable[[], list[tuple[str, float | None, float]]]) -> None:
        self._read = read

    def collect(self) -> Iterator[Metric]:
        spent = GaugeMetricFamily(
            "act_ct_spend_today_usd", "Spend today (Asia/Dubai) per provider.", labels=["provider"]
        )
        cap = GaugeMetricFamily(
            "act_ct_spend_cap_usd", "Daily cap per capped provider.", labels=["provider"]
        )
        try:
            rows = self._read()
        except Exception:
            logging.getLogger(__name__).warning("spend metrics unavailable", exc_info=True)
            rows = []
        for provider, cap_usd, spent_usd in rows:
            spent.add_metric([provider], spent_usd)
            if cap_usd is not None:
                cap.add_metric([provider], cap_usd)
        yield spent
        yield cap
