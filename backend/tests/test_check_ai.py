"""Tests for ``scripts/check_ai.py`` with a fake provider client (task 3.9).

Requirements 27.1 (text request), 27.2 (sample bill image request), 27.3 (provider, model and
a clear error with a non-zero exit on failure) and 27.4 (the key is never printed). The
extraction prompt, image preparation and parsing that ``check_ai`` relies on are requirements
6.1 to 6.4, 6.8 and 6.9. No network is used.
"""

from __future__ import annotations

import io
import json
from typing import Any

import pytest
from PIL import Image

from app.config import ConfigurationError, Settings
from app.extractors.prompts import build_extraction_prompt
from app.extractors.provider_factory import ProviderCallError, RawModelOutput
from scripts import check_ai
from scripts.check_ai import EXIT_FAILED, EXIT_OK, SAMPLE_BILL, TEXT_PROMPT, run_check

KEY = "sk-check-ai-secret-0123456789"
BILL_REPLY = json.dumps(
    {"bill_type": "tax_invoice", "bill_number": "TI/26-27/0555", "total": "1486.80", "lines": []}
)


def make_settings(**overrides: Any) -> Settings:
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
        ai_provider="openai",
        ai_model="model-x",
        ai_api_key=KEY,
        extractor="ai",
    )
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


class FakeClient:
    """A ``ProviderClient`` that answers from a list. An exception in the list is raised."""

    provider = "openai"
    model = "model-x"

    def __init__(self, replies: list[Any]) -> None:
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []

    def complete_json(self, *, prompt, images, media_types, schema=None) -> RawModelOutput:
        self.calls.append({"prompt": prompt, "images": list(images), "media_types": list(media_types)})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return RawModelOutput(text=reply, provider=self.provider, model=self.model,
                              latency_ms=5, input_hash="h" * 64)


def run(client: FakeClient | None, settings: Settings | None = None, **kwargs: Any):
    out, err = io.StringIO(), io.StringIO()
    code = run_check(settings or make_settings(), client, stdout=out, stderr=err, **kwargs)
    return code, out.getvalue(), err.getvalue()


def ok_client() -> FakeClient:
    return FakeClient(['{"status": "ok", "message": "hello"}', BILL_REPLY])


# --------------------------------------------------------------------------- success


def test_success_sends_a_text_request_then_a_bill_image_request():
    client = ok_client()
    code, out, err = run(client)
    assert code == EXIT_OK and err == ""
    text_call, image_call = client.calls
    assert text_call["prompt"] == TEXT_PROMPT and text_call["images"] == []  # 27.1
    assert image_call["prompt"] == build_extraction_prompt()  # 27.2, requirements 6.1 to 6.4
    assert len(image_call["images"]) == 1 and image_call["media_types"] == ["image/png"]
    assert Image.open(io.BytesIO(image_call["images"][0])).format == "PNG"


def test_success_prints_provider_model_and_both_results():
    code, out, _ = run(ok_client())
    assert code == EXIT_OK
    assert "Provider: openai" in out and "Model: model-x" in out
    assert '"status": "ok"' in out  # the text result
    assert "TI/26-27/0555" in out  # the bill result
    assert "AI check passed." in out


def test_sample_bill_is_a_real_image_that_check_ai_sends():
    assert SAMPLE_BILL.exists() and SAMPLE_BILL.suffix == ".png"
    assert max(Image.open(SAMPLE_BILL).size) > 0


def test_non_json_text_reply_is_printed_as_is():
    client = FakeClient(["plain words, not json", BILL_REPLY])
    code, out, _ = run(client)
    assert code == EXIT_OK and "plain words, not json" in out


# --------------------------------------------------------------------------- failure


def test_text_request_failure_names_provider_model_and_reason_and_exits_non_zero():
    error = ProviderCallError("The AI provider timed out. Gave up after 3 attempts.",
                              attempts=3, retryable=True)
    client = FakeClient([error])
    code, out, err = run(client)
    assert code == EXIT_FAILED != 0
    assert "AI check FAILED" in err
    assert "Provider: openai" in err and "Model: model-x" in err
    assert "text request failed" in err and "timed out" in err
    assert len(client.calls) == 1  # the image request is not tried after a failure
    assert "AI check passed." not in out


