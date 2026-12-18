"""Spend cap on the Control Tower side (UC-4): usage events, caps, spend section, spend view."""

from __future__ import annotations

import base64
import json
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from act_control_tower.money import (
    DUBAI,
    dubai_day,
    nano_per_token,
    nano_to_usd,
    today,
    usd_to_nano,
)

if TYPE_CHECKING:
    from conftest import Api

OWNED = {"owner": "o", "team_id": "ai-platform", "risk_tier": "low"}


def event(seq: int, cost: int = 1000, day: date | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "seq": seq,
        "request_id": f"req-{seq}",
        "consumer_id": "dispute-assistant",
        "alias": "bank-chat-standard",
        "route_version": 1,
        "provider_id": "mock",
        "model": "claude-sonnet-5-5",
        "tokens_in": 10,
        "tokens_out": 20,
        "cost_nano_usd": cost,
        "status": 200,
        "latency_ms": 12,
        "day": (day or today()).isoformat(),
        "at": datetime.now(UTC).isoformat(),
    } | extra


def send(
    api: Api, events: list[dict[str, Any]], instance: str = "gateway-1/abc", status: int = 200
) -> Any:
    response = api.client.post(
        "/api/v1/gateway/usage-events",
        json={"gateway_instance": instance, "events": events},
        headers=api.gateway,
    )
    assert response.status_code == status, response.text
    return response.json()


def bundle_spend(api: Api) -> dict[str, Any]:
    envelope = api.client.get("/api/v1/gateway/bundle", headers=api.gateway).json()
    payload: dict[str, Any] = json.loads(base64.b64decode(envelope["payload"]))
    spend: dict[str, Any] = payload["spend"]
    return spend


# --- money and the business day -------------------------------------------------------------


@pytest.mark.parametrize(
    ("utc", "expected"),
    [
        (datetime(2026, 12, 11, 19, 59, 59, tzinfo=UTC), date(2026, 12, 11)),
        (datetime(2026, 12, 11, 20, 0, 0, tzinfo=UTC), date(2026, 12, 12)),
        (datetime(2026, 12, 31, 20, 0, 0, tzinfo=UTC), date(2027, 1, 1)),
    ],
)
def test_dubai_day_boundaries(utc: datetime, expected: date) -> None:
    assert dubai_day(utc) == expected
    assert DUBAI.utcoffset(None) == timedelta(hours=4)


@pytest.mark.parametrize(
    ("per_mtok", "nano"),
    [(0, 0), (4, 4000), (0.1, 100), (0.0001, 1), (0.00001, 1), (2.5, 2500), (20, 20000)],
)
def test_prices_convert_to_whole_nano_usd_rounded_up(per_mtok: float, nano: int) -> None:
    assert nano_per_token(per_mtok) == nano


def test_usd_and_nano() -> None:
    assert usd_to_nano(5) == 5_000_000_000
    assert usd_to_nano(0.000000001) == 1
    assert nano_to_usd(1_500_000_000) == 1.5


# --- usage events ---------------------------------------------------------------------------


def test_usage_events_are_stored_once(api: Api) -> None:
    api.seed()
    result = send(api, [event(1), event(2)])
    assert result == {"accepted": 2, "duplicates": 0, "last_seq": 2}
    again = send(api, [event(2), event(3)])  # a resent batch overlapping the last one
    assert again == {"accepted": 1, "duplicates": 1, "last_seq": 3}
    assert api.get("/spend")["providers"][0]["requests"] == 3


def test_same_seq_from_another_instance_is_a_different_event(api: Api) -> None:
    api.seed()
    send(api, [event(1)], instance="gateway-1/aaa")
    assert send(api, [event(1)], instance="gateway-1/bbb")["accepted"] == 1


