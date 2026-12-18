"""Operator commands (migrate, dev-secrets, seed-demo) and settings validation."""

from __future__ import annotations

import base64
import hashlib
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from act_control_tower.bundle import build_payload
from act_control_tower.cli import dev_secrets, main, migrate, seed_demo
from act_control_tower.settings import Settings
from act_control_tower.signing import Signer

if TYPE_CHECKING:
    from conftest import Api


def test_dev_secrets_are_valid_settings() -> None:
    values = dict(
        line.split("=", 1) for line in dev_secrets().splitlines() if not line.startswith("#")
    )
    settings = Settings.from_env(values | {"DATABASE_URL": "postgresql+psycopg://x@y/z"})
    assert Signer(settings.signing_key_seed).public_key_b64 == values["GATEWAY_BUNDLE_PUBLIC_KEY"]
    assert len(values["POSTGRES_PASSWORD"]) >= 24
    assert dev_secrets() != dev_secrets()


def test_migrate_is_idempotent(engine: Engine, database_url: str) -> None:
    migrate(database_url)  # already at head: no error, no change


def test_seed_demo_builds_a_servable_catalog(engine: Engine, database_url: str) -> None:
    keys = seed_demo(database_url, "http://mock-provider:8002")
    assert set(keys) == {"dispute-assistant", "branch-faq-bot"}
    with Session(engine) as session:
        payload = build_payload(session, profile="dev", issued_at=datetime.now(UTC))
    assert {r["alias"] for r in payload["routes"]} == {
        "bank-chat-standard",
        "bank-chat-fast",
        "bank-chat-premium",
    }
    assert payload["spend"]["providers"] == {
        "mock-paid": {"cap_nano_usd": 50_000_000, "spent_nano_usd": 0}
    }
    by_id = {c["id"]: c for c in payload["consumers"]}
    assert by_id["branch-faq-bot"]["entitled_aliases"] == ["bank-chat-fast"]
    assert by_id["dispute-assistant"]["key_hashes"] == [
        hashlib.sha256(keys["dispute-assistant"].encode()).hexdigest()
    ]
    with pytest.raises(SystemExit, match="not empty"):
        seed_demo(database_url, "http://mock-provider:8002")


def test_seeded_catalog_is_visible_through_the_api(api: Api, database_url: str) -> None:
    seed_demo(database_url, "http://mock-provider:8002")
    assert [r["alias"] for r in api.get("/routes")] == [
        "bank-chat-fast",
        "bank-chat-premium",
        "bank-chat-standard",
    ]
    assert api.get("/audit-events")[0]["actor"] == "seed-demo"


def test_main_usage(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    assert main([]) == 2
    assert main(["drop-everything"]) == 2
    assert main(["dev-secrets"]) == 0
    assert "CT_SIGNING_KEY=" in capsys.readouterr().out
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main(["migrate"]) == 2


GOOD = {
    "DATABASE_URL": "postgresql+psycopg://act@db/act",
    "CT_SIGNING_KEY": base64.b64encode(bytes(32)).decode(),
    "CT_ADMIN_TOKEN": "a" * 32,
    "CT_GATEWAY_TOKEN": "g" * 32,
}


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        ({"CT_ADMIN_TOKEN": ""}, "missing required settings: CT_ADMIN_TOKEN"),
        ({"CT_SIGNING_KEY": "!!!"}, "must be base64"),
        ({"CT_SIGNING_KEY": base64.b64encode(bytes(16)).decode()}, "exactly 32 bytes"),
        ({"CT_GATEWAY_TOKEN": "short"}, "at least 32"),
        ({"CT_GATEWAY_TOKEN": "a" * 32}, "must differ"),
        ({"ACT_PROFILE": "prod"}, "ACT_PROFILE"),
    ],
)
def test_bad_settings_fail_fast(change: dict[str, str], fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        Settings.from_env(GOOD | change)


def test_settings_hide_secrets_in_repr() -> None:
    settings = Settings.from_env(GOOD)
    assert "a" * 32 not in repr(settings)
    assert settings.profile == "dev"
