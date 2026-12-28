"""Unit tests for settings loading (requirements 1.1 to 1.4)."""

from __future__ import annotations

from datetime import date

import pytest

from app.config import ConfigurationError, Settings, load_settings

VALID_ENV = {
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
    "AI_API_KEY": "sk-test-key",
    "EXTRACTOR": "ai",
}


@pytest.fixture
def env(monkeypatch):
    """Start from an empty environment so a developer's real .env or shell never leaks in."""
    for name in list(VALID_ENV) + ["DEMO_TODAY", "AI_BASE_URL", "AI_TIMEOUT_SECONDS", "SEED_DEMO_PASSWORD"]:
        monkeypatch.delenv(name, raising=False)

    def apply(**values):
        merged = {**VALID_ENV, **values}
        for name, value in merged.items():
            if value is None:
                monkeypatch.delenv(name, raising=False)
            else:
                monkeypatch.setenv(name, value)

    return apply


def test_loads_all_settings_from_environment(env):
    env(DEMO_TODAY="2026-11-15", AI_BASE_URL="https://example.test/v1")
    s = load_settings(env_file=None)
    assert s.mysql_port == 3306
    assert s.jwt_expire_minutes == 720
    assert s.cors_origins == ["http://localhost:5173"]
    assert s.demo_today == date(2026, 11, 15)
    assert s.ai_provider == "bharatgen"
    assert s.ai_timeout_seconds == 60
    assert s.ai_base_url == "https://example.test/v1"


def test_reads_the_env_file(env, tmp_path):
    env(MYSQL_HOST=None)
    env_file = tmp_path / ".env"
    env_file.write_text("MYSQL_HOST=from-file\nMYSQL_ROOT_PASSWORD=ignored\n", encoding="utf-8")
    assert load_settings(env_file=env_file).mysql_host == "from-file"


def test_cors_origins_split_on_commas(env):
    env(CORS_ORIGINS="http://a.test, http://b.test")
    assert load_settings(env_file=None).cors_origins == ["http://a.test", "http://b.test"]


def test_missing_setting_is_named(env):
    env(MYSQL_HOST=None, JWT_SECRET=None)
    with pytest.raises(ConfigurationError) as info:
        load_settings(env_file=None)
    assert info.value.missing == ["MYSQL_HOST", "JWT_SECRET"]
    assert "MYSQL_HOST" in str(info.value) and "JWT_SECRET" in str(info.value)


def test_empty_required_setting_counts_as_missing(env):
    env(MYSQL_USER="")
    with pytest.raises(ConfigurationError) as info:
        load_settings(env_file=None)
    assert info.value.missing == ["MYSQL_USER"]


def test_invalid_value_is_named(env):
    env(MYSQL_PORT="not-a-number", EXTRACTOR="magic")
    with pytest.raises(ConfigurationError) as info:
        load_settings(env_file=None)
    assert set(info.value.invalid) == {"MYSQL_PORT", "EXTRACTOR"}


def test_api_key_required_when_extractor_is_ai(env):
    env(EXTRACTOR="ai", AI_API_KEY="")
    with pytest.raises(ConfigurationError) as info:
        load_settings(env_file=None)
    assert any(name.startswith("AI_API_KEY") for name in info.value.missing)


@pytest.mark.parametrize("extractor", ["ocr", "replay"])
@pytest.mark.parametrize("key", ["", None])
def test_api_key_may_be_empty_for_ocr_and_replay(env, extractor, key):
    env(EXTRACTOR=extractor, AI_API_KEY=key)
    s = load_settings(env_file=None)
    assert s.ai_api_key is None


def test_empty_demo_today_and_base_url_mean_not_set(env):
    env(DEMO_TODAY="", AI_BASE_URL="")
    s = load_settings(env_file=None)
    assert s.demo_today is None
    assert s.ai_base_url is None


def test_secrets_are_not_in_repr(env):
    env()
    text = repr(load_settings(env_file=None))
    assert "sk-test-key" not in text
    assert "secret" not in text.replace("jwt_secret", "")


def test_settings_class_is_the_loaded_type(env):
    env()
    assert isinstance(load_settings(env_file=None), Settings)
