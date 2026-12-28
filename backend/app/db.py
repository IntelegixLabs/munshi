"""Database layer: declarative base, engine and session.

The engine is built on first use, so importing this module (for example from Alembic
or from the models) needs no settings and opens no connection.
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import MetaData, create_engine
from sqlalchemy.engine import URL, Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import Settings, get_settings

# Stable constraint names, so migrations can drop or alter them on MySQL.
# Check constraints are named explicitly in the models (see app.models._common).
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def database_url(settings: Settings) -> URL:
    """Build the SQLAlchemy URL for MySQL through PyMySQL.

    ``URL.create`` escapes the user name and password, so special characters in
    ``MYSQL_PASSWORD`` are safe.
    """
    return URL.create(
        "mysql+pymysql",
        username=settings.mysql_user,
        password=settings.mysql_password,
        host=settings.mysql_host,
        port=settings.mysql_port,
        database=settings.mysql_database,
        query={"charset": "utf8mb4"},
    )


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Return the process-wide engine, creating it on first use."""
    return create_engine(
        database_url(get_settings()),
        pool_pre_ping=True,  # MySQL closes idle connections
        pool_recycle=1800,
    )


@lru_cache(maxsize=1)
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, closed afterwards.

    The caller commits. A request that raises leaves the session to roll back on close.
    """
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.close()
