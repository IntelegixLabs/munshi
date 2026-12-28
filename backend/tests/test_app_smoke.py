"""Smoke tests for the application wiring that need no database.

They check that the app imports with settings loaded, mounts the routes under
``/api/v1``, rejects bad tokens before any database access, and limits CORS to the
configured origins. Database behaviour (login, tenancy, audit) is tested with the
Phase 1 integration tests.
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

ENV = {
    "APP_ENV": "development",
    "MYSQL_HOST": "127.0.0.1",
    "MYSQL_PORT": "1",  # nothing listens here, so the database is unreachable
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


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from app import config, db

    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    db.get_sessionmaker.cache_clear()
    sys.modules.pop("app.main", None)
    main = importlib.import_module("app.main")
    with TestClient(main.app) as test_client:
        yield test_client
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    db.get_sessionmaker.cache_clear()
    sys.modules.pop("app.main", None)


def test_health_reports_unreachable_database(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "degraded", "database": False}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/v1/auth/me"),
        ("patch", "/api/v1/auth/me"),
        ("patch", "/api/v1/auth/me/language"),
        ("get", "/api/v1/parties"),
        ("post", "/api/v1/parties"),
        ("patch", "/api/v1/parties/1"),
    ],
)
def test_protected_routes_need_a_valid_token(client: TestClient, method: str, path: str) -> None:
    without = getattr(client, method)(path)
    garbage = getattr(client, method)(path, headers={"Authorization": "Bearer not-a-token"})
    assert without.status_code == 401
    assert garbage.status_code == 401


def test_cors_allows_only_listed_origins(client: TestClient) -> None:
    ask = {"Access-Control-Request-Method": "GET"}
    allowed = client.options("/api/v1/health", headers={"Origin": "http://localhost:5173", **ask})
    other = client.options("/api/v1/health", headers={"Origin": "http://evil.example", **ask})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "access-control-allow-origin" not in other.headers