def test_priced_usage_raises_the_version_free_usage_does_not(api: Api) -> None:
    api.seed()
    start = int(api.get("/system")["catalog_version"])
    send(api, [event(1, cost=0)])
    assert int(api.get("/system")["catalog_version"]) == start
    send(api, [event(2, cost=5)])
    assert int(api.get("/system")["catalog_version"]) == start + 1
    send(api, [event(2, cost=5)])  # duplicate: nothing new
    assert int(api.get("/system")["catalog_version"]) == start + 1


def test_usage_needs_the_gateway_token(api: Api) -> None:
    body = {"gateway_instance": "g/1", "events": [event(1)]}
    assert api.client.post("/api/v1/gateway/usage-events", json=body).status_code == 401
    admin = api.client.post("/api/v1/gateway/usage-events", json=body, headers=api.admin)
    assert admin.status_code == 401


@pytest.mark.parametrize(
    ("change", "instance"),
    [
        ({"cost_nano_usd": -1}, "g/1"),
        ({"seq": 0}, "g/1"),
        ({"tokens_in": -5}, "g/1"),
        ({"status": 99}, "g/1"),
        ({"prompt": "leaked text"}, "g/1"),  # unknown fields (like prompt text) are refused
        ({"day": "11-12-2026"}, "g/1"),
        ({}, "has spaces"),
        ({}, ""),
    ],
)
def test_invalid_usage_is_refused(api: Api, change: dict[str, Any], instance: str) -> None:
    api.seed()
    send(api, [event(1) | change], instance=instance, status=422)


def test_batch_size_limits(api: Api) -> None:
    api.seed()
    send(api, [], status=422)
    send(api, [event(i) for i in range(1, 1002)], status=422)
    assert send(api, [event(i) for i in range(1, 1001)])["accepted"] == 1000


# --- caps -------------------------------------------------------------------------------------


def priced_provider(api: Api, cap: float | None) -> None:
    api.post(
        "/providers",
        {
            "id": "paid",
            "type": "anthropic",
            "base_url": "https://api.example.invalid",
            "secret_ref": "ANTHROPIC_API_KEY",
            "region": "us",
            "resident": False,
            "daily_cap_usd": cap,
        }
        | OWNED,
    )
    api.post("/providers/paid/approve", status=200)
    api.post(
        "/models",
        {
            "id": "opus",
            "provider_id": "paid",
            "provider_model_id": "claude-opus-5-5",
            "max_data_class": "internal",
            "price_in_per_mtok_usd": 4,
            "price_out_per_mtok_usd": 20,
            "supports_sampling": False,
            "supports_forced_tool_choice": False,
        }
        | OWNED,
    )


def test_priced_model_needs_a_capped_provider(api: Api) -> None:
    api.seed()
    priced_provider(api, cap=None)
    detail = api.post("/models/opus/approve", status=422)["detail"]
    assert "daily_cap_usd" in detail
    response = api.client.put(
        "/api/v1/providers/paid/cap", json={"daily_cap_usd": 5}, headers=api.admin
    )
    assert response.status_code == 200
    api.post("/models/opus/approve", status=200)


def test_free_model_needs_no_cap(api: Api) -> None:
    api.seed()
    api.post(
        "/providers",
        {
            "id": "free",
            "type": "mock",
            "base_url": "http://m",
            "secret_ref": "K",
            "region": "local",
            "resident": True,
        }
        | OWNED,
    )
    api.post("/providers/free/approve", status=200)
    api.post(
        "/models",
        {
            "id": "free-model",
            "provider_id": "free",
            "provider_model_id": "x",
            "max_data_class": "public",
            "price_in_per_mtok_usd": 0,
            "price_out_per_mtok_usd": 0,
            "supports_sampling": True,
            "supports_forced_tool_choice": True,
        }
        | OWNED,
    )
    api.post("/models/free-model/approve", status=200)


