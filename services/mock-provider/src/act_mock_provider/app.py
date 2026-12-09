"""ASGI application for the mock-provider service.

Scaffold version: health endpoint only. Features arrive in the Milestone 1 build.
Run locally: uv run uvicorn act_mock_provider.app:app --port 8002
"""

from fastapi import FastAPI

from act_mock_provider import __version__

app = FastAPI(title="mock-provider", version=__version__)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness: the process is up and serving requests."""
    return {"status": "ok", "service": "mock-provider", "version": __version__}
