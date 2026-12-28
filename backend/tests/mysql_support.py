"""Helpers for tests that need a real MySQL 8 server.

The server comes from the application settings (``MYSQL_HOST``, ``MYSQL_PORT`` and so
on, from the environment or ``backend/.env``). In the Docker Compose stack that is the
``mysql`` service, so ``docker compose exec backend pytest`` runs these tests.

The tests never touch the configured application database. Each one creates its own
throwaway database named ``<MYSQL_DATABASE>_t114_<random>`` and drops it afterwards.
Creating a database needs more rights than the application user has, so the helpers
connect as ``root`` with ``MYSQL_ROOT_PASSWORD`` when it is available and fall back to
the application user. If the server cannot be reached, or the account may not create a
database, the tests skip with a message that says what to fix.
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.exc import SQLAlchemyError

from app.config import ENV_FILE, ConfigurationError, Settings, load_settings
from app.db import database_url

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"

_HOW_TO_RUN = (
    "Start MySQL (docker compose up -d mysql), set the MYSQL_* settings in backend/.env "
    "(or run inside the backend container) and run the tests again."
)


@dataclass(frozen=True)
class MysqlServer:
    """A reachable MySQL server and the account the tests use to build databases."""

    settings: Settings  # application settings, with the account the tests use
    admin_engine: Engine  # connected to the server, not to one database


def _admin_password(settings: Settings) -> tuple[str, str]:
    """Return (user, password): root when its password is known, else the app user."""
    root_password = os.environ.get("MYSQL_ROOT_PASSWORD")
    if not root_password and ENV_FILE.exists():
        root_password = dotenv_values(ENV_FILE).get("MYSQL_ROOT_PASSWORD") or None
    if root_password:
        return "root", root_password
    return settings.mysql_user, settings.mysql_password


def find_server() -> MysqlServer:
    """Connect to the configured MySQL server, or skip the calling test with a reason."""
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        pytest.skip(f"MySQL settings are not available ({exc}). {_HOW_TO_RUN}")
    user, password = _admin_password(settings)
    settings = settings.model_copy(update={"mysql_user": user, "mysql_password": password})
    url = URL.create(
        "mysql+pymysql",
        username=user,
        password=password,
        host=settings.mysql_host,
        port=settings.mysql_port,
        query={"charset": "utf8mb4"},
    )
    engine = create_engine(url, connect_args={"connect_timeout": 5}, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            version = connection.execute(text("SELECT VERSION()")).scalar_one()
            probe = f"{settings.mysql_database}_t114_probe_{uuid.uuid4().hex[:8]}"
            connection.execute(text(f"CREATE DATABASE `{probe}`"))
            connection.execute(text(f"DROP DATABASE `{probe}`"))
    except SQLAlchemyError as exc:
        engine.dispose()
        reason = str(getattr(exc, "orig", exc)).splitlines()[0]
        pytest.skip(
            f"MySQL is not usable at {settings.mysql_host}:{settings.mysql_port} as '{user}' "
            f"({reason}). {_HOW_TO_RUN}"
        )
    if not str(version).startswith("8."):
        engine.dispose()
        pytest.skip(f"These tests need MySQL 8, but the server reports {version}.")
    return MysqlServer(settings=settings, admin_engine=engine)


@dataclass(frozen=True)
class TempDatabase:
    """A throwaway database and settings that point the application at it."""

    name: str
    settings: Settings
    engine: Engine


@contextmanager
def temp_database(server: MysqlServer) -> Iterator[TempDatabase]:
    """Create an empty database, yield it, and drop it afterwards."""
    name = f"{server.settings.mysql_database}_t114_{uuid.uuid4().hex[:8]}"
    with server.admin_engine.connect() as connection:
        connection.execute(
            text(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        )
    settings = server.settings.model_copy(update={"mysql_database": name})
    engine = create_engine(database_url(settings), pool_pre_ping=True)
    try:
        yield TempDatabase(name=name, settings=settings, engine=engine)
    finally:
        engine.dispose()
        with server.admin_engine.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS `{name}`"))


def upgrade_to_head(engine: Engine) -> None:
    """Run ``alembic upgrade head`` against ``engine`` and restore the logging setup.

    ``alembic/env.py`` calls ``logging.config.fileConfig``, which replaces the root
    handlers. That would hide log output from other tests, so the state is put back.
    """
    root = logging.getLogger()
    saved_handlers, saved_level = list(root.handlers), root.level
    config = Config(str(ALEMBIC_INI))
    try:
        with engine.connect() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            connection.commit()
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)
        for name in ("alembic", "sqlalchemy.engine"):
            logging.getLogger(name).disabled = False


def head_revision() -> str:
    """The revision id that ``alembic upgrade head`` ends at."""
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    return script.get_current_head()  # type: ignore[return-value]


def user_tables(engine: Engine) -> list[str]:
    """Application tables, without Alembic's bookkeeping table."""
    from sqlalchemy import inspect

    return sorted(t for t in inspect(engine).get_table_names() if t != "alembic_version")


def row_counts(engine: Engine) -> dict[str, int]:
    """Number of rows in every application table."""
    counts: dict[str, int] = {}
    with engine.connect() as connection:
        for table in user_tables(engine):
            counts[table] = connection.execute(text(f"SELECT COUNT(*) FROM `{table}`")).scalar_one()
    return counts


def schema_signature(engine: Engine) -> dict[str, Any]:
    """``SHOW CREATE TABLE`` for every table, with the auto-increment counter removed.

    Two databases with the same signature have the same tables, columns, types,
    indexes and constraints.
    """
    import re

    signature: dict[str, Any] = {}
    with engine.connect() as connection:
        for table in sorted(
            connection.execute(text("SHOW TABLES")).scalars().all()
        ):
            ddl = connection.execute(text(f"SHOW CREATE TABLE `{table}`")).one()[1]
            signature[table] = re.sub(r" AUTO_INCREMENT=\d+", "", ddl)
    return signature
