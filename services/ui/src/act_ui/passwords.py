"""Password hashing for the demo logins (012 S2).

API keys are long random values, so the Control Tower stores them with a fast SHA-256. Passwords are
chosen by people and can be guessed, so they get a deliberately slow, memory-hard hash: scrypt, from
Python's standard library. The UI process only ever receives the hashes, never the passwords.

Format (no `$`, so the value is safe in a Docker Compose `.env` file):

    scrypt:<n>:<r>:<p>:<salt, base64url>:<hash, base64url>
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

N, R, P = 2**15, 8, 1  # about 32 MiB and tens of milliseconds per check
_MAXMEM = 64 * 1024 * 1024
_KEY_LEN = 32


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM, dklen=_KEY_LEN
    )


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("passwords must be at least 12 characters")
    salt = secrets.token_bytes(16)
    return f"scrypt:{N}:{R}:{P}:{_b64(salt)}:{_b64(_derive(password, salt, N, R, P))}"


def check_format(stored: str) -> None:
    """Raise ValueError unless `stored` is a hash this module produced (checked at start-up)."""
    parts = stored.split(":")
    if len(parts) != 6 or parts[0] != "scrypt":
        raise ValueError("not a scrypt password hash")
    n, r, p = (int(x) for x in parts[1:4])
    if n < 2**14 or n & (n - 1) or r < 8 or p < 1:
        raise ValueError("scrypt parameters are too weak")
    if len(_unb64(parts[4])) < 16 or len(_unb64(parts[5])) != _KEY_LEN:
        raise ValueError("malformed scrypt salt or hash")


def verify_password(password: str, stored: str) -> bool:
    """Constant-time comparison of a password with a stored hash."""
    try:
        check_format(stored)
    except ValueError:
        return False
    _, n, r, p, salt, digest = stored.split(":")
    candidate = _derive(password, _unb64(salt), int(n), int(r), int(p))
    return hmac.compare_digest(candidate, _unb64(digest))


# Used when the username is unknown, so a wrong username costs as long as a wrong password and
# response time doesn't reveal which usernames exist.
DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
