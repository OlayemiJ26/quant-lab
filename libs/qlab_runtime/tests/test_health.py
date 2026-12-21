import json
import urllib.error
import urllib.request

import pytest

from qlab_runtime import HealthServer, HealthState


@pytest.fixture
def server():
    state = HealthState(service="test-svc")
    srv = HealthServer(state, host="127.0.0.1", port=0).start()
    yield state, srv
    srv.stop()


def _get(port: int, path: str = "/health") -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=2) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        raw = err.read()
        is_json = err.headers.get("Content-Type") == "application/json"
        return err.code, json.loads(raw) if is_json else {}


def test_starting_service_reports_unhealthy(server):
    _, srv = server
    code, body = _get(srv.port)
    assert code == 503
    assert body["status"] == "starting"
    assert body["service"] == "test-svc"


def test_stub_status_counts_as_healthy(server):
    state, srv = server
    state.set("stub", built_in="milestone 3")
    code, body = _get(srv.port)
    assert code == 200
    assert body["details"] == {"built_in": "milestone 3"}


def test_failed_status_is_unhealthy(server):
    state, srv = server
    state.set("failed", error="feed closed")
    code, _ = _get(srv.port)
    assert code == 503


def test_unknown_path_is_404(server):
    _, srv = server
    code, _ = _get(srv.port, "/nope")
    assert code == 404
