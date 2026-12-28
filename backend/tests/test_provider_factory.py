"""Unit tests for the provider factory with fake SDK clients (task 3.9).

Covers provider selection and default base URLs (requirements 5.1 to 5.4), structured output
or a JSON instruction (5.7, 5.8), one retry on invalid JSON (5.10), bounded retry on timeout
and rate limit and the failure message (5.11), and the ``model_calls`` fields (5.13).

Requirement 5.12 (the bill is set to ``failed`` with the message) belongs to the bill pipeline
(task 7.5). Here only the provider-level failure message is checked: ``ProviderCallError``
carries a safe message that the pipeline can store. No network is used.
"""

from __future__ import annotations

import dataclasses
import json
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import openai
import pytest

from app.config import Settings
from app.extractors import provider_factory as pf
from app.extractors.parsing import UNREADABLE_MESSAGE, ExtractionParseError, parse_with_retry
from app.extractors.prompts import build_extraction_prompt
from app.extractors.provider_factory import (
    DEFAULT_BASE_URLS,
    MAX_ATTEMPTS,
    PROVIDERS,
    AnthropicClient,
    DbModelCallRecorder,
    ModelCallRecord,
    OpenAICompatibleClient,
    ProviderCallError,
    ProviderConfigError,
    build_client,
    compute_input_hash,
    resolve_base_url,
)

REQUEST = httpx.Request("POST", "https://api.example.test/v1/chat/completions")
KEY = "test-key-0123456789abcdef"
SCHEMA = {"type": "object", "properties": {"total": {"type": ["string", "null"]}}}
GOOD_REPLY = json.dumps({"bill_number": "TI/26-27/0555", "total": "1486.80", "lines": []})
PNG = b"\x89PNG-fake-bytes"
OPENAI_LIKE = [p for p in PROVIDERS if p != "anthropic"]


def make_settings(provider: str = "openai", **overrides: Any) -> Settings:
    values: dict[str, Any] = dict(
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
        ai_api_key=KEY,
        extractor="ai",
    )
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


class FakeSdk:
    """Stands in for ``openai.OpenAI`` or ``anthropic.Anthropic``.

    ``script`` is a list of replies. A reply that is an exception is raised, a string is
    returned as the model text, and the last item repeats when the list runs out.
    """

    def __init__(self, provider: str, script: list[Any]) -> None:
        self.calls: list[dict[str, Any]] = []
        self._script = list(script)
        self._provider = provider

        def create(**kwargs: Any) -> Any:
            self.calls.append(kwargs)
            item = self._script.pop(0) if len(self._script) > 1 else self._script[0]
            if isinstance(item, Exception):
                raise item
            return self._response(item)

        if provider == "anthropic":
            self.messages = SimpleNamespace(create=create)
        else:
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))

    def _response(self, text: str) -> Any:
        if self._provider == "anthropic":
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


def status_error(cls: type[Exception], status: int) -> Exception:
    response = httpx.Response(status, request=REQUEST, json={"error": {"message": "x"}})
    return cls("provider text", response=response, body=None)


def timeout_error(provider: str) -> Exception:
    sdk = anthropic if provider == "anthropic" else openai
    return sdk.APITimeoutError(request=REQUEST)


def rate_limit_error(provider: str) -> Exception:
    sdk = anthropic if provider == "anthropic" else openai
    return status_error(sdk.RateLimitError, 429)


def client_for(provider: str, script: list[Any], sleeps: list[float] | None = None):
    fake = FakeSdk(provider, script)
    records: list[ModelCallRecord] = []
    waits = sleeps if sleeps is not None else []
    client = build_client(
        make_settings(provider), on_call=records.append, sdk_client=fake, sleep=waits.append
    )
    return client, fake, records, waits


def complete(client: Any, schema: dict[str, Any] | None = None) -> Any:
    return client.complete_json(
        prompt="Read this bill.", images=[PNG], media_types=["image/png"], schema=schema
    )


# ------------------------------------------------------------------ provider selection


