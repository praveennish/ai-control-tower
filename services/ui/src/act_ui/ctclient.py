"""A small client for the Control Tower API (ADR-0010: the UI talks to the Control Tower API only).

Every call sends the admin service token, and every change also sends the logged-in person as
`X-Acting-User`, so the Control Tower's audit log records who did it (UC-2, UC-6).
"""

from __future__ import annotations

from typing import Any

import httpx2

# The catalog kinds the UI shows, in display order: URL path -> (title, Control Tower path).
CATALOG = {
    "teams": "Teams",
    "providers": "Providers",
    "models": "Models",
    "routes": "Routes",
    "consumers": "Consumers",
    "agents": "Agents",
    "mcp-servers": "MCP servers",
}


class CTError(Exception):
    """The Control Tower refused a request (4xx) or could not be reached."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


class ControlTower:
    def __init__(
        self, base_url: str, token: str, transport: httpx2.BaseTransport | None = None
    ) -> None:
        self._http = httpx2.Client(
            base_url=f"{base_url}/api/v1",
            headers={"Authorization": f"Bearer {token}"},
            timeout=5.0,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def _call(self, method: str, path: str, actor: str | None = None, body: Any = None) -> Any:
        headers = {"X-Acting-User": actor} if actor else {}
        try:
            response = self._http.request(method, path, json=body, headers=headers)
        except httpx2.HTTPError:
            raise CTError("The Control Tower is not reachable right now.", 503) from None
        if response.status_code >= 500:
            raise CTError("The Control Tower had a problem. Try again shortly.", 502)
        if response.status_code >= 400:
            raise CTError(_explain(response), response.status_code)
        return response.json()

    # --- reads ---
    def system(self) -> dict[str, Any]:
        return self._call("GET", "/system")  # type: ignore[no-any-return]

    def spend(self) -> dict[str, Any]:
        return self._call("GET", "/spend")  # type: ignore[no-any-return]

    def suspensions(self) -> list[dict[str, Any]]:
        """Active suspensions, oldest first."""
        return self._call("GET", "/suspensions")  # type: ignore[no-any-return]

    def audit(self, limit: int = 10) -> list[dict[str, Any]]:
        return self._call("GET", f"/audit-events?limit={limit}")  # type: ignore[no-any-return]

    def list_assets(self, kind: str) -> list[dict[str, Any]]:
        if kind not in CATALOG:
            raise CTError("Unknown catalog kind.", 404)
        return self._call("GET", f"/{kind}")  # type: ignore[no-any-return]

    def get_asset(self, kind: str, asset_id: str) -> dict[str, Any]:
        if kind not in CATALOG:
            raise CTError("Unknown catalog kind.", 404)
        if kind == "teams":  # the API has no single-team endpoint
            for team in self.list_assets("teams"):
                if team["id"] == asset_id:
                    return team
            raise CTError("No such team.", 404)
        return self._call("GET", f"/{kind}/{asset_id}")  # type: ignore[no-any-return]

    def keys(self, consumer_id: str) -> list[dict[str, Any]]:
        return self._call("GET", f"/consumers/{consumer_id}/keys")  # type: ignore[no-any-return]

    # --- changes (always with the acting person) ---
    def create_consumer(self, actor: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._call("POST", "/consumers", actor, body)  # type: ignore[no-any-return]

    def approve_consumer(self, actor: str, consumer_id: str) -> dict[str, Any]:
        return self._call("POST", f"/consumers/{consumer_id}/approve", actor)  # type: ignore[no-any-return]

    def issue_key(self, actor: str, consumer_id: str) -> dict[str, Any]:
        return self._call("POST", f"/consumers/{consumer_id}/keys", actor)  # type: ignore[no-any-return]

    def suspend(self, actor: str, kind: str, asset_id: str, reason: str) -> dict[str, Any]:
        body = {"asset_kind": kind, "asset_id": asset_id, "reason": reason}
        return self._call("POST", "/suspensions", actor, body)  # type: ignore[no-any-return]

    def resume(self, actor: str, suspension_id: str) -> dict[str, Any]:
        return self._call("DELETE", f"/suspensions/{suspension_id}", actor)  # type: ignore[no-any-return]


def _explain(response: httpx2.Response) -> str:
    """Turn a Control Tower error into one sentence for the page."""
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list) and detail:  # FastAPI validation errors
        first = detail[0]
        field = ".".join(str(p) for p in first.get("loc", [])[1:]) or "request"
        return f"{field}: {first.get('msg', 'invalid value')}"
    return f"The Control Tower refused the request (HTTP {response.status_code})."
