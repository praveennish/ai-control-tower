"""Consumer keys (B3, UC-2) and the kill switch (A5, UC-6)."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import Engine, text

if TYPE_CHECKING:
    from conftest import Api


def test_key_is_shown_once_and_only_its_hash_is_stored(api: Api, engine: Engine) -> None:
    seeded = api.seed()
    secret = seeded["key"]
    assert secret.startswith("act_live_")
    assert len(secret) >= 9 + 43  # 256 bits in URL-safe base64
    with engine.connect() as conn:
        stored = conn.execute(text("SELECT key_hash, prefix FROM consumer_keys")).one()
    assert stored.key_hash == hashlib.sha256(secret.encode()).hexdigest()
    assert secret not in str(stored)
    listed = api.get("/consumers/dispute-assistant/keys")
    assert "secret" not in listed[0]
    assert listed[0]["prefix"] == secret[:13]


def test_revoke_key(api: Api) -> None:
    seeded = api.seed()
    path = f"/api/v1/consumers/dispute-assistant/keys/{seeded['key_id']}"
    first = api.client.delete(path, headers=api.admin).json()
    assert first["revoked_by"] == "alice.admin"
    again = api.client.delete(path, headers=api.admin).json()
    assert again["revoked_at"] == first["revoked_at"]
    assert (
        api.client.delete(
            "/api/v1/consumers/dispute-assistant/keys/key_x", headers=api.admin
        ).status_code
        == 404
    )


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"asset_kind": "global", "reason": "bank-wide incident"}, 201),
        ({"asset_kind": "consumer", "asset_id": "dispute-assistant", "reason": "leaked key"}, 201),
        ({"asset_kind": "alias", "asset_id": "bank-chat-standard", "reason": "bad answers"}, 201),
        ({"asset_kind": "route", "asset_id": "route-std", "reason": "provider incident"}, 201),
        ({"asset_kind": "consumer", "asset_id": "ghost", "reason": "x" * 5}, 404),
        ({"asset_kind": "global", "asset_id": "x", "reason": "nope"}, 422),
        ({"asset_kind": "route", "reason": "missing id"}, 422),
        ({"asset_kind": "agent", "asset_id": "a", "reason": "M2 only"}, 422),
        ({"asset_kind": "global", "reason": ""}, 422),
    ],
)
def test_suspend(api: Api, body: dict[str, Any], status: int) -> None:
    api.seed()
    api.post("/suspensions", body, status=status)


def test_suspend_resume_lifecycle_is_audited(api: Api) -> None:
    api.seed()
    body = {
        "asset_kind": "alias",
        "asset_id": "bank-chat-standard",
        "reason": "hallucination report",
    }
    suspension = api.post("/suspensions", body)
    assert suspension["id"].startswith("sus_")
    api.post("/suspensions", body, status=409)
    assert [s["id"] for s in api.get("/suspensions")] == [suspension["id"]]

    resumed = api.client.delete(f"/api/v1/suspensions/{suspension['id']}", headers=api.admin).json()
    assert resumed["resumed_by"] == "alice.admin"
    assert api.get("/suspensions") == []
    assert len(api.get("/suspensions?include_resumed=true")) == 1
    api.post("/suspensions", body)  # can be suspended again after a resume

    events = [(e["action"], e["detail"].get("reason")) for e in api.get("/audit-events")]
    assert ("suspend", "hallucination report") in events
    assert ("resume", None) in events
