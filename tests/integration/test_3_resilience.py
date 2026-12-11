"""Resilience end to end (N5, P1, D-001): outages are simulated by stopping real services.

These tests run last (file order) and always restart what they stop.
"""

from __future__ import annotations

import time

from itkit import World, eventually, http


def test_control_tower_outage_fails_closed_then_recovers(world: World) -> None:
    """N5: "verified by a test that stops the Control Tower"."""
    stack = world.stack
    assert world.chat().status == 200
    stopped = (
        time.monotonic()
    )  # the Control Tower can stop answering as soon as this command starts
    stack.stop("control-tower")
    try:
        # Within the limit the gateway keeps serving, governed by its last signed bundle.
        time.sleep(stack.staleness / 3)
        assert world.chat().status == 200

        # Past the limit it fails closed: 503 governance_unavailable with Retry-After.
        _, _ = eventually(
            lambda: True if world.chat().status == 503 else None,
            stack.staleness + stack.refresh + 5,
        )
        failed_after = time.monotonic() - stopped
        response = world.chat()
        assert response.body["error"]["code"] == "governance_unavailable"
        assert int(response.headers["Retry-After"]) >= 1
        assert http("GET", f"{stack.gateway}/readyz").body["reason"] == "policy_bundle_stale"
        # It must not fail closed early: the last proof was at most one poll before the stop.
        assert failed_after >= stack.staleness - stack.refresh - 1, failed_after
        print(f"failed closed {failed_after:.1f}s after the Control Tower stopped")
    finally:
        stack.start("control-tower")
    _, took = eventually(lambda: True if world.chat().status == 200 else None, 90)
    print(f"recovered {took:.1f}s after the Control Tower was started")


def test_database_outage_keeps_the_gateway_governed(world: World) -> None:
    stack = world.stack
    stack.stop("db")
    try:
        eventually(
            lambda: True if http("GET", f"{stack.control_tower}/readyz").status == 503 else None, 30
        )
        # The Control Tower can't build a bundle, so the gateway keeps its last good one.
        assert world.chat().status == 200
        # Changes are refused while the database is down; nothing half-done reaches the gateway.
        assert world.ct("GET", "/routes").status >= 500
    finally:
        stack.start("db")
    eventually(
        lambda: True if http("GET", f"{stack.control_tower}/readyz").status == 200 else None, 60
    )
    world.ok("GET", "/routes")
    world.wait_status(200)


def test_provider_outage_is_an_upstream_error_not_a_hang(world: World) -> None:
    stack = world.stack
    stack.stop("mock-provider")
    try:
        response = world.chat()
        assert response.status in (502, 504)
        assert response.body["error"]["code"] in ("upstream_error", "upstream_timeout")
    finally:
        stack.start("mock-provider")
    world.wait_status(200, timeout=60)


def test_gateway_with_the_wrong_signing_key_never_serves(world: World) -> None:
    url = world.stack.wrong_key_gateway
    ready = http("GET", f"{url}/readyz")
    assert ready.status == 503
    assert ready.body["reason"] == "no_policy_bundle"
    response = http(
        "POST",
        f"{url}/v1/chat/completions",
        {"model": world.standard, "messages": [{"role": "user", "content": "x"}]},
        {"Authorization": f"Bearer {world.keys['disputes']}"},
    )
    assert response.status == 503
    assert response.body["error"]["code"] == "governance_unavailable"
