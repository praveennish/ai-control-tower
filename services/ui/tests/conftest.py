"""Fixtures for the UI tests; the helpers live in uikit.py."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient
from uikit import FakeCT, login, settings

from act_ui.app import create_app


@pytest.fixture
def fake() -> FakeCT:
    return FakeCT()


@pytest.fixture
def make_client(fake: FakeCT) -> Callable[..., TestClient]:
    def build(**overrides: Any) -> TestClient:
        app = create_app(settings(**overrides), transport=httpx2.MockTransport(fake.handler))
        return TestClient(app, follow_redirects=False)

    return build


@pytest.fixture
def anon(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


@pytest.fixture
def as_role(make_client: Callable[..., TestClient]) -> Callable[[str], TestClient]:
    return lambda role: login(make_client(), role)
