"""Open signup: ``POST /api/v1/auth/signup``.

Runs the real route through a ``TestClient`` against in-memory SQLite holding only the
``shops`` and ``users`` tables, the same way ``test_property_login.py`` does.
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, create_engine, select
from sqlalchemy.ext.compiler import compiles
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

@compiles(BigInteger, "sqlite")
def _sqlite_bigint_as_integer(_type, _compiler, **_kw) -> str:
    """SQLite only auto-numbers ``INTEGER`` primary keys, and these are ``BIGINT``."""
    return "INTEGER"


SIGNUP_URL = "/api/v1/auth/signup"
LOGIN_URL = "/api/v1/auth/login"
ME_URL = "/api/v1/auth/me"
VALID_GSTIN = "36RUCPK1142D2ZQ"  # the seeded shop's GSTIN


@pytest.fixture()
def env() -> Iterator[dict]:
    """The real app wired to a fresh in-memory SQLite database for each test."""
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

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    db.Base.metadata.create_all(engine, tables=[Shop.__table__, User.__table__])
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db() -> Iterator:
        with factory() as session:
            yield session

    main.app.dependency_overrides[db.get_db] = override_get_db
    with TestClient(main.app) as client:
        yield {"client": client, "factory": factory, "Shop": Shop, "User": User}

    main.app.dependency_overrides.clear()
    engine.dispose()
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    db.get_sessionmaker.cache_clear()
    sys.modules.pop("app.main", None)
    monkeypatch.undo()


def _body(**overrides: object) -> dict:
    body = {"username": "ravi", "password": "a-long-password", "shop_name": "Ravi Stores"}
    body.update(overrides)
    return body


def test_signup_creates_owner_and_shop_and_signs_in(env: dict) -> None:
    client: TestClient = env["client"]
    response = client.post(SIGNUP_URL, json=_body(gstin=VALID_GSTIN, language="hi"))
    assert response.status_code == 201
    token = response.json()["access_token"]

    me = client.get(ME_URL, headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    data = me.json()
    assert data["username"] == "ravi"
    assert data["role"] == "owner"
    assert data["language"] == "hi"
    assert data["shop"]["name"] == "Ravi Stores"
    assert data["shop"]["gstin"] == VALID_GSTIN
    assert data["shop"]["state_code"] == "36"


def test_signup_then_login_with_the_same_password(env: dict) -> None:
    client: TestClient = env["client"]
    assert client.post(SIGNUP_URL, json=_body()).status_code == 201
    login = client.post(LOGIN_URL, json={"username": "ravi", "password": "a-long-password"})
    assert login.status_code == 200


def test_password_is_stored_hashed(env: dict) -> None:
    client: TestClient = env["client"]
    client.post(SIGNUP_URL, json=_body())
    with env["factory"]() as session:
        user = session.scalars(select(env["User"])).one()
    assert user.password_hash != "a-long-password"
    assert user.password_hash.startswith("$argon2id$")


def test_gstin_is_optional(env: dict) -> None:
    client: TestClient = env["client"]
    response = client.post(SIGNUP_URL, json=_body(gstin=""))
    assert response.status_code == 201
    me = client.get(
        ME_URL, headers={"Authorization": f"Bearer {response.json()['access_token']}"}
    )
    assert me.json()["shop"]["gstin"] is None
    assert me.json()["shop"]["state_code"] is None


def test_gstin_is_uppercased_before_checking(env: dict) -> None:
    client: TestClient = env["client"]
    response = client.post(SIGNUP_URL, json=_body(gstin=VALID_GSTIN.lower()))
    assert response.status_code == 201


def test_username_is_lowercased_and_unique_ignoring_case(env: dict) -> None:
    client: TestClient = env["client"]
    assert client.post(SIGNUP_URL, json=_body(username="Ravi")).status_code == 201
    again = client.post(SIGNUP_URL, json=_body(username="RAVI"))
    assert again.status_code == 409
    with env["factory"]() as session:
        assert session.scalars(select(env["User"].username)).all() == ["ravi"]


def test_taken_username_creates_no_second_shop(env: dict) -> None:
    client: TestClient = env["client"]
    client.post(SIGNUP_URL, json=_body())
    assert client.post(SIGNUP_URL, json=_body(shop_name="Other")).status_code == 409
    with env["factory"]() as session:
        assert len(session.scalars(select(env["Shop"])).all()) == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"password": "short"},
        {"password": "x" * 1025},
        {"username": "ab"},
        {"username": "has space"},
        {"username": "x" * 65},
        {"shop_name": ""},
        {"shop_name": "   "},
        {"gstin": "36RUCPK1142D2ZX"},  # wrong check character
        {"gstin": "not-a-gstin"},
        {"language": "fr"},
        {"role": "accountant"},  # unknown field: no choosing a role
    ],
)
def test_invalid_input_is_rejected(env: dict, overrides: dict) -> None:
    client: TestClient = env["client"]
    response = client.post(SIGNUP_URL, json=_body(**overrides))
    assert response.status_code == 422
    with env["factory"]() as session:
        assert session.scalars(select(env["User"])).all() == []
        assert session.scalars(select(env["Shop"])).all() == []