@pytest.mark.parametrize("provider", PROVIDERS)
def test_provider_selects_sdk_client_class(provider):
    client = build_client(make_settings(provider))
    expected = AnthropicClient if provider == "anthropic" else OpenAICompatibleClient
    assert type(client) is expected
    assert client.provider == provider and client.model == "model-x"
    sdk_type = anthropic.Anthropic if provider == "anthropic" else openai.OpenAI
    assert isinstance(client._client, sdk_type)


def test_unknown_provider_is_a_config_error():
    bad = SimpleNamespace(ai_provider="nope", ai_model="m", ai_api_key=KEY, ai_base_url=None,
                          ai_timeout_seconds=60)
    with pytest.raises(ProviderConfigError, match="Unknown AI_PROVIDER"):
        build_client(bad)  # type: ignore[arg-type]
    with pytest.raises(ProviderConfigError):
        resolve_base_url("nope", None)


def test_missing_api_key_is_a_config_error_naming_the_setting():
    settings = make_settings("openai", ai_api_key=None, extractor="replay")
    with pytest.raises(ProviderConfigError, match="AI_API_KEY"):
        build_client(settings)


def test_providers_are_the_five_required():
    assert set(PROVIDERS) == {"bharatgen", "openai", "gemini", "huggingface", "anthropic"}


# ---------------------------------------------------------------------- base URLs


