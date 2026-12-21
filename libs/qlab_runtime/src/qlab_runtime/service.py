"""Run loop for services that are still stubs in this milestone."""

from __future__ import annotations

import os
import signal
import threading

from qlab_runtime.health import HealthServer, HealthState
from qlab_runtime.logging import configure_logging


def run_stub_service(name: str, built_in: str) -> None:
    """Start a placeholder service that only reports ``stub`` on ``/health``.

    ``built_in`` names the milestone that replaces the stub, so the Data and ops page and
    the logs say plainly that the service does nothing yet.
    """
    log = configure_logging(name, os.environ.get("LOG_LEVEL", "INFO"))
    state = HealthState(service=name)
    server = HealthServer(state, port=int(os.environ.get("HEALTH_PORT", "8000"))).start()
    state.set("stub", built_in=built_in)
    log.info("stub running; real service arrives in %s", built_in)

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    stop.wait()
    log.info("stopping")
    server.stop()
