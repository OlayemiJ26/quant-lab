from fastapi.testclient import TestClient

from qlab_services.api.app import app

client = TestClient(app)


def test_health_is_ok():
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["service"] == "api"
    assert body["status"] == "ok"


def test_version_reports_qcore():
    assert client.get("/version").json()["qcore"] == "0.1.0"
