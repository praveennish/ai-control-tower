"""Command line for the UI service.

python -m act_ui dev-secrets   print the UI's lines for deploy/compose/.env (make dev-secrets)
"""

from __future__ import annotations

import secrets
import sys

from act_ui.passwords import hash_password
from act_ui.settings import ROLES


def dev_secrets() -> str:
    """Demo passwords for people (and the integration tests), and their hashes for the UI.

    Compose passes only the hashes and the session secret to the UI container.
    """
    lines = ["# UI demo logins (012 S2): username = role. Passwords for people, hashes for the UI."]
    lines.append(f"UI_SESSION_SECRET={secrets.token_urlsafe(32)}")
    for role in ROLES:
        password = secrets.token_urlsafe(15)
        lines.append(f"UI_DEMO_PASSWORD_{role.upper()}={password}")
        lines.append(f"UI_USER_{role.upper()}_HASH={hash_password(password)}")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if argv == ["dev-secrets"]:
        sys.stdout.write(dev_secrets())
        return 0
    sys.stderr.write(__doc__ or "")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
