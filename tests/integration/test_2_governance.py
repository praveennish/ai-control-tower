"""UC-2 and UC-6 end to end: changes made through the Control Tower API reach the gateway within one
poll, through the signed bundle."""

from __future__ import annotations

from itkit import World, eventually


def suspend(world: World, kind: str, asset_id: str = "") -> str:
    body = {"asset_kind": kind, "asset_id": asset_id, "reason": "integration test"}
    suspension_id: str = world.ok("POST", "/suspensions", body)["id"]
    return suspension_id


def test_alias_suspension_and_resume(world: World) -> None:
    sid = suspend(world, "alias", world.standard)
    try:
        took = world.wait_status(403)
        assert world.chat().body["error"]["code"] == "asset_suspended"
        assert world.chat(model=world.fast).status == 200  # other aliases keep working
        print(f"alias suspension took effect after {took:.1f}s")
    finally:
        world.ok("DELETE", f"/suspensions/{sid}")
    world.wait_status(200)


def test_route_suspension(world: World) -> None:
    sid = suspend(world, "route", world.name("route-fast"))
    try:
        world.wait_status(403, model=world.fast)
        assert world.chat(model=world.standard).status == 200
    finally:
        world.ok("DELETE", f"/suspensions/{sid}")
    world.wait_status(200, model=world.fast)


def test_consumer_suspension_isolates_one_consumer(world: World) -> None:
    sid = suspend(world, "consumer", world.name("faq"))
    try:
        world.wait_status(403, consumer="faq", model=world.fast)
        assert world.chat(consumer="disputes", model=world.fast).status == 200
    finally:
        world.ok("DELETE", f"/suspensions/{sid}")
    world.wait_status(200, consumer="faq", model=world.fast)


def test_global_stop(world: World) -> None:
    sid = suspend(world, "global")
    try:
        world.wait_status(403)
        assert world.chat(consumer="faq", model=world.fast).status == 403
    finally:
        world.ok("DELETE", f"/suspensions/{sid}")
    world.wait_status(200)


def test_key_issue_and_revocation(world: World) -> None:
    key = world.ok("POST", f"/consumers/{world.name('faq')}/keys")
    world.keys["faq-2"] = key["secret"]
    world.wait_status(200, consumer="faq-2", model=world.fast)
    world.ok("DELETE", f"/consumers/{world.name('faq')}/keys/{key['id']}")
    world.wait_status(401, consumer="faq-2", model=world.fast)
    assert world.chat(consumer="faq", model=world.fast).status == 200  # the other key still works


def test_route_update_creates_a_new_version(world: World) -> None:
    body = {"max_tokens": 1024, "default_max_tokens": 64, "targets": [world.name("haiku")]}
    world.ok("PUT", f"/routes/{world.name('route-fast')}", body)

    def new_version_served() -> bool | None:
        response = world.chat(model=world.fast)
        return True if response.headers.get("X-Act-Route") == f"{world.fast}@v2" else None

    eventually(new_version_served, world.stack.propagation)


def test_entitlement_removal(world: World) -> None:
    world.ok("PUT", f"/consumers/{world.name('faq')}/entitlements", {"entitled_aliases": []})
    try:
        world.wait_status(404, consumer="faq", model=world.fast)
    finally:
        world.ok(
            "PUT",
            f"/consumers/{world.name('faq')}/entitlements",
            {"entitled_aliases": [world.fast]},
        )
    world.wait_status(200, consumer="faq", model=world.fast)


def test_audit_and_system_views(world: World) -> None:
    events = world.ok("GET", "/audit-events?limit=500")
    ours = [e for e in events if e["actor"] == "it-runner"]
    actions = {e["action"] for e in ours}
    assert {"create", "approve", "issue_key", "suspend", "resume", "revoke_key"} <= actions
    gateways = {g["gateway_id"]: g for g in world.ok("GET", "/system")["gateways"]}
    assert "gateway-1" in gateways
    assert gateways["gateway-1"]["seconds_since_poll"] < world.stack.refresh * 3 + 5
