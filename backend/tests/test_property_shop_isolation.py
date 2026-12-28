"""Property test for shop isolation (requirements 4.6, 4.7, 7.10, 14.2, 23.5).

Feature: munshi-app, Property 6: Shop isolation

For any records spread over several shops, a repository built for one shop returns only
that shop's records. Another shop's record id behaves exactly like an id that does not
exist: ``get`` gives ``None``, ``get_required`` and ``update`` raise ``RecordNotFound``,
and the HTTP route answers with the same ``404`` body. A write attempt against another
shop's record changes nothing.

Only parties exist today, so the repository checks run over a registry of every
``ShopRepository`` subclass. A test fails when a new repository is not in the registry,
which forces its isolation to be covered here when Phase 3+ adds more tables.

The tests use an in-memory SQLite database, so they need no MySQL.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import BigInteger, create_engine, delete, event, select
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_db
from app.errors import RecordNotFound
from app.models import AuditLog, Bill, Party, Shop, User
from app.repositories.base import ShopRepository
from app.repositories.bills import BillRepository
from app.repositories.parties import PartyRepository
from app.security import create_access_token

# Feature: munshi-app, Property 6: Shop isolation
# **Validates: Requirements 4.6, 4.7, 7.10, 14.2, 23.5**

SHOP_COUNT = 3
HIJACK = "HIJACKED"


# --- In-memory SQLite database ---------------------------------------------------------


@compiles(BigInteger, "sqlite")
def _bigint_as_integer(_type: BigInteger, _compiler: Any, **_kw: Any) -> str:
    """SQLite only auto-numbers a column declared exactly ``INTEGER PRIMARY KEY``."""
    return "INTEGER"


_TABLES = [Shop.__table__, User.__table__, Party.__table__, Bill.__table__, AuditLog.__table__]

ENGINE = create_engine(
    "sqlite://",
    poolclass=StaticPool,  # one shared in-memory database for every session
    connect_args={"check_same_thread": False},  # TestClient runs routes in worker threads
)


@event.listens_for(ENGINE, "connect")
def _add_if(dbapi_connection: Any, _record: Any) -> None:
    # MySQL's IF(), used by the generated column ``bills.dup_key``.
    dbapi_connection.create_function("IF", 3, lambda cond, a, b: a if cond else b, deterministic=True)


for _table in _TABLES:
    _table.create(ENGINE)
SessionLocal = sessionmaker(bind=ENGINE, expire_on_commit=False)


@dataclass(frozen=True)
class World:
    """Ids of the shops and of one owner per shop, in the same order."""

    shop_ids: list[int]
    owner_ids: list[int]


def fresh_world(session: Session) -> World:
    """Empty the tables and create ``SHOP_COUNT`` shops with one owner each."""
    for table in (AuditLog, Bill, Party, User, Shop):
        session.execute(delete(table))
    shops = [Shop(name=f"Shop {i}") for i in range(SHOP_COUNT)]
    session.add_all(shops)
    session.flush()
    owners = [
        User(shop_id=shop.id, username=f"owner{i}", password_hash="x", role="owner")
        for i, shop in enumerate(shops)
    ]
    session.add_all(owners)
    session.commit()
    return World([s.id for s in shops], [u.id for u in owners])


# --- Repository registry ---------------------------------------------------------------

_ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
_names = st.text(alphabet=_ALNUM, min_size=1, max_size=20)
_gstins = st.none() | st.text(alphabet=_ALNUM.upper()[:26] + "0123456789", min_size=15, max_size=15)

party_values: st.SearchStrategy[dict[str, Any]] = st.fixed_dictionaries(
    {"kind": st.sampled_from(["supplier", "customer"]), "name": _names, "gstin": _gstins}
)

# Add one entry here when a new ShopRepository subclass is written. The value is a
# strategy for the keyword arguments of ``repo.add`` (without ``shop_id``).
bill_values: st.SearchStrategy[dict[str, Any]] = st.fixed_dictionaries(
    {"file_path": _names, "file_hash": _names}
)

REGISTRY: dict[type[ShopRepository[Any]], st.SearchStrategy[dict[str, Any]]] = {
    PartyRepository: party_values,
    BillRepository: bill_values,
}


def _all_repository_classes() -> set[type[ShopRepository[Any]]]:
    found: set[type[ShopRepository[Any]]] = set()
    stack: list[type[ShopRepository[Any]]] = list(ShopRepository.__subclasses__())
    while stack:
        cls = stack.pop()
        found.add(cls)
        stack.extend(cls.__subclasses__())
    return found


def test_every_shop_repository_is_covered_by_this_property() -> None:
    """A new repository without an entry in REGISTRY must not slip past this test."""
    uncovered = {cls.__name__ for cls in _all_repository_classes() - set(REGISTRY)}
    assert not uncovered, f"Add these repositories to REGISTRY in {__name__}: {sorted(uncovered)}"


def _placements(values: st.SearchStrategy[dict[str, Any]]) -> st.SearchStrategy[list[tuple[int, dict[str, Any]]]]:
    """A list of (shop index, record values) pairs, so shops get uneven shares."""
    return st.lists(st.tuples(st.integers(0, SHOP_COUNT - 1), values), max_size=12)


def _create(
    session: Session,
    repo_cls: type[ShopRepository[Any]],
    world: World,
    placements: list[tuple[int, dict[str, Any]]],
) -> list[set[int]]:
    """Create each record through its own shop's repository. Return ids per shop."""
    ids: list[set[int]] = [set() for _ in range(SHOP_COUNT)]
    for shop_index, values in placements:
        record = repo_cls(session, world.shop_ids[shop_index]).add(**values)
        assert record.shop_id == world.shop_ids[shop_index]
        ids[shop_index].add(record.id)
    session.commit()
    return ids


