"""Fault injection: added latency, random errors, rate limiting, and per-request directives.

Directives let a single test or demo request ask for a specific fault without restarting the mock.
Put them anywhere in the last user message:
    [mock:status=529]     return this HTTP error (any status in settings.ERROR_TYPES)
    [mock:latency=2000]   wait this many milliseconds first (capped at 120000)
    [mock:no-tool]        answer with text even when tools are offered
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from act_mock_provider.settings import ERROR_TYPES

MAX_DIRECTIVE_LATENCY_MS = 120_000
_DIRECTIVE = re.compile(r"\[mock:(status|latency)=(\d{1,6})\]")
_NO_TOOL = "[mock:no-tool]"


@dataclass(frozen=True)
class Directives:
    status: int | None = None
    latency_ms: int = 0
    no_tool: bool = False


def parse_directives(text: str) -> Directives:
    """Read fault directives from message text. Unknown statuses are ignored."""
    status: int | None = None
    latency_ms = 0
    for name, value in _DIRECTIVE.findall(text):
        number = int(value)
        if name == "status" and number in ERROR_TYPES:
            status = number
        elif name == "latency":
            latency_ms = min(number, MAX_DIRECTIVE_LATENCY_MS)
    return Directives(status=status, latency_ms=latency_ms, no_tool=_NO_TOOL in text)


@dataclass(frozen=True)
class RateDecision:
    allowed: bool
    limit: int
    remaining: int
    reset_epoch: float

    def headers(self, now: float) -> dict[str, str]:
        reset = datetime.fromtimestamp(math.ceil(self.reset_epoch), tz=UTC).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        result = {
            "anthropic-ratelimit-requests-limit": str(self.limit),
            "anthropic-ratelimit-requests-remaining": str(self.remaining),
            "anthropic-ratelimit-requests-reset": reset,
        }
        if not self.allowed:
            result["retry-after"] = str(max(1, math.ceil(self.reset_epoch - now)))
        return result


@dataclass
class FixedWindowLimiter:
    """Requests-per-minute limit per API key, in fixed 60-second windows.

    Single process, single event loop: `check` has no awaits, so it runs atomically.
    """

    rpm: int
    clock: Callable[[], float]
    _windows: dict[str, tuple[float, int]] = field(default_factory=dict)

    def check(self, key: str) -> RateDecision:
        now = self.clock()
        start, count = self._windows.get(key, (now, 0))
        if now - start >= 60.0:
            start, count = now, 0
        reset = start + 60.0
        if count >= self.rpm:
            return RateDecision(False, self.rpm, 0, reset)
        self._windows[key] = (start, count + 1)
        return RateDecision(True, self.rpm, self.rpm - count - 1, reset)
