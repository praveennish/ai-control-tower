"""UC-4 end to end: the hard daily spend cap, with the mock provider charging like a paid model."""

from __future__ import annotations

from itkit import World, eventually


def provider_spend(world: World, provider: str) -> dict[str, float]:
    spend = world.ok("GET", "/spend")
    [row] = [p for p in spend["providers"] if p["provider_id"] == provider]
    return row  # type: ignore[no-any-return]


def test_cap_is_hard_and_reported(world: World) -> None:
    paid = world.name("paid")
    successes = 0
    refusal = None
    for _ in range(30):
        response = world.chat(model=world.premium)
        if response.status == 200:
            successes += 1
            continue
        refusal = response
        break
    assert refusal is not None, "the cap was never reached"
    assert successes >= 1, "the cap refused even the first request"
    assert refusal.status == 429
    assert refusal.body["error"]["code"] == "spend_cap_exceeded"
    retry_after = int(refusal.headers["Retry-After"])
    assert 0 < retry_after <= 24 * 3600  # seconds until midnight in Dubai

    # Free aliases keep working when a paid provider is capped.
    assert world.chat(model=world.standard).status == 200

    # The Control Tower's authoritative total reaches the successes, and never the cap.
    def counted() -> dict[str, float] | None:
        row = provider_spend(world, paid)
        return row if row["requests"] >= successes else None

    row, _ = eventually(counted, world.stack.propagation)
    assert 0 < row["spent_usd"] <= 0.002
    assert row["daily_cap_usd"] == 0.002
    print(
        f"{successes} paid requests allowed, then 429; counted USD {row['spent_usd']:.6f} of 0.002"
    )


def test_raising_the_cap_takes_effect_within_one_poll(world: World) -> None:
    paid = world.name("paid")
    assert world.chat(model=world.premium).status == 429  # still capped from the previous test
    world.ok("PUT", f"/providers/{paid}/cap", {"daily_cap_usd": 1.0})
    try:
        world.wait_status(200, model=world.premium)
    finally:
        world.ok("PUT", f"/providers/{paid}/cap", {"daily_cap_usd": 0.002})
    world.wait_status(429, model=world.premium)


def test_every_call_is_metered_including_free_ones(world: World) -> None:
    before = provider_spend(world, world.name("mock"))["requests"]
    for _ in range(3):
        assert world.chat(model=world.fast).status == 200

    def metered() -> bool | None:
        return True if provider_spend(world, world.name("mock"))["requests"] >= before + 3 else None

    eventually(metered, world.stack.propagation)
    consumers = {c["consumer_id"]: c for c in world.ok("GET", "/spend")["consumers"]}
    assert consumers[world.name("disputes")]["tokens_out"] > 0
