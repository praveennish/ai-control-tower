"""Telemetry on the Control Tower (UC-5): metrics, traces and JSON logs."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from act_control_tower.money import today
from act_control_tower.settings import Settings
from act_control_tower.telemetry import JsonFormatter, configure_logging, tracer_provider

if TYPE_CHECKING:
    from conftest import Api

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
TRACEPARENT = f"00-{TRACE_ID}-00f067aa0ba902b7-01"


@pytest.fixture
def spans() -> Iterator[InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    processor = SimpleSpanProcessor(exporter)
    provider = tracer_provider(None, 1.0, processor)
    yield exporter
    processor.shutdown()
    provider._active_span_processor._span_processors = tuple(
        p for p in provider._active_span_processor._span_processors if p is not processor
    )


def metrics_text(api: Api) -> str:
    response = api.client.get("/metrics")
    assert response.status_code == 200
    return response.text


def test_metrics_use_route_templates_not_raw_paths(api: Api) -> None:
    api.seed()
    api.get("/routes/route-std")
    api.client.get("/api/v1/routes/no-such-route", headers=api.admin)
    text = metrics_text(api)
    assert 'route="/api/v1/routes/{route_id}"' in text
    assert "route-std" not in text and "no-such-route" not in text  # no unbounded labels
    assert 'act_ct_http_request_duration_seconds_bucket{le="0.3"' in text.replace(
        'method="GET",route="/api/v1/routes/{route_id}",', ""
    )


def test_health_and_metrics_calls_are_not_counted(api: Api) -> None:
    api.client.get("/healthz")
    api.client.get("/readyz")
    api.client.get("/metrics")
    assert 'route="/healthz"' not in metrics_text(api)


def test_bundle_and_usage_counters(api: Api) -> None:
    api.seed()
    first = api.client.get("/api/v1/gateway/bundle", headers=api.gateway)
    api.client.get(
        "/api/v1/gateway/bundle", headers=api.gateway | {"If-None-Match": first.headers["ETag"]}
    )
    event = {
        "seq": 1,
        "request_id": "r",
        "consumer_id": "c",
        "alias": "a",
        "route_version": 1,
        "provider_id": "mock",
        "model": "m",
        "tokens_in": 1,
        "tokens_out": 1,
        "cost_nano_usd": 0,
        "status": 200,
        "latency_ms": 1,
        "day": today().isoformat(),
        "at": "2026-12-18T10:00:00Z",
        "trace_id": TRACE_ID,
    }
    for _ in range(2):
        api.client.post(
            "/api/v1/gateway/usage-events",
            json={"gateway_instance": "g/1", "events": [event]},
            headers=api.gateway,
        )
    text = metrics_text(api)
    assert 'act_ct_bundle_responses_total{status="200"} 1.0' in text
    assert 'act_ct_bundle_responses_total{status="304"} 1.0' in text
    assert 'act_ct_usage_events_total{result="accepted"} 1.0' in text
    assert 'act_ct_usage_events_total{result="duplicate"} 1.0' in text


@pytest.mark.parametrize("trace_id", ["4BF92F3577B34DA6A3CE929D0E0E4736", "abc", "x" * 32])
def test_usage_trace_id_must_be_32_lowercase_hex(api: Api, trace_id: str) -> None:
    event: dict[str, Any] = {
        "seq": 1,
        "request_id": "r",
        "consumer_id": "c",
        "alias": "a",
        "route_version": 1,
        "provider_id": "mock",
        "model": "m",
        "tokens_in": 1,
        "tokens_out": 1,
        "cost_nano_usd": 0,
        "status": 200,
        "latency_ms": 1,
        "day": today().isoformat(),
        "at": "2026-12-18T10:00:00Z",
        "trace_id": trace_id,
    }
    response = api.client.post(
        "/api/v1/gateway/usage-events",
        json={"gateway_instance": "g/1", "events": [event]},
        headers=api.gateway,
    )
    assert response.status_code == 422


def test_api_calls_are_traced_and_continue_the_callers_trace(
    api: Api, spans: InMemorySpanExporter
) -> None:
    api.client.post(
        "/api/v1/teams",
        json={"id": "traced", "name": "T", "cost_centre": "CC-VALUE-9931"},
        headers=api.admin | {"traceparent": TRACEPARENT},
    )
    finished = spans.get_finished_spans()
    server = [s for s in finished if s.kind == trace.SpanKind.SERVER]
    assert server, [s.name for s in finished]
    assert all(format(s.context.trace_id, "032x") == TRACE_ID for s in finished)
    assert any(s.attributes and s.attributes.get("db.system") for s in finished), (
        "no database spans"
    )
    for span in finished:  # no request values on spans: SQL uses bind parameters
        assert "CC-VALUE-9931" not in json.dumps(dict(span.attributes or {}))


def test_noisy_endpoints_are_not_traced(api: Api, spans: InMemorySpanExporter) -> None:
    api.seed()
    spans.clear()
    api.client.get("/healthz")
    api.client.get("/metrics")
    api.client.get("/api/v1/gateway/bundle", headers=api.gateway)
    assert [s for s in spans.get_finished_spans() if s.kind == trace.SpanKind.SERVER] == []


def test_json_log_lines_carry_service_and_trace_ids() -> None:
    record = logging.LogRecord("act", logging.INFO, __file__, 1, "request completed", None, None)
    record.fields = {"event": "request.completed", "status": 201}
    tracer = tracer_provider(None, 1.0).get_tracer("test")
    with tracer.start_as_current_span("x") as span:
        line = json.loads(JsonFormatter().format(record))
    assert line["service"] == "control-tower"
    assert line["msg"] == "request completed"
    assert line["status"] == 201
    assert line["trace_id"] == format(span.get_span_context().trace_id, "032x")
    outside = json.loads(JsonFormatter().format(record))
    assert "trace_id" not in outside


def test_json_log_includes_errors() -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        record = logging.LogRecord(
            "act", logging.ERROR, __file__, 1, "failed", None, sys.exc_info()
        )
    assert "ValueError: boom" in json.loads(JsonFormatter().format(record))["error"]


def test_configure_logging_writes_json_to_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    root = logging.getLogger()
    saved = root.handlers[:], root.level
    try:
        configure_logging()
        assert logging.getLogger("uvicorn.access").disabled
        logging.getLogger("act_control_tower.test").info("hello", extra={"fields": {"k": "v"}})
        out = capsys.readouterr().out.strip().splitlines()[-1]
        line = json.loads(out)
        assert {k: line[k] for k in ("msg", "k", "service")} == {
            "msg": "hello",
            "k": "v",
            "service": "control-tower",
        }
    finally:
        root.handlers, _ = saved
        root.setLevel(saved[1])
        logging.getLogger("uvicorn.access").disabled = False


def test_access_log_has_route_and_actor(api: Api, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="act_control_tower.access")
    api.post("/teams", {"id": "logged", "name": "T", "cost_centre": "C"})
    [record] = [r for r in caplog.records if r.name == "act_control_tower.access"]
    fields = record.fields  # type: ignore[attr-defined]
    assert fields["route"] == "/api/v1/teams"
    assert fields["status"] == 201
    assert fields["actor"] == "alice.admin"
    assert "logged" not in json.dumps(fields)  # no request body content


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"CT_TRACE_SAMPLE_RATIO": "0.25"}, {"trace_sample_ratio": 0.25}),
        ({"ACT_LOG_JSON": "0"}, {"json_logs": False}),
        (
            {"OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://otel-collector:4318/v1/traces"},
            {"otlp_endpoint": "http://otel-collector:4318/v1/traces"},
        ),
        ({}, {"trace_sample_ratio": 1.0, "json_logs": True, "otlp_endpoint": None}),
    ],
)
def test_telemetry_settings(env: dict[str, str], expected: dict[str, Any]) -> None:
    base = {
        "DATABASE_URL": "postgresql+psycopg://x@y/z",
        "CT_SIGNING_KEY": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        "CT_ADMIN_TOKEN": "a" * 32,
        "CT_GATEWAY_TOKEN": "g" * 32,
    }
    settings = Settings.from_env(base | env)
    for key, value in expected.items():
        assert getattr(settings, key) == value


@pytest.mark.parametrize("ratio", ["2", "-0.1", "most"])
def test_bad_sample_ratio(ratio: str) -> None:
    with pytest.raises(ValueError, match="CT_TRACE_SAMPLE_RATIO"):
        Settings.from_env(
            {
                "DATABASE_URL": "postgresql+psycopg://x@y/z",
                "CT_SIGNING_KEY": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
                "CT_ADMIN_TOKEN": "a" * 32,
                "CT_GATEWAY_TOKEN": "g" * 32,
                "CT_TRACE_SAMPLE_RATIO": ratio,
            }
        )


def test_spend_and_caps_are_metrics(api: Api) -> None:
    api.seed()  # provider "mock" with a USD 5 cap
    event = {
        "seq": 1,
        "request_id": "r",
        "consumer_id": "c",
        "alias": "a",
        "route_version": 1,
        "provider_id": "mock",
        "model": "m",
        "tokens_in": 1,
        "tokens_out": 1,
        "cost_nano_usd": 1_250_000_000,
        "status": 200,
        "latency_ms": 1,
        "day": today().isoformat(),
        "at": "2026-12-18T10:00:00Z",
    }
    api.client.post(
        "/api/v1/gateway/usage-events",
        json={"gateway_instance": "g/1", "events": [event]},
        headers=api.gateway,
    )
    text = metrics_text(api)
    assert 'act_ct_spend_today_usd{provider="mock"} 1.25' in text
    assert 'act_ct_spend_cap_usd{provider="mock"} 5.0' in text


def test_spend_metrics_survive_a_database_outage(settings: Settings) -> None:
    from fastapi.testclient import TestClient

    from act_control_tower.app import create_app
    from act_control_tower.db import make_engine

    dead = make_engine("postgresql+psycopg://act@127.0.0.1:1/none?connect_timeout=1")
    response = TestClient(create_app(settings, dead)).get("/metrics")
    assert response.status_code == 200  # the scrape works; spend gauges are simply absent
    assert "act_ct_spend_today_usd{" not in response.text
    dead.dispose()