def test_image_request_failure_is_reported_as_the_image_request():
    error = ProviderCallError("The AI provider rejected the API key.", attempts=1, retryable=False)
    code, out, err = run(FakeClient(['{"status": "ok"}', error]))
    assert code == EXIT_FAILED
    assert "image request failed" in err and "rejected the API key" in err
    assert "AI check passed." not in out


def test_reply_that_is_not_bill_data_fails_and_shows_the_reply():
    code, _, err = run(FakeClient(['{"status": "ok"}', "I cannot read this image."]))
    assert code == EXIT_FAILED
    assert "not with bill data" in err and "I cannot read this image." in err


def test_unexpected_error_still_ends_with_a_message_and_exit_1():
    code, _, err = run(FakeClient([RuntimeError("boom")]))
    assert code == EXIT_FAILED and "Unexpected error (RuntimeError): boom" in err


def test_missing_sample_bill_fails_clearly(tmp_path):
    code, _, err = run(ok_client(), image_path=tmp_path / "missing.png")
    assert code == EXIT_FAILED and "Cannot read the sample bill" in err


def test_unsupported_sample_bill_type_fails_clearly(tmp_path):
    path = tmp_path / "bill.bmp"
    path.write_bytes(b"BM")
    code, _, err = run(ok_client(), image_path=path)
    assert code == EXIT_FAILED and "Unsupported sample bill type" in err


def test_unreadable_sample_bill_image_fails_clearly(tmp_path):
    path = tmp_path / "bill.png"
    path.write_bytes(b"not a png")
    code, _, err = run(ok_client(), image_path=path)
    assert code == EXIT_FAILED and "image request failed" in err


def test_missing_api_key_is_reported_without_a_client():
    settings = make_settings(ai_api_key=None, extractor="replay")
    code, out, err = run(None, settings)
    assert code == EXIT_FAILED
    assert "AI_API_KEY" in err and "Provider: openai" in err and "Model: model-x" in err


def test_run_check_builds_the_client_from_settings_when_none_is_given(monkeypatch):
    client = ok_client()
    seen: list[Settings] = []

    def fake_build(settings: Settings) -> FakeClient:
        seen.append(settings)
        return client

    monkeypatch.setattr(check_ai, "build_client", fake_build)
    settings = make_settings()
    code, _, _ = run(None, settings)
    assert code == EXIT_OK and seen == [settings]


# ----------------------------------------------------------------- the key never printed


def test_key_is_not_printed_on_success_or_failure():
    code, out, err = run(ok_client())
    assert KEY not in out + err

    leaky = ProviderCallError(f"The provider said bad key {KEY}", attempts=1, retryable=False)
    code, out, err = run(FakeClient([leaky]))
    assert code == EXIT_FAILED and KEY not in out + err and "[REDACTED]" in err

    code, out, err = run(FakeClient([RuntimeError(f"Authorization: Bearer {KEY}")]))
    assert code == EXIT_FAILED and KEY not in out + err

    code, out, err = run(FakeClient(['{"status": "ok"}', f"model echoed {KEY}"]))
    assert code == EXIT_FAILED and KEY not in out + err


# ------------------------------------------------------------------------------ main()


def test_main_returns_1_when_settings_are_invalid(monkeypatch, capsys):
    def bad_settings():
        raise ConfigurationError(["AI_MODEL"], [])

    monkeypatch.setattr(check_ai, "get_settings", bad_settings)
    assert check_ai.main() == EXIT_FAILED
    assert "AI check FAILED" in capsys.readouterr().err


def test_main_runs_the_check_with_loaded_settings(monkeypatch):
    settings = make_settings()
    monkeypatch.setattr(check_ai, "get_settings", lambda: settings)
    monkeypatch.setattr(check_ai, "run_check", lambda s: 0 if s is settings else 1)
    assert check_ai.main() == EXIT_OK
