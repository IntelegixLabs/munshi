"""Property test for token rejection (requirement 4.5).

Protected endpoints must answer ``401`` for a missing, malformed, wrongly signed,
tampered or expired JWT. The tests mount the real routers (``app.routes.api_router``)
in their own FastAPI app, so they need no ``.env`` and no database: a rejected token
never reaches the user lookup. Settings for token signing are patched in with a
module-scoped fixture, so this file does not depend on any other test file.
"""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Iterator
from unittest.mock import patch

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from app.config import Settings
from app.db import get_db
from app.routes import api_router
from app.security import (
    JWT_ALGORITHM,
    InvalidTokenError,
    create_access_token,
    decode_access_token,
)

# Feature: munshi-app, Property 5: Invalid tokens are rejected
# **Validates: Requirements 4.5**

# The tests sign tokens with short and odd keys on purpose; PyJWT warns about key length.
pytestmark = pytest.mark.filterwarnings("ignore:The HMAC key is")

SECRET = "property-test-secret-with-32-bytes!"
EXPIRE_MINUTES = 30

# Every protected route mounted by the API today. Public ones (/health, /auth/login) are excluded.
PROTECTED = [
    ("get", "/api/v1/auth/me"),
    ("patch", "/api/v1/auth/me"),
    ("patch", "/api/v1/auth/me/language"),
    ("get", "/api/v1/parties"),
    ("post", "/api/v1/parties"),
    ("patch", "/api/v1/parties/1"),
]

_routes = st.sampled_from(PROTECTED)

# Printable ASCII without spaces: safe inside an HTTP header value.
_header_safe = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126), min_size=0, max_size=200
)
_other_secret = st.text(min_size=1, max_size=64).filter(lambda s: s != SECRET)
_user_id = st.integers(min_value=1, max_value=2**31 - 1)


def _make_settings(secret: str = SECRET, minutes: int = EXPIRE_MINUTES) -> Settings:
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


@pytest.fixture(scope="module", autouse=True)
def _patched_settings() -> Iterator[None]:
    """Make the app's token code use known settings, whatever the environment holds."""
    with patch("app.security.get_settings", return_value=_make_settings()):
        yield


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    app = FastAPI()
    app.include_router(api_router)

    def _no_database() -> Iterator[None]:
        # A rejected token must never need the database. A real session would fail to connect.
        yield None

    app.dependency_overrides[get_db] = _no_database
    with TestClient(app) as test_client:
        yield test_client


def _call(client: TestClient, route: tuple[str, str], headers: dict[str, str] | None = None):
    method, path = route
    return getattr(client, method)(path, headers=headers or {})


def _b64(data: dict) -> str:
    raw = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _encode(claims: dict, secret: str = SECRET, algorithm: str = JWT_ALGORITHM) -> str:
    return jwt.encode(claims, secret, algorithm=algorithm)


# --- missing and malformed credentials ---------------------------------------------------


@settings(max_examples=100, deadline=None)
@given(route=_routes)
def test_property_5_missing_token_is_401(client: TestClient, route: tuple[str, str]) -> None:
    # Feature: munshi-app, Property 5: Invalid tokens are rejected
    assert _call(client, route).status_code == 401


@settings(max_examples=100, deadline=None)
@given(route=_routes, garbage=_header_safe)
def test_property_5_arbitrary_bearer_strings_are_401(
    client: TestClient, route: tuple[str, str], garbage: str
) -> None:
    # Feature: munshi-app, Property 5: Invalid tokens are rejected
    response = _call(client, route, {"Authorization": f"Bearer {garbage}"})
    assert response.status_code == 401


@settings(max_examples=100, deadline=None)
@given(
    route=_routes,
    scheme=st.sampled_from(["Basic", "Token", "Digest", "bearerx", "JWT"]),
    user_id=_user_id,
)
def test_property_5_wrong_auth_scheme_is_401(
    client: TestClient, route: tuple[str, str], scheme: str, user_id: int
) -> None:
    # Feature: munshi-app, Property 5: Invalid tokens are rejected
    # Even a perfectly valid token is refused when it is not sent as a Bearer credential.
    token = create_access_token(user_id)
    response = _call(client, route, {"Authorization": f"{scheme} {token}"})
    assert response.status_code == 401


# --- wrong signature, tampering, wrong algorithm -----------------------------------------


@settings(max_examples=100, deadline=None)
@given(route=_routes, user_id=_user_id, secret=_other_secret)
def test_property_5_token_signed_with_another_key_is_401(
    client: TestClient, route: tuple[str, str], user_id: int, secret: str
) -> None:
    # Feature: munshi-app, Property 5: Invalid tokens are rejected
    token = _encode({"sub": str(user_id), "exp": int(time.time()) + 3600}, secret=secret)
    assert _call(client, route, {"Authorization": f"Bearer {token}"}).status_code == 401


