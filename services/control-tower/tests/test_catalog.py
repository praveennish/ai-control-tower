"""Catalog API: typed assets with owners, approvals, versioned routes, audit (A1, A2, UC-2)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from conftest import Api

OWNED = {"owner": "platform-lead", "team_id": "ai-platform", "risk_tier": "medium"}


def test_seeded_catalog_is_approved_and_listed(api: Api) -> None:
    api.seed()
    assert [p["lifecycle_state"] for p in api.get("/providers")] == ["approved"]
    assert api.get("/providers/mock")["base_url"] == "http://mock-provider:8002"
    route = api.get("/routes/route-std")
    assert route["version"] == 1
    assert route["targets"] == ["sonnet"]
    assert route["created_by"] == "alice.admin"
    assert api.get("/consumers/dispute-assistant")["entitled_aliases"] == ["bank-chat-standard"]


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({}, 401),
        ({"Authorization": "Bearer wrong-token"}, 401),
        ({"Authorization": "Basic abc"}, 401),
    ],
)
def test_admin_token_is_required(api: Api, headers: dict[str, str], status: int) -> None:
    assert api.client.get("/api/v1/providers", headers=headers).status_code == status


def test_gateway_token_cannot_use_the_admin_api(api: Api) -> None:
    assert api.client.get("/api/v1/providers", headers=api.gateway).status_code == 401


def test_changes_need_an_acting_user(api: Api) -> None:
    headers = {"Authorization": api.admin["Authorization"]}
    body = {"id": "t1", "name": "T", "cost_centre": "C"}
    response = api.client.post("/api/v1/teams", json=body, headers=headers)
    assert response.status_code == 400
    assert "X-Acting-User" in response.json()["detail"]


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ({"surprise": True}, "extra_forbidden"),
        ({"owner": ""}, "owner"),
        ({"risk_tier": "extreme"}, "risk_tier"),
        ({"base_url": "not a url"}, "base_url"),
        ({"secret_ref": "has spaces"}, "secret_ref"),
        ({"id": "Bad_ID"}, "id"),
    ],
)
def test_provider_validation(api: Api, body: dict[str, Any], fragment: str) -> None:
    api.post("/teams", {"id": "ai-platform", "name": "AI Platform", "cost_centre": "CC-1"})
    base = {
        "id": "p1",
        "type": "mock",
        "base_url": "http://x",
        "secret_ref": "K",
        "region": "local",
        "resident": True,
    } | OWNED
    result = api.post("/providers", base | body, status=422)
    assert fragment in str(result["detail"])


def test_unknown_team_and_duplicates(api: Api) -> None:
    body = {"id": "t1", "name": "T", "cost_centre": "C"}
    api.post("/teams", body)
    api.post("/teams", body, status=409)
    provider = {
        "id": "p1",
        "type": "mock",
        "base_url": "http://x",
        "secret_ref": "K",
        "region": "local",
        "resident": True,
        "owner": "o",
        "team_id": "nope",
        "risk_tier": "low",
    }
    assert "team 'nope'" in api.post("/providers", provider, status=422)["detail"]


def test_approval_order_is_enforced(api: Api) -> None:
    api.post("/teams", {"id": "ai-platform", "name": "AI Platform", "cost_centre": "CC-1"})
    api.post(
        "/providers",
        {
            "id": "p1",
            "type": "anthropic",
            "base_url": "https://api.example.invalid",
            "secret_ref": "ANTHROPIC_KEY",
            "region": "us",
            "resident": False,
            "daily_cap_usd": 5,
        }
        | OWNED,
    )
    api.post(
        "/models",
        {
            "id": "m1",
            "provider_id": "p1",
            "provider_model_id": "claude-opus-5-5",
            "max_data_class": "internal",
            "price_in_per_mtok_usd": 4,
            "price_out_per_mtok_usd": 20,
            "supports_sampling": False,
            "supports_forced_tool_choice": False,
        }
        | OWNED,
    )
    assert "provider 'p1' must be approved" in api.post("/models/m1/approve", status=422)["detail"]
    api.post(
        "/routes",
        {
            "id": "r1",
            "alias": "bank-chat",
            "max_tokens": 100,
            "default_max_tokens": 50,
            "targets": ["m1"],
        }
        | OWNED,
    )
    assert "model 'm1' must be approved" in api.post("/routes/r1/approve", status=422)["detail"]
    api.post("/providers/p1/approve", status=200)
    api.post("/models/m1/approve", status=200)
    assert api.post("/routes/r1/approve", status=200)["lifecycle_state"] == "approved"


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        ({"default_max_tokens": 9000}, "default_max_tokens"),
        ({"targets": []}, "targets"),
        ({"targets": ["sonnet", "sonnet"]}, "repeat"),
        ({"max_tokens": 9000}, "max_tokens"),
        ({"alias": "Bank Chat"}, "alias"),
    ],
)
def test_route_validation(api: Api, change: dict[str, Any], fragment: str) -> None:
    api.seed()
    body = {
        "id": "r2",
        "alias": "bank-chat-2",
        "max_tokens": 1000,
        "default_max_tokens": 100,
        "targets": ["sonnet"],
    } | OWNED
    assert fragment in str(api.post("/routes", body | change, status=422)["detail"])


def test_route_alias_is_unique_and_targets_must_exist(api: Api) -> None:
    api.seed()
    body = {
        "id": "r2",
        "alias": "bank-chat-standard",
        "max_tokens": 100,
        "default_max_tokens": 10,
        "targets": ["sonnet"],
    } | OWNED
    api.post("/routes", body, status=409)
    missing = body | {"alias": "bank-chat-x", "targets": ["ghost"]}
    api.post("/routes", missing, status=404)


def test_route_update_makes_a_new_version(api: Api) -> None:
    api.seed()
    body = {"max_tokens": 2048, "default_max_tokens": 256, "targets": ["haiku", "sonnet"]}
    response = api.client.put("/api/v1/routes/route-std", json=body, headers=api.admin)
    assert response.status_code == 200, response.text
    route = response.json()
    assert route["version"] == 2
    assert route["targets"] == ["haiku", "sonnet"]
    assert route["max_tokens"] == 2048


def test_consumer_entitlements_must_be_approved_routes(api: Api) -> None:
    api.seed()
    body = {"id": "c2", "name": "C2", "entitled_aliases": ["bank-chat-premium"]} | OWNED
    assert "bank-chat-premium" in api.post("/consumers", body, status=422)["detail"]
    response = api.client.put(
        "/api/v1/consumers/dispute-assistant/entitlements",
        json={"entitled_aliases": ["bank-chat-standard", "bank-chat-standard"]},
        headers=api.admin,
    )
    assert response.json()["entitled_aliases"] == ["bank-chat-standard"]


def test_agents_and_mcp_servers_are_registered(api: Api) -> None:
    api.seed()
    agent = api.post(
        "/agents",
        {
            "id": "dispute-agent",
            "name": "Dispute agent",
            "consumer_id": "dispute-assistant",
            "purpose": "Answer card dispute questions with synthetic data",
            "models_used": ["bank-chat-standard"],
            "allowed_tools": ["get_dispute_status"],
            "datasets": ["synthetic-disputes"],
            "mcp_servers": ["case-mcp"],
        }
        | OWNED,
    )
    assert agent["lifecycle_state"] == "draft"
    mcp = api.post(
        "/mcp-servers",
        {
            "id": "case-mcp",
            "name": "Case MCP",
            "url": "http://case-mcp:9000/mcp",
            "region": "local",
            "tools": ["get_dispute_status"],
        }
        | OWNED,
    )
    assert mcp["tools"] == ["get_dispute_status"]
    api.post(
        "/agents",
        {"id": "a2", "name": "A", "consumer_id": "ghost", "purpose": "p"} | OWNED,
        status=404,
    )
    assert (
        api.post("/agents/dispute-agent/retire", {"reason": "replaced"}, status=200)[
            "lifecycle_state"
        ]
        == "retired"
    )


def test_every_change_is_audited(api: Api) -> None:
    api.seed()
    api.post("/routes/route-std/retire", {"reason": "replaced by v2"}, status=200)
    events = api.get("/audit-events?limit=500")
    assert {e["actor"] for e in events} == {"alice.admin"}
    retire = events[0]
    assert (retire["action"], retire["asset_kind"], retire["asset_id"]) == (
        "retire",
        "route",
        "route-std",
    )
    assert retire["detail"] == {"reason": "replaced by v2"}
    actions = [e["action"] for e in events]
    assert actions.count("approve") == 5
    assert "issue_key" in actions


def test_unknown_asset_is_404(api: Api) -> None:
    assert api.client.get("/api/v1/models/ghost", headers=api.admin).status_code == 404
    assert api.client.post("/api/v1/routes/ghost/approve", headers=api.admin).status_code == 404
