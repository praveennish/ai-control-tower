"""The Control Tower UI on the real stack (M1, 012 S1 and S2).

The UI's actions go through the real Control Tower and reach the real gateway: a consumer onboarded
in the UI can call a model with its key, and a suspension made in the UI stops it at the gateway.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterator

import httpx2
import pytest
from itkit import World, eventually, http


def password(role: str) -> str:
    return os.environ[f"UI_DEMO_PASSWORD_{role.upper()}"]


def csrf(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, "no CSRF token on the page"
    return match.group(1)


class Browser:
    """A cookie-keeping HTTP client for the UI (the browser test below uses a real one)."""

    def __init__(self, base: str) -> None:
        self.http = httpx2.Client(base_url=base, follow_redirects=False, timeout=15)

    def login(self, role: str) -> Browser:
        token = csrf(self.http.get("/login").text)
        response = self.http.post(
            "/login", data={"username": role, "password": password(role), "csrf_token": token}
        )
        assert response.status_code == 303, response.text
        return self

    def post_form(self, page: str, action: str, data: dict[str, object]) -> httpx2.Response:
        token = csrf(self.http.get(page).text)
        return self.http.post(action, data={"csrf_token": token, **data})


@pytest.fixture
def ui(world: World) -> Iterator[Callable[[str], Browser]]:
    opened: list[Browser] = []

    def open_as(role: str) -> Browser:
        browser = Browser(world.stack.ui).login(role)
        opened.append(browser)
        return browser

    yield open_as
    for browser in opened:
        browser.http.close()


def test_login_is_required_and_wrong_passwords_are_refused(world: World) -> None:
    browser = Browser(world.stack.ui)
    assert browser.http.get("/").headers["location"] == "/login?next=/"
    token = csrf(browser.http.get("/login").text)
    wrong = browser.http.post(
        "/login", data={"username": "admin", "password": "not-the-password", "csrf_token": token}
    )
    assert wrong.status_code == 401
    browser.http.close()


def test_overview_shows_the_live_system(world: World, ui: Callable[[str], Browser]) -> None:
    page = ui("viewer").http.get("/").text
    system = world.ok("GET", "/system")
    assert f"profile: {system['profile']}" in page
    assert "gateway" in page and "badge-fresh" in page  # the gateway polled within 45 s
    assert "Spend today" in page


def test_viewer_cannot_use_the_kill_switch(world: World, ui: Callable[[str], Browser]) -> None:
    response = ui("viewer").post_form(
        "/kill-switch",
        "/kill-switch",
        {"asset_kind": "consumer", "asset_id": world.name("faq"), "reason": "not allowed"},
    )
    assert response.status_code == 403
    assert all(s["asset_id"] != world.name("faq") for s in world.ok("GET", "/suspensions"))


def test_kill_switch_in_the_ui_stops_the_consumer_at_the_gateway(
    world: World, ui: Callable[[str], Browser]
) -> None:
    operator = ui("operator")
    faq = world.name("faq")
    assert world.chat(consumer="faq", model=world.fast).status == 200
    suspended = operator.post_form(
        "/kill-switch",
        "/kill-switch",
        {"asset_kind": "consumer", "asset_id": faq, "reason": "integration test via the UI"},
    )
    assert suspended.status_code == 303
    took = world.wait_status(403, consumer="faq", model=world.fast)
    print(f"UI suspension effective at the gateway after {took:.1f}s")
    audit = world.ok("GET", "/audit-events?limit=20")
    assert any(e["actor"] == "ui:operator" and e["asset_id"] == faq for e in audit)

    page = operator.http.get("/kill-switch").text
    assert "integration test via the UI" in page
    [suspension] = [s for s in world.ok("GET", "/suspensions") if s["asset_id"] == faq]
    resumed = operator.post_form("/kill-switch", f"/kill-switch/{suspension['id']}/resume", {})
    assert resumed.status_code == 303
    world.wait_status(200, consumer="faq", model=world.fast)


def test_consumer_onboarded_in_the_ui_can_call_the_gateway(
    world: World, ui: Callable[[str], Browser]
) -> None:
    admin = ui("admin")
    new_id = world.name("ui-onboarded")
    page = admin.post_form(
        "/onboard",
        "/onboard",
        {
            "consumer_id": new_id,
            "name": "Onboarded in the UI",
            "owner": "it-owner",
            "team_id": world.name("team"),
            "risk_tier": "low",
            "aliases": [world.standard],
        },
    )
    assert page.status_code == 200, page.text
    match = re.search(r'id="secret" class="secret" readonly value="(act_live_[^"]+)"', page.text)
    assert match, "the key page shows the key"
    key = match.group(1)
    consumer = world.ok("GET", f"/consumers/{new_id}")
    assert consumer["lifecycle_state"] == "approved"
    assert consumer["created_by"] == "ui:admin"

    def answered() -> bool | None:
        body = {"model": world.standard, "messages": [{"role": "user", "content": "Hello"}]}
        headers = {"Authorization": f"Bearer {key}"}
        reply = http("POST", f"{world.stack.gateway}/v1/chat/completions", body, headers)
        return True if reply.status == 200 else None

    _, took = eventually(answered, timeout=world.stack.propagation)
    print(f"UI-onboarded key accepted by the gateway after {took:.1f}s")
    # The key is never shown again: the consumer page lists only its prefix.
    detail = admin.http.get(f"/catalog/consumers/{new_id}").text
    assert key not in detail and key[:11] in detail


def test_ui_in_a_real_browser(world: World) -> None:
    """Login, the HTMX status panel and the kill switch in Chromium, with no CSP violations."""
    if os.environ.get("ACT_IT_BROWSER") != "1":
        pytest.skip("set ACT_IT_BROWSER=1 to run the browser test (CI does)")
    from playwright.sync_api import sync_playwright

    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("ACT_IT_CHROMIUM") or None)
        page = browser.new_page()
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(f"{world.stack.ui}/")
        page.select_option("#username", "operator")
        page.fill("#password", password("operator"))
        page.click("button[type=submit]")
        page.wait_for_url(f"{world.stack.ui}/")
        assert page.evaluate("typeof window.htmx") == "object"  # loaded under the CSP
        page.wait_for_selector("#status table")
        with page.expect_response(lambda r: r.url.endswith("/overview/status"), timeout=15_000):
            pass  # the panel refreshes itself every 10 s
        page.click("text=Kill switch")
        page.select_option("#asset_kind", "alias")
        page.fill("#asset_id", world.fast)
        page.fill("#reason", "browser test")
        page.click("button.danger")
        page.wait_for_selector("text=browser test")
        world.wait_status(403, consumer="faq", model=world.fast)
        page.click("text=Resume")
        page.wait_for_selector("text=Nothing is suspended.")
        world.wait_status(200, consumer="faq", model=world.fast)
        browser.close()
    assert not [e for e in errors if "Content Security Policy" in e or "Refused" in e], errors
