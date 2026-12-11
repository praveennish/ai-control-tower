"""Edge and negative cases across the Control Tower: rollbacks, concurrency, odd inputs, outages."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from act_control_tower.app import create_app
from act_control_tower.db import make_engine
from act_control_tower.settings import Settings

if TYPE_CHECKING:
    from conftest import Api

OWNED = {"owner": "platform-lead", "team_id": "ai-platform", "risk_tier": "medium"}


def catalog_version(api: Api) -> int:
    return int(api.get("/system")["catalog_version"])


def test_readyz_reports_a_database_outage(settings: Settings) -> None:
    dead = make_engine("postgresql+psycopg://act@127.0.0.1:1/none?connect_timeout=1")
    client = TestClient(create_app(settings, dead))
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "reason": "database"}
    assert client.get("/healthz").status_code == 200  # alive, just not ready
    dead.dispose()


def test_failed_route_update_changes_nothing(api: Api) -> None:
    api.seed()
    before_version = catalog_version(api)
    body = {"max_tokens": 100, "default_max_tokens": 10, "targets": ["sonnet", "ghost-model"]}
    response = api.client.put("/api/v1/routes/route-std", json=body, headers=api.admin)
    assert response.status_code == 404
    route = api.get("/routes/route-std")
    assert (route["version"], route["targets"], route["max_tokens"]) == (1, ["sonnet"], 4096)
    assert catalog_version(api) == before_version
    assert api.get("/audit-events")[0]["action"] != "update"


def test_update_unknown_route_is_404(api: Api) -> None:
    body = {"max_tokens": 100, "default_max_tokens": 10, "targets": ["some-model"]}
    assert api.client.put("/api/v1/routes/ghost", json=body, headers=api.admin).status_code == 404


def test_concurrent_changes_each_raise_the_version_once(api: Api) -> None:
    api.seed()
    start = catalog_version(api)

    def make_team(i: int) -> int:
        body = {"id": f"team-{i}", "name": f"Team {i}", "cost_centre": "CC"}
        return api.client.post("/api/v1/teams", json=body, headers=api.admin).status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(make_team, range(20)))
    assert statuses == [201] * 20
    assert catalog_version(api) == start + 20


def test_duplicate_create_under_concurrency_yields_one_winner(api: Api) -> None:
    api.seed()

    def suspend(_: int) -> int:
        body = {"asset_kind": "route", "asset_id": "route-std", "reason": "same time"}
        return api.client.post("/api/v1/suspensions", json=body, headers=api.admin).status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = sorted(pool.map(suspend, range(8)))
    # A partial unique index guarantees one active suspension per asset, even under a race.
    assert statuses == [201] + [409] * 7
    assert len([s for s in api.get("/suspensions") if s["asset_id"] == "route-std"]) == 1


@pytest.mark.parametrize("etag", ['"999"', "garbage", '""', '"1", "2"', "*"])
def test_unmatched_if_none_match_gets_the_full_bundle(api: Api, etag: str) -> None:
    api.seed()
    headers = api.gateway | {"If-None-Match": etag}
    assert api.client.get("/api/v1/gateway/bundle", headers=headers).status_code == 200


def test_gateway_id_is_optional_and_bounded(api: Api) -> None:
    headers = {"Authorization": api.gateway["Authorization"]}
    api.client.get("/api/v1/gateway/bundle", headers=headers)
    api.client.get("/api/v1/gateway/bundle", headers=headers | {"X-Gateway-Id": "g" * 500})
    ids = sorted(g["gateway_id"] for g in api.get("/system")["gateways"])
    assert ids == ["g" * 128, "unknown"]


@pytest.mark.parametrize("actor", ["", "has space", "x" * 129, "semi;colon", "<script>"])
def test_invalid_acting_users_are_refused(api: Api, actor: str) -> None:
    headers = {"Authorization": api.admin["Authorization"], "X-Acting-User": actor}
    body = {"id": "t1", "name": "T", "cost_centre": "C"}
    assert api.client.post("/api/v1/teams", json=body, headers=headers).status_code == 400


def test_reads_need_no_acting_user_but_writes_do(api: Api) -> None:
    headers = {"Authorization": api.admin["Authorization"]}
    assert api.client.get("/api/v1/teams", headers=headers).status_code == 200
    assert api.client.post("/api/v1/suspensions", json={}, headers=headers).status_code == 400


def test_keys_for_unknown_or_other_consumers(api: Api) -> None:
    seeded = api.seed()
    api.post("/consumers/ghost/keys", status=404)
    assert api.client.get("/api/v1/consumers/ghost/keys", headers=api.admin).status_code == 404
    api.post(
        "/consumers",
        {"id": "other", "name": "Other", "entitled_aliases": ["bank-chat-standard"]} | OWNED,
    )
    path = f"/api/v1/consumers/other/keys/{seeded['key_id']}"
    assert api.client.delete(path, headers=api.admin).status_code == 404


def test_each_issued_key_is_unique(api: Api) -> None:
    api.seed()
    secrets = {api.post("/consumers/dispute-assistant/keys")["secret"] for _ in range(5)}
    assert len(secrets) == 5


def test_entitlement_to_a_retired_route_is_refused(api: Api) -> None:
    api.seed()
    api.post("/routes/route-std/retire", status=200)
    response = api.client.put(
        "/api/v1/consumers/dispute-assistant/entitlements",
        json={"entitled_aliases": ["bank-chat-standard"]},
        headers=api.admin,
    )
    assert response.status_code == 422


def test_retired_assets_can_be_reapproved_and_are_audited(api: Api) -> None:
    api.seed()
    api.post("/providers/mock/retire", {"reason": "provider incident"}, status=200)
    assert (
        api.post("/providers/mock/approve", {"reason": "incident closed"}, status=200)[
            "lifecycle_state"
        ]
        == "approved"
    )
    reasons = [e["detail"].get("reason") for e in api.get("/audit-events")[:2]]
    assert reasons == ["incident closed", "provider incident"]


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/teams", {"id": "x" * 65, "name": "T", "cost_centre": "C"}),
        ("/teams", {"id": "ok", "name": "", "cost_centre": "C"}),
        ("/teams", {"id": "ok", "name": "N" * 129, "cost_centre": "C"}),
        ("/suspensions", {"asset_kind": "route", "asset_id": "r", "reason": "x" * 1025}),
        (
            "/suspensions",
            {"asset_kind": "route", "asset_id": "r", "reason": "ok", "until": "tomorrow"},
        ),
    ],
)
def test_length_and_unknown_field_limits(api: Api, path: str, body: dict[str, Any]) -> None:
    api.post(path, body, status=422)


def test_non_json_body_is_422(api: Api) -> None:
    response = api.client.post(
        "/api/v1/teams",
        content=b"not json",
        headers=api.admin | {"Content-Type": "application/json"},
    )
    assert response.status_code == 422


def test_unicode_names_round_trip(api: Api) -> None:
    team = api.post("/teams", {"id": "arabic", "name": "فريق المنصة", "cost_centre": "CC-٩"})
    assert team["name"] == "فريق المنصة"


def test_bundle_endpoint_fails_cleanly_when_the_database_is_down(
    settings: Settings, engine: Engine
) -> None:
    dead = make_engine("postgresql+psycopg://act@127.0.0.1:1/none?connect_timeout=1")
    client = TestClient(create_app(settings, dead), raise_server_exceptions=False)
    headers = {"Authorization": f"Bearer {settings.gateway_token}"}
    # The gateway sees an error and keeps its last good bundle (D-001); it never gets a partial one.
    assert client.get("/api/v1/gateway/bundle", headers=headers).status_code == 500
    dead.dispose()


def test_migrations_match_the_models(engine: Engine) -> None:
    """The schema built by the migrations is exactly what the models describe (no drift)."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from act_control_tower.db import Base

    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], f"models and migrations differ: {diff}"
