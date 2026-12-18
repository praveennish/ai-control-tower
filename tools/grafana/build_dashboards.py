"""Generate the Grafana dashboards (UC-5) as JSON, so they are reviewed and versioned as code.

    uv run python tools/grafana/build_dashboards.py

Writes deploy/compose/observability/grafana/dashboards/*.json. A test checks the files are current.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parents[2] / "deploy/compose/observability/grafana/dashboards"
PROM = {"type": "prometheus", "uid": "prometheus"}


def panel(
    title: str,
    exprs: list[tuple[str, str]],
    *,
    kind: str = "timeseries",
    unit: str = "short",
    x: int = 0,
    y: int = 0,
    w: int = 12,
    h: int = 8,
    thresholds: list[tuple[str, float | None]] | None = None,
    description: str = "",
    exemplars: bool = False,
) -> dict[str, Any]:
    steps = [{"color": color, "value": value} for color, value in (thresholds or [("green", None)])]
    return {
        "type": kind,
        "title": title,
        "description": description,
        "datasource": PROM,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "fieldConfig": {
            "defaults": {"unit": unit, "thresholds": {"mode": "absolute", "steps": steps}},
            "overrides": [],
        },
        "options": {"legend": {"displayMode": "list", "placement": "bottom"}}
        if kind == "timeseries"
        else {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "background"},
        "targets": [
            {
                "refId": chr(65 + i),
                "datasource": PROM,
                "expr": expr,
                "legendFormat": legend,
                "exemplar": exemplars,
            }
            for i, (expr, legend) in enumerate(exprs)
        ],
    }


def dashboard(
    uid: str, title: str, description: str, panels: list[dict[str, Any]]
) -> dict[str, Any]:
    for i, p in enumerate(panels, start=1):
        p["id"] = i
    return {
        "uid": uid,
        "title": title,
        "description": description,
        "tags": ["ai-control-tower"],
        "timezone": "browser",
        "schemaVersion": 39,
        "version": 1,
        "refresh": "10s",
        "time": {"from": "now-30m", "to": "now"},
        "panels": panels,
    }


def p95(metric: str, by: str = "") -> str:
    group = f"le{', ' + by if by else ''}"
    return f"histogram_quantile(0.95, sum by ({group}) (rate({metric}_bucket[5m])))"


GATEWAY = dashboard(
    "act-gateway",
    "Gateway overview",
    "Request rate, errors, latency, gateway overhead (N1), tokens and policy freshness (D-001).",
    [
        panel(
            "Requests / s",
            [("sum(rate(act_gateway_requests_total[5m]))", "requests/s")],
            kind="stat",
            unit="reqps",
            w=6,
            h=4,
        ),
        panel(
            "Refused or failed (%)",
            [
                (
                    '100 * sum(rate(act_gateway_requests_total{code!="ok"}[5m])) '
                    "/ clamp_min(sum(rate(act_gateway_requests_total[5m])), 1e-9)",
                    "",
                )
            ],
            kind="stat",
            unit="percent",
            x=6,
            w=6,
            h=4,
            thresholds=[("green", None), ("orange", 5), ("red", 20)],
        ),
        panel(
            "Gateway overhead p95 (N1 < 10 ms)",
            [(p95("act_gateway_overhead_seconds"), "p95")],
            kind="stat",
            unit="s",
            x=12,
            w=6,
            h=4,
            thresholds=[("green", None), ("orange", 0.008), ("red", 0.01)],
        ),
        panel(
            "Policy bundle age (fail closed at 300 s)",
            [("act_policy_bundle_age_seconds", "age")],
            kind="stat",
            unit="s",
            x=18,
            w=6,
            h=4,
            thresholds=[("green", None), ("orange", 120), ("red", 300)],
            description="Seconds since the last verified bundle or heartbeat. -1 = no bundle yet.",
        ),
        panel(
            "Requests by outcome",
            [("sum by (code) (rate(act_gateway_requests_total[5m]))", "{{code}}")],
            y=4,
            unit="reqps",
        ),
        panel(
            "Latency p50 / p95 / p99 (with trace exemplars)",
            [
                (p95("act_gateway_request_duration_seconds").replace("0.95", q), lbl)
                for q, lbl in (("0.5", "p50"), ("0.95", "p95"), ("0.99", "p99"))
            ],
            x=12,
            y=4,
            unit="s",
            exemplars=True,
        ),
        panel(
            "Gateway overhead p95 (provider time excluded)",
            [(p95("act_gateway_overhead_seconds"), "overhead p95")],
            y=12,
            unit="s",
            exemplars=True,
            thresholds=[("green", None), ("red", 0.01)],
        ),
        panel(
            "Tokens / s",
            [("sum by (direction) (rate(act_gateway_tokens_total[5m]))", "{{direction}}")],
            x=12,
            y=12,
            unit="short",
        ),
        panel(
            "Usage events waiting for the Control Tower",
            [("act_usage_backlog_events", "backlog")],
            y=20,
            w=24,
            h=6,
        ),
    ],
)

CONSUMERS = dashboard(
    "act-consumers",
    "Consumers and spend",
    "Calls, tokens and cost per consumer, and spend today against each provider's cap (L4, UC-4).",
    [
        panel(
            "Spend today vs cap (USD, Asia/Dubai day)",
            [
                ("act_ct_spend_today_usd", "{{provider}} spent"),
                ("act_ct_spend_cap_usd", "{{provider}} cap"),
            ],
            kind="bargauge",
            unit="currencyUSD",
            w=24,
            h=6,
        ),
        panel(
            "Requests by consumer",
            [("sum by (consumer) (rate(act_gateway_requests_total[5m]))", "{{consumer}}")],
            y=6,
            unit="reqps",
        ),
        panel(
            "Refusals by consumer and reason",
            [
                (
                    'sum by (consumer, code) (rate(act_gateway_requests_total{code!="ok"}[5m]))',
                    "{{consumer}} {{code}}",
                )
            ],
            x=12,
            y=6,
            unit="reqps",
        ),
        panel(
            "Tokens by consumer",
            [("sum by (consumer) (rate(act_gateway_tokens_total[5m]))", "{{consumer}}")],
            y=14,
            unit="short",
        ),
        panel(
            "Cost by consumer (USD, last hour)",
            [("sum by (consumer) (increase(act_gateway_cost_usd_total[1h]))", "{{consumer}}")],
            x=12,
            y=14,
            unit="currencyUSD",
        ),
    ],
)

PROVIDERS = dashboard(
    "act-providers",
    "Providers",
    "Provider latency, errors and tokens (foundation for provider scorecards, J1).",
    [
        panel(
            "Provider latency p95",
            [
                (
                    p95("act_gateway_provider_duration_seconds", "provider, model"),
                    "{{provider}} {{model}}",
                )
            ],
            unit="s",
        ),
        panel(
            "Provider calls by outcome",
            [
                (
                    "sum by (provider, outcome) "
                    "(rate(act_gateway_provider_duration_seconds_count[5m]))",
                    "{{provider}} {{outcome}}",
                )
            ],
            x=12,
            unit="reqps",
        ),
        panel(
            "Tokens by provider",
            [
                (
                    "sum by (provider, direction) (rate(act_gateway_tokens_total[5m]))",
                    "{{provider}} {{direction}}",
                )
            ],
            y=8,
            unit="short",
        ),
        panel(
            "Control Tower API p95 (N3 < 300 ms)",
            [(p95("act_ct_http_request_duration_seconds", "route"), "{{route}}")],
            x=12,
            y=8,
            unit="s",
            thresholds=[("green", None), ("red", 0.3)],
        ),
    ],
)


def render() -> dict[str, str]:
    return {
        f"{d['uid']}.json": json.dumps(d, indent=2, sort_keys=True) + "\n"
        for d in (GATEWAY, CONSUMERS, PROVIDERS)
    }


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in render().items():
        (OUT / name).write_text(text)
        print(f"wrote {OUT / name}")
