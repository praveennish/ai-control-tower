"""ASGI application for the control-plane service.

Scaffold version: health endpoint only. Features arrive in the Milestone 1 build.
Run locally: uv run uvicorn act_control_plane.app:app --port 8000
"""

from fastapi import FastAPI

from act_control_plane import __version__

app = FastAPI(title="control-plane", version=__version__)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness: the process is up and serving requests."""
    return {"status": "ok", "service": "control-plane", "version": __version__}
