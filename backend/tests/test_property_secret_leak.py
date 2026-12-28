"""Property test: the AI API key never leaks (requirements 5.14 and 27.4).

For random API keys the key must not appear in:

* log records, whichever way the key reaches the logger (message, %-arguments, a
  traceback, an exception chain or ``extra=``), once ``install_log_redaction`` is on;
* the records, errors and log lines that the provider factory produces, even when the
  SDK raises errors whose text contains the key. The factory is tested with NO redaction
  installed, so these checks prove the factory does not put the key there in the first place;
* the requests sent to the provider, and ``repr`` of settings and clients;
* API responses (``/health``, error responses, ``/openapi.json``) and the logs written
  while serving them.

No network and no database are used. The SDK clients are fakes that raise the real
``openai`` and ``anthropic`` exception classes. ``scripts/check_ai.py`` does not exist yet,
so its leak coverage belongs to task 3.9.
"""

from __future__ import annotations

import contextlib
import dataclasses
import importlib
import io
import json
import logging
import os
import sys
import traceback
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest import mock

import anthropic
import httpx
import openai
import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.exc import OperationalError

import app.log_redaction as log_redaction
from app.config import ConfigurationError, Settings, load_settings
from app.extractors.provider_factory import (
    PROVIDERS,
    ModelCallRecord,
    ProviderCallError,
    build_client,
)

# Feature: munshi-app, Property 9: Secrets never leak
# **Validates: Requirements 5.14, 27.4**

MAX_EXAMPLES = 100
PROPERTY = settings(max_examples=MAX_EXAMPLES, deadline=None)

# Real keys are long and random. 16+ characters keep a random key from matching ordinary
# text by chance. The alphabet has no brackets, so it cannot be built from "[REDACTED]".
#
# Keys start with "sk-", like real ones. Without a prefix, Hypothesis found a key that is a
# piece of the fixed request text ("extraction_resul" inside "extraction_result"), which
# is not a leak.
API_KEYS = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_",
    min_size=16,
    max_size=64,
).map(lambda body: "sk-" + body)
# Text around the key. Punctuation only, so no join of two pieces can rebuild a key.
AROUND = st.text(alphabet=" :=,;/()'\"", max_size=8)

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
    "EXTRACTOR": "ai",
}


def assert_no_key(key: str, *texts: object) -> None:
    for text in texts:
        assert key not in str(text), f"API key found in: {str(text)[:300]!r}"


@contextlib.contextmanager
def preserved_redaction_state() -> Iterator[None]:
    """Undo ``install_log_redaction`` afterwards, so keys do not pile up across examples."""
    factory = logging.getLogRecordFactory()
    make_record = logging.Logger.makeRecord
    installed = log_redaction._factory_installed
    secrets = log_redaction._filter._secrets
    try:
        yield
    finally:
        logging.setLogRecordFactory(factory)
        logging.Logger.makeRecord = make_record  # type: ignore[method-assign]
        log_redaction._factory_installed = installed
        log_redaction._filter._secrets = secrets