# --- Property: repository layer --------------------------------------------------------


@pytest.mark.parametrize("repo_cls", list(REGISTRY), ids=lambda cls: cls.__name__)
def test_repository_only_sees_its_own_shop(repo_cls: type[ShopRepository[Any]]) -> None:
    @settings(max_examples=100, deadline=None)
    @given(placements=_placements(REGISTRY[repo_cls]))
    def check(placements: list[tuple[int, dict[str, Any]]]) -> None:
        # Feature: munshi-app, Property 6: Shop isolation
        with SessionLocal() as session:
            world = fresh_world(session)
            ids = _create(session, repo_cls, world, placements)
            every_id = set().union(*ids)
            missing_id = max(every_id, default=0) + 1000

            for index, shop_id in enumerate(world.shop_ids):
                repo = repo_cls(session, shop_id)
                own, foreign = ids[index], every_id - ids[index]

                # Listing shows exactly this shop's records.
                assert {r.id for r in repo.list_all()} == own
                assert {r.shop_id for r in repo.list_all()} <= {shop_id}
                assert {r.id for r in session.scalars(repo.select())} == own

                for record_id in own:
                    assert repo.get(record_id).id == record_id
                    assert repo.get_required(record_id).id == record_id

                # Another shop's id looks the same as an id that does not exist.
                for record_id in foreign | {missing_id}:
                    assert repo.get(record_id) is None
                    with pytest.raises(RecordNotFound):
                        repo.get_required(record_id)

                # The repository does not let a caller choose the shop.
                with pytest.raises(ValueError):
                    repo.add(shop_id=world.shop_ids[(index + 1) % SHOP_COUNT])

    check()


def test_party_repository_filters_and_updates_stay_inside_the_shop() -> None:
    @settings(max_examples=100, deadline=None)
    @given(placements=_placements(party_values), kind=st.sampled_from(["supplier", "customer"]))
    def check(placements: list[tuple[int, dict[str, Any]]], kind: str) -> None:
        # Feature: munshi-app, Property 6: Shop isolation
        with SessionLocal() as session:
            world = fresh_world(session)
            ids = _create(session, PartyRepository, world, placements)
            every_id = set().union(*ids)
            missing_id = max(every_id, default=0) + 1000
            kinds = {pid: k for pid, k in session.execute(select(Party.id, Party.kind))}

            for index, shop_id in enumerate(world.shop_ids):
                repo = PartyRepository(session, shop_id)
                assert {p.id for p in repo.list_parties()} == ids[index]
                assert {p.id for p in repo.list_parties(kind)} == {
                    pid for pid in ids[index] if kinds[pid] == kind
                }

            # Writing to another shop's party (or a missing one) fails the same way
            # and changes no row.
            before = {pid: name for pid, name in session.execute(select(Party.id, Party.name))}
            for index, shop_id in enumerate(world.shop_ids):
                repo = PartyRepository(session, shop_id)
                for party_id in (every_id - ids[index]) | {missing_id}:
                    with pytest.raises(RecordNotFound):
                        repo.update(party_id, {"name": HIJACK})
            session.rollback()
            after = {pid: name for pid, name in session.execute(select(Party.id, Party.name))}
            assert after == before

            # Control: an update inside the shop works, and touches only that row.
            for index, shop_id in enumerate(world.shop_ids):
                if ids[index]:
                    target = min(ids[index])
                    PartyRepository(session, shop_id).update(target, {"name": HIJACK})
                    session.commit()
                    changed = {
                        pid
                        for pid, name in session.execute(select(Party.id, Party.name))
                        if name == HIJACK
                    }
                    assert changed == {target}
                    PartyRepository(session, shop_id).update(target, {"name": before[target]})
                    session.commit()

    check()


