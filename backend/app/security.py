"""Password hashing and JSON Web Tokens.

Passwords are stored only as salted Argon2id hashes (requirement 4.3). Each call to
``hash_password`` draws a fresh random salt, so the same password never produces the
same hash twice.

Tokens are HS256 JWTs signed with ``JWT_SECRET`` that expire ``JWT_EXPIRE_MINUTES``
after they are issued (requirement 4.1). Expiry is real elapsed time, so it uses
``time.time()`` and is not affected by ``DEMO_TODAY``.
"""

from __future__ import annotations

import time
from functools import lru_cache

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.config import Settings, get_settings

JWT_ALGORITHM = "HS256"

_hasher = PasswordHasher()


class InvalidTokenError(Exception):
    """The token is missing a claim, malformed, wrongly signed or expired."""


def hash_password(password: str) -> str:
    """Return a salted Argon2id hash of ``password``."""
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Return True only when ``password`` matches ``password_hash``.

    A wrong password and a malformed stored hash both return False, never raise.
    """
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return _hasher.hash("munshi-dummy-password")


def burn_password_check(password: str) -> None:
    """Do the same hashing work as a real check, for a username that does not exist.

    Login calls this for unknown users so the response time does not reveal whether
    the username exists (requirement 4.2).
    """
    verify_password(_dummy_hash(), password)


def create_access_token(
    user_id: int, settings: Settings | None = None, *, now: float | None = None
) -> str:
    """Issue a JWT for ``user_id`` that expires after ``JWT_EXPIRE_MINUTES`` minutes."""
    active = settings if settings is not None else get_settings()
    issued_at = int(time.time() if now is None else now)
    claims = {
        "sub": str(user_id),
        "iat": issued_at,
        "exp": issued_at + active.jwt_expire_minutes * 60,
    }
    return jwt.encode(claims, active.jwt_secret, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str, settings: Settings | None = None) -> int:
    """Return the user id in ``token``.

    Raises ``InvalidTokenError`` for any token that is malformed, signed with another
    key or algorithm, expired, or lacking a numeric ``sub`` and an ``exp``.
    """
    active = settings if settings is not None else get_settings()
    try:
        claims = jwt.decode(
            token,
            active.jwt_secret,
            algorithms=[JWT_ALGORITHM],  # a fixed list rejects "alg": "none" tokens
            options={"require": ["exp", "sub"]},
        )
        return int(claims["sub"])
    except (jwt.PyJWTError, ValueError, TypeError, KeyError) as exc:
        raise InvalidTokenError("Invalid or expired token") from exc