@settings(max_examples=100, deadline=None)
@given(route=_routes, user_id=_user_id, other_id=_user_id)
def test_property_5_tampered_payload_is_401(
    client: TestClient, route: tuple[str, str], user_id: int, other_id: int
) -> None:
    # Feature: munshi-app, Property 5: Invalid tokens are rejected
    # Swap the payload for another user's claims and keep the original signature.
    header, _payload, signature = create_access_token(user_id).split(".")
    forged = _b64({"sub": str(other_id), "iat": 0, "exp": int(time.time()) + 3600})
    token = f"{header}.{forged}.{signature}"
    if token == create_access_token(user_id):  # the same claims would be a valid token
        return
    assert _call(client, route, {"Authorization": f"Bearer {token}"}).status_code == 401


@settings(max_examples=100, deadline=None)
@given(route=_routes, user_id=_user_id)
def test_property_5_unsigned_alg_none_token_is_401(
    client: TestClient, route: tuple[str, str], user_id: int
) -> None:
    # Feature: munshi-app, Property 5: Invalid tokens are rejected
    header = _b64({"alg": "none", "typ": "JWT"})
    payload = _b64({"sub": str(user_id), "exp": int(time.time()) + 3600})
    for token in (f"{header}.{payload}.", f"{header}.{payload}"):
        assert _call(client, route, {"Authorization": f"Bearer {token}"}).status_code == 401


@settings(max_examples=100, deadline=None)
@given(route=_routes, user_id=_user_id, algorithm=st.sampled_from(["HS384", "HS512"]))
def test_property_5_other_hmac_algorithm_is_401(
    client: TestClient, route: tuple[str, str], user_id: int, algorithm: str
) -> None:
    # Feature: munshi-app, Property 5: Invalid tokens are rejected
    # Signed with the right secret but with an algorithm the server does not accept.
    token = _encode({"sub": str(user_id), "exp": int(time.time()) + 3600}, algorithm=algorithm)
    assert _call(client, route, {"Authorization": f"Bearer {token}"}).status_code == 401


# --- expiry and missing claims ------------------------------------------------------------


@settings(max_examples=100, deadline=None)
@given(
    route=_routes,
    user_id=_user_id,
    extra_age=st.integers(min_value=1, max_value=10 * 365 * 24 * 3600),
)
def test_property_5_expired_token_is_401(
    client: TestClient, route: tuple[str, str], user_id: int, extra_age: int
) -> None:
    # Feature: munshi-app, Property 5: Invalid tokens are rejected
    # Issued long enough ago that exp (iat + JWT_EXPIRE_MINUTES) is already in the past.
    issued_at = int(time.time()) - EXPIRE_MINUTES * 60 - extra_age
    token = create_access_token(user_id, now=issued_at)
    assert _call(client, route, {"Authorization": f"Bearer {token}"}).status_code == 401


@settings(max_examples=100, deadline=None)
@given(
    route=_routes,
    user_id=_user_id,
    missing=st.sampled_from(["exp", "sub"]),
)
def test_property_5_token_without_required_claim_is_401(
    client: TestClient, route: tuple[str, str], user_id: int, missing: str
) -> None:
    # Feature: munshi-app, Property 5: Invalid tokens are rejected
    claims = {"sub": str(user_id), "exp": int(time.time()) + 3600}
    del claims[missing]
    token = _encode(claims)
    assert _call(client, route, {"Authorization": f"Bearer {token}"}).status_code == 401


@settings(max_examples=100, deadline=None)
@given(route=_routes, subject=st.text(min_size=1, max_size=20).filter(lambda s: not s.isdigit()))
def test_property_5_non_numeric_subject_is_401(
    client: TestClient, route: tuple[str, str], subject: str
) -> None:
    # Feature: munshi-app, Property 5: Invalid tokens are rejected
    try:
        int(subject)
        return  # int() also accepts forms such as " 7" or "1_0"; those are not what this tests
    except ValueError:
        pass
    token = _encode({"sub": subject, "exp": int(time.time()) + 3600})
    assert _call(client, route, {"Authorization": f"Bearer {token}"}).status_code == 401


# --- the same rules, one level down, with a valid-token control ---------------------------


@settings(max_examples=100, deadline=None)
@given(user_id=_user_id)
def test_property_5_decoder_accepts_valid_and_rejects_expired(user_id: int) -> None:
    # Feature: munshi-app, Property 5: Invalid tokens are rejected
    # Control: the same user id is accepted when fresh and rejected once expired,
    # so the rejections above come from the token and not from a broken decoder.
    assert decode_access_token(create_access_token(user_id)) == user_id
    expired = create_access_token(user_id, now=time.time() - EXPIRE_MINUTES * 60 - 10)
    with pytest.raises(InvalidTokenError):
        decode_access_token(expired)