# --- Property: HTTP routes -------------------------------------------------------------


@pytest.fixture(scope="module")
def app() -> Iterator[FastAPI]:
    """The real app, with its database dependency pointed at the SQLite engine."""
    from app import config

    env = {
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
    patch = pytest.MonkeyPatch()
    for name, value in env.items():
        patch.setenv(name, value)
    config.get_settings.cache_clear()
    main = importlib.import_module("app.main")

    def override_get_db() -> Iterator[Session]:
        with SessionLocal() as session:
            yield session

    main.app.dependency_overrides[get_db] = override_get_db
    yield main.app
    main.app.dependency_overrides.pop(get_db, None)
    patch.undo()
    config.get_settings.cache_clear()


@pytest.fixture(scope="module")
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def test_routes_never_expose_or_change_another_shops_parties(client: TestClient) -> None:
    @settings(max_examples=100, deadline=None)
    @given(placements=_placements(party_values))
    def check(placements: list[tuple[int, dict[str, Any]]]) -> None:
        # Feature: munshi-app, Property 6: Shop isolation
        with SessionLocal() as session:
            world = fresh_world(session)
            ids = _create(session, PartyRepository, world, placements)
        every_id = set().union(*ids)
        missing_id = max(every_id, default=0) + 1000
        base = "/api/v1/parties"

        for index, owner_id in enumerate(world.owner_ids):
            headers = _auth(owner_id)

            listed = client.get(base, headers=headers)
            assert listed.status_code == 200
            assert {row["id"] for row in listed.json()} == ids[index]

            missing = client.patch(f"{base}/{missing_id}", json={"name": HIJACK}, headers=headers)
            assert missing.status_code == 404
            for party_id in every_id - ids[index]:
                other = client.patch(f"{base}/{party_id}", json={"name": HIJACK}, headers=headers)
                # Same status and same body as a party that does not exist.
                assert (other.status_code, other.json()) == (missing.status_code, missing.json())

            # A shop_id in the body is refused, so a caller cannot pick the shop.
            forged = client.post(
                base,
                json={"kind": "supplier", "name": "Forged", "shop_id": world.shop_ids[(index + 1) % SHOP_COUNT]},
                headers=headers,
            )
            assert forged.status_code == 422

        with SessionLocal() as session:
            names = {pid: name for pid, name in session.execute(select(Party.id, Party.name))}
            assert HIJACK not in names.values()
            assert "Forged" not in names.values()

        # A party created through the route lands in the caller's shop only.
        created = client.post(
            base, json={"kind": "customer", "name": "Fresh"}, headers=_auth(world.owner_ids[0])
        )
        assert created.status_code == 201
        with SessionLocal() as session:
            assert session.get(Party, created.json()["id"]).shop_id == world.shop_ids[0]
        for index in range(1, SHOP_COUNT):
            listed = client.get(base, headers=_auth(world.owner_ids[index]))
            assert created.json()["id"] not in {row["id"] for row in listed.json()}

        # Control: the owner can still update a party of their own shop.
        if ids[0]:
            own_id = min(ids[0])
            updated = client.patch(
                f"{base}/{own_id}", json={"name": "Renamed"}, headers=_auth(world.owner_ids[0])
            )
            assert updated.status_code == 200
            assert updated.json()["name"] == "Renamed"

    check()
