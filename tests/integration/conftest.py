"""Integration suite (ADR-0028): the real stack, driven only through its public interfaces.

The stack is started separately (`make integration` or the CI job). Each test run creates its own
catalog through the Control Tower API (team, provider, models, routes, consumers, keys), with a
unique prefix, so the suite can run again on the same stack.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator

import pytest
from itkit import Stack, World, eventually, http


@pytest.fixture(scope="session")
def stack() -> Stack:
    s = Stack()
    eventually(
        lambda: True if http("GET", f"{s.control_tower}/readyz").status == 200 else None, 120
    )
    eventually(lambda: True if http("GET", f"{s.gateway}/readyz").status == 200 else None, 120)
    return s


@pytest.fixture(scope="session")
def world(stack: Stack) -> Iterator[World]:
    w = World(stack=stack, run=secrets.token_hex(3), keys={}, key_ids={})
    owned = {"owner": "it-owner", "team_id": w.name("team"), "risk_tier": "low"}
    w.ok("POST", "/teams", {"id": w.name("team"), "name": "Integration", "cost_centre": "CC-IT"})
    provider = w.name("mock")
    w.ok(
        "POST",
        "/providers",
        {
            "id": provider,
            "type": "mock",
            "base_url": stack.mock_url_for_gateway,
            "secret_ref": "MOCK_PROVIDER_API_KEY",
            "region": "local",
            "resident": True,
        }
        | owned,
    )
    w.ok("POST", f"/providers/{provider}/approve")
    for model, physical, forced in (
        ("sonnet", "claude-sonnet-5-5", False),
        ("haiku", "claude-haiku-5-5", True),
    ):
        w.ok(
            "POST",
            "/models",
            {
                "id": w.name(model),
                "provider_id": provider,
                "provider_model_id": physical,
                "max_data_class": "internal",
                "price_in_per_mtok_usd": 0,
                "price_out_per_mtok_usd": 0,
                "supports_sampling": False,
                "supports_forced_tool_choice": forced,
            }
            | owned,
        )
        w.ok("POST", f"/models/{w.name(model)}/approve")
    for route, alias, model in (
        ("route-standard", w.standard, "sonnet"),
        ("route-fast", w.fast, "haiku"),
    ):
        w.ok(
            "POST",
            "/routes",
            {
                "id": w.name(route),
                "alias": alias,
                "max_tokens": 2048,
                "default_max_tokens": 128,
                "targets": [w.name(model)],
            }
            | owned,
        )
        w.ok("POST", f"/routes/{w.name(route)}/approve")
    # A priced route on a capped provider: the mock, charging USD 1 / 10 per million tokens, with a
    # USD 0.002 daily cap, so a handful of requests reach the cap (UC-4) at no real cost.
    paid = w.name("paid")
    w.ok(
        "POST",
        "/providers",
        {
            "id": paid,
            "type": "mock",
            "base_url": stack.mock_url_for_gateway,
            "secret_ref": "MOCK_PROVIDER_API_KEY",
            "region": "local",
            "resident": True,
            "daily_cap_usd": 0.002,
        }
        | owned,
    )
    w.ok("POST", f"/providers/{paid}/approve")
    w.ok(
        "POST",
        "/models",
        {
            "id": w.name("opus"),
            "provider_id": paid,
            "provider_model_id": "claude-opus-5-5",
            "max_data_class": "internal",
            "price_in_per_mtok_usd": 1,
            "price_out_per_mtok_usd": 10,
            "supports_sampling": False,
            "supports_forced_tool_choice": False,
        }
        | owned,
    )
    w.ok("POST", f"/models/{w.name('opus')}/approve")
    w.ok(
        "POST",
        "/routes",
        {
            "id": w.name("route-premium"),
            "alias": w.premium,
            "max_tokens": 512,
            "default_max_tokens": 64,
            "targets": [w.name("opus")],
        }
        | owned,
    )
    w.ok("POST", f"/routes/{w.name('route-premium')}/approve")
    for consumer, aliases in (("disputes", [w.standard, w.fast, w.premium]), ("faq", [w.fast])):
        w.ok(
            "POST",
            "/consumers",
            {"id": w.name(consumer), "name": consumer, "entitled_aliases": aliases} | owned,
        )
        w.ok("POST", f"/consumers/{w.name(consumer)}/approve")
        key = w.ok("POST", f"/consumers/{w.name(consumer)}/keys")
        w.keys[consumer], w.key_ids[consumer] = key["secret"], key["id"]
    # The new catalog reaches the gateway at its next poll.
    w.wait_status(200)
    yield w
    w.close()
    # Leave no active suspension behind for later runs on the same stack.
    for suspension in w.ok("GET", "/suspensions"):
        if (
            suspension["asset_id"].startswith(f"it-{w.run}-")
            or suspension["asset_kind"] == "global"
        ):
            w.ct("DELETE", f"/suspensions/{suspension['id']}")
