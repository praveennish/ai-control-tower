"""ASGI application for the mock LLM provider (ADR-0009).

It answers the parts of the Anthropic Messages API that the AI Gateway uses:
    POST /v1/messages   text and tool-use replies, with token usage
    GET  /v1/models     the models the mock serves
    GET  /healthz       liveness
Responses and errors have the same shape as the real API, so the gateway's provider adapter
can be built and tested without spending money. Streaming is not supported (backlog B11).

Run locally: uv run uvicorn act_mock_provider.app:app --port 8002
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from act_mock_provider import __version__
from act_mock_provider.engine import build_reply, message_text, new_id
from act_mock_provider.errors import MockAPIError
from act_mock_provider.faults import Directives, FixedWindowLimiter, parse_directives
from act_mock_provider.schemas import MessagesRequest
from act_mock_provider.settings import (
    SAMPLING_REMOVED_VERSIONS,
    SUPPORTED_API_VERSIONS,
    MockSettings,
)

Sleeper = Callable[[float], Awaitable[None]]
_MODEL_CREATED_AT = "2026-11-01T00:00:00Z"


def create_app(
    settings: MockSettings | None = None,
    *,
    clock: Callable[[], float] = time.time,
    sleep: Sleeper = asyncio.sleep,
) -> FastAPI:
    """Build the app. Tests pass their own settings, clock and sleep function."""
    config = settings if settings is not None else MockSettings.from_env()
    # Not for security: the generator only picks latency jitter and which requests fail.
    rng = random.Random(config.seed)  # noqa: S311
    limiter = FixedWindowLimiter(config.rate_limit_rpm, clock) if config.rate_limit_rpm else None

    app = FastAPI(title="mock-provider", version=__version__, docs_url=None, redoc_url=None)
    app.state.settings = config

    @app.middleware("http")
    async def add_request_id(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.request_id = new_id("req")
        response = await call_next(request)
        response.headers["request-id"] = request.state.request_id
        return response

    @app.exception_handler(MockAPIError)
    async def handle_mock_error(request: Request, exc: MockAPIError) -> JSONResponse:
        return _error_response(request, exc)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 405:
            error = MockAPIError(405, f"Method {request.method} not allowed for this endpoint")
            error.error_type = "invalid_request_error"
        else:
            error = MockAPIError(exc.status_code, f"Not found: {request.url.path}")
        return _error_response(request, error)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        """Liveness: the process is up and serving requests."""
        return {"status": "ok", "service": "mock-provider", "version": __version__}

    @app.get("/v1/models")
    def list_models(request: Request) -> dict[str, Any]:
        _authenticate(request, config)
        data = [
            {
                "type": "model",
                "id": model,
                "display_name": f"Mock {model}",
                "created_at": _MODEL_CREATED_AT,
            }
            for model in config.models
        ]
        return {
            "data": data,
            "has_more": False,
            "first_id": config.models[0],
            "last_id": config.models[-1],
        }

    @app.post("/v1/messages")
    async def create_message(request: Request) -> JSONResponse:
        api_key = _authenticate(request, config)
        version = _api_version(request)
        rate_headers: dict[str, str] = {}
        if limiter is not None:
            decision = limiter.check(api_key)
            rate_headers = decision.headers(clock())
            if not decision.allowed:
                raise MockAPIError(
                    429,
                    "This request would exceed the mock's rate limit of "
                    f"{config.rate_limit_rpm} requests per minute.",
                    rate_headers,
                )

        body = _parse(await request.body())
        _check_semantics(body, version, config)
        directives = parse_directives(message_text(body.messages[-1]))
        await _inject_faults(directives, config, rng, sleep)

        reply = build_reply(
            body,
            reply_tokens=config.reply_tokens,
            emit_thinking=config.emit_thinking,
            no_tool=directives.no_tool,
        )
        return JSONResponse(reply, headers=rate_headers)

    return app


def _error_response(request: Request, error: MockAPIError) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None) or new_id("req")
    return JSONResponse(error.body(request_id), status_code=error.status, headers=error.headers)


def _authenticate(request: Request, config: MockSettings) -> str:
    """Return the caller's key. Accepts `x-api-key` or `Authorization: Bearer`, like the API."""
    key = request.headers.get("x-api-key", "")
    if not key:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        key = token.strip() if scheme.lower() == "bearer" else ""
    if not key:
        raise MockAPIError(401, "x-api-key header is required")
    if config.api_key is not None and key != config.api_key:
        raise MockAPIError(401, "invalid x-api-key")
    return key