@pytest.fixture
def no_sdk_env(monkeypatch):
    # AI_BASE_URL is also cleared: inside the container it comes from .env and would
    # replace the provider default that these tests check.
    for name in ("OPENAI_BASE_URL", "ANTHROPIC_BASE_URL", "AI_BASE_URL"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize(
    "provider, expected",
    [
        ("bharatgen", "https://api-fnvaqy8u.bharatgen.com/v1"),
        ("openai", "https://api.openai.com/v1"),
        ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai"),
        ("huggingface", "https://router.huggingface.co/v1"),
        ("anthropic", "https://api.anthropic.com"),
    ],
)
def test_default_base_url_reaches_the_sdk_client(provider, expected, no_sdk_env):
    client = build_client(make_settings(provider))
    assert str(client._client.base_url).rstrip("/") == expected


@pytest.mark.parametrize("provider", PROVIDERS)
def test_ai_base_url_overrides_the_default(provider, no_sdk_env):
    client = build_client(make_settings(provider, ai_base_url="https://proxy.example.test/v9"))
    assert str(client._client.base_url).rstrip("/") == "https://proxy.example.test/v9"


def test_resolve_base_url_rules():
    assert resolve_base_url("gemini", None) == DEFAULT_BASE_URLS["gemini"]
    assert resolve_base_url("gemini", "  ") == DEFAULT_BASE_URLS["gemini"]
    assert resolve_base_url("openai", None) is None  # SDK default
    assert resolve_base_url("huggingface", " https://x.test/v1 ") == "https://x.test/v1"


def test_sdk_client_gets_timeout_and_no_sdk_retries(no_sdk_env):
    client = build_client(make_settings("openai", ai_timeout_seconds=17))
    assert client._client.timeout == 17.0
    assert client._client.max_retries == 0  # the factory owns the retry policy


# ------------------------------------------------------------- request shape (fake clients)


@pytest.mark.parametrize("provider", OPENAI_LIKE)
def test_openai_sdk_providers_send_chat_completions_with_images(provider):
    client, fake, _, _ = client_for(provider, [GOOD_REPLY])
    output = complete(client, SCHEMA)
    assert output.text == GOOD_REPLY and output.provider == provider and output.model == "model-x"
    [call] = fake.calls
    assert call["model"] == "model-x"
    parts = call["messages"][0]["content"]
    assert parts[0]["type"] == "text"
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")


@pytest.mark.parametrize("provider", ["openai", "gemini"])
def test_json_schema_providers_use_structured_output(provider):
    client, fake, _, _ = client_for(provider, [GOOD_REPLY])
    complete(client, SCHEMA)
    assert fake.calls[0]["response_format"]["type"] == "json_schema"
    assert fake.calls[0]["response_format"]["json_schema"]["schema"] == SCHEMA


@pytest.mark.parametrize("provider", ["bharatgen", "huggingface"])
def test_other_openai_providers_get_a_json_instruction_in_the_prompt(provider):
    client, fake, _, _ = client_for(provider, [GOOD_REPLY])
    complete(client, SCHEMA)
    call = fake.calls[0]
    assert "response_format" not in call
    assert "JSON" in call["messages"][0]["content"][0]["text"]


def test_anthropic_uses_images_max_tokens_and_a_forced_tool():
    client, fake, _, _ = client_for("anthropic", [GOOD_REPLY])
    complete(client, SCHEMA)
    call = fake.calls[0]
    assert call["max_tokens"] > 0
    blocks = call["messages"][0]["content"]
    assert blocks[0]["type"] == "image" and blocks[0]["source"]["media_type"] == "image/png"
    assert call["tool_choice"]["type"] == "tool"
    assert call["tools"][0]["input_schema"] == SCHEMA


def test_anthropic_tool_use_reply_becomes_json_text():
    tool_reply = SimpleNamespace(content=[SimpleNamespace(type="tool_use", input={"total": "5"})])
    fake = SimpleNamespace(messages=SimpleNamespace(create=lambda **_: tool_reply))
    client = build_client(make_settings("anthropic"), sdk_client=fake, sleep=lambda _s: None)
    assert json.loads(complete(client, SCHEMA).text) == {"total": "5"}


def test_openai_falls_back_to_prompt_json_when_response_format_is_refused():
    refused = status_error(openai.BadRequestError, 400)
    client, fake, records, _ = client_for("openai", [refused, GOOD_REPLY])
    assert complete(client, SCHEMA).text == GOOD_REPLY
    assert "response_format" in fake.calls[0] and "response_format" not in fake.calls[1]
    assert [r.ok for r in records] == [False, True]


# ------------------------------------------------------------- retry on invalid JSON (once)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_invalid_json_is_retried_once_then_succeeds(provider):
    client, fake, records, _ = client_for(provider, ["this is not json", GOOD_REPLY])
    parsed = parse_with_retry(lambda: complete(client, SCHEMA).text)
    assert parsed.attempts == 2
    assert parsed.result.bill_number == "TI/26-27/0555"
    assert len(fake.calls) == 2 and len(records) == 2


def test_invalid_json_is_retried_only_once_then_fails_with_a_message():
    client, fake, _, _ = client_for("openai", ["not json at all"])
    with pytest.raises(ExtractionParseError, match=UNREADABLE_MESSAGE):
        parse_with_retry(lambda: complete(client, SCHEMA).text)
    assert len(fake.calls) == 2  # the original call and one retry


# ----------------------------------------------------- retry on timeout / rate limit (bounded)


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("make_error", [timeout_error, rate_limit_error])
def test_timeout_and_rate_limit_are_retried_with_backoff_then_succeed(provider, make_error):
    script = [make_error(provider), make_error(provider), GOOD_REPLY]
    client, fake, records, sleeps = client_for(provider, script)
    assert complete(client).text == GOOD_REPLY
    assert len(fake.calls) == 3
    assert sleeps == [1.0, 2.0]  # exponential backoff between attempts
    assert [r.ok for r in records] == [False, False, True]


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
@pytest.mark.parametrize("make_error", [timeout_error, rate_limit_error])
def test_retries_are_bounded_at_three_attempts(provider, make_error):
    client, fake, records, sleeps = client_for(provider, [make_error(provider)])
    with pytest.raises(ProviderCallError) as caught:
        complete(client)
    assert MAX_ATTEMPTS == 3 and len(fake.calls) == 3
    assert len(sleeps) == 2  # no wait after the last attempt
    assert caught.value.attempts == 3 and caught.value.retryable is True
    assert len(records) == 3 and not any(r.ok for r in records)


@pytest.mark.parametrize(
    "cls, status",
    [(openai.AuthenticationError, 401), (openai.NotFoundError, 404),
     (openai.InternalServerError, 500)],
)
def test_other_errors_are_not_retried(cls, status):
    client, fake, _, sleeps = client_for("openai", [status_error(cls, status)])
    with pytest.raises(ProviderCallError) as caught:
        complete(client)
    assert len(fake.calls) == 1 and sleeps == []
    assert caught.value.attempts == 1 and caught.value.retryable is False


# --------------------------------------------------------------------- failure message


def test_failure_message_is_clear_and_leaks_nothing():
    client, _, _, _ = client_for("openai", [timeout_error("openai")])
    with pytest.raises(ProviderCallError) as caught:
        complete(client)
    message = caught.value.message
    assert "timed out" in message and "3 attempts" in message
    assert str(caught.value) == message and KEY not in message


def test_authentication_failure_message_points_at_the_settings():
    client, _, _, _ = client_for("openai", [status_error(openai.AuthenticationError, 401)])
    with pytest.raises(ProviderCallError) as caught:
        complete(client)
    assert "AI_API_KEY" in caught.value.message
    assert "provider text" not in caught.value.message  # the provider's own text is not echoed


def test_empty_answer_is_a_failure_without_retry():
    client, fake, records, _ = client_for("openai", [""])
    with pytest.raises(ProviderCallError, match="empty answer"):
        complete(client)
    assert len(fake.calls) == 1 and records[0].ok is False


# --------------------------------------------------------------------- model_calls fields


@pytest.mark.parametrize("provider", PROVIDERS)
def test_model_call_record_has_hash_output_latency_and_model(provider):
    client, _, records, _ = client_for(provider, [GOOD_REPLY])
    output = complete(client, SCHEMA)
    [record] = records
    expected_hash = compute_input_hash("Read this bill.", [PNG], SCHEMA)
    assert record.input_hash == expected_hash == output.input_hash
    assert len(record.input_hash) == 64
    assert record.raw_output == GOOD_REPLY
    assert isinstance(record.latency_ms, int) and record.latency_ms >= 0
    assert record.provider == provider and record.model == "model-x" and record.ok is True


def test_model_call_record_has_no_key_field_and_failed_calls_have_no_output():
    names = {f.name for f in dataclasses.fields(ModelCallRecord)}
    assert names == {"provider", "model", "input_hash", "raw_output", "latency_ms", "ok"}
    client, _, records, _ = client_for("openai", [status_error(openai.NotFoundError, 404)])
    with pytest.raises(ProviderCallError):
        complete(client)
    assert records[0].raw_output is None and records[0].ok is False
    assert KEY not in repr(records)


def test_input_hash_depends_on_prompt_images_and_schema():
    base = compute_input_hash("p", [b"a"], None)
    assert base == compute_input_hash("p", [b"a"], None)
    assert len({base, compute_input_hash("q", [b"a"], None), compute_input_hash("p", [b"b"], None),
                compute_input_hash("p", [b"a"], SCHEMA), compute_input_hash("p", [b"a", b"b"])}) == 5


def test_db_recorder_writes_a_model_calls_row(monkeypatch):
    added: list[Any] = []

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def add(self, row):
            added.append(row)

        def commit(self):
            added.append("committed")

    import app.db as db

    monkeypatch.setattr(db, "get_sessionmaker", lambda: (lambda: FakeSession()))
    record = ModelCallRecord("openai", "m", "h" * 64, "raw", 12, True)
    DbModelCallRecorder(shop_id=7, bill_id=9)(record)
    row = added[0]
    assert (row.shop_id, row.bill_id, row.provider, row.model) == (7, 9, "openai", "m")
    assert (row.input_hash, row.raw_output, row.latency_ms, row.ok) == ("h" * 64, "raw", 12, True)
    assert added[1] == "committed"


def test_db_recorder_failure_does_not_break_extraction(monkeypatch):
    import app.db as db

    def boom():
        raise RuntimeError("database down")

    monkeypatch.setattr(db, "get_sessionmaker", boom)
    DbModelCallRecorder(shop_id=1)(ModelCallRecord("openai", "m", "h" * 64, None, 1, False))


def test_extraction_prompt_is_what_check_ai_style_callers_send():
    client, fake, _, _ = client_for("bharatgen", [GOOD_REPLY])
    client.complete_json(prompt=build_extraction_prompt(), images=[PNG], media_types=["image/png"])
    sent = fake.calls[0]["messages"][0]["content"][0]["text"]
    assert build_extraction_prompt() in sent and pf.JSON_ONLY_INSTRUCTION in sent
