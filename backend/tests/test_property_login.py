"""Property test for login failures (requirement 4.2).

Runs the real ``POST /api/v1/auth/login`` route through a ``TestClient`` against an
in-memory SQLite database that holds only the ``shops`` and ``users`` tables. MySQL is
not needed. The route, the repository lookup and the Argon2 check are the production
code. Only the database session is swapped, through FastAPI's dependency override.
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

ENV = {
    "APP_ENV": "development",
    "MYSQL_HOST": "127.0.0.1",
    "MYSQL_PORT": "1",
    "MYSQL_DATABASE": "munshi",
    "MYSQL_USER": "munshi",
    "MYSQL_PASSWORD": "pw",
    "JWT_SECRET": "test-secret-with-enough-length-32b",
    "JWT_EXPIRE_MINUTES": "30",
    "CORS_ORIGINS": "http://localhost:5173",
    "AI_PROVIDER": "openai",
    "AI_MODEL": "m",
    "EXTRACTOR": "replay",
}

LOGIN_URL = "/api/v1/auth/login"
EXISTING_USERNAME = "lakshmi"
EXISTING_PASSWORD = "correct-horse-battery-staple"

# Feature: munshi-app, Property 3: Login failures are indistinguishable
# **Validates: Requirements 4.2**


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    """The real app, wired to in-memory SQLite with one shop and one owner."""
    monkeypatch = pytest.MonkeyPatch()
    from app import config, db

    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    db.get_sessionmaker.cache_clear()
    sys.modules.pop("app.main", None)
    main = importlib.import_module("app.main")

    from app.models import Shop, User
    from app.security import hash_password

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    db.Base.metadata.create_all(engine, tables=[Shop.__table__, User.__table__])
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        # Explicit ids: SQLite only auto-numbers INTEGER keys, and these may be BIGINT.
        session.add(Shop(id=1, name="Lakshmi Kirana"))
        session.add(
            User(
                id=1,
                shop_id=1,
                username=EXISTING_USERNAME,
                password_hash=hash_password(EXISTING_PASSWORD),
                role="owner",
            )
        )
        session.commit()

    def override_get_db() -> Iterator:
        with factory() as session:
            yield session

    main.app.dependency_overrides[db.get_db] = override_get_db
    with TestClient(main.app) as test_client:
        yield test_client

    main.app.dependency_overrides.clear()
    engine.dispose()
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    db.get_sessionmaker.cache_clear()
    sys.modules.pop("app.main", None)
    monkeypatch.undo()


def _fingerprint(response) -> tuple[int, bytes, str | None, str | None]:
    """Everything a caller can observe except timing and per-request headers."""
    return (
        response.status_code,
        response.content,
        response.headers.get("content-type"),
        response.headers.get("www-authenticate"),
    )


@pytest.fixture(scope="module")
def reference(client: TestClient) -> tuple[int, bytes, str | None, str | None]:
    """The failure response for a clearly unknown user."""
    response = client.post(LOGIN_URL, json={"username": "nobody-here", "password": "x"})
    assert response.status_code == 401
    return _fingerprint(response)


def test_valid_credentials_still_log_in(client: TestClient) -> None:
    """Guards the property: the existing user and password really are valid."""
    response = client.post(
        LOGIN_URL, json={"username": EXISTING_USERNAME, "password": EXISTING_PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"


@settings(max_examples=100, deadline=None)
@given(
    username=st.text(max_size=40).filter(lambda u: u != EXISTING_USERNAME),
    password=st.text(max_size=40),
)
def test_property_3_unknown_user_matches_reference(
    client: TestClient, reference: tuple, username: str, password: str
) -> None:
    # Feature: munshi-app, Property 3: Login failures are indistinguishable
    response = client.post(LOGIN_URL, json={"username": username, "password": password})
    assert _fingerprint(response) == reference


@settings(max_examples=100, deadline=None)
@given(password=st.text(max_size=40).filter(lambda p: p != EXISTING_PASSWORD))
def test_property_3_wrong_password_matches_reference(
    client: TestClient, reference: tuple, password: str
) -> None:
    # Feature: munshi-app, Property 3: Login failures are indistinguishable
    response = client.post(
        LOGIN_URL, json={"username": EXISTING_USERNAME, "password": password}
    )
    assert _fingerprint(response) == reference


@settings(max_examples=100, deadline=None)
@given(
    username=st.text(max_size=40).filter(lambda u: u != EXISTING_USERNAME),
    password=st.text(max_size=40),
)
def test_property_3_unknown_and_wrong_password_are_equal(
    client: TestClient, username: str, password: str
) -> None:
    """Pairs one unknown-user attempt with one wrong-password attempt, directly."""
    # Feature: munshi-app, Property 3: Login failures are indistinguishable
    wrong = password if password != EXISTING_PASSWORD else password + "!"
    unknown = client.post(LOGIN_URL, json={"username": username, "password": password})
    bad_password = client.post(
        LOGIN_URL, json={"username": EXISTING_USERNAME, "password": wrong}
    )
    assert _fingerprint(unknown) == _fingerprint(bad_password)


def test_oversized_password_gets_the_same_failure(
    client: TestClient, reference: tuple
) -> None:
    huge = "p" * 5000
    for username in (EXISTING_USERNAME, "nobody-here"):
        response = client.post(LOGIN_URL, json={"username": username, "password": huge})
        assert _fingerprint(response) == reference
