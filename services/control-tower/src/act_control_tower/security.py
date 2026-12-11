"""Service-token authentication (ADR-0008) and the acting user for audit (ADR-0010).

Two tokens with different powers:
- the admin token (UI and admin scripts) can read and change the catalog;
- the gateway token can only fetch policy bundles.
Mutations must name the human acting through the UI in `X-Acting-User`; it goes to the audit log.
"""

from __future__ import annotations

import hmac
import re
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from act_control_tower.settings import Settings

_ACTOR = re.compile(r"^[A-Za-z0-9._@:-]{1,128}$")


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _bearer(authorization: str | None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def _check(presented: str, expected: str) -> None:
    # Constant-time comparison, so response timing does not leak how much of a token matched.
    if not presented or not hmac.compare_digest(presented.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid service token")


def require_admin(
    settings: Annotated[Settings, Depends(_settings)],
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    _check(_bearer(authorization), settings.admin_token)


def require_gateway(
    settings: Annotated[Settings, Depends(_settings)],
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    _check(_bearer(authorization), settings.gateway_token)


def acting_user(
    _: Annotated[None, Depends(require_admin)],
    x_acting_user: Annotated[str | None, Header()] = None,
) -> str:
    if not x_acting_user or not _ACTOR.match(x_acting_user):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "X-Acting-User header is required for changes (audit)"
        )
    return x_acting_user


Admin = Annotated[None, Depends(require_admin)]
Actor = Annotated[str, Depends(acting_user)]
GatewayCaller = Annotated[None, Depends(require_gateway)]
