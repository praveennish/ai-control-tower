"""Mock provider settings, read from environment variables at start-up.

Every knob has a safe default, so `uvicorn act_mock_provider.app:app` works with no configuration.
Runtime changes through an admin API arrive in Milestone 3 (D3); in Milestone 1 you restart with
new environment variables.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

# API versions the mock accepts in the `anthropic-version` header.
SUPPORTED_API_VERSIONS: tuple[str, ...] = ("2023-06-01", "2026-10-21")
# On these versions the real API rejects temperature, top_p and top_k on every model.
SAMPLING_REMOVED_VERSIONS: frozenset[str] = frozenset({"2026-10-21"})
# HTTP statuses the mock can inject, with the Anthropic error type each one carries.
ERROR_TYPES: dict[int, str] = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    404: "not_found_error",
    413: "request_too_large",
    429: "rate_limit_error",
    500: "api_error",
    504: "timeout_error",
    529: "overloaded_error",
}


@dataclass(frozen=True)
class MockSettings:
    """Behaviour of the mock provider. Field docs name the environment variable."""

    # MOCK_MODELS: comma-separated model IDs the mock serves; others get 404.
    models: tuple[str, ...] = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
    # MOCK_FORCED_TOOL_CHOICE_UNSUPPORTED: models that reject tool_choice "any" / "tool" (400),
    # as current Claude models do.
    forced_tool_choice_unsupported: tuple[str, ...] = ("claude-opus-5-5", "claude-sonnet-5-5")
    # MOCK_API_KEY: if set, only this key is accepted; if unset, any non-empty key is accepted.
    api_key: str | None = None
    # MOCK_LATENCY_MS and MOCK_LATENCY_JITTER_MS: added delay per request, in milliseconds.
    latency_ms: int = 0
    latency_jitter_ms: int = 0
    # MOCK_ERROR_RATE (0 to 1) and MOCK_ERROR_STATUS: fraction of requests that fail, and how.
    error_rate: float = 0.0
    error_status: int = 529
    # MOCK_RATE_LIMIT_RPM: requests per minute per API key; 0 turns rate limiting off.
    rate_limit_rpm: int = 0
    # MOCK_REPLY_TOKENS: approximate length of a generated text reply.
    reply_tokens: int = 40
    # MOCK_EMIT_THINKING: start replies with an empty thinking block, as current models do.
    emit_thinking: bool = True
    # MOCK_SEED: seed for the random number generator (latency jitter, error injection).
    seed: int | None = None
    # MOCK_MAX_OUTPUT_TOKENS: largest max_tokens the mock accepts.
    max_output_tokens: int = 128_000

    def __post_init__(self) -> None:
        if not self.models:
            raise ValueError("MOCK_MODELS must name at least one model")
        if self.latency_ms < 0 or self.latency_jitter_ms < 0:
            raise ValueError("MOCK_LATENCY_MS and MOCK_LATENCY_JITTER_MS must be >= 0")
        if not 0.0 <= self.error_rate <= 1.0:
            raise ValueError("MOCK_ERROR_RATE must be between 0 and 1")
        if self.error_status not in ERROR_TYPES:
            allowed = ", ".join(str(code) for code in ERROR_TYPES)
            raise ValueError(f"MOCK_ERROR_STATUS must be one of: {allowed}")
        if self.rate_limit_rpm < 0:
            raise ValueError("MOCK_RATE_LIMIT_RPM must be >= 0")
        if self.reply_tokens < 1 or self.max_output_tokens < 1:
            raise ValueError("MOCK_REPLY_TOKENS and MOCK_MAX_OUTPUT_TOKENS must be >= 1")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> MockSettings:
        """Build settings from environment variables (or a given mapping, for tests)."""
        source: Mapping[str, str] = os.environ if env is None else env
        defaults = cls()
        return cls(
            models=_csv(source.get("MOCK_MODELS"), defaults.models),
            forced_tool_choice_unsupported=_csv(
                source.get("MOCK_FORCED_TOOL_CHOICE_UNSUPPORTED"),
                defaults.forced_tool_choice_unsupported,
            ),
            api_key=source.get("MOCK_API_KEY") or None,
            latency_ms=_int(source, "MOCK_LATENCY_MS", defaults.latency_ms),
            latency_jitter_ms=_int(source, "MOCK_LATENCY_JITTER_MS", defaults.latency_jitter_ms),
            error_rate=_float(source, "MOCK_ERROR_RATE", defaults.error_rate),
            error_status=_int(source, "MOCK_ERROR_STATUS", defaults.error_status),
            rate_limit_rpm=_int(source, "MOCK_RATE_LIMIT_RPM", defaults.rate_limit_rpm),
            reply_tokens=_int(source, "MOCK_REPLY_TOKENS", defaults.reply_tokens),
            emit_thinking=_bool(source, "MOCK_EMIT_THINKING", defaults.emit_thinking),
            seed=_int(source, "MOCK_SEED", 0) if source.get("MOCK_SEED") else None,
            max_output_tokens=_int(source, "MOCK_MAX_OUTPUT_TOKENS", defaults.max_output_tokens),
        )


def _csv(raw: str | None, default: tuple[str, ...]) -> tuple[str, ...]:
    if raw is None:
        return default
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from None


def _float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number, got {raw!r}") from None


def _bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be true or false, got {raw!r}")
