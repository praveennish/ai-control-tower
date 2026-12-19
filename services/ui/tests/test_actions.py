"""The two actions: the kill switch (UC-6, operator) and onboarding (UC-2, admin)."""

from __future__ import annotations

from collections.abc import Callable

import httpx2
import pytest
from fastapi.testclient import TestClient
from uikit import FakeCT, csrf_of


def suspend(client: TestClient, **form: str) -> httpx2.Response:
    token = csrf_of(client.get("/kill-switch").text)
    return client.post("/kill-switch", data={"csrf_token": token, **form})


def onboard(client: TestClient, **form: object) -> httpx2.Response:
    token = csrf_of(client.get("/onboard").text)
    data = {
        "consumer_id": "fraud-triage",
        "name": "Fraud triage",
        "owner": "Omar Saleh",
        "team_id": "payments",
        "risk_tier": "high",
        "aliases": ["bank-chat-standard"],
        "csrf_token": token,
    } | form
    return client.post("/onboard", data=data)


# --- roles ---------------------------------------------------------------------------------------


def test_a_viewer_sees_suspensions_but_cannot_change_them(
    as_role: Callable[[str], TestClient], fake: FakeCT
) -> None:
    client = as_role("viewer")
    page = client.get("/kill-switch").text
    assert "Your role can view suspensions" in page
    assert 'action="/kill-switch"' not in page
    token = csrf_of(page)
    response = client.post(
        "/kill-switch",
        data={
            "csrf_token": token,
            "asset_kind": "global",
            "reason": "test",
            "confirm_global": "yes",
        },
    )
    assert response.status_code == 403
    assert fake.changes() == []


@pytest.mark.parametrize("role", ["viewer", "operator"])
def test_only_an_admin_can_onboard(
    as_role: Callable[[str], TestClient], fake: FakeCT, role: str
) -> None:
    client = as_role(role)
    assert client.get("/onboard").status_code == 403
    assert 'href="/onboard"' not in client.get("/").text
    token = csrf_of(client.get("/").text)
    response = client.post(
        "/onboard",
        data={
            "consumer_id": "x-y",
            "name": "n",
            "owner": "o",
            "team_id": "payments",
            "risk_tier": "low",
            "csrf_token": token,
        },
    )
    assert response.status_code == 403
    assert fake.changes() == []


# --- kill switch ---------------------------------------------------------------------------------


def test_operator_suspends_and_resumes_with_their_name(
    as_role: Callable[[str], TestClient], fake: FakeCT
) -> None:
    client = as_role("operator")
    response = suspend(
        client, asset_kind="consumer", asset_id=" disputes ", reason="key exposed in a ticket"
    )
    assert response.status_code == 303
    assert fake.changes()[-1] == (
        "POST",
        "/suspensions",
        "ui:operator",
        {"asset_kind": "consumer", "asset_id": "disputes", "reason": "key exposed in a ticket"},
    )
    page = client.get("/kill-switch").text
    assert "key exposed in a ticket" in page and "Resume" in page
    token = csrf_of(page)
    sid = fake.suspensions[0]["id"]
    assert client.post(f"/kill-switch/{sid}/resume", data={"csrf_token": token}).status_code == 303
    assert fake.changes()[-1][:3] == ("DELETE", f"/suspensions/{sid}", "ui:operator")
    assert "Nothing is suspended." in client.get("/kill-switch").text


def test_admin_can_use_the_kill_switch_too(as_role: Callable[[str], TestClient]) -> None:
    response = suspend(
        as_role("admin"), asset_kind="alias", asset_id="bank-chat-standard", reason="model incident"
    )
    assert response.status_code == 303


def test_global_stop_needs_an_explicit_confirmation(
    as_role: Callable[[str], TestClient], fake: FakeCT
) -> None:
    client = as_role("operator")
    refused = suspend(client, asset_kind="global", reason="incident drill")
    assert refused.status_code == 400
    assert "Tick the box" in refused.text
    assert "incident drill" in refused.text  # the form keeps what was typed
    assert fake.changes() == []
    done = suspend(
        client,
        asset_kind="global",
        asset_id="ignored",
        reason="incident drill",
        confirm_global="yes",
    )
    assert done.status_code == 303
    assert fake.changes()[-1][3] == {
        "asset_kind": "global",
        "asset_id": "",
        "reason": "incident drill",
    }


def test_unknown_suspension_kind(as_role: Callable[[str], TestClient], fake: FakeCT) -> None:
    response = suspend(as_role("operator"), asset_kind="agent", asset_id="x", reason="nope")
    assert response.status_code == 400
    assert fake.changes() == []


def test_a_control_tower_refusal_is_shown_on_the_form(
    as_role: Callable[[str], TestClient], fake: FakeCT
) -> None:
    fake.fail_next[("POST", "/suspensions")] = (409, "consumer 'disputes' is already suspended")
    response = suspend(
        as_role("operator"), asset_kind="consumer", asset_id="disputes", reason="again"
    )
    assert response.status_code == 400
    assert "already suspended" in response.text


