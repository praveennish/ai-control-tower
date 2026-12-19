"""Demo logins, roles and CSRF protection (012 S2).

Three fixed accounts; the username is the role:

- **viewer**: reads everything.
- **operator**: also suspends and resumes (the kill switch, UC-6).
- **admin**: also onboards consumers and issues keys (UC-2).

The session lives in a signed cookie (HttpOnly, SameSite=Strict, Secure in the cloud). Every form
carries a per-session CSRF token as well, checked on every POST.
"""

from __future__ import annotations

import hmac
import secrets
from dataclasses import dataclass
from typing import Any

from fastapi import Request

from act_ui.passwords import DUMMY_HASH, verify_password

RANK = {"viewer": 1, "operator": 2, "admin": 3}
CAN = {
    "view": "viewer",
    "suspend": "operator",
    "onboard": "admin",
}


@dataclass(frozen=True)
class User:
    name: str

    def can(self, action: str) -> bool:
        return RANK[self.name] >= RANK[CAN[action]]

    @property
    def actor(self) -> str:
        """How the person appears in the Control Tower's audit log."""
        return f"ui:{self.name}"


class LoginRequiredError(Exception):
    pass


class ForbiddenError(Exception):
    pass


class BadCSRFError(Exception):
    pass


def authenticate(username: str, password: str, hashes: dict[str, str]) -> User | None:
    stored = hashes.get(username)
    # Always run one slow hash, so timing doesn't reveal which usernames exist.
    ok = verify_password(password, stored or DUMMY_HASH)
    return User(username) if stored and ok else None


def csrf_token(session: dict[str, Any]) -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return str(session["csrf"])


def check_csrf(request: Request, submitted: str) -> None:
    expected = request.session.get("csrf", "")
    if not expected or not hmac.compare_digest(str(expected), submitted):
        raise BadCSRFError


def log_in(request: Request, user: User) -> None:
    request.session.clear()  # nothing from before the login survives, including the CSRF token
    request.session["user"] = user.name
    request.session["csrf"] = secrets.token_urlsafe(32)


def current_user(request: Request) -> User | None:
    name = request.session.get("user")
    return User(name) if name in RANK else None


def require(request: Request, action: str = "view") -> User:
    user = current_user(request)
    if user is None:
        raise LoginRequiredError
    if not user.can(action):
        raise ForbiddenError
    return user