def test_cap_changes_are_audited_and_cannot_strand_a_priced_model(api: Api) -> None:
    api.seed()
    priced_provider(api, cap=5)
    api.post("/models/opus/approve", status=200)
    response = api.client.put(
        "/api/v1/providers/paid/cap", json={"daily_cap_usd": 2.5}, headers=api.admin
    )
    assert response.json()["daily_cap_usd"] == 2.5
    event_ = api.get("/audit-events")[0]
    assert (event_["action"], event_["detail"]) == ("set_cap", {"before": 5.0, "after": 2.5})
    removal = api.client.put(
        "/api/v1/providers/paid/cap", json={"daily_cap_usd": None}, headers=api.admin
    )
    assert removal.status_code == 422
    api.post("/models/opus/retire", status=200)
    removal = api.client.put(
        "/api/v1/providers/paid/cap", json={"daily_cap_usd": None}, headers=api.admin
    )
    assert removal.status_code == 200


@pytest.mark.parametrize("cap", [-1, 100_001, "five"])
def test_cap_validation(api: Api, cap: Any) -> None:
    api.seed()
    response = api.client.put(
        "/api/v1/providers/mock/cap", json={"daily_cap_usd": cap}, headers=api.admin
    )
    assert response.status_code == 422


def test_cap_for_unknown_provider(api: Api) -> None:
    response = api.client.put(
        "/api/v1/providers/ghost/cap", json={"daily_cap_usd": 1}, headers=api.admin
    )
    assert response.status_code == 404


# --- the spend section of the bundle ---------------------------------------------------------


def test_bundle_carries_caps_today_spend_and_acks(api: Api) -> None:
    api.seed()  # provider "mock" has a USD 5 cap
    yesterday = today() - timedelta(days=1)
    send(
        api,
        [event(1, cost=700), event(2, cost=300), event(3, cost=999, day=yesterday)],
        instance="gw/a",
    )
    send(api, [event(1, cost=50)], instance="gw/b")
    spend = bundle_spend(api)
    assert spend["day"] == today().isoformat()
    assert spend["providers"] == {"mock": {"cap_nano_usd": 5_000_000_000, "spent_nano_usd": 1050}}
    assert spend["acks"] == {"gw/a": 3, "gw/b": 1}


def test_uncapped_and_unapproved_providers_are_not_in_the_spend_section(api: Api) -> None:
    api.seed()
    priced_provider(api, cap=None)
    api.post("/providers/paid/retire", status=200)
    assert set(bundle_spend(api)["providers"]) == {"mock"}


# --- the spend view -------------------------------------------------------------------------


def test_spend_view_per_provider_and_consumer(api: Api) -> None:
    api.seed()
    send(api, [event(1, cost=1_000_000_000), event(2, cost=500_000_000, consumer_id="other-app")])
    view = api.get("/spend")
    assert view["day"] == today().isoformat()
    [mock] = view["providers"]
    assert (mock["spent_usd"], mock["remaining_usd"], mock["requests"]) == (1.5, 3.5, 2)
    consumers = {c["consumer_id"]: c for c in view["consumers"]}
    assert consumers["dispute-assistant"]["spent_usd"] == 1.0
    assert consumers["other-app"]["tokens_out"] == 20


def test_spend_view_for_another_day_and_bad_input(api: Api) -> None:
    api.seed()
    send(api, [event(1, cost=10, day=date(2026, 1, 1))])
    assert api.get("/spend?day=2026-01-01")["providers"][0]["requests"] == 1
    assert api.get("/spend")["providers"][0]["requests"] == 0
    assert api.client.get("/api/v1/spend?day=yesterday", headers=api.admin).status_code == 422
    assert api.client.get("/api/v1/spend", headers=api.gateway).status_code == 401


def test_spend_view_never_shows_negative_remaining(api: Api) -> None:
    api.seed()
    send(api, [event(1, cost=usd_to_nano(6))])  # over the cap (possible across several gateways)
    assert api.get("/spend")["providers"][0]["remaining_usd"] == 0.0
