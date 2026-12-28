"""Phase 1 integration tests: the HTTP API against a real MySQL 8 server.

The tests migrate and seed a throwaway database, point the application at it and call
the real routes with no dependency overrides. They cover requirements 2.10 (health),
4.1 (login and token lifetime), 4.4 (``/auth/me``), 4.8 (accountants cannot write),
4.9 (accountants can read) and 4.10 (audit entries), using the seeded owner ``lakshmi``.

They skip when MySQL cannot be reached (see ``mysql_support``).
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import config, db
from app.models import AuditLog, Party, User
from app.security import JWT_ALGORITHM, hash_password
from mysql_support import (
    MysqlServer,
    TempDatabase,
    find_server,
    temp_database,
    upgrade_to_head,
)
from seeds import seed as seed_module

OWNER = "lakshmi"
OWNER_PASSWORD = "Demo-pass-for-tests-1"
ACCOUNTANT = "ca_ravi"
ACCOUNTANT_PASSWORD = "Accountant-pass-1"
API = "/api/v1"


@dataclass
class Api:
    client: TestClient
    database: TempDatabase
    shop_id: int
    supplier_id: int

    def login(self, username: str, password: str) -> dict[str, str]:
        response = self.client.post(
            f"{API}/auth/login", json={"username": username, "password": password}
        )
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def audit_rows(self) -> list[AuditLog]:
        with Session(self.database.engine) as session:
            return list(session.scalars(select(AuditLog).order_by(AuditLog.id)))

    def parties(self) -> list[tuple]:
        with Session(self.database.engine) as session:
            return [
                tuple(row)
                for row in session.execute(
                    select(Party.id, Party.name, Party.credit_days, Party.gstin).order_by(Party.id)
                )
            ]


@pytest.fixture(scope="module")
def api(server: MysqlServer) -> Iterator[Api]:
    with temp_database(server) as database:
        upgrade_to_head(database.engine)
        with Session(database.engine, expire_on_commit=False) as session:
            seed_module.seed(session, OWNER_PASSWORD)
            owner = session.scalars(select(User).where(User.username == OWNER)).one()
            session.add(
                User(
                    shop_id=owner.shop_id,
                    username=ACCOUNTANT,
                    password_hash=hash_password(ACCOUNTANT_PASSWORD),
                    role="accountant",
                )
            )
            supplier_id = session.scalars(select(Party.id)).one()
            session.commit()
            shop_id = owner.shop_id

        patch = pytest.MonkeyPatch()
        settings = database.settings
        for name, value in {
            "MYSQL_HOST": settings.mysql_host,
            "MYSQL_PORT": str(settings.mysql_port),
            "MYSQL_DATABASE": settings.mysql_database,
            "MYSQL_USER": settings.mysql_user,
            "MYSQL_PASSWORD": settings.mysql_password,
        }.items():
            patch.setenv(name, value)

        def reset() -> None:
            config.get_settings.cache_clear()
            db.get_engine.cache_clear()
            db.get_sessionmaker.cache_clear()
            sys.modules.pop("app.main", None)

        reset()
        try:
            main = importlib.import_module("app.main")
            with TestClient(main.app) as client:
                yield Api(client, database, shop_id, supplier_id)
        finally:
            db.get_engine().dispose()
            patch.undo()
            reset()


# --- /health (2.10) ----------------------------------------------------------------------


def test_health_reports_a_reachable_database(api: Api) -> None:
    response = api.client.get(f"{API}/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": True}


# --- Login and /auth/me (4.1, 4.4) -------------------------------------------------------


def test_seeded_owner_logs_in_and_the_token_expires_after_the_configured_minutes(api: Api) -> None:
    response = api.client.post(
        f"{API}/auth/login", json={"username": OWNER, "password": OWNER_PASSWORD}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    settings = config.get_settings()
    claims = jwt.decode(body["access_token"], settings.jwt_secret, algorithms=[JWT_ALGORITHM])
    assert claims["exp"] - claims["iat"] == settings.jwt_expire_minutes * 60
    assert OWNER_PASSWORD not in response.text


def test_wrong_password_and_unknown_user_get_the_same_answer(api: Api) -> None:
    wrong_password = api.client.post(
        f"{API}/auth/login", json={"username": OWNER, "password": "not-the-password"}
    )
    unknown_user = api.client.post(
        f"{API}/auth/login", json={"username": "nobody", "password": "not-the-password"}
    )
    assert wrong_password.status_code == unknown_user.status_code == 401
    assert wrong_password.json() == unknown_user.json()


def test_me_returns_the_owner_role_language_and_shop(api: Api) -> None:
    response = api.client.get(f"{API}/auth/me", headers=api.login(OWNER, OWNER_PASSWORD))
    assert response.status_code == 200
    body = response.json()
    assert (body["username"], body["name"], body["role"], body["language"]) == (
        OWNER, OWNER, "owner", "en",
    )  # fmt: skip
    assert body["shop"] == {
        "id": api.shop_id,
        "name": "Lakshmi Kirana",
        "gstin": "36RUCPK1142D2ZQ",
        "state_code": "36",
    }


def test_me_returns_the_accountant_role(api: Api) -> None:
    response = api.client.get(f"{API}/auth/me", headers=api.login(ACCOUNTANT, ACCOUNTANT_PASSWORD))
    assert response.status_code == 200
    assert response.json()["role"] == "accountant"
    assert response.json()["shop"]["name"] == "Lakshmi Kirana"


def test_me_needs_a_valid_token(api: Api) -> None:
    assert api.client.get(f"{API}/auth/me").status_code == 401
    bad = api.client.get(f"{API}/auth/me", headers={"Authorization": "Bearer nonsense"})
    assert bad.status_code == 401


# --- Accountant: reads allowed, writes denied (4.8, 4.9) ---------------------------------


def test_accountant_can_read_the_shops_parties(api: Api) -> None:
    headers = api.login(ACCOUNTANT, ACCOUNTANT_PASSWORD)
    listed = api.client.get(f"{API}/parties", headers=headers)
    assert listed.status_code == 200
    assert [p["name"] for p in listed.json()] == ["Om Sai Provisions"]
    assert api.client.get(f"{API}/parties?kind=supplier", headers=headers).status_code == 200
    assert api.client.get(f"{API}/parties?kind=customer", headers=headers).json() == []


def test_accountant_cannot_create_or_change_parties_and_nothing_is_recorded(api: Api) -> None:
    headers = api.login(ACCOUNTANT, ACCOUNTANT_PASSWORD)
    parties_before, audit_before = api.parties(), api.audit_rows()

    created = api.client.post(
        f"{API}/parties", json={"kind": "customer", "name": "Blocked"}, headers=headers
    )
    changed = api.client.patch(
        f"{API}/parties/{api.supplier_id}", json={"credit_days": 90}, headers=headers
    )
    missing = api.client.patch(f"{API}/parties/999999", json={"credit_days": 90}, headers=headers)

    assert created.status_code == changed.status_code == missing.status_code == 403
    assert api.parties() == parties_before
    assert [a.id for a in api.audit_rows()] == [a.id for a in audit_before]


# --- Owner writes are saved and audited (4.10) -------------------------------------------


def test_owner_changes_are_saved_and_each_one_writes_an_audit_entry(api: Api) -> None:
    headers = api.login(OWNER, OWNER_PASSWORD)
    audit_before = len(api.audit_rows())

    created = api.client.post(
        f"{API}/parties",
        json={"kind": "customer", "name": "Ramesh Stores", "credit_days": 7},
        headers=headers,
    )
    assert created.status_code == 201
    party_id = created.json()["id"]
    updated = api.client.patch(
        f"{API}/parties/{party_id}", json={"credit_days": 30, "phone": "9876543210"}, headers=headers
    )
    assert updated.status_code == 200
    assert updated.json()["credit_days"] == 30

    new_entries = api.audit_rows()[audit_before:]
    assert [(e.action, e.entity, e.entity_id) for e in new_entries] == [
        ("party.create", "party", party_id),
        ("party.update", "party", party_id),
    ]
    with Session(api.database.engine) as session:
        owner_id = session.scalars(select(User.id).where(User.username == OWNER)).one()
        database_now = session.execute(text("SELECT NOW()")).scalar_one()
    for entry in new_entries:
        assert entry.user_id == owner_id
        assert entry.shop_id == api.shop_id
        assert isinstance(entry.at, datetime)
        assert abs(database_now - entry.at) < timedelta(minutes=1)
    assert new_entries[0].detail_json == {"kind": "customer", "name": "Ramesh Stores"}
    assert new_entries[1].detail_json == {"fields": ["credit_days", "phone"]}


def test_a_rejected_owner_write_leaves_no_audit_entry(api: Api) -> None:
    headers = api.login(OWNER, OWNER_PASSWORD)
    audit_before = len(api.audit_rows())
    missing = api.client.patch(f"{API}/parties/999999", json={"name": "Nobody"}, headers=headers)
    invalid = api.client.post(
        f"{API}/parties", json={"kind": "customer", "name": ""}, headers=headers
    )
    assert missing.status_code == 404
    assert invalid.status_code == 422
    assert len(api.audit_rows()) == audit_before


def test_the_seed_itself_writes_no_audit_entries(api: Api) -> None:
    with Session(api.database.engine) as session:
        seed_entries = session.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.action.not_like("party.%"))
        )
    assert seed_entries == 0
