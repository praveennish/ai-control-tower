from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from act_mock_provider.app import create_app
from act_mock_provider.settings import MockSettings

HEADERS = {"x-api-key": "test-key", "anthropic-version": "2026-10-21"}


class FakeClock:
    def __init__(self, now: float = 1_800_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class FakeSleep:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def body(text: str = "What is a control tower?", **extra: Any) -> dict[str, Any]:
    request: dict[str, Any] = {
        "model": "claude-haiku-5-5",
        "max_tokens": 256,
        "messages": [{"role": "user", "content": text}],
    }
    request.update(extra)
    return request


MakeClient = Callable[..., TestClient]


@pytest.fixture
def sleeper() -> FakeSleep:
    return FakeSleep()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def make_client(sleeper: FakeSleep, clock: FakeClock) -> MakeClient:
    """Build a test client; keyword arguments become MockSettings fields."""

    def build(**settings: Any) -> TestClient:
        app = create_app(MockSettings(**settings), clock=clock, sleep=sleeper)
        return TestClient(app)

    return build


@pytest.fixture
def client(make_client: MakeClient) -> TestClient:
    return make_client(emit_thinking=False)
