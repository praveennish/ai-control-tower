from fastapi.testclient import TestClient

from act_control_tower.app import app


def test_healthz_reports_ok() -> None:
    response = TestClient(app).get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["service"] == "control-tower"
