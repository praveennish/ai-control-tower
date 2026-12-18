"""UC-5 end to end: one request can be followed in traces (Tempo), metrics (Prometheus) and
logs (Loki), and the dashboards are provisioned in Grafana (E1, E2, E3, N12).

The observability checks need the full Compose stack, so they run when ACT_IT_TELEMETRY=1 (the CI
job sets it). The Server-Timing check always runs.
"""

from __future__ import annotations

import base64
import os
import re
import secrets
import time
import urllib.parse
from typing import Any

import pytest
from itkit import World, eventually, http

TELEMETRY = os.environ.get("ACT_IT_TELEMETRY") == "1"
needs_stack = pytest.mark.skipif(
    not TELEMETRY, reason="needs the observability stack (ACT_IT_TELEMETRY=1)"
)

TEMPO = os.environ.get("ACT_IT_TEMPO_URL", "http://localhost:3200")
PROMETHEUS = os.environ.get("ACT_IT_PROMETHEUS_URL", "http://localhost:9090")
LOKI = os.environ.get("ACT_IT_LOKI_URL", "http://localhost:3100")
GRAFANA = os.environ.get("ACT_IT_GRAFANA_URL", "http://localhost:3000")


def traced_request(world: World) -> str:
    """Send one request inside a trace of our own; return its trace ID."""
    trace_id = secrets.token_hex(16)
    headers = {
        "Authorization": f"Bearer {world.keys['disputes']}",
        "traceparent": f"00-{trace_id}-{secrets.token_hex(8)}-01",
    }
    body = {"model": world.standard, "messages": [{"role": "user", "content": "trace me"}]}
    response = http("POST", f"{world.stack.gateway}/v1/chat/completions", body, headers)
    assert response.status == 200, response.body
    return trace_id


def test_server_timing_reports_gateway_and_provider_time(world: World) -> None:
    timing = world.chat().headers["Server-Timing"]
    match = re.fullmatch(r"gw;dur=([\d.]+), provider;dur=([\d.]+)", timing)
    assert match, timing
    total, provider = float(match[1]), float(match[2])
    assert 0 <= provider <= total


@needs_stack
def test_request_is_traced_in_tempo(world: World) -> None:
    trace_id = traced_request(world)

    def spans() -> list[str] | None:
        response = http("GET", f"{TEMPO}/api/v2/traces/{trace_id}")
        if response.status != 200 or not isinstance(response.body, dict):
            return None
        names = [
            span["name"]
            for batch in response.body.get("trace", {}).get("resourceSpans", [])
            for scope in batch.get("scopeSpans", [])
            for span in scope.get("spans", [])
        ]
        return names if "POST /v1/messages" in names else None

    names, took = eventually(spans, 60, interval=1)
    assert {"POST /v1/chat/completions", f"chat {world.standard}", "POST /v1/messages"} <= set(
        names
    )
    print(f"trace visible in Tempo after {took:.1f}s: {sorted(set(names))}")


def prometheus(query: str) -> list[dict[str, Any]]:
    response = http("GET", f"{PROMETHEUS}/api/v1/query?query={urllib.parse.quote(query)}")
    assert response.status == 200, response.body
    result: list[dict[str, Any]] = response.body["data"]["result"]
    return result


@needs_stack
def test_metrics_reach_prometheus(world: World) -> None:
    world.chat()
    query = f'act_gateway_requests_total{{alias="{world.standard}",code="ok"}}'
    eventually(lambda: prometheus(query) or None, 60, interval=1)
    eventually(
        lambda: prometheus(f'act_ct_spend_cap_usd{{provider="{world.name("paid")}"}}') or None,
        60,
        1,
    )
    assert prometheus("act_policy_bundle_age_seconds")[0]["value"][1] != "-1"
    targets = http("GET", f"{PROMETHEUS}/api/v1/targets").body["data"]["activeTargets"]
    assert {t["labels"]["job"]: t["health"] for t in targets} == {
        "gateway": "up",
        "control-tower": "up",
        "otel-collector": "up",
    }


@needs_stack
def test_log_line_is_in_loki_with_its_trace_id(world: World) -> None:
    trace_id = traced_request(world)
    query = urllib.parse.quote(f'{{service_name="gateway"}} |= "{trace_id}"')
    start = int((time.time() - 300) * 1e9)

    def lines() -> list[Any] | None:
        response = http(
            "GET", f"{LOKI}/loki/api/v1/query_range?query={query}&start={start}&limit=10"
        )
        if response.status != 200:
            return None
        streams = response.body["data"]["result"]
        return streams or None

    streams, took = eventually(lines, 60, interval=1)
    print(f"log line visible in Loki after {took:.1f}s")
    assert any("request.completed" in value[1] for s in streams for value in s["values"])


@needs_stack
def test_grafana_has_the_dashboards_and_linked_data_sources(world: World) -> None:
    password = os.environ["GRAFANA_ADMIN_PASSWORD"]
    auth = {"Authorization": "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()}
    eventually(lambda: True if http("GET", f"{GRAFANA}/api/health").status == 200 else None, 60, 1)
    found = http("GET", f"{GRAFANA}/api/search?tag=ai-control-tower", headers=auth).body
    assert {d["uid"] for d in found} == {"act-gateway", "act-consumers", "act-providers"}
    sources = {d["uid"]: d for d in http("GET", f"{GRAFANA}/api/datasources", headers=auth).body}
    assert {"prometheus", "tempo", "loki"} <= set(sources)
    for uid in ("prometheus", "loki"):
        health = http("GET", f"{GRAFANA}/api/datasources/uid/{uid}/health", headers=auth)
        assert health.status == 200, (uid, health.body)
    # Grafana's Tempo plugin has no health API, so prove Grafana can reach Tempo through its proxy.
    echo = http("GET", f"{GRAFANA}/api/datasources/proxy/uid/tempo/api/echo", headers=auth)
    assert echo.status == 200 and "echo" in str(echo.body), echo.body
