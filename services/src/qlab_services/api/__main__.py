"""FastAPI service: snapshot, history and health endpoints."""

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "qlab_services.api.app:app_from_env",
        factory=True,
        host="0.0.0.0",
        port=int(os.environ.get("HEALTH_PORT", "8000")),
        log_level=os.environ.get("LOG_LEVEL", "info").lower(),
    )
