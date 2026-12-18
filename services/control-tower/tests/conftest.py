"""Test fixtures. Tests run against real PostgreSQL, with the schema built by the migrations.

Set ACT_TEST_DATABASE_URL to point at an empty database (CI uses a postgres service container).
"""

from __future__ import annotations

import base64
import os
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from act_control_tower.app import create_app
from act_control_tower.cli import migrate
from act_control_tower.db import Base, make_engine
from act_control_tower.settings import Settings

DEFAULT_URL = "postgresql+psycopg://act@127.0.0.1:5433/act_test"
DATABASE_URL = os.environ.get("ACT_TEST_DATABASE_URL", DEFAULT_URL)
ACTOR = "alice.admin"


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    eng = make_engine(DATABASE_URL)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    migrate(DATABASE_URL)
    yield eng
    eng.dispose()


@pytest.fixture(autouse=True)
def clean(engine: Engine) -> Iterator[None]:
    yield
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        conn.execute(text("INSERT INTO catalog_state (id, version) VALUES (1, 1)"))


@pytest.fixture
def database_url() -> str:
    return DATABASE_URL


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url=DATABASE_URL,
        signing_key_seed=secrets.token_bytes(32),
        admin_token=secrets.token_urlsafe(32),
        gateway_token=secrets.token_urlsafe(32),
        profile="dev",
        json_logs=False,  # keep pytest's log capture; JSON logging has its own tests
    )


@dataclass
class Api:
    """A test client with helpers for the admin and gateway tokens."""

    client: TestClient
    settings: Settings

    @property
    def admin(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.settings.admin_token}", "X-Acting-User": ACTOR}

    @property
    def gateway(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.settings.gateway_token}", "X-Gateway-Id": "gw-1"}

    def post(self, path: str, body: dict[str, Any] | None = None, status: int = 201) -> Any:
        response = self.client.post(f"/api/v1{path}", json=body, headers=self.admin)
        assert response.status_code == status, response.text
        return response.json()

    def get(self, path: str) -> Any:
        response = self.client.get(f"/api/v1{path}", headers=self.admin)
        assert response.status_code == 200, response.text
        return response.json()

    def public_key(self) -> bytes:
        return base64.b64decode(self.get("/system")["signing_public_key"])

    # A minimal approved catalog: team, provider, two models, one route, one consumer with a key.
    def seed(self) -> dict[str, str]:
        owned = {"owner": "platform-lead", "team_id": "ai-platform", "risk_tier": "medium"}
        self.post("/teams", {"id": "ai-platform", "name": "AI Platform", "cost_centre": "CC-1"})
        self.post(
            "/providers",
            {
                "id": "mock",
                "type": "mock",
                "base_url": "http://mock-provider:8002/",
                "secret_ref": "MOCK_PROVIDER_API_KEY",
                "region": "local",
                "resident": True,
                "daily_cap_usd": 5.0,
            }
            | owned,
        )
        self.post("/providers/mock/approve", status=200)
        for model_id, forced in (("sonnet", False), ("haiku", True)):
            self.post(
                "/models",
                {
                    "id": model_id,
                    "provider_id": "mock",
                    "provider_model_id": f"claude-{model_id}-5-5",
                    "max_data_class": "internal",
                    "price_in_per_mtok_usd": 2.0,
                    "price_out_per_mtok_usd": 10.0,
                    "supports_sampling": False,
                    "supports_forced_tool_choice": forced,
                }
                | owned,
            )
            self.post(f"/models/{model_id}/approve", status=200)
        self.post(
            "/routes",
            {
                "id": "route-std",
                "alias": "bank-chat-standard",
                "max_tokens": 4096,
                "default_max_tokens": 512,
                "targets": ["sonnet"],
            }
            | owned,
        )
        self.post("/routes/route-std/approve", status=200)
        self.post(
            "/consumers",
            {
                "id": "dispute-assistant",
                "name": "Disputes",
                "entitled_aliases": ["bank-chat-standard"],
            }
            | owned,
        )
        self.post("/consumers/dispute-assistant/approve", status=200)
        key = self.post("/consumers/dispute-assistant/keys")
        return {"key": key["secret"], "key_id": key["id"]}


@pytest.fixture
def api(engine: Engine, settings: Settings) -> Api:
    return Api(TestClient(create_app(settings, engine)), settings)