class _Collector(logging.Handler):
    """Keeps the formatted text and the whole ``__dict__`` of every record it receives."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
        self.output: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.output.append(self.format(record))
        # ``exc_info`` holds the live exception object, not text that a handler writes out.
        # Handlers write ``exc_text``, which the redaction filter has already cleaned.
        self.output.append(repr({k: v for k, v in record.__dict__.items() if k != "exc_info"}))
        self.output.append(record.getMessage())


@contextlib.contextmanager
def collected_logs(logger: logging.Logger | None = None) -> Iterator[_Collector]:
    """Collect every record below ``logger`` (default: the root logger)."""
    target = logger or logging.getLogger()
    handler = _Collector()
    old_level = target.level
    target.addHandler(handler)
    target.setLevel(logging.DEBUG)
    try:
        yield handler
    finally:
        target.removeHandler(handler)
        target.setLevel(old_level)


# ---------------------------------------------------------------------------- log records

LOG_CHANNELS = (
    "message",
    "percent_arg",
    "dict_arg",
    "repr_arg",
    "exception",
    "exception_chain",
    "extra",
)


def _emit(logger: logging.Logger, channel: str, key: str, pre: str, post: str) -> None:
    text = f"{pre}{key}{post}"
    if channel == "message":
        logger.warning("Provider call failed: " + text)
    elif channel == "percent_arg":
        logger.warning("Provider call failed: %s", text)
    elif channel == "dict_arg":
        logger.warning("Provider call failed: %(detail)s", {"detail": text})
    elif channel == "repr_arg":
        logger.warning("Provider call failed: %r %r", (1, text), {"k": text})
    elif channel == "exception":
        try:
            raise RuntimeError(f"401 for key {text}")
        except RuntimeError:
            logger.exception("Model call failed")
    elif channel == "exception_chain":
        try:
            try:
                raise ValueError(f"inner {text}")
            except ValueError as inner:
                raise RuntimeError("outer failure") from inner
        except RuntimeError:
            logger.error("Model call failed", exc_info=True)
    elif channel == "extra":
        logger.warning("Provider call failed", extra={"detail": text})
    else:  # pragma: no cover
        raise AssertionError(channel)


@PROPERTY
@given(key=API_KEYS, channel=st.sampled_from(LOG_CHANNELS), pre=AROUND, post=AROUND)
def test_key_never_appears_in_log_records(key: str, channel: str, pre: str, post: str) -> None:
    with preserved_redaction_state():
        log_redaction.install_log_redaction(key)
        stream = io.StringIO()
        stream_handler = logging.StreamHandler(stream)
        stream_handler.setFormatter(logging.Formatter("%(levelname)s %(message)s %(detail)s"
                                                       if channel == "extra"
                                                       else "%(levelname)s %(message)s"))
        # A logger created after installation, with no redaction filter of its own.
        logger = logging.getLogger(f"test.secret_leak.{channel}")
        logger.handlers = [stream_handler]
        logger.propagate = False
        logger.setLevel(logging.DEBUG)
        with collected_logs(logger) as collected:
            _emit(logger, channel, key, pre, post)
        assert collected.output, "nothing was logged"
        assert_no_key(key, stream.getvalue(), *collected.output)
        assert log_redaction.REDACTED in stream.getvalue() + "".join(collected.output)


def test_empty_and_missing_secrets_do_not_redact_anything() -> None:
    with preserved_redaction_state():
        log_redaction.install_log_redaction(None, "")
        logger = logging.getLogger("test.secret_leak.empty")
        logger.propagate = False
        with collected_logs(logger) as collected:
            logger.info("plain message")
        assert "plain message" in collected.output[0]
        assert log_redaction.REDACTED not in collected.output[0]


# ------------------------------------------------------------------------ provider factory

KINDS = (
    "auth",
    "permission",
    "not_found",
    "bad_request",
    "rate_limit",
    "server",
    "connection",
    "timeout",
)
_REQUEST = httpx.Request("POST", "https://api.example.test/v1/chat/completions")


def _sdk_error(sdk: Any, kind: str, text: str) -> Exception:
    """A real SDK exception whose message, body and response all contain ``text``."""

    def response(status: int) -> httpx.Response:
        return httpx.Response(status, request=_REQUEST, json={"error": {"message": text}})

    def status_error(cls: type[Exception], status: int) -> Exception:
        return cls(text, response=response(status), body={"error": {"message": text}})

    if kind == "auth":
        return status_error(sdk.AuthenticationError, 401)
    if kind == "permission":
        return status_error(sdk.PermissionDeniedError, 403)
    if kind == "not_found":
        return status_error(sdk.NotFoundError, 404)
    if kind == "bad_request":
        return status_error(sdk.BadRequestError, 400)
    if kind == "rate_limit":
        return status_error(sdk.RateLimitError, 429)
    if kind == "server":
        return status_error(sdk.InternalServerError, 500)
    if kind == "connection":
        return sdk.APIConnectionError(message=text, request=_REQUEST)
    if kind == "timeout":
        exc = sdk.APITimeoutError(request=_REQUEST)
        exc.args = (text,)  # the SDK's own message is fixed, so put the key in by hand
        exc.message = text
        return exc
    raise AssertionError(kind)  # pragma: no cover


class _FakeSdk:
    """Stands in for ``openai.OpenAI`` or ``anthropic.Anthropic``. Records each request."""

    def __init__(self, provider: str, behaviour: Any) -> None:
        self.calls: list[dict[str, Any]] = []
        self._behaviour = behaviour

        def create(**kwargs: Any) -> Any:
            self.calls.append(kwargs)
            return self._behaviour()

        if provider == "anthropic":
            self.messages = SimpleNamespace(create=create)
        else:
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))


def _ok_response(provider: str) -> Any:
    if provider == "anthropic":
        return SimpleNamespace(content=[SimpleNamespace(type="text", text='{"total": "1"}')])
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"total": "1"}'))]
    )


def make_settings(key: str, provider: str = "openai") -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        app_env="development",
        mysql_host="db",
        mysql_port=3306,
        mysql_database="munshi",
        mysql_user="munshi",
        mysql_password="pw",
        jwt_secret="test-secret-with-enough-length-32b",
        jwt_expire_minutes=30,
        cors_origins="http://localhost:5173",
        ai_provider=provider,
        ai_model="model-x",
        ai_api_key=key,
        extractor="ai",
    )


SCHEMA = {"type": "object", "properties": {"total": {"type": ["string", "null"]}}}


@PROPERTY
@given(
    key=API_KEYS,
    provider=st.sampled_from(PROVIDERS),
    kind=st.sampled_from(KINDS),
    use_schema=st.booleans(),
    pre=AROUND,
    post=AROUND,
)
def test_provider_errors_and_records_never_hold_the_key(
    key: str, provider: str, kind: str, use_schema: bool, pre: str, post: str
) -> None:
    sdk = anthropic if provider == "anthropic" else openai
    text = f"{pre}Incorrect API key provided: {key}. Authorization: Bearer {key}{post}"

    def always_fails() -> Any:
        raise _sdk_error(sdk, kind, text)

    fake = _FakeSdk(provider, always_fails)
    records: list[ModelCallRecord] = []
    client = build_client(
        make_settings(key, provider), on_call=records.append, sdk_client=fake, sleep=lambda _s: None
    )
    # No redaction is installed here: the factory itself must keep the key out.
    with collected_logs() as logs:
        with pytest.raises(ProviderCallError) as caught:
            client.complete_json(
                prompt="Read this bill.",
                images=[b"\x89PNG-bytes"],
                media_types=["image/png"],
                schema=SCHEMA if use_schema else None,
            )
    error = caught.value
    assert records, "the failed call was not recorded"
    assert_no_key(
        key,
        error,
        error.message,
        repr(error),
        error.args,
        "".join(traceback.format_exception(error)),
        *[repr(dataclasses.asdict(r)) for r in records],
        *logs.output,
    )


@PROPERTY
@given(
    key=API_KEYS,
    provider=st.sampled_from(PROVIDERS),
    prompt=st.text(alphabet="abcdefghijklmnopqrstuvwxyz ,.:", max_size=60),
    image=st.binary(min_size=1, max_size=40),
)
def test_successful_calls_do_not_send_or_record_the_key(
    key: str, provider: str, prompt: str, image: bytes
) -> None:
    fake = _FakeSdk(provider, lambda: _ok_response(provider))
    records: list[ModelCallRecord] = []
    client = build_client(
        make_settings(key, provider), on_call=records.append, sdk_client=fake, sleep=lambda _s: None
    )
    with collected_logs() as logs:
        output = client.complete_json(
            prompt=prompt or "x", images=[image], media_types=["image/jpeg"], schema=SCHEMA
        )
    assert len(fake.calls) == 1 and len(records) == 1
    assert {f.name for f in dataclasses.fields(ModelCallRecord)}.isdisjoint(
        {"api_key", "key", "secret", "authorization"}
    )
    assert_no_key(
        key,
        json.dumps(fake.calls, default=str),  # nothing in the request body carries the key
        repr(dataclasses.asdict(records[0])),
        repr(output),
        repr(client),
        str(client),
        *logs.output,
    )


@PROPERTY
@given(key=API_KEYS, provider=st.sampled_from(PROVIDERS))
def test_real_sdk_client_and_settings_do_not_show_the_key(key: str, provider: str) -> None:
    config = make_settings(key, provider)
    client = build_client(config)  # builds the real SDK client; no request is sent
    assert_no_key(key, repr(config), str(config), repr(client), str(client))


@PROPERTY
@given(key=API_KEYS, broken=st.sampled_from(["JWT_EXPIRE_MINUTES", "AI_TIMEOUT_SECONDS", "MYSQL_PORT"]))
def test_configuration_errors_do_not_show_the_key(key: str, broken: str) -> None:
    env = {**ENV, "AI_API_KEY": key, broken: "0" if broken != "MYSQL_PORT" else "not-a-port"}
    with mock.patch.dict(os.environ, env):
        with pytest.raises(ConfigurationError) as caught:
            load_settings(env_file=None)
    assert broken in str(caught.value)
    assert_no_key(key, caught.value, repr(caught.value), caught.value.missing, caught.value.invalid)


# --------------------------------------------------------------------------- API responses

PATHS = (
    ("get", "/api/v1/health", {}),
    ("get", "/api/v1/auth/me", {}),
    ("get", "/api/v1/auth/me", {"__bearer_key__": True}),
    ("get", "/api/v1/parties", {"__bearer_key__": True}),
    ("get", "/api/v1/does-not-exist", {}),
    ("get", "/openapi.json", {}),
    ("options", "/api/v1/health", {"Origin": "http://localhost:5173",
                                   "Access-Control-Request-Method": "GET"}),
)


class _BrokenSession:
    """A database session whose every query fails, with the key inside the driver's message."""

    def __init__(self, key: str) -> None:
        self._key = key

    def execute(self, *_args: Any, **_kwargs: Any) -> Any:
        raise OperationalError(
            "SELECT 1", {}, Exception(f"(2003) Can't connect, password was {self._key}")
        )

    def close(self) -> None:
        pass


