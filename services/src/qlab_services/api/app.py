"""The Quant Lab API. Milestone 1 serves health and version only.

Snapshot and history endpoints arrive in milestone 6.
"""

from __future__ import annotations

import time

from fastapi import FastAPI

import qcore

STARTED_AT = time.time()

app = FastAPI(title="Quant Lab API", version="0.1.0")


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "service": "api",
        "status": "ok",
        "uptime_s": round(time.time() - STARTED_AT, 1),
        "details": {"qcore": qcore.__version__},
    }


@app.get("/version")
def version() -> dict[str, str]:
    return {"api": app.version, "qcore": qcore.__version__}