def test_validation_errors_are_explained(
    as_role: Callable[[str], TestClient], fake: FakeCT
) -> None:
    fake.fail_next[("POST", "/suspensions")] = (
        422,
        [{"loc": ["body", "reason"], "msg": "String should have at least 3 characters"}],
    )
    response = suspend(as_role("operator"), asset_kind="consumer", asset_id="disputes", reason="x")
    assert "reason: String should have at least 3 characters" in response.text


def test_kill_switch_needs_the_csrf_token(
    as_role: Callable[[str], TestClient], fake: FakeCT
) -> None:
    client = as_role("operator")
    response = client.post(
        "/kill-switch",
        data={
            "csrf_token": "forged",
            "asset_kind": "consumer",
            "asset_id": "disputes",
            "reason": "test",
        },
    )
    assert response.status_code == 403
    assert fake.changes() == []


@pytest.mark.parametrize("sid", ["sus_../../consumers", "nope", "sus_00000000000000zz"])
def test_resume_checks_the_suspension_id(
    as_role: Callable[[str], TestClient], fake: FakeCT, sid: str
) -> None:
    client = as_role("operator")
    token = csrf_of(client.get("/kill-switch").text)
    response = client.post(f"/kill-switch/{sid}/resume", data={"csrf_token": token})
    assert response.status_code == 404
    assert fake.changes() == []


def test_resuming_something_already_resumed(as_role: Callable[[str], TestClient]) -> None:
    client = as_role("operator")
    token = csrf_of(client.get("/kill-switch").text)
    response = client.post("/kill-switch/sus_00000000000000aa/resume", data={"csrf_token": token})
    assert response.status_code == 404
    assert "suspension not found" in response.text


# --- onboarding ----------------------------------------------------------------------------------


def test_onboarding_form_offers_only_approved_aliases(as_role: Callable[[str], TestClient]) -> None:
    page = as_role("admin").get("/onboard").text
    assert 'value="bank-chat-standard"' in page
    assert "bank-chat-draft" not in page
    assert "Payments (CC-100)" in page


def test_admin_onboards_a_consumer_and_sees_the_key_once(
    as_role: Callable[[str], TestClient], fake: FakeCT
) -> None:
    client = as_role("admin")
    response = onboard(client)
    assert response.status_code == 200
    assert "act_live_zzSECRETvalue0123456789" in response.text
    assert "will not be shown again" in response.text
    assert response.headers["cache-control"] == "no-store"
    assert [c[:3] for c in fake.changes()] == [
        ("POST", "/consumers", "ui:admin"),
        ("POST", "/consumers/fraud-triage/approve", "ui:admin"),
        ("POST", "/consumers/fraud-triage/keys", "ui:admin"),
    ]
    assert fake.changes()[0][3] == {
        "id": "fraud-triage",
        "name": "Fraud triage",
        "owner": "Omar Saleh",
        "team_id": "payments",
        "risk_tier": "high",
        "entitled_aliases": ["bank-chat-standard"],
    }
    # Afterwards only the prefix is visible.
    detail = client.get("/catalog/consumers/fraud-triage").text
    assert "act_live_zz" in detail and "SECRET" not in detail


def test_onboarding_without_aliases(as_role: Callable[[str], TestClient], fake: FakeCT) -> None:
    client = as_role("admin")
    token = csrf_of(client.get("/onboard").text)
    response = client.post(
        "/onboard",
        data={
            "consumer_id": "no-models",
            "name": "n",
            "owner": "o",
            "team_id": "payments",
            "risk_tier": "low",
            "csrf_token": token,
        },
    )
    assert response.status_code == 200
    assert fake.changes()[0][3]["entitled_aliases"] == []


def test_a_refused_onboarding_keeps_the_form(
    as_role: Callable[[str], TestClient], fake: FakeCT
) -> None:
    response = onboard(as_role("admin"), consumer_id="disputes")  # already exists
    assert response.status_code == 400
    assert "already exists" in response.text
    assert 'value="Omar Saleh"' in response.text
    assert "checked" in response.text
    assert len(fake.changes()) == 1  # no approval, no key


def test_onboarding_when_the_control_tower_fails(
    as_role: Callable[[str], TestClient], fake: FakeCT
) -> None:
    client = as_role("admin")
    fake.fail_next[("POST", "/consumers")] = (503, "maintenance")
    response = onboard(client)
    assert response.status_code == 502
    assert "SECRET" not in response.text


def test_onboarding_needs_the_csrf_token(
    as_role: Callable[[str], TestClient], fake: FakeCT
) -> None:
    response = onboard(as_role("admin"), csrf_token="forged")  # noqa: S106 - not a password
    assert response.status_code == 403
    assert fake.changes() == []
