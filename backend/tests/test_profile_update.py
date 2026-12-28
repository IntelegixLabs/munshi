"""Edit the signed-in user's profile: ``PATCH /api/v1/auth/me``.

Runs the real route through a ``TestClient`` against in-memory SQLite holding only the
``shops`` and ``users`` tables, the same way ``test_signup.py`` does.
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
PASSWORD = "a-long-password"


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


def _signup(client: TestClient, username: str = "ravi", shop_name: str = "Ravi Stores") -> dict:
    response = client.post(
        SIGNUP_URL, json={"username": username, "password": PASSWORD, "shop_name": shop_name}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _patch(env: dict, headers: dict, **body: object):
    return env["client"].patch(ME_URL, json=body, headers=headers)


def _login(env: dict, username: str, password: str):
    return env["client"].post(LOGIN_URL, json={"username": username, "password": password})


def test_shop_name_can_be_changed_by_the_owner_without_a_password(env: dict) -> None:
    headers = _signup(env["client"])
    response = _patch(env, headers, shop_name="  Ravi General Store  ")
    assert response.status_code == 200
    assert response.json()["shop"]["name"] == "Ravi General Store"
    me = env["client"].get(ME_URL, headers=headers).json()
    assert me["shop"]["name"] == "Ravi General Store"


def test_username_change_needs_the_current_password_and_is_lowercased(env: dict) -> None:
    headers = _signup(env["client"])
    response = _patch(env, headers, username="Ravi.Kumar", current_password=PASSWORD)
    assert response.status_code == 200
    assert response.json()["username"] == "ravi.kumar"
    assert _login(env, "ravi.kumar", PASSWORD).status_code == 200
    assert _login(env, "ravi", PASSWORD).status_code == 401
    # The token still works: it names the user by id, not by username.
    assert env["client"].get(ME_URL, headers=headers).json()["username"] == "ravi.kumar"


def test_password_change_works_for_login_and_is_stored_hashed(env: dict) -> None:
    headers = _signup(env["client"])
    response = _patch(env, headers, password="brand-new-password", current_password=PASSWORD)
    assert response.status_code == 200
    assert _login(env, "ravi", "brand-new-password").status_code == 200
    assert _login(env, "ravi", PASSWORD).status_code == 401
    with env["factory"]() as session:
        user = session.scalars(select(env["User"])).one()
    assert user.password_hash.startswith("$argon2id$")
    assert "brand-new-password" not in user.password_hash


def test_everything_can_change_at_once(env: dict) -> None:
    headers = _signup(env["client"])
    response = _patch(
        env,
        headers,
        username="ravi2",
        password="another-password",
        shop_name="New Name",
        current_password=PASSWORD,
    )
    assert response.status_code == 200
    data = response.json()
    assert (data["username"], data["shop"]["name"]) == ("ravi2", "New Name")
    assert _login(env, "ravi2", "another-password").status_code == 200


def test_wrong_current_password_is_400_not_401_and_changes_nothing(env: dict) -> None:
    headers = _signup(env["client"])
    for body in (
        {"username": "other", "current_password": "wrong-password"},
        {"password": "brand-new-password", "current_password": "wrong-password"},
    ):
        response = _patch(env, headers, **body)
        # 401 would sign the person out in the app. A typo must not do that.
        assert response.status_code == 400
    assert _login(env, "ravi", PASSWORD).status_code == 200
    assert _login(env, "other", PASSWORD).status_code == 401


def test_a_wrong_password_does_not_block_a_shop_name_only_change(env: dict) -> None:
    headers = _signup(env["client"])
    response = _patch(env, headers, shop_name="Fine", current_password="not-checked")
    assert response.status_code == 200


def test_username_must_be_unique_ignoring_case(env: dict) -> None:
    _signup(env["client"], "ravi", "Ravi Stores")
    headers = _signup(env["client"], "sita", "Sita Stores")
    response = _patch(env, headers, username="RAVI", current_password=PASSWORD)
    assert response.status_code == 409
    assert _login(env, "sita", PASSWORD).status_code == 200


def test_keeping_your_own_username_is_not_a_conflict(env: dict) -> None:
    headers = _signup(env["client"])
    response = _patch(env, headers, username="ravi", current_password=PASSWORD)
    assert response.status_code == 200


def test_an_accountant_cannot_change_the_shop_name_but_can_change_their_login(env: dict) -> None:
    from app.security import hash_password

    owner_headers = _signup(env["client"])
    with env["factory"]() as session:
        shop = session.scalars(select(env["Shop"])).one()
        session.add(
            env["User"](
                shop_id=shop.id,
                username="accountant",
                password_hash=hash_password(PASSWORD),
                role="accountant",
                language="en",
            )
        )
        session.commit()
    token = _login(env, "accountant", PASSWORD).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    assert _patch(env, headers, shop_name="Hijacked").status_code == 403
    me = env["client"].get(ME_URL, headers=owner_headers).json()
    assert me["shop"]["name"] == "Ravi Stores"

    response = _patch(env, headers, username="acct2", current_password=PASSWORD)
    assert response.status_code == 200
    assert response.json()["username"] == "acct2"


def test_a_user_cannot_touch_another_shops_data(env: dict) -> None:
    _signup(env["client"], "ravi", "Ravi Stores")
    headers = _signup(env["client"], "sita", "Sita Stores")
    assert _patch(env, headers, shop_name="Sita Mart").status_code == 200
    with env["factory"]() as session:
        names = sorted(shop.name for shop in session.scalars(select(env["Shop"])).all())
    assert names == ["Ravi Stores", "Sita Mart"]


@pytest.mark.parametrize(
    "body",
    [
        {},  # nothing to change
        {"current_password": PASSWORD},  # nothing to change
        {"username": "newname"},  # needs the current password
        {"password": "brand-new-password"},  # needs the current password
        {"username": "ab", "current_password": PASSWORD},
        {"username": "has space", "current_password": PASSWORD},
        {"password": "short", "current_password": PASSWORD},
        {"password": "x" * 1025, "current_password": PASSWORD},
        {"shop_name": ""},
        {"shop_name": "   "},
        {"shop_name": "x" * 201},
        {"role": "owner", "shop_name": "X"},  # unknown field
        {"language": "hi", "shop_name": "X"},  # language has its own route
    ],
)
def test_invalid_input_is_rejected_and_changes_nothing(env: dict, body: dict) -> None:
    headers = _signup(env["client"])
    response = env["client"].patch(ME_URL, json=body, headers=headers)
    assert response.status_code == 422
    me = env["client"].get(ME_URL, headers=headers).json()
    assert (me["username"], me["shop"]["name"]) == ("ravi", "Ravi Stores")
    assert _login(env, "ravi", PASSWORD).status_code == 200


def test_it_needs_a_token(env: dict) -> None:
    assert env["client"].patch(ME_URL, json={"shop_name": "X"}).status_code == 401
