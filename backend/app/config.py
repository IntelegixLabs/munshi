"""Application settings, loaded from ``backend/.env`` through pydantic-settings.

Environment variables win over the file, so Docker Compose (which passes ``backend/.env``
as ``env_file``) and a local run both work.

Startup fails with ``ConfigurationError`` when a required setting is missing. The
error names each setting the way it is written in ``.env`` (for example
``MYSQL_HOST``). ``AI_API_KEY`` is required only when ``EXTRACTOR=ai``.
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic_core import PydanticCustomError
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.log_redaction import install_log_redaction

# backend/app/config.py -> the backend folder holds the .env file (backend/.env).
# Inside the Docker image this file is not copied (see .dockerignore), which is fine: Compose
# passes the same values as environment variables. In development Compose mounts backend/
# over /app, so the file is also found there.
ENV_FILE = Path(__file__).resolve().parents[1] / ".env"

_AI_KEY_ERROR_TYPE = "ai_api_key_required"


class ConfigurationError(Exception):
    """Raised at startup when settings are missing or invalid.

    ``missing`` lists the names of absent settings as written in ``.env``.
    ``invalid`` maps the name of each setting that has a bad value to the reason.
    """

    def __init__(self, missing: list[str], invalid: dict[str, str]) -> None:
        self.missing = missing
        self.invalid = invalid
        parts: list[str] = []
        if missing:
            parts.append("Missing required settings: " + ", ".join(missing))
        if invalid:
            parts.append(
                "Invalid settings: "
                + "; ".join(f"{name} ({reason})" for name, reason in invalid.items())
            )
        super().__init__(". ".join(parts) + ". Check the backend .env file (see backend/.env.example).")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",  # .env also holds MYSQL_ROOT_PASSWORD, used only by Compose
        env_ignore_empty=True,  # "DEMO_TODAY=" or "AI_BASE_URL=" means "not set"
    )

    app_env: str
    mysql_host: str
    mysql_port: int
    mysql_database: str
    mysql_user: str
    mysql_password: str = Field(repr=False)

    jwt_secret: str = Field(repr=False)
    jwt_expire_minutes: int = Field(gt=0)
    # Comma-separated in .env; NoDecode stops pydantic-settings from expecting JSON.
    cors_origins: Annotated[list[str], NoDecode]

    demo_today: date | None = None
    seed_demo_password: str | None = Field(default=None, repr=False)

    ai_provider: Literal["bharatgen", "openai", "gemini", "anthropic", "huggingface"]
    ai_model: str
    ai_api_key: str | None = Field(default=None, repr=False)
    ai_base_url: str | None = None
    ai_timeout_seconds: int = Field(default=60, gt=0)

    extractor: Literal["ai", "ocr", "replay"]

    # Private bill files (a named volume in Compose) and the size limit per uploaded file.
    upload_dir: Path = Path("/data/uploads")
    max_upload_mb: int = Field(default=10, gt=0)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @field_validator("ai_api_key", "ai_base_url", mode="after")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode="after")
    def key_required_for_ai(self) -> "Settings":
        """AI_API_KEY is required for EXTRACTOR=ai and may be empty for ocr or replay."""
        if self.extractor == "ai" and not self.ai_api_key:
            raise PydanticCustomError(
                _AI_KEY_ERROR_TYPE, "AI_API_KEY is required when EXTRACTOR=ai"
            )
        return self


def _to_configuration_error(exc: ValidationError) -> ConfigurationError:
    missing: list[str] = []
    invalid: dict[str, str] = {}
    for err in exc.errors():
        if err["type"] == _AI_KEY_ERROR_TYPE:
            missing.append("AI_API_KEY (required when EXTRACTOR=ai)")
            continue
        name = str(err["loc"][0]).upper() if err["loc"] else "SETTINGS"
        if err["type"] == "missing":
            missing.append(name)
        else:
            invalid[name] = err["msg"]
    return ConfigurationError(missing, invalid)


def load_settings(env_file: str | Path | None = ENV_FILE) -> Settings:
    """Build Settings from the environment and ``env_file``.

    Pass ``env_file=None`` to read the process environment only.
    Raises ConfigurationError that names every missing or invalid setting.
    """
    try:
        return Settings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as exc:
        raise _to_configuration_error(exc) from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings, loading them on first use.

    Also installs log redaction for the AI API key, so no log record can carry it.
    """
    settings = load_settings()
    install_log_redaction(settings.ai_api_key)
    return settings