def _api_version(request: Request) -> str:
    version = request.headers.get("anthropic-version")
    if not version:
        raise MockAPIError(400, "anthropic-version: header is required")
    if version not in SUPPORTED_API_VERSIONS:
        supported = ", ".join(SUPPORTED_API_VERSIONS)
        raise MockAPIError(
            400, f"anthropic-version: {version} is not supported by the mock ({supported})"
        )
    return version


def _parse(raw: bytes) -> MessagesRequest:
    try:
        payload = json.loads(raw)
    except ValueError:
        raise MockAPIError(400, "The request body is not valid JSON.") from None
    if not isinstance(payload, dict):
        raise MockAPIError(400, "The request body must be a JSON object.")
    try:
        return MessagesRequest.model_validate(payload)
    except ValidationError as exc:
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first["loc"])
        raise MockAPIError(400, f"{location}: {first['msg']}") from None


def _check_semantics(body: MessagesRequest, version: str, config: MockSettings) -> None:
    """Checks the real API makes after the body parses."""
    if body.model not in config.models:
        raise MockAPIError(404, f"model: {body.model}")
    if body.max_tokens > config.max_output_tokens:
        raise MockAPIError(
            400,
            f"max_tokens: {body.max_tokens} > {config.max_output_tokens}, which is the maximum "
            f"allowed number of output tokens for {body.model}",
        )
    if body.stream:
        raise MockAPIError(400, "stream: streaming is not supported by the mock provider")
    if version in SAMPLING_REMOVED_VERSIONS:
        for name in ("temperature", "top_p", "top_k"):
            if getattr(body, name) is not None:
                raise MockAPIError(
                    400, f"{name}: is not supported with anthropic-version {version}"
                )
    names = [tool.name for tool in body.tools or []]
    if len(names) != len(set(names)):
        raise MockAPIError(400, "tools: Tool names must be unique.")
    choice = body.tool_choice
    if choice is None:
        return
    if choice.type in {"any", "tool"} and not names:
        raise MockAPIError(400, "tool_choice: requires at least one tool in tools")
    if choice.type == "tool" and choice.name not in names:
        raise MockAPIError(400, f"tool_choice.name: no tool named {choice.name!r} in tools")
    if choice.type in {"any", "tool"} and body.model in config.forced_tool_choice_unsupported:
        raise MockAPIError(
            400,
            f"tool_choice: type {choice.type!r} is not supported with {body.model}; "
            "use 'auto' or 'none'",
        )


async def _inject_faults(
    directives: Directives, config: MockSettings, rng: random.Random, sleep: Sleeper
) -> None:
    delay_ms = config.latency_ms + directives.latency_ms
    if config.latency_jitter_ms:
        delay_ms += rng.randint(0, config.latency_jitter_ms)
    if delay_ms:
        await sleep(delay_ms / 1000)

    status = directives.status
    if status is None and config.error_rate and rng.random() < config.error_rate:
        status = config.error_status
    if status is None:
        return
    headers = {"retry-after": "1"} if status in {429, 529} else {}
    messages = {
        429: "Number of requests has exceeded your rate limit (injected by the mock).",
        529: "Overloaded",
    }
    raise MockAPIError(status, messages.get(status, f"Injected error {status}"), headers)


app = create_app()
