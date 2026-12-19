"""ASGI application for the Control Tower UI (requirement M1, 012 S1 and S2).

Server-rendered pages (FastAPI, Jinja2, HTMX; ADR-0012) over the Control Tower API (ADR-0010):

- `/` overview: run profile, policy version, gateway freshness, spend against caps, suspensions,
  recent audited changes (the status panel refreshes itself with HTMX);
- `/catalog/<kind>` and `/catalog/<kind>/<id>`: every asset kind, read only;
- `/onboard`: create, approve and issue a key for a consumer, with the key shown once (UC-2, admin);
- `/kill-switch`: suspend and resume (UC-6, operator).

Run locally: uv run uvicorn act_ui.app:create_app --factory --port 8001
"""

from __future__ import annotations

import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

import httpx2
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from act_ui import __version__
from act_ui.auth import (
    BadCSRFError,
    ForbiddenError,
    LoginRequiredError,
    authenticate,
    check_csrf,
    csrf_token,
    current_user,
    log_in,
    require,
)
from act_ui.ctclient import CATALOG, ControlTower, CTError
from act_ui.settings import Settings

HERE = Path(__file__).parent
HTMX = "htmx-2.0.11.min.js"
SUSPENSION_KINDS = ("consumer", "alias", "route", "global")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
SUSPENSION_ID = re.compile(r"^sus_[0-9a-f]{16}$")
# A gateway polls every 15 s (ADR-0006); it fails closed after 300 s without fresh policy (D-001).
FRESH_SECONDS, FAIL_CLOSED_SECONDS = 45, 300
SYSTEM_CACHE_SECONDS = 10

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
)


def gateway_state(seconds_since_poll: float) -> str:
    if seconds_since_poll <= FRESH_SECONDS:
        return "fresh"
    if seconds_since_poll <= FAIL_CLOSED_SECONDS:
        return "late"
    return "silent"


def ago(seconds: float) -> str:
    """A poll age people can read at a glance: 4 s, 12 min, 19 h, 3 days."""
    if seconds < 90:
        return f"{round(seconds)} s"
    if seconds < 90 * 60:
        return f"{round(seconds / 60)} min"
    if seconds < 48 * 3600:
        return f"{round(seconds / 3600)} h"
    return f"{round(seconds / 86400)} days"


def usd(amount: float) -> str:
    """Dollars with cents, and more decimals only when needed (a USD 0.002 cap stays visible)."""
    if amount == 0 or abs(amount) >= 1:
        return f"USD {amount:,.2f}"
    return f"USD {amount:.6f}".rstrip("0")


