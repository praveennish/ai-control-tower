"""ASGI application for the Control Tower service (Layer 2, ADR-0026).

Run locally (after `make dev-secrets` and `python -m act_control_tower migrate`):
    uv run uvicorn act_control_tower.app:create_app --factory --port 8000
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.engine import Engine

from act_control_tower import __version__
from act_control_tower.api import router
from act_control_tower.db import make_engine, make_sessionmaker
from act_control_tower.settings import Settings
from act_control_tower.signing import Signer


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    config = settings if settings is not None else Settings.from_env()
    db_engine = engine if engine is not None else make_engine(config.database_url)

    app = FastAPI(
        title="AI Control Tower — Control Tower API",
        version=__version__,
        description=(
            "Internal API (code-first, ADR-0011): catalog, consumer keys, kill switch, audit, "
            "system status, and the Ed25519-signed policy bundle for gateways."
        ),
    )
    app.state.settings = config
    app.state.engine = db_engine
    app.state.sessionmaker = make_sessionmaker(db_engine)
    app.state.signer = Signer(config.signing_key_seed)
    app.include_router(router)

    @app.get("/healthz", tags=["health"])
    def healthz() -> dict[str, str]:
        """Liveness: the process is up and serving requests."""
        return {"status": "ok", "service": "control-tower", "version": __version__}

    @app.get("/readyz", tags=["health"])
    def readyz() -> JSONResponse:
        """Readiness: the database answers."""
        try:
            with db_engine.connect() as connection:
                connection.execute(text("select 1"))
        except Exception:
            return JSONResponse({"status": "not_ready", "reason": "database"}, status_code=503)
        return JSONResponse({"status": "ready"})

    return app
