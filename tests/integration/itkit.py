"""Helpers for the integration suite (ADR-0028): stack settings, HTTP, waiting, the test catalog.

Settings come from the environment; defaults match deploy/compose/docker-compose.integration.yml.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from openai import OpenAI

COMPOSE = os.environ.get(
    "ACT_IT_COMPOSE",
    "docker compose -f deploy/compose/docker-compose.yml"
    " -f deploy/compose/docker-compose.integration.yml",
)


@dataclass(frozen=True)
class Stack:
    gateway: str = os.environ.get("ACT_IT_GATEWAY_URL", "http://localhost:8080")
    wrong_key_gateway: str = os.environ.get("ACT_IT_WRONG_KEY_GATEWAY_URL", "http://localhost:8081")
    control_tower: str = os.environ.get("ACT_IT_CT_URL", "http://localhost:8000")
    ui: str = os.environ.get("ACT_IT_UI_URL", "http://localhost:8001")
    mock_url_for_gateway: str = os.environ.get("ACT_IT_MOCK_URL", "http://mock-provider:8002")
    admin_token: str = field(default_factory=lambda: os.environ["CT_ADMIN_TOKEN"], repr=False)
    refresh: float = float(os.environ.get("ACT_IT_REFRESH_SECONDS", "2"))
    staleness: float = float(os.environ.get("ACT_IT_STALENESS_SECONDS", "12"))
    # Commands that stop and start one service; {service} is the Compose service name.
    stop_cmd: str = os.environ.get("ACT_IT_STOP", COMPOSE + " stop {service}")
    start_cmd: str = os.environ.get("ACT_IT_START", COMPOSE + " start {service}")

    @property
    def propagation(self) -> float:
        """How long a Control Tower change may take to reach the gateway, with a safety margin."""
        return self.refresh * 3 + 3

    def stop(self, service: str) -> None:
        subprocess.run(shlex.split(self.stop_cmd.format(service=service)), check=True, timeout=120)  # noqa: S603

    def start(self, service: str) -> None:
        subprocess.run(shlex.split(self.start_cmd.format(service=service)), check=True, timeout=120)  # noqa: S603


@dataclass
class Response:
    status: int
    headers: dict[str, str]
    body: Any


def http(
    method: str, url: str, body: Any = None, headers: dict[str, str] | None = None
) -> Response:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(  # noqa: S310 - test URLs from our own settings
        url, data=data, method=method, headers=headers or {}
    )
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:  # noqa: S310 - test URLs only
            raw = resp.read()
            status, hdrs = resp.status, dict(resp.headers)
    except urllib.error.HTTPError as err:
        with err:  # an error response holds its connection open until closed
            raw, status, hdrs = err.read(), err.code, dict(err.headers)
    except (urllib.error.URLError, ConnectionError, TimeoutError):
        return Response(0, {}, None)
    try:
        parsed = json.loads(raw) if raw else None
    except ValueError:
        parsed = raw.decode(errors="replace")
    return Response(status, hdrs, parsed)


def eventually[T](
    check: Callable[[], T | None], timeout: float, interval: float = 0.25
) -> tuple[T, float]:
    """Call `check` until it returns a value; return it and the seconds it took."""
    start = time.monotonic()
    while True:
        result = check()
        if result is not None:
            return result, time.monotonic() - start
        if time.monotonic() - start > timeout:
            raise AssertionError(f"condition not met within {timeout:.0f}s")
        time.sleep(interval)


@dataclass
class World:
    """The catalog this test run created."""

    stack: Stack
    run: str
    keys: dict[str, str]
    key_ids: dict[str, str]
    clients: list[OpenAI] = field(default_factory=list)

    def name(self, suffix: str) -> str:
        return f"it-{self.run}-{suffix}"

    @property
    def standard(self) -> str:
        return self.name("standard")

    @property
    def fast(self) -> str:
        return self.name("fast")

    @property
    def premium(self) -> str:
        """A priced alias on a capped provider (the mock, charging like a paid model)."""
        return self.name("premium")

    def ct(self, method: str, path: str, body: Any = None) -> Response:
        headers = {
            "Authorization": f"Bearer {self.stack.admin_token}",
            "X-Acting-User": "it-runner",
        }
        return http(method, f"{self.stack.control_tower}/api/v1{path}", body, headers)

    def ok(self, method: str, path: str, body: Any = None) -> Any:
        response = self.ct(method, path, body)
        assert 200 <= response.status < 300, f"{method} {path}: {response.status} {response.body}"
        return response.body

    def client(self, consumer: str = "disputes") -> OpenAI:
        """An OpenAI SDK client for one consumer; closed when the test session ends."""
        sdk = OpenAI(
            api_key=self.keys[consumer], base_url=f"{self.stack.gateway}/v1", max_retries=0
        )
        self.clients.append(sdk)
        return sdk

    def close(self) -> None:
        for sdk in self.clients:
            sdk.close()
        self.clients.clear()

    def chat(
        self, consumer: str = "disputes", model: str | None = None, content: str = "Hello"
    ) -> Response:
        body = {"model": model or self.standard, "messages": [{"role": "user", "content": content}]}
        headers = {"Authorization": f"Bearer {self.keys[consumer]}"}
        return http("POST", f"{self.stack.gateway}/v1/chat/completions", body, headers)

    def wait_status(self, want: int, timeout: float | None = None, **chat_args: Any) -> float:
        """Wait until a chat request returns `want`; return how long it took."""
        _, took = eventually(
            lambda: True if self.chat(**chat_args).status == want else None,
            timeout or self.stack.propagation,
        )
        return took
