"""Fault injection (latency, errors, rate limits) and settings from the environment."""

from __future__ import annotations

import pytest

from act_mock_provider.faults import parse_directives
from act_mock_provider.settings import MockSettings

from .conftest import HEADERS, FakeClock, FakeSleep, MakeClient, body


def test_configured_latency_and_jitter(make_client: MakeClient, sleeper: FakeSleep) -> None:
    client = make_client(latency_ms=200, latency_jitter_ms=50, seed=7)
    for _ in range(5):
        assert client.post("/v1/messages", json=body(), headers=HEADERS).status_code == 200
    assert len(sleeper.calls) == 5
    assert all(0.2 <= seconds <= 0.25 for seconds in sleeper.calls)


def test_no_latency_means_no_sleep(make_client: MakeClient, sleeper: FakeSleep) -> None:
    make_client().post("/v1/messages", json=body(), headers=HEADERS)
    assert sleeper.calls == []


def test_latency_directive(make_client: MakeClient, sleeper: FakeSleep) -> None:
    client = make_client()
    client.post("/v1/messages", json=body("slow please [mock:latency=1500]"), headers=HEADERS)
    assert sleeper.calls == [1.5]


@pytest.mark.parametrize(
    ("status", "error_type"),
    [(500, "api_error"), (529, "overloaded_error"), (429, "rate_limit_error")],
)
def test_status_directive(make_client: MakeClient, status: int, error_type: str) -> None:
    response = make_client().post(
        "/v1/messages", json=body(f"fail [mock:status={status}]"), headers=HEADERS
    )
    assert response.status_code == status
    assert response.json()["error"]["type"] == error_type
    if status in {429, 529}:
        assert response.headers["retry-after"] == "1"


def test_directives_only_read_from_the_last_message() -> None:
    assert parse_directives("[mock:status=999] [mock:latency=999999]").status is None
    assert parse_directives("[mock:latency=999999]").latency_ms == 120_000


@pytest.mark.parametrize("rate", [0.0, 1.0])
def test_error_rate_extremes(make_client: MakeClient, rate: float) -> None:
    client = make_client(error_rate=rate, error_status=500)
    statuses = {
        client.post("/v1/messages", json=body(), headers=HEADERS).status_code for _ in "x" * 10
    }
    assert statuses == ({200} if rate == 0.0 else {500})


def test_error_rate_is_reproducible_with_a_seed(make_client: MakeClient) -> None:
    def run() -> list[int]:
        client = make_client(error_rate=0.5, seed=42)
        return [
            client.post("/v1/messages", json=body(), headers=HEADERS).status_code for _ in "x" * 20
        ]

    first = run()
    assert first == run()
    assert {200, 529} == set(first)


def test_rate_limit_per_key_with_headers(make_client: MakeClient, clock: FakeClock) -> None:
    client = make_client(rate_limit_rpm=2)
    ok = [client.post("/v1/messages", json=body(), headers=HEADERS) for _ in range(2)]
    assert [r.headers["anthropic-ratelimit-requests-remaining"] for r in ok] == ["1", "0"]
    assert ok[0].headers["anthropic-ratelimit-requests-limit"] == "2"
    assert ok[0].headers["anthropic-ratelimit-requests-reset"].endswith("Z")

    clock.now += 15
    limited = client.post("/v1/messages", json=body(), headers=HEADERS)
    assert limited.status_code == 429
    assert limited.json()["error"]["type"] == "rate_limit_error"
    assert limited.headers["retry-after"] == "45"

    other_key = client.post("/v1/messages", json=body(), headers={**HEADERS, "x-api-key": "other"})
    assert other_key.status_code == 200

    clock.now += 45
    assert client.post("/v1/messages", json=body(), headers=HEADERS).status_code == 200


def test_settings_from_environment() -> None:
    settings = MockSettings.from_env(
        {
            "MOCK_MODELS": "a, b",
            "MOCK_API_KEY": "secret-for-tests",
            "MOCK_LATENCY_MS": "100",
            "MOCK_ERROR_RATE": "0.25",
            "MOCK_ERROR_STATUS": "500",
            "MOCK_RATE_LIMIT_RPM": "60",
            "MOCK_EMIT_THINKING": "false",
            "MOCK_SEED": "3",
        }
    )
    assert settings.models == ("a", "b")
    assert settings.api_key == "secret-for-tests"
    assert settings.latency_ms == 100
    assert settings.error_rate == 0.25
    assert settings.error_status == 500
    assert settings.rate_limit_rpm == 60
    assert settings.emit_thinking is False
    assert settings.seed == 3


def test_default_settings() -> None:
    settings = MockSettings.from_env({})
    assert settings == MockSettings()
    assert "claude-opus-5-5" in settings.models
    assert settings.api_key is None


@pytest.mark.parametrize(
    ("env", "fragment"),
    [
        ({"MOCK_ERROR_RATE": "2"}, "MOCK_ERROR_RATE"),
        ({"MOCK_ERROR_STATUS": "418"}, "MOCK_ERROR_STATUS"),
        ({"MOCK_LATENCY_MS": "fast"}, "MOCK_LATENCY_MS"),
        ({"MOCK_LATENCY_MS": "-1"}, "MOCK_LATENCY_MS"),
        ({"MOCK_EMIT_THINKING": "maybe"}, "MOCK_EMIT_THINKING"),
        ({"MOCK_MODELS": " , "}, "MOCK_MODELS"),
        ({"MOCK_ERROR_RATE": "x"}, "MOCK_ERROR_RATE"),
    ],
)
def test_bad_settings_fail_at_start_up(env: dict[str, str], fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        MockSettings.from_env(env)
