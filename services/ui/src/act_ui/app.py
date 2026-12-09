"""ASGI application for the ui service.

Scaffold version: health endpoint only. Features arrive in the Milestone 1 build.
Run locally: uv run uvicorn act_ui.app:app --port 8001
"""

from fastapi import FastAPI

from act_ui import __version__

app = FastAPI(title="ui", version=__version__)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness: the process is up and serving requests."""
    return {"status": "ok", "service": "ui", "version": __version__}
