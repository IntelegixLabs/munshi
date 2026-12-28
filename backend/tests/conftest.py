"""Shared fixtures. Only the MySQL server fixture lives here; see ``mysql_support``."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from mysql_support import MysqlServer, find_server


@pytest.fixture(scope="session")
def server() -> Iterator[MysqlServer]:
    """The configured MySQL 8 server. A test that uses it skips if the server is unusable."""
    found = find_server()
    yield found
    found.admin_engine.dispose()
