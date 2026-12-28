"""Property test for settings loading.

Feature: munshi-app, Property 1: Missing settings are named
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.config import ConfigurationError, load_settings

# Every setting that has no default, as written in .env. AI_API_KEY is conditional
# (required only for EXTRACTOR=ai) and is covered by the unit tests in test_config.py.
REQUIRED_SETTINGS = {
    "APP_ENV": "development",
    "MYSQL_HOST": "mysql",
    "MYSQL_PORT": "3306",
    "MYSQL_DATABASE": "munshi",
    "MYSQL_USER": "munshi",
    "MYSQL_PASSWORD": "pw",
    "JWT_SECRET": "secret",
    "JWT_EXPIRE_MINUTES": "720",
    "CORS_ORIGINS": "http://localhost:5173",
    "AI_PROVIDER": "bharatgen",
    "AI_MODEL": "patram1.5-7B",
    "EXTRACTOR": "ai",
}
OPTIONAL_SETTINGS = ["AI_API_KEY", "DEMO_TODAY", "AI_BASE_URL", "AI_TIMEOUT_SECONDS", "SEED_DEMO_PASSWORD"]


@settings(max_examples=100, deadline=None)
@given(
    removed=st.sets(st.sampled_from(sorted(REQUIRED_SETTINGS)), min_size=1),
    remove_by=st.sampled_from(["unset", "empty"]),
)
def test_missing_settings_are_named(removed, remove_by):
    # Feature: munshi-app, Property 1: Missing settings are named
    # Validates: Requirements 1.2
    with pytest.MonkeyPatch.context() as mp:
        for name in OPTIONAL_SETTINGS:
            mp.delenv(name, raising=False)
        mp.setenv("AI_API_KEY", "sk-test-key")
        for name, value in REQUIRED_SETTINGS.items():
            if name not in removed:
                mp.setenv(name, value)
            elif remove_by == "unset":
                mp.delenv(name, raising=False)
            else:
                mp.setenv(name, "")

        with pytest.raises(ConfigurationError) as info:
            load_settings(env_file=None)

    error = info.value
    message = str(error)
    for name in removed:
        assert name in error.missing
        assert name in message
