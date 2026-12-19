"""UI test helpers: an in-memory fake of the Control Tower API and login helpers."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx2
from fastapi.testclient import TestClient

from act_ui.passwords import hash_password
from act_ui.settings import Settings

TOKEN = "t" * 40
PASSWORDS = {
    "viewer": "viewer-password-1",
    "operator": "operator-pass-2",
    "admin": "admin-password-3",
}
HASHES = {role: hash_password(pw) for role, pw in PASSWORDS.items()}
NOW = "2026-12-19T08:00:00+00:00"


def asset(**fields: Any) -> dict[str, Any]:
    base = {
        "owner": "Layla Haddad",
        "team_id": "payments",
        "risk_tier": "medium",
        "lifecycle_state": "approved",
        "created_by": "seed",
        "updated_by": "seed",
        "created_at": NOW,
        "updated_at": NOW,
    }
    return base | fields


@dataclass
class FakeCT:
    """Just enough of the Control Tower API for the UI, with the calls it received."""

    calls: list[tuple[str, str, str | None, Any]] = field(default_factory=list)
    down: bool = False
    fail_next: dict[tuple[str, str], tuple[int, Any]] = field(default_factory=dict)
    teams: list[dict[str, Any]] = field(
        default_factory=lambda: [
            {
                "id": "payments",
                "name": "Payments",
                "cost_centre": "CC-100",
                "created_by": "seed",
                "created_at": NOW,
            },
        ]
    )
    routes: list[dict[str, Any]] = field(
        default_factory=lambda: [
            asset(
                id="chat-std",
                alias="bank-chat-standard",
                version=2,
                max_tokens=1024,
                default_max_tokens=512,
                targets=["mock-std"],
            ),
            asset(
                id="chat-draft",
                alias="bank-chat-draft",
                version=1,
                max_tokens=1024,
                default_max_tokens=512,
                targets=["mock-std"],
                lifecycle_state="draft",
            ),
        ]
    )
    consumers: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {
            "disputes": asset(
                id="disputes",
                name="Card disputes assistant",
                entitled_aliases=["bank-chat-standard"],
            ),
        }
    )
    keys: dict[str, list[dict[str, Any]]] = field(
        default_factory=lambda: {
            "disputes": [
                {
                    "id": "key_0000000000000001",
                    "consumer_id": "disputes",
                    "prefix": "act_live_ab",
                    "created_by": "seed",
                    "created_at": NOW,
                    "revoked_at": None,
                    "revoked_by": None,
                },
            ]
        }
    )
    suspensions: list[dict[str, Any]] = field(default_factory=list)
    gateways: list[dict[str, Any]] = field(
        default_factory=lambda: [
            {
                "gateway_id": "gw-1",
                "last_poll_at": NOW,
                "last_version": "41",
                "last_status": 304,
                "seconds_since_poll": 4.2,
            },
            {
                "gateway_id": "gw-2",
                "last_poll_at": NOW,
                "last_version": "40",
                "last_status": 200,
                "seconds_since_poll": 120.0,
            },
        ]
    )

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path.removeprefix("/api/v1")
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, path, request.headers.get("x-acting-user"), body))
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        if self.down:
            raise httpx2.ConnectError("connection refused", request=request)
        if (request.method, path) in self.fail_next:
            status, detail = self.fail_next.pop((request.method, path))
            return httpx2.Response(status, json={"detail": detail})
        return self.route(request.method, path, request.headers.get("x-acting-user"), body)

    def route(self, method: str, path: str, actor: str | None, body: Any) -> httpx2.Response:
        ok = httpx2.Response
        if method != "GET":
            assert actor, f"{method} {path} without X-Acting-User"
        if (method, path) == ("GET", "/system"):
            return ok(
                200,
                json={
                    "service": "control-tower",
                    "version": "0.1.0",
                    "profile": "demo",
                    "catalog_version": "41",
                    "signing_key_id": "94a607116506b996",
                    "signing_public_key": "x",
                    "gateways": self.gateways,
                },
            )
        if (method, path) == ("GET", "/spend"):
            return ok(
                200,
                json={
                    "day": "2026-12-19",
                    "consumers": [],
                    "providers": [
                        {
                            "provider_id": "anthropic",
                            "daily_cap_usd": 5.0,
                            "spent_usd": 4.0,
                            "remaining_usd": 1.0,
                            "requests": 12,
                        },
                        {
                            "provider_id": "mock",
                            "daily_cap_usd": None,
                            "spent_usd": 0.0,
                            "remaining_usd": None,
                            "requests": 99,
                        },
                    ],
                },
            )
        if (method, path) == ("GET", "/audit-events"):
            return ok(
                200,
                json=[
                    {
                        "id": 7,
                        "at": NOW,
                        "actor": "ui:operator",
                        "action": "suspend",
                        "asset_kind": "consumer",
                        "asset_id": "disputes",
                        "detail": {},
                    }
                ],
            )
        if (method, path) == ("GET", "/suspensions"):
            return ok(200, json=[s for s in self.suspensions if s["resumed_at"] is None])
        if (method, path) == ("POST", "/suspensions"):
            sid = f"sus_{len(self.suspensions) + 1:016x}"
            self.suspensions.append(
                body
                | {
                    "id": sid,
                    "created_by": actor,
                    "created_at": NOW,
                    "resumed_at": None,
                    "resumed_by": None,
                }
            )
            return ok(201, json=self.suspensions[-1])
        if method == "DELETE" and (m := re.fullmatch(r"/suspensions/(sus_\w+)", path)):
            for s in self.suspensions:
                if s["id"] == m.group(1):
                    s["resumed_at"], s["resumed_by"] = NOW, actor
                    return ok(200, json=s)
            return ok(404, json={"detail": "suspension not found"})
        if (method, path) == ("GET", "/teams"):
            return ok(200, json=self.teams)
        if (method, path) == ("GET", "/routes"):
            return ok(200, json=self.routes)
        if (method, path) == ("GET", "/consumers"):
            return ok(200, json=list(self.consumers.values()))
        if (method, path) == ("POST", "/consumers"):
            if body["id"] in self.consumers:
                return ok(409, json={"detail": f"'{body['id']}' already exists"})
            row = asset(**{k: v for k, v in body.items()}, lifecycle_state="draft")
            self.consumers[body["id"]] = row
            return ok(201, json=row)
        if m := re.fullmatch(r"/consumers/([\w-]+)/approve", path):
            self.consumers[m.group(1)]["lifecycle_state"] = "approved"
            return ok(200, json=self.consumers[m.group(1)])
        if m := re.fullmatch(r"/consumers/([\w-]+)/keys", path):
            if method == "POST":
                key = {
                    "id": "key_00000000000000ff",
                    "consumer_id": m.group(1),
                    "prefix": "act_live_zz",
                    "created_by": actor,
                    "created_at": NOW,
                    "revoked_at": None,
                    "revoked_by": None,
                }
                self.keys.setdefault(m.group(1), []).append(key)
                return ok(201, json=key | {"secret": "act_live_zzSECRETvalue0123456789"})
            return ok(200, json=self.keys.get(m.group(1), []))
        if m := re.fullmatch(r"/(\w[\w-]*)/([\w-]+)", path):
            kind, asset_id = m.groups()
            rows = {"consumers": list(self.consumers.values()), "routes": self.routes}.get(kind, [])
            for row in rows:
                if row["id"] == asset_id:
                    return ok(200, json=row)
            return ok(404, json={"detail": f"{kind} '{asset_id}' not found"})
        if method == "GET" and re.fullmatch(r"/[\w-]+", path):
            return ok(200, json=[])
        return ok(404, json={"detail": "not found"})

    def changes(self) -> list[tuple[str, str, str | None, Any]]:
        return [c for c in self.calls if c[0] != "GET"]


def settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "ct_url": "http://control-tower:8000",
        "ct_token": TOKEN,
        "session_secret": "s" * 40,
        "password_hashes": HASHES,
        "secure_cookies": False,  # the test client talks plain http
    }
    return Settings(**(values | overrides))


def csrf_of(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, "no CSRF token on the page"
    return match.group(1)


def login(client: TestClient, role: str, password: str | None = None) -> TestClient:
    token = csrf_of(client.get("/login").text)
    response = client.post(
        "/login",
        data={"username": role, "password": password or PASSWORDS[role], "csrf_token": token},
    )
    assert response.status_code == 303, response.text
    return client