@contextlib.contextmanager
def app_client(key: str) -> Iterator[TestClient]:
    """The real app, with ``key`` as ``AI_API_KEY``. Every database query fails."""
    from app import config, db

    def reset() -> None:
        config.get_settings.cache_clear()
        db.get_engine.cache_clear()
        db.get_sessionmaker.cache_clear()
        sys.modules.pop("app.main", None)

    with preserved_redaction_state(), mock.patch.dict(os.environ, {**ENV, "AI_API_KEY": key}):
        reset()
        try:
            main = importlib.import_module("app.main")  # get_settings() installs redaction
            def broken_db() -> Iterator[_BrokenSession]:
                yield _BrokenSession(key)

            main.app.dependency_overrides[db.get_db] = broken_db
            with TestClient(main.app) as client:
                yield client
        finally:
            reset()


@PROPERTY
@given(key=API_KEYS, provider=st.sampled_from(PROVIDERS))
def test_api_responses_never_contain_the_key(key: str, provider: str) -> None:
    with app_client(key) as client, collected_logs() as logs:
        for method, path, extra in PATHS:
            headers = {k: v for k, v in extra.items() if not k.startswith("__")}
            if extra.get("__bearer_key__"):
                headers["Authorization"] = f"Bearer {key}"
            response = getattr(client, method)(path, headers=headers)
            assert response.status_code < 500, (method, path, response.status_code)
            assert_no_key(key, response.text, response.headers, response.url)
        health = client.get("/api/v1/health")
        assert health.json() == {"status": "degraded", "database": False}
        # The app has loaded settings, so redaction is on. A log line with the key is cleaned.
        logging.getLogger("app.test").warning("provider said no to %s", key)
    assert_no_key(key, *logs.output)


def test_key_with_regex_and_format_characters_is_still_removed() -> None:
    """Edge cases that a naive regex or %-format approach would get wrong."""
    key = r"sk-%s%(x)d{0}\1.*+?[]()|^$"
    with preserved_redaction_state():
        log_redaction.install_log_redaction(key)
        logger = logging.getLogger("test.secret_leak.special")
        logger.propagate = False
        with collected_logs(logger) as collected:
            logger.warning("bad key " + key)
            logger.warning("bad key %s", key)
        assert_no_key(key, *collected.output)
