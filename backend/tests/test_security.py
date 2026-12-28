"""Example tests for password hashing and tokens (requirements 4.1, 4.3, 4.5)."""

from __future__ import annotations

import jwt
import pytest

from app.config import Settings
from app.security import (
    JWT_ALGORITHM,
    InvalidTokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def _settings(secret: str = "test-secret-with-enough-length-32b", minutes: int = 30) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="development",
        mysql_host="h",
        mysql_port=3306,
        mysql_database="d",
        mysql_user="u",
        mysql_password="p",
        jwt_secret=secret,
        jwt_expire_minutes=minutes,
        cors_origins=["http://localhost:5173"],
        ai_provider="openai",
        ai_model="m",
        extractor="replay",
    )


def test_hash_is_salted_and_verifies() -> None:
    first = hash_password("correct horse")
    second = hash_password("correct horse")
    assert first != "correct horse"
    assert first != second
    assert verify_password(first, "correct horse")
    assert not verify_password(first, "wrong horse")


def test_verify_password_rejects_malformed_hash() -> None:
    assert verify_password("not-a-hash", "anything") is False


def test_token_round_trip_and_expiry_claim() -> None:
    settings = _settings(minutes=45)
    token = create_access_token(7, settings, now=1_000_000)
    claims = jwt.decode(token, settings.jwt_secret, algorithms=[JWT_ALGORITHM], options={"verify_exp": False})
    assert claims["exp"] - claims["iat"] == 45 * 60
    # The token is issued at a fixed time in the past, so a real-time decode finds it expired.
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, settings)


def test_valid_token_returns_user_id() -> None:
    settings = _settings()
    assert decode_access_token(create_access_token(42, settings), settings) == 42


@pytest.mark.parametrize("token", ["", "abc", "a.b.c"])
def test_malformed_tokens_are_rejected(token: str) -> None:
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, _settings())


def test_token_signed_with_another_key_is_rejected() -> None:
    token = create_access_token(1, _settings(secret="another-secret-with-enough-length-1"))
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, _settings())


def test_unsigned_token_is_rejected() -> None:
    token = jwt.encode({"sub": "1", "exp": 4_000_000_000}, key=None, algorithm="none")
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, _settings())
