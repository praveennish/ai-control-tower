"""Pages, login, roles and CSRF against a fake Control Tower (012 S1, S2)."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from uikit import PASSWORDS, FakeCT, csrf_of, login


def test_healthz_needs_no_login(anon: TestClient) -> None:
    response = anon.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "ui", "version": "0.1.0"}


@pytest.mark.parametrize("path", ["/", "/catalog/consumers", "/kill-switch", "/onboard"])
def test_pages_need_a_login(anon: TestClient, path: str) -> None:
    response = anon.get(path)
    assert response.status_code == 303
    assert response.headers["location"] == f"/login?next={path}"


def test_an_expired_session_during_an_htmx_refresh_goes_to_login(anon: TestClient) -> None:
    response = anon.get("/overview/status", headers={"HX-Request": "true"})
    assert response.status_code == 401
    assert response.headers["HX-Redirect"] == "/login"


def test_login_shows_the_run_profile(anon: TestClient) -> None:
    page = anon.get("/login")
    assert page.status_code == 200
    assert "profile: demo" in page.text


@pytest.mark.parametrize(
    ("username", "password"),
    [("admin", "wrong-password-0"), ("nobody", "whatever-password"), ("viewer", "")],
)
def test_wrong_credentials_get_one_generic_message(
    anon: TestClient, username: str, password: str
) -> None:
    token = csrf_of(anon.get("/login").text)
    response = anon.post(
        "/login", data={"username": username, "password": password, "csrf_token": token}
    )
    assert response.status_code in (401, 422)  # an empty password fails form validation
    if response.status_code == 401:
        assert "Wrong username or password." in response.text
    assert anon.get("/").status_code == 303  # still not signed in


def test_login_without_the_csrf_token_is_refused(anon: TestClient) -> None:
    anon.get("/login")
    response = anon.post(
        "/login",
        data={"username": "admin", "password": PASSWORDS["admin"], "csrf_token": "forged"},
    )
    assert response.status_code == 403
    assert anon.get("/").status_code == 303  # still not signed in


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("/kill-switch", "/kill-switch"),
        ("//evil.example", "/"),
        ("https://evil.example", "/"),
        ("/\\evil.example", "/"),
    ],
)
def test_login_only_redirects_to_local_pages(anon: TestClient, target: str, expected: str) -> None:
    token = csrf_of(anon.get("/login").text)
    response = anon.post(
        "/login",
        data={
            "username": "viewer",
            "password": PASSWORDS["viewer"],
            "csrf_token": token,
            "next": target,
        },
    )
    assert response.headers["location"] == expected


def test_login_rotates_the_csrf_token(anon: TestClient) -> None:
    before = csrf_of(anon.get("/login").text)
    login(anon, "viewer")
    after = csrf_of(anon.get("/").text)
    assert before != after


def test_session_cookie_flags(make_client: Callable[..., TestClient]) -> None:
    client = make_client(secure_cookies=True)
    token = csrf_of(client.get("/login").text)
    response = client.post(
        "/login",
        data={"username": "viewer", "password": PASSWORDS["viewer"], "csrf_token": token},
    )
    cookie = response.headers["set-cookie"].lower()
    for flag in ("httponly", "samesite=strict", "secure", "max-age=28800"):
        assert flag in cookie


def test_security_headers(as_role: Callable[[str], TestClient]) -> None:
    client = as_role("viewer")
    page = client.get("/")
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["x-frame-options"] == "DENY"
    assert page.headers["x-content-type-options"] == "nosniff"
    assert page.headers["referrer-policy"] == "no-referrer"
    assert page.headers["cache-control"] == "no-store"
    static = client.get("/static/app.css")
    assert static.status_code == 200
    assert (
        "cache-control" not in static.headers or "no-store" not in static.headers["cache-control"]
    )
    assert ' style="' not in page.text  # the CSP forbids inline styles


def test_logout_ends_the_session(as_role: Callable[[str], TestClient]) -> None:
    client = as_role("viewer")
    token = csrf_of(client.get("/").text)
    assert client.post("/logout", data={"csrf_token": token}).status_code == 303
    assert client.get("/").status_code == 303


def test_logout_needs_the_csrf_token(as_role: Callable[[str], TestClient]) -> None:
    client = as_role("viewer")
    assert client.post("/logout", data={"csrf_token": "forged"}).status_code == 403
    assert client.get("/").status_code == 200


def test_signed_in_people_see_a_continue_link_on_the_login_page(
    as_role: Callable[[str], TestClient],
) -> None:
    assert "You are signed in as viewer" in as_role("viewer").get("/login").text


def test_overview(as_role: Callable[[str], TestClient]) -> None:
    page = as_role("viewer").get("/").text
    assert "profile: demo" in page
    assert "v41" in page  # the policy version
    assert "badge-fresh" in page and "badge-late" in page  # gw-1 at 4 s, gw-2 at 120 s
    assert 'value="80"' in page  # USD 4 of a USD 5 cap
    assert "none (free models only)" in page
    assert "USD 4.00" in page and "USD 5.00" in page
    assert "4 s ago" in page and "2 min ago" in page
    assert "Nothing suspended" in page
    assert "ui:operator" in page  # the recent audited change
    assert 'hx-get="/overview/status"' in page
    assert "htmx-2.0.11.min.js" in page


def test_overview_status_panel(as_role: Callable[[str], TestClient], fake: FakeCT) -> None:
    fake.suspensions.append(
        {
            "id": "sus_0000000000000001",
            "asset_kind": "global",
            "asset_id": "",
            "reason": "drill",
            "created_by": "ui:operator",
            "created_at": "x",
            "resumed_at": None,
            "resumed_by": None,
        }
    )
    panel = as_role("viewer").get("/overview/status").text
    assert "<html" not in panel  # a fragment for HTMX, not a page
    assert "1 active" in panel


def test_a_silent_gateway_is_flagged(as_role: Callable[[str], TestClient], fake: FakeCT) -> None:
    fake.gateways[0]["seconds_since_poll"] = 400.0
    assert "badge-silent" in as_role("viewer").get("/").text


@pytest.mark.parametrize(
    "kind", ["teams", "providers", "models", "routes", "consumers", "agents", "mcp-servers"]
)
def test_every_catalog_kind_has_a_page(as_role: Callable[[str], TestClient], kind: str) -> None:
    assert as_role("viewer").get(f"/catalog/{kind}").status_code == 200


def test_catalog_list_and_detail(as_role: Callable[[str], TestClient]) -> None:
    client = as_role("viewer")
    assert client.get("/catalog").headers["location"] == "/catalog/consumers"
    routes = client.get("/catalog/routes").text
    assert "bank-chat-standard @v2" in routes and "badge-draft" in routes
    team = client.get("/catalog/teams/payments").text
    assert "CC-100" in team
    detail = client.get("/catalog/consumers/disputes").text
    assert "Card disputes assistant" in detail
    assert "act_live_ab" in detail  # the prefix only
    assert "SECRET" not in detail


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("/catalog/secrets", 404),
        ("/catalog/consumers/UPPER", 404),
        ("/catalog/consumers/ghost", 404),
        ("/catalog/teams/ghost", 404),
        ("/catalog/consumers/a..b", 404),
    ],
)
def test_unknown_catalog_pages(
    as_role: Callable[[str], TestClient], path: str, status: int
) -> None:
    assert as_role("viewer").get(path).status_code == status


def test_control_tower_down(as_role: Callable[[str], TestClient], fake: FakeCT) -> None:
    client = as_role("viewer")
    fake.down = True
    response = client.get("/catalog/consumers")
    assert response.status_code == 503
    assert "not reachable" in response.text


def test_control_tower_server_error(as_role: Callable[[str], TestClient], fake: FakeCT) -> None:
    client = as_role("viewer")
    fake.fail_next[("GET", "/consumers")] = (500, "boom")
    response = client.get("/catalog/consumers")
    assert response.status_code == 502
    assert "boom" not in response.text  # internal details stay in the Control Tower's logs


def test_profile_shows_unknown_when_the_control_tower_is_down(
    make_client: Callable[..., TestClient], fake: FakeCT
) -> None:
    fake.down = True
    assert "profile: unknown" in make_client().get("/login").text
