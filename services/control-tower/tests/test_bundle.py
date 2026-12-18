"""The signed policy bundle for gateways (UC-3, ADR-0006, D-001)."""

from __future__ import annotations

import base64
import hashlib
import json
from typing import TYPE_CHECKING, Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

if TYPE_CHECKING:
    from conftest import Api
    from httpx2 import Response


def verify(public_key: bytes, payload_b64: str, signature_b64: str) -> dict[str, Any]:
    data = base64.b64decode(payload_b64)
    Ed25519PublicKey.from_public_bytes(public_key).verify(base64.b64decode(signature_b64), data)
    result: dict[str, Any] = json.loads(data)
    return result


def fetch(api: Api, etag: str | None = None) -> Response:
    headers = api.gateway | ({"If-None-Match": etag} if etag else {})
    return api.client.get("/api/v1/gateway/bundle", headers=headers)


def bundle(api: Api) -> dict[str, Any]:
    response = fetch(api)
    assert response.status_code == 200, response.text
    envelope = response.json()
    assert envelope["format"] == "act.signed.v1"
    return verify(api.public_key(), envelope["payload"], envelope["signature"])


def test_bundle_is_signed_and_contains_the_approved_catalog(api: Api) -> None:
    seeded = api.seed()
    payload = bundle(api)
    assert payload["kind"] == "bundle"
    assert payload["schema_version"] == 1
    assert payload["profile"] == "dev"
    assert payload["issued_at"].endswith("Z")
    assert payload["providers"] == {
        "mock": {
            "type": "mock",
            "base_url": "http://mock-provider:8002",
            "secret_ref": "MOCK_PROVIDER_API_KEY",
            "region": "local",
            "resident": True,
        }
    }
    [route] = payload["routes"]
    assert route["alias"] == "bank-chat-standard"
    assert route["targets"] == [
        {
            "provider": "mock",
            "model": "claude-sonnet-5-5",
            "supports_sampling": False,
            "supports_forced_tool_choice": False,
            # USD 2 and 10 per million tokens = 2000 and 10000 nano-USD per token
            "price_in_nano_usd_per_token": 2000,
            "price_out_nano_usd_per_token": 10000,
        }
    ]
    [consumer] = payload["consumers"]
    assert consumer["key_hashes"] == [hashlib.sha256(seeded["key"].encode()).hexdigest()]
    assert consumer["team"] == "ai-platform"
    assert payload["suspensions"] == []
    assert seeded["key"] not in json.dumps(payload)


def test_tampering_breaks_the_signature(api: Api) -> None:
    api.seed()
    envelope = fetch(api).json()
    data = bytearray(base64.b64decode(envelope["payload"]))
    data[10] ^= 1
    tampered = base64.b64encode(bytes(data)).decode()
    try:
        verify(api.public_key(), tampered, envelope["signature"])
    except Exception as exc:  # cryptography raises InvalidSignature
        assert type(exc).__name__ == "InvalidSignature"
    else:
        raise AssertionError("a tampered bundle verified")


def test_only_approved_and_complete_assets_are_included(api: Api) -> None:
    seeded = api.seed()
    owned = {"owner": "o", "team_id": "ai-platform", "risk_tier": "low"}
    # A draft route is left out.
    api.post(
        "/routes",
        {
            "id": "route-draft",
            "alias": "bank-chat-draft",
            "max_tokens": 100,
            "default_max_tokens": 10,
            "targets": ["haiku"],
        }
        | owned,
    )
    # An approved route whose new version adds an unapproved model is left out entirely.
    api.post(
        "/models",
        {
            "id": "draft-model",
            "provider_id": "mock",
            "provider_model_id": "x",
            "max_data_class": "public",
            "price_in_per_mtok_usd": 0,
            "price_out_per_mtok_usd": 0,
            "supports_sampling": True,
            "supports_forced_tool_choice": True,
        }
        | owned,
    )
    api.client.put(
        "/api/v1/routes/route-std",
        headers=api.admin,
        json={"max_tokens": 100, "default_max_tokens": 10, "targets": ["sonnet", "draft-model"]},
    )
    payload = bundle(api)
    assert payload["routes"] == []
    # Entitlements to routes that are not served are dropped; the consumer keeps its key.
    assert payload["consumers"][0]["entitled_aliases"] == []

    # A revoked key removes the consumer, which has no other key.
    api.client.delete(
        f"/api/v1/consumers/dispute-assistant/keys/{seeded['key_id']}", headers=api.admin
    )
    assert bundle(api)["consumers"] == []


def test_retiring_the_provider_removes_its_routes(api: Api) -> None:
    api.seed()
    api.post("/providers/mock/retire", status=200)
    payload = bundle(api)
    assert payload["providers"] == {}
    assert payload["routes"] == []


def test_suspensions_are_in_the_bundle(api: Api) -> None:
    api.seed()
    api.post("/suspensions", {"asset_kind": "global", "reason": "incident drill"})
    api.post(
        "/suspensions", {"asset_kind": "route", "asset_id": "route-std", "reason": "provider down"}
    )
    suspensions = bundle(api)["suspensions"]
    assert [(s["asset_kind"], s["asset_id"]) for s in suspensions] == [
        ("global", ""),
        ("route", "route-std"),
    ]
    assert all(s["since"].endswith("Z") for s in suspensions)


def test_unchanged_catalog_gets_304_with_a_signed_heartbeat(api: Api) -> None:
    api.seed()
    first = fetch(api)
    etag = first.headers["ETag"]
    version = verify(api.public_key(), first.json()["payload"], first.json()["signature"])[
        "version"
    ]

    second = fetch(api, etag)
    assert second.status_code == 304
    assert second.content == b""
    beat = verify(
        api.public_key(),
        second.headers["X-ACT-Heartbeat"],
        second.headers["X-ACT-Heartbeat-Signature"],
    )
    assert beat["kind"] == "heartbeat"
    assert beat["version"] == version
    assert second.headers["X-ACT-Key-Id"] == api.get("/system")["signing_key_id"]

    api.post("/suspensions", {"asset_kind": "global", "reason": "incident drill"})
    third = fetch(api, etag)
    assert third.status_code == 200
    assert third.headers["ETag"] != etag


def test_bundle_needs_the_gateway_token(api: Api) -> None:
    assert api.client.get("/api/v1/gateway/bundle").status_code == 401
    assert api.client.get("/api/v1/gateway/bundle", headers=api.admin).status_code == 401


def test_system_shows_each_gateways_last_poll(api: Api) -> None:
    api.seed()
    fetch(api)
    system = api.get("/system")
    assert system["profile"] == "dev"
    assert len(base64.b64decode(system["signing_public_key"])) == 32
    [gateway] = system["gateways"]
    assert gateway["gateway_id"] == "gw-1"
    assert gateway["last_status"] == 200
    assert gateway["last_version"] == system["catalog_version"]
    assert gateway["seconds_since_poll"] < 60
