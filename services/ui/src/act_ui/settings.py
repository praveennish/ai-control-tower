"""UI settings, read from environment variables at start-up (fail fast).

Secrets come from a git-ignored `.env` file made by `make dev-secrets` locally, and from SSM in the
cloud (ADR-0022, step 7). The UI receives password **hashes** only.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

from act_ui.passwords import check_format

ROLES = ("viewer", "operator", "admin")


@dataclass(frozen=True)
class Settings:
    # UI_CT_URL: the Control Tower API, for example http://control-tower:8000 (ADR-0010)
    ct_url: str
    # CT_ADMIN_TOKEN: the Control Tower admin service token (ADR-0008)
    ct_token: str = field(repr=False)
    # UI_SESSION_SECRET: signs the session cookie; at least 32 characters
    session_secret: str = field(repr=False)
    # UI_USER_<ROLE>_HASH: scrypt hash per demo login; the username is the role name (012 S2)
    password_hashes: dict[str, str] = field(repr=False)
    # UI_SECURE_COOKIES: session cookie over HTTPS only (on in the cloud; off for local http)
    secure_cookies: bool = True
    # UI_GRAFANA_URL: link to the dashboards from the overview page
    grafana_url: str = "http://localhost:3000"
    # UI_SESSION_HOURS: how long a login lasts
    session_hours: int = 8

    def __post_init__(self) -> None:
        if not self.ct_url.startswith(("http://", "https://")):
            raise ValueError("UI_CT_URL must be an http(s) URL")
        if len(self.ct_token) < 32:
            raise ValueError("CT_ADMIN_TOKEN must be at least 32 characters")
        if len(self.session_secret) < 32:
            raise ValueError("UI_SESSION_SECRET must be at least 32 characters")
        if not self.password_hashes:
            raise ValueError("set at least one UI_USER_<ROLE>_HASH")
        for role, stored in self.password_hashes.items():
            if role not in ROLES:
                raise ValueError(f"unknown role {role!r}")
            try:
                check_format(stored)
            except ValueError as err:
                raise ValueError(f"UI_USER_{role.upper()}_HASH: {err}") from None
        if not 1 <= self.session_hours <= 24:
            raise ValueError("UI_SESSION_HOURS must be from 1 to 24")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        source: Mapping[str, str] = os.environ if env is None else env
        missing = [
            n for n in ("UI_CT_URL", "CT_ADMIN_TOKEN", "UI_SESSION_SECRET") if not source.get(n)
        ]
        if missing:
            raise ValueError(f"missing required settings: {', '.join(missing)}")
        hashes = {
            role: source[f"UI_USER_{role.upper()}_HASH"]
            for role in ROLES
            if source.get(f"UI_USER_{role.upper()}_HASH")
        }
        try:
            hours = int(source.get("UI_SESSION_HOURS", "8"))
        except ValueError:
            raise ValueError("UI_SESSION_HOURS must be a whole number") from None
        return cls(
            ct_url=source["UI_CT_URL"].rstrip("/"),
            ct_token=source["CT_ADMIN_TOKEN"],
            session_secret=source["UI_SESSION_SECRET"],
            password_hashes=hashes,
            secure_cookies=source.get("UI_SECURE_COOKIES", "1") not in ("0", "false", "no"),
            grafana_url=source.get("UI_GRAFANA_URL", "http://localhost:3000"),
            session_hours=hours,
        )
