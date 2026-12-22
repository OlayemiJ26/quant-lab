"""The connectivity check's WebSocket handshake and verdicts, against a local server."""

import importlib.util
import socket
import sys
import threading
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "connectivity_check", Path(__file__).parents[2] / "tools" / "connectivity_check.py"
)
assert spec and spec.loader
cc = importlib.util.module_from_spec(spec)
sys.modules["connectivity_check"] = cc  # dataclasses look their module up here
spec.loader.exec_module(cc)


def serve_once(reply: bytes) -> int:
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def handle() -> None:
        conn, _ = srv.accept()
        conn.recv(4096)
        conn.sendall(reply)
        conn.close()
        srv.close()

    threading.Thread(target=handle, daemon=True).start()
    return int(srv.getsockname()[1])


def test_websocket_upgrade_is_a_pass() -> None:
    port = serve_once(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n\r\n")
    ok, detail = cc.run(cc.Check("ws", f"ws://127.0.0.1:{port}/x?y=1", ok_codes=(101,)), 5)
    assert ok and "HTTP 101" in detail


def test_451_is_reported_as_a_location_block() -> None:
    port = serve_once(b"HTTP/1.1 451 Unavailable For Legal Reasons\r\n\r\n")
    ok, detail = cc.run(cc.Check("ws", f"ws://127.0.0.1:{port}/", ok_codes=(101,)), 5)
    assert not ok and "BLOCKED" in detail


def test_nothing_listening_is_a_failure() -> None:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    ok, detail = cc.run(cc.Check("ws", f"ws://127.0.0.1:{port}/", ok_codes=(101,)), 2)
    assert not ok and detail.startswith("no answer")
