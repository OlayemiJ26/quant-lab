"""A tiny HTTP health endpoint every service exposes on ``/health``.

Docker Compose health checks and the Data and ops page both read it. It uses only the
standard library so a service needs no web framework just to report its state.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

HEALTHY_STATUSES = frozenset({"ok", "stub", "degraded"})


@dataclass
class HealthState:
    """What a service reports about itself. Thread-safe to update."""

    service: str
    status: str = "starting"
    details: dict[str, Any] = field(default_factory=dict)
    started_at: float = field(default_factory=time.time)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def set(self, status: str, **details: Any) -> None:
        with self._lock:
            self.status = status
            self.details.update(details)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "service": self.service,
                "status": self.status,
                "uptime_s": round(time.time() - self.started_at, 1),
                "details": dict(self.details),
            }

    @property
    def healthy(self) -> bool:
        with self._lock:
            return self.status in HEALTHY_STATUSES


class HealthServer:
    """Serves ``GET /health`` from a background thread.

    Returns 200 while the status is ok, stub or degraded, and 503 otherwise, so a
    container that is starting or failed shows as unhealthy.
    """

    def __init__(self, state: HealthState, host: str = "0.0.0.0", port: int = 8000) -> None:
        self.state = state
        handler = self._make_handler(state)
        self._server = ThreadingHTTPServer((host, port), handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def port(self) -> int:
        return int(self._server.server_address[1])

    def start(self) -> HealthServer:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    @staticmethod
    def _make_handler(state: HealthState) -> type[BaseHTTPRequestHandler]:
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path.rstrip("/") != "/health":
                    self.send_error(404)
                    return
                body = json.dumps(state.snapshot()).encode()
                self.send_response(200 if state.healthy else 503)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:  # silence access logs
                return

        return Handler
