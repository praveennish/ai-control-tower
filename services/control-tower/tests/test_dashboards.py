"""The Grafana dashboards in the repo are exactly what tools/grafana/build_dashboards.py produces,
and every panel queries a metric that the services actually expose."""

from __future__ import annotations

import json
import re
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GENERATOR = ROOT / "tools/grafana/build_dashboards.py"
DASHBOARDS = ROOT / "deploy/compose/observability/grafana/dashboards"

# Metric families the gateway and Control Tower register (Go and Python code).
KNOWN = {
    "act_gateway_requests_total",
    "act_gateway_request_duration_seconds",
    "act_gateway_overhead_seconds",
    "act_gateway_provider_duration_seconds",
    "act_gateway_tokens_total",
    "act_gateway_cost_usd_total",
    "act_policy_bundle_age_seconds",
    "act_policy_bundle_version",
    "act_usage_backlog_events",
    "act_ct_http_requests_total",
    "act_ct_http_request_duration_seconds",
    "act_ct_bundle_responses_total",
    "act_ct_usage_events_total",
    "act_ct_spend_today_usd",
    "act_ct_spend_cap_usd",
}


def test_dashboards_are_generated_from_the_code() -> None:
    rendered = runpy.run_path(str(GENERATOR))["render"]()
    on_disk = {p.name: p.read_text() for p in DASHBOARDS.glob("*.json")}
    assert rendered == on_disk, "run: uv run python tools/grafana/build_dashboards.py"


def test_every_panel_uses_a_real_metric() -> None:
    for path in DASHBOARDS.glob("*.json"):
        dashboard = json.loads(path.read_text())
        for panel in dashboard["panels"]:
            for target in panel["targets"]:
                names = set(
                    re.findall(r"\b(act_[a-z_]+?)(?:_bucket|_count|_sum)?\b", target["expr"])
                )
                assert names, (path.name, panel["title"])
                assert names <= KNOWN, (path.name, panel["title"], names - KNOWN)
