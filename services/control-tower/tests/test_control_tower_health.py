from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from conftest import Api


def test_healthz_reports_ok(api: Api) -> None:
    response = api.client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["service"] == "control-tower"


def test_readyz_checks_the_database(api: Api) -> None:
    assert api.client.get("/readyz").json() == {"status": "ready"}
