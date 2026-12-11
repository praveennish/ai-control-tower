"""Errors in the Anthropic error envelope.

Shape, as returned by the real API:
    {"type": "error", "error": {"type": "...", "message": "..."}, "request_id": "req_..."}
The same request ID is also sent in the `request-id` response header.
"""

from __future__ import annotations

from typing import Any

from act_mock_provider.settings import ERROR_TYPES


class MockAPIError(Exception):
    """An error the mock returns to the caller as an Anthropic error response."""

    def __init__(self, status: int, message: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.error_type = ERROR_TYPES.get(status, "api_error")
        self.message = message
        self.headers = headers or {}

    def body(self, request_id: str) -> dict[str, Any]:
        return {
            "type": "error",
            "error": {"type": self.error_type, "message": self.message},
            "request_id": request_id,
        }
