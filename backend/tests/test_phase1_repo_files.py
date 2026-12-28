"""Phase 1 smoke tests for the repository files: compose, ``.gitignore``, ``.env.example``.

The compose file and ``.env.example`` live in ``backend/``, next to the Dockerfile. The tests
need no database. Inside the backend container only ``backend/`` is mounted, so the files in
the repository root (``.gitignore``, ``frontend/``) are not there and those tests skip with a
message. Run them from a checkout (``cd backend && pytest``) to include them.

Requirements: 1.7, 1.8, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6. The Vite dev server settings
(2.6 port, 2.7 proxy) are checked by ``frontend/src/test/viteConfig.test.js``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.config import Settings, load_settings

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent  # the repository root; not present inside the backend container


def _require(path: Path) -> Path:
    if not path.exists():
        pytest.skip(f"{path.name} is not available here (repository root: {ROOT}). Run from a checkout.")
    return path


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    return yaml.safe_load(_require(BACKEND / "docker-compose.yml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def env_example() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in _require(BACKEND / ".env.example").read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, separator, value = stripped.partition("=")
        assert separator == "=", f"not a KEY=VALUE line: {line!r}"
        values[key.strip()] = value.strip()
    return values


# --- docker-compose.yml (2.1 to 2.5) -----------------------------------------------------


def test_compose_defines_only_the_database_and_the_backend(compose: dict[str, Any]) -> None:
    assert set(compose["services"]) == {"mysql", "backend"}  # 2.1, and no frontend service


def test_database_service_is_mysql_8_with_a_named_volume_and_a_health_check(
    compose: dict[str, Any],
) -> None:
    mysql = compose["services"]["mysql"]
    assert re.fullmatch(r"mysql:8(\.\d+)*", mysql["image"]), mysql["image"]  # 2.2
    data_volumes = [v for v in mysql["volumes"] if v.endswith(":/var/lib/mysql")]
    assert len(data_volumes) == 1
    volume_name = data_volumes[0].split(":")[0]
    assert not volume_name.startswith((".", "/")), "the data volume must be a named volume"
    assert volume_name in compose["volumes"]
    check = mysql["healthcheck"]
    assert check["test"] and check["interval"] and check["retries"]


def test_backend_waits_for_a_healthy_database(compose: dict[str, Any]) -> None:
    depends_on = compose["services"]["backend"]["depends_on"]
    assert depends_on["mysql"]["condition"] == "service_healthy"  # 2.3


def test_backend_listens_on_8000_and_mounts_the_source_in_development(
    compose: dict[str, Any],
) -> None:
    backend = compose["services"]["backend"]
    assert "8000:8000" in [str(p) for p in backend["ports"]]  # 2.4
    assert ".:/app" in backend["volumes"]  # 2.5 (the compose file is in backend/, so "." is the source)
    dockerfile = _require(BACKEND / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"--host 0\.0\.0\.0 --port 8000", dockerfile)
    assert "EXPOSE 8000" in dockerfile
    # Neither the image nor the container command runs migrations or seeds (2.8).
    assert not re.search(r"alembic|seeds\.seed", re.sub(r"(?m)^\s*#.*$", "", dockerfile))


def test_backend_reads_the_backend_env_file_and_compose_holds_no_literal_secrets(
    compose: dict[str, Any],
) -> None:
    assert ".env" in compose["services"]["backend"]["env_file"]  # backend/.env, next to the compose file
    for name, value in compose["services"]["mysql"]["environment"].items():
        assert str(value).startswith("${"), f"{name} must come from .env, not be written here"


def test_compose_builds_the_backend_folder_and_keeps_the_project_name(compose: dict[str, Any]) -> None:
    build = compose["services"]["backend"]["build"]
    assert build["context"] == "." and build["dockerfile"] == "Dockerfile"
    _require(BACKEND / "Dockerfile")
    # Moving the file must not rename the named volumes, or the database would start empty.
    assert compose["name"] == "munshi_ai"


def test_settings_load_from_backend_dot_env_and_no_env_is_left_in_the_root() -> None:
    from app.config import ENV_FILE

    assert ENV_FILE == BACKEND / ".env"
    _require(ROOT / "frontend")  # skips inside the container, where the repository root is absent
    assert not (ROOT / ".env").exists()
    assert not (ROOT / "docker-compose.yml").exists()


def test_frontend_env_example_lists_the_vite_settings() -> None:
    path = _require(ROOT / "frontend" / ".env.example")
    names = {
        line.partition("=")[0].strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    assert {"VITE_APP_NAME", "VITE_API_URL"} <= names
    assert all(name.startswith("VITE_") for name in names), "only VITE_ names reach the browser"


def test_frontend_has_no_dockerfile_and_runs_with_npm_run_dev() -> None:
    frontend = ROOT / "frontend"
    _require(frontend / "package.json")
    assert not list(frontend.glob("Dockerfile*"))  # 2.6
    assert not list(frontend.glob("docker-compose*"))
    scripts = json.loads((frontend / "package.json").read_text(encoding="utf-8"))["scripts"]
    assert scripts["dev"].startswith("vite")


# --- .gitignore (1.8) --------------------------------------------------------------------


def test_gitignore_lists_the_env_file_but_not_the_example() -> None:
    lines = [
        line.strip()
        for line in _require(ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert ".env" in lines  # 1.8
    assert not {".env.example", "/.env.example", "*.example"} & set(lines)
    # The more specific rule must not hide the example file.
    if ".env.*" in lines:
        assert lines.index("!.env.example") > lines.index(".env.*")


# --- .env.example (1.7) ------------------------------------------------------------------

SECRET_NAMES = ("MYSQL_PASSWORD", "MYSQL_ROOT_PASSWORD", "JWT_SECRET", "SEED_DEMO_PASSWORD", "AI_API_KEY")
SETTING_NAMES_NOT_FROM_SETTINGS_CLASS = {"MYSQL_ROOT_PASSWORD"}  # used only by Compose


def test_env_example_lists_every_setting(env_example: dict[str, str]) -> None:
    wanted = {name.upper() for name in Settings.model_fields} | SETTING_NAMES_NOT_FROM_SETTINGS_CLASS
    assert wanted - set(env_example) == set()  # 1.7


def test_env_example_holds_placeholders_and_no_real_secret(env_example: dict[str, str]) -> None:
    for name in SECRET_NAMES:
        assert env_example[name] in {"", "change-me"}, f"{name} must be a placeholder"
    for name, value in env_example.items():
        assert not re.search(r"\bsk-[A-Za-z0-9_-]{16,}", value), f"{name} looks like an API key"
        assert not re.search(r"\bAIza[0-9A-Za-z_-]{20,}", value), f"{name} looks like an API key"


def test_env_example_loads_into_valid_settings_once_the_placeholders_are_filled(
    env_example: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in env_example:
        monkeypatch.delenv(name, raising=False)
    # The reader is "ai" in the example, which needs a key. "replay" does not (1.4).
    monkeypatch.setenv("EXTRACTOR", "replay")
    settings = load_settings(_require(BACKEND / ".env.example"))
    assert settings.mysql_port == 3306
    assert settings.cors_origins == ["http://localhost:5173"]
    assert settings.ai_api_key is None
    assert settings.jwt_expire_minutes > 0
