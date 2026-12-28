"""Unit tests for the clock (requirements 1.5, 1.6)."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from app import clock
from app.config import load_settings

BASE_ENV = {
    "APP_ENV": "development",
    "MYSQL_HOST": "h",
    "MYSQL_PORT": "3306",
    "MYSQL_DATABASE": "d",
    "MYSQL_USER": "u",
    "MYSQL_PASSWORD": "p",
    "JWT_SECRET": "s",
    "JWT_EXPIRE_MINUTES": "60",
    "CORS_ORIGINS": "http://localhost:5173",
    "AI_PROVIDER": "openai",
    "AI_MODEL": "m",
    "EXTRACTOR": "replay",
}


@pytest.fixture
def make_settings(monkeypatch):
    def build(demo_today):
        for name, value in BASE_ENV.items():
            monkeypatch.setenv(name, value)
        monkeypatch.delenv("AI_API_KEY", raising=False)
        if demo_today is None:
            monkeypatch.delenv("DEMO_TODAY", raising=False)
        else:
            monkeypatch.setenv("DEMO_TODAY", demo_today)
        return load_settings(env_file=None)

    return build


def test_today_returns_demo_today_when_set(make_settings):
    assert clock.today(make_settings("2026-11-15")) == date(2026, 11, 15)


def test_today_returns_system_date_when_demo_today_unset(make_settings):
    assert clock.today(make_settings(None)) == date.today()


def test_clock_is_the_only_source_of_todays_date():
    """No module under app/ except clock.py may read the system date itself."""
    pattern = re.compile(r"\b(?:date|datetime)\.(?:today|now|utcnow)\s*\(|\.today\s*\(\s*\)")
    app_dir = Path(clock.__file__).parent
    offenders = [
        str(path.relative_to(app_dir))
        for path in app_dir.rglob("*.py")
        if path.name != "clock.py" and pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []
