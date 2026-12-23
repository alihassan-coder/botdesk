"""Passwords and session tokens.

- Passwords are hashed with Argon2id (the current OWASP recommendation).
- Session tokens are random; the database stores only their SHA-256 hash, so a leaked
  database can't be used to sign in.
"""

import asyncio
import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()

# Checked when the email is unknown, so a wrong email takes as long as a wrong password.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def burn_password_check(password: str) -> None:
    """Spend the same time as a real check, for unknown emails."""
    verify_password(_DUMMY_HASH, password)


# The same three in a worker thread, for async code: Argon2 spends tens of milliseconds of CPU on
# purpose, which on the event loop would stall every other request meanwhile.
async def hash_password_async(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password_hash: str, password: str) -> bool:
    return await asyncio.to_thread(verify_password, password_hash, password)


async def burn_password_check_async(password: str) -> None:
    await asyncio.to_thread(burn_password_check, password)


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# A desktop's token (ADR 0033): it authenticates only the desktop app's own routes, never as a session.
DESKTOP_TOKEN_PREFIX = "bdd_"  # noqa: S105  (a prefix, not a secret)


def new_desktop_token() -> str:
    return DESKTOP_TOKEN_PREFIX + secrets.token_urlsafe(32)


def is_desktop_token(token: str) -> bool:
    return token.startswith(DESKTOP_TOKEN_PREFIX)


# A code that links a computer (ADR 0052): 80 random bits, in letters and digits nobody mixes up, so it can be
# typed by hand on a computer where nothing can be pasted.
_LINK_CODE_LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_READ_AS = str.maketrans("OIL", "011")


def new_link_code() -> str:
    """`K7QM-2F9X-0TBD-R4WS`."""
    return "-".join("".join(secrets.choice(_LINK_CODE_LETTERS) for _ in range(4)) for _ in range(4))


def hash_link_code(code: str) -> str:
    """The same for a code however it was typed: small letters, no dashes, O for 0."""
    return hash_token("".join(c for c in code.upper().translate(_READ_AS) if c in _LINK_CODE_LETTERS))