def safe_next(target: str | None) -> str:
    """Only local paths, so the login page can't be used to send people to another site."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return "/"


def create_app(
    settings: Settings | None = None, transport: httpx2.BaseTransport | None = None
) -> FastAPI:
    settings = settings or Settings.from_env()
    ct = ControlTower(settings.ct_url, settings.ct_token, transport)
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters.update(ago=ago, usd=usd)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        ct.close()

    app = FastAPI(
        title="ui",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    system_cache: dict[str, Any] = {"at": float("-inf"), "value": None}

    def system() -> dict[str, Any] | None:
        """The Control Tower's system view, cached briefly; None when it can't be reached."""
        if time.monotonic() - system_cache["at"] > SYSTEM_CACHE_SECONDS:
            try:
                system_cache["value"] = ct.system()
            except CTError:
                system_cache["value"] = None
            system_cache["at"] = time.monotonic()
        value: dict[str, Any] | None = system_cache["value"]
        return value

    def page(request: Request, name: str, status: int = 200, **context: Any) -> HTMLResponse:
        sysinfo = system()
        return templates.TemplateResponse(
            request,
            name,
            {
                "user": current_user(request),
                "csrf": csrf_token(request.session),
                "profile": sysinfo["profile"] if sysinfo else "unknown",
                "catalog": CATALOG,
                "htmx": HTMX,
                **context,
            },
            status_code=status,
        )

    # --- errors -----------------------------------------------------------------------------
    @app.exception_handler(LoginRequiredError)
    def _login(request: Request, _: Exception) -> Response:
        if request.headers.get("HX-Request"):  # the session expired during an HTMX refresh
            return Response(status_code=401, headers={"HX-Redirect": "/login"})
        return RedirectResponse(f"/login?next={quote(request.url.path)}", status_code=303)

    @app.exception_handler(ForbiddenError)
    def _forbidden(request: Request, _: Exception) -> Response:
        message = "Your role can't do this. Ask someone with a higher role."
        return page(request, "error.html", 403, title="Not allowed", message=message)

    @app.exception_handler(BadCSRFError)
    def _csrf(request: Request, _: Exception) -> Response:
        message = "This form is out of date. Go back, reload the page and try again."
        return page(request, "error.html", 403, title="Form expired", message=message)

    @app.exception_handler(CTError)
    def _ct(request: Request, err: Exception) -> Response:
        assert isinstance(err, CTError)  # noqa: S101 - narrowing for the type checker
        status = err.status if err.status >= 500 else 404 if err.status == 404 else 400
        return page(request, "error.html", status, title="Control Tower", message=err.message)

    # --- security headers on every response ---------------------------------------------------
    @app.middleware("http")
    async def headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    # Added after the header middleware, so it wraps it and the session exists inside.
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        session_cookie="act_ui_session",
        max_age=settings.session_hours * 3600,
        same_site="strict",
        https_only=settings.secure_cookies,
    )

    # --- health -------------------------------------------------------------------------------
    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        """Liveness: the process is up and serving requests."""
        return {"status": "ok", "service": "ui", "version": __version__}

    # --- login --------------------------------------------------------------------------------
    @app.get("/login", response_class=HTMLResponse)
    def login_form(request: Request, next: str = "/") -> HTMLResponse:
        if current_user(request):
            return page(request, "login.html", next=safe_next(next), error=None, signed_in=True)
        return page(request, "login.html", next=safe_next(next), error=None)

    @app.post("/login", response_class=HTMLResponse)
    def login(
        request: Request,
        username: Annotated[str, Form(max_length=64)],
        password: Annotated[str, Form(max_length=256)],
        csrf_token: Annotated[str, Form(max_length=128)],
        next: Annotated[str, Form(max_length=512)] = "/",
    ) -> Response:
        check_csrf(request, csrf_token)
        user = authenticate(username, password, settings.password_hashes)
        if user is None:
            error = "Wrong username or password."
            return page(request, "login.html", 401, next=safe_next(next), error=error)
        log_in(request, user)
        return RedirectResponse(safe_next(next), status_code=303)

    @app.post("/logout")
    def logout(request: Request, csrf_token: Annotated[str, Form(max_length=128)]) -> Response:
        check_csrf(request, csrf_token)
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    # --- overview -----------------------------------------------------------------------------
    def status_context() -> dict[str, Any]:
        sysinfo = ct.system()
        system_cache.update(at=time.monotonic(), value=sysinfo)
        for gateway in sysinfo["gateways"]:
            gateway["state"] = gateway_state(gateway["seconds_since_poll"])
        spend = ct.spend()
        for provider in spend["providers"]:
            cap = provider["daily_cap_usd"]
            provider["percent"] = min(100, round(100 * provider["spent_usd"] / cap)) if cap else 0
        return {"system": sysinfo, "spend": spend, "suspensions": ct.suspensions()}

    @app.get("/", response_class=HTMLResponse)
    def overview(request: Request) -> HTMLResponse:
        require(request)
        context = status_context()
        return page(
            request,
            "overview.html",
            audit=ct.audit(10),
            grafana_url=settings.grafana_url,
            **context,
        )

    @app.get("/overview/status", response_class=HTMLResponse)
    def overview_status(request: Request) -> HTMLResponse:
        require(request)
        return page(request, "_status.html", **status_context())

    # --- catalog ------------------------------------------------------------------------------
    @app.get("/catalog")
    def catalog_index(request: Request) -> Response:
        require(request)
        return RedirectResponse("/catalog/consumers", status_code=303)

    @app.get("/catalog/{kind}", response_class=HTMLResponse)
    def catalog_list(request: Request, kind: str) -> HTMLResponse:
        require(request)
        if kind not in CATALOG:
            raise CTError("Unknown catalog kind.", 404)
        rows = ct.list_assets(kind)
        return page(request, "catalog_list.html", kind=kind, title=CATALOG[kind], rows=rows)

    @app.get("/catalog/{kind}/{asset_id}", response_class=HTMLResponse)
    def catalog_detail(request: Request, kind: str, asset_id: str) -> HTMLResponse:
        require(request)
        if kind not in CATALOG or not SLUG.match(asset_id):
            raise CTError("No such asset.", 404)
        asset = ct.get_asset(kind, asset_id)
        keys = ct.keys(asset_id) if kind == "consumers" else None
        return page(
            request, "catalog_detail.html", kind=kind, title=CATALOG[kind], asset=asset, keys=keys
        )

    # --- onboarding (UC-2, admin) ---------------------------------------------------------------
    def onboard_options() -> dict[str, Any]:
        routes = ct.list_assets("routes")
        aliases = sorted({r["alias"] for r in routes if r["lifecycle_state"] == "approved"})
        return {"teams": ct.list_assets("teams"), "aliases": aliases}

    @app.get("/onboard", response_class=HTMLResponse)
    def onboard_form(request: Request) -> HTMLResponse:
        require(request, "onboard")
        return page(request, "onboard.html", form={}, error=None, **onboard_options())

    @app.post("/onboard", response_class=HTMLResponse)
    def onboard(
        request: Request,
        consumer_id: Annotated[str, Form(max_length=64)],
        name: Annotated[str, Form(max_length=128)],
        owner: Annotated[str, Form(max_length=128)],
        team_id: Annotated[str, Form(max_length=64)],
        risk_tier: Annotated[str, Form(max_length=16)],
        csrf_token: Annotated[str, Form(max_length=128)],
        aliases: Annotated[list[str] | None, Form()] = None,
    ) -> Response:
        user = require(request, "onboard")
        check_csrf(request, csrf_token)
        chosen = aliases or []
        form = {
            "consumer_id": consumer_id,
            "name": name,
            "owner": owner,
            "team_id": team_id,
            "risk_tier": risk_tier,
            "aliases": chosen,
        }
        new_id = consumer_id.strip()
        body = {
            "id": new_id,
            "name": name.strip(),
            "owner": owner.strip(),
            "team_id": team_id,
            "risk_tier": risk_tier,
            "entitled_aliases": chosen,
        }
        try:
            ct.create_consumer(user.actor, body)
        except CTError as err:
            if err.status >= 500:
                raise
            options = onboard_options()
            return page(request, "onboard.html", 400, form=form, error=err.message, **options)
        # Created as a draft; approving it and issuing its key complete onboarding (UC-2 steps 3-7).
        ct.approve_consumer(user.actor, new_id)
        key = ct.issue_key(user.actor, new_id)
        return page(request, "key_issued.html", consumer_id=new_id, key=key)

    # --- kill switch (UC-6, operator) -----------------------------------------------------------
    def killswitch_page(
        request: Request,
        status: int = 200,
        error: str | None = None,
        form: dict[str, str] | None = None,
    ) -> HTMLResponse:
        return page(
            request,
            "kill_switch.html",
            status,
            suspensions=ct.suspensions(),
            kinds=SUSPENSION_KINDS,
            error=error,
            form=form or {},
        )

    @app.get("/kill-switch", response_class=HTMLResponse)
    def killswitch(request: Request) -> HTMLResponse:
        require(request)
        return killswitch_page(request)

    @app.post("/kill-switch", response_class=HTMLResponse)
    def suspend(
        request: Request,
        asset_kind: Annotated[str, Form(max_length=16)],
        reason: Annotated[str, Form(max_length=1024)],
        csrf_token: Annotated[str, Form(max_length=128)],
        asset_id: Annotated[str, Form(max_length=128)] = "",
        confirm_global: Annotated[str, Form(max_length=8)] = "",
    ) -> Response:
        user = require(request, "suspend")
        check_csrf(request, csrf_token)
        form = {"asset_kind": asset_kind, "asset_id": asset_id, "reason": reason}
        if asset_kind not in SUSPENSION_KINDS:
            return killswitch_page(request, 400, "Choose what to suspend.", form)
        if asset_kind == "global" and confirm_global != "yes":
            error = "Tick the box to confirm you want to stop all AI traffic."
            return killswitch_page(request, 400, error, form)
        target = "" if asset_kind == "global" else asset_id.strip()
        try:
            ct.suspend(user.actor, asset_kind, target, reason.strip())
        except CTError as err:
            if err.status >= 500:
                raise
            return killswitch_page(request, 400, err.message, form)
        return RedirectResponse("/kill-switch", status_code=303)

    @app.post("/kill-switch/{suspension_id}/resume")
    def resume(
        request: Request, suspension_id: str, csrf_token: Annotated[str, Form(max_length=128)]
    ) -> Response:
        user = require(request, "suspend")
        check_csrf(request, csrf_token)
        if not SUSPENSION_ID.match(suspension_id):
            raise CTError("No such suspension.", 404)
        ct.resume(user.actor, suspension_id)
        return RedirectResponse("/kill-switch", status_code=303)

    app.state.ct = ct
    return app
