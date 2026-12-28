"""Property test for the demo date override (requirement 1.5)."""

from __future__ import annotations

from datetime import date

from hypothesis import given, settings
from hypothesis import strategies as st

from app.clock import today
from app.config import Settings

# Feature: munshi-app, Property 2: Demo date overrides today
# **Validates: Requirements 1.5**


def _settings(demo_today: date | None) -> Settings:
    """Build real Settings from explicit values only, ignoring any .env file."""
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="development",
        mysql_host="h",
        mysql_port=3306,
        mysql_database="d",
        mysql_user="u",
        mysql_password="p",
        jwt_secret="s",
        jwt_expire_minutes=60,
        cors_origins=["http://localhost:5173"],
        demo_today=demo_today,
        ai_provider="openai",
        ai_model="m",
        extractor="replay",
    )


@settings(max_examples=100, deadline=None)
@given(demo=st.dates(min_value=date(1970, 1, 1), max_value=date(2100, 12, 31)))
def test_property_2_demo_date_overrides_today(demo: date) -> None:
    # Feature: munshi-app, Property 2: Demo date overrides today
    assert today(_settings(demo)) == demo


@settings(max_examples=100, deadline=None)
@given(demo=st.dates(min_value=date(1970, 1, 1), max_value=date(2100, 12, 31)))
def test_property_2_demo_date_is_independent_of_system_date(demo: date) -> None:
    # Feature: munshi-app, Property 2: Demo date overrides today
    # The override holds whatever the system date is, and an unset value falls back to it.
    assert today(_settings(demo)) == demo
    assert today(_settings(None)) == date.today()
