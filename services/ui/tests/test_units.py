"""Passwords, settings, the dev-secrets command and small helpers."""

from __future__ import annotations

import httpx2
import pytest
from uikit import HASHES, TOKEN

from act_ui import __main__ as cli
from act_ui.app import ago, gateway_state, safe_next, usd
from act_ui.ctclient import ControlTower, CTError, _explain
from act_ui.passwords import check_format, hash_password, verify_password
from act_ui.settings import Settings


def test_password_hash_round_trip() -> None:
    stored = hash_password("correct horse battery")
    assert stored.startswith("scrypt:32768:8:1:")
    assert "$" not in stored  # safe in a Compose .env file
    assert verify_password("correct horse battery", stored)
    assert not verify_password("correct horse batterY", stored)
    assert hash_password("correct horse battery") != stored  # a fresh salt each time


@pytest.mark.parametrize(
    "stored",
    [
        "",
        "bcrypt:x",
        "scrypt:1024:8:1:c2FsdHNhbHRzYWx0c2FsdA:aGFzaA",  # n too small
        "scrypt:30000:8:1:c2FsdHNhbHRzYWx0c2FsdA:aGFzaA",  # n not a power of two
        "scrypt:32768:8:1:c2FsdA:" + "A" * 43,  # salt too short
        "scrypt:32768:8:1:c2FsdHNhbHRzYWx0c2FsdA:aGFzaA",
    ],  # hash too short
)
def test_malformed_or_weak_hashes_are_rejected(stored: str) -> None:
    with pytest.raises(ValueError):
        check_format(stored)
    assert not verify_password("anything-at-all", stored)


def test_short_passwords_are_refused() -> None:
    with pytest.raises(ValueError, match="12 characters"):
        hash_password("short")


def env(**extra: str) -> dict[str, str]:
    base = {
        "UI_CT_URL": "http://control-tower:8000/",
        "CT_ADMIN_TOKEN": TOKEN,
        "UI_SESSION_SECRET": "s" * 40,
        "UI_USER_ADMIN_HASH": HASHES["admin"],
    }
    return base | extra


def test_settings_from_env() -> None:
    s = Settings.from_env(
        env(UI_SECURE_COOKIES="0", UI_GRAFANA_URL="https://grafana.example", UI_SESSION_HOURS="4")
    )
    assert s.ct_url == "http://control-tower:8000"
    assert s.password_hashes == {"admin": HASHES["admin"]}
    assert (s.secure_cookies, s.grafana_url, s.session_hours) == (
        False,
        "https://grafana.example",
        4,
    )
    assert Settings.from_env(env()).secure_cookies is True
    assert TOKEN not in repr(s) and HASHES["admin"] not in repr(s)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"UI_CT_URL": ""}, "missing"),
        ({"UI_CT_URL": "ftp://x"}, "http"),
        ({"CT_ADMIN_TOKEN": "short"}, "CT_ADMIN_TOKEN"),
        ({"UI_SESSION_SECRET": "short"}, "SESSION"),
        ({"UI_USER_ADMIN_HASH": ""}, "at least one"),
        ({"UI_USER_ADMIN_HASH": "plain-password"}, "UI_USER_ADMIN_HASH"),
        ({"UI_SESSION_HOURS": "0"}, "SESSION_HOURS"),
        ({"UI_SESSION_HOURS": "x"}, "whole number"),
    ],
)
def test_bad_settings_fail_fast(overrides: dict[str, str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Settings.from_env(env(**overrides))


def test_unknown_roles_are_rejected() -> None:
    with pytest.raises(ValueError, match="unknown role"):
        Settings("http://x", TOKEN, "s" * 40, {"root": HASHES["admin"]})


def test_dev_secrets_hashes_match_the_passwords(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["dev-secrets"]) == 0
    lines = dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines() if "=" in line)
    assert len(lines["UI_SESSION_SECRET"]) >= 32
    for role in ("VIEWER", "OPERATOR", "ADMIN"):
        assert verify_password(lines[f"UI_DEMO_PASSWORD_{role}"], lines[f"UI_USER_{role}_HASH"])
    Settings.from_env(env(**lines))  # the output is a valid configuration


def test_cli_usage(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([]) == 2
    assert "dev-secrets" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("seconds", "state"),
    [(0, "fresh"), (45, "fresh"), (45.1, "late"), (300, "late"), (301, "silent")],
)
def test_gateway_state(seconds: float, state: str) -> None:
    assert gateway_state(seconds) == state


@pytest.mark.parametrize(
    ("target", "safe"),
    [
        (None, "/"),
        ("", "/"),
        ("/catalog", "/catalog"),
        ("//x", "/"),
        ("http://x", "/"),
        ("/\\x", "/"),
    ],
)
def test_safe_next(target: str | None, safe: str) -> None:
    assert safe_next(target) == safe


@pytest.mark.parametrize(
    ("response", "text"),
    [
        (httpx2.Response(404, json={"detail": "nope"}), "nope"),
        (httpx2.Response(422, json={"detail": [{"loc": ["body"], "msg": "bad"}]}), "request: bad"),
        (httpx2.Response(400, text="<html>"), "HTTP 400"),
        (httpx2.Response(400, json={"detail": {"x": 1}}), "HTTP 400"),
    ],
)
def test_control_tower_errors_become_one_sentence(response: httpx2.Response, text: str) -> None:
    assert text in _explain(response)


def test_unknown_catalog_kinds_never_reach_the_control_tower() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError(f"unexpected call {request.url}")

    ct = ControlTower("http://x", TOKEN, httpx2.MockTransport(refuse))
    for call in (lambda: ct.list_assets("secrets"), lambda: ct.get_asset("secrets", "a")):
        with pytest.raises(CTError):
            call()
    ct.close()


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (4.2, "4 s"),
        (89, "89 s"),
        (90, "2 min"),
        (5399, "90 min"),
        (5400, "2 h"),
        (69094, "19 h"),
        (172800, "2 days"),
    ],
)
def test_ago(seconds: float, text: str) -> None:
    assert ago(seconds) == text


@pytest.mark.parametrize(
    ("amount", "text"),
    [
        (0, "USD 0.00"),
        (5, "USD 5.00"),
        (1234.5, "USD 1,234.50"),
        (0.002, "USD 0.002"),
        (0.001528, "USD 0.001528"),
        (0.5, "USD 0.5"),
    ],
)
def test_usd(amount: float, text: str) -> None:
    assert usd(amount) == text
