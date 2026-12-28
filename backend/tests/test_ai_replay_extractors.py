"""Tests for AIExtractor, ReplayExtractor and extractor selection (task 7.4).

Requirements 5.9, 5.10, 5.12, 5.13, 6.5, 6.6, 6.7, 6.11, 6.12.
"""
from __future__ import annotations

import hashlib
import io
import json
import socket
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from app.config import Settings
from app.extractors import selection
from app.extractors.ai_extractor import AIExtractor, extraction_json_schema
from app.extractors.base import ExtractionOutcome, Extractor, ImageInput
from app.extractors.parsing import UNREADABLE_MESSAGE, ExtractionParseError
from app.extractors.prompts import build_extraction_prompt
from app.extractors.provider_factory import (
    ModelCallRecord,
    ProviderCallError,
    ProviderConfigError,
    RawModelOutput,
    build_client,
)
from app.extractors.replay_extractor import (
    MANIFEST_NAME,
    REPLAY_DIR,
    ReplayError,
    ReplayExtractor,
    ReplayNotFoundError,
    build_manifest,
    replay_name_for,
    restrict_to_fields,
)
from app.extractors.selection import ExtractorUnavailableError, create_extractor, record_reader
from app.schemas.extraction import ExtractionResult

SAMPLE_DIR = REPLAY_DIR.parent
MAIN = "bill_TI-26-27-0555"
FAULTY = "bill_TI-26-27-0556"
TYPO = "bill_TI-26-27-0555_gstin_typo"

VALID_REPLY = json.dumps(
    {
        "bill_type": "tax_invoice",
        "supplier_name": "Om Sai Provisions",
        "supplier_gstin": "10QLHFO3278C3ZJ",
        "bill_number": "TI/26-27/0555",
        "bill_date": "2026-10-03",
        "lines": [{"name": "Moong Dal", "quantity": "12", "rate": "118.00", "amount": "1416.00"}],
        "total": "14771.00",
    }
)


def png_bytes(width: int = 40, height: int = 20) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(out, format="PNG")
    return out.getvalue()


def sample_image(stem: str, filename: str | None = None) -> ImageInput:
    data = (SAMPLE_DIR / f"{stem}.png").read_bytes()
    return ImageInput(data, "image/png", filename if filename is not None else f"{stem}.png")


def make_settings(extractor: str = "ai", **overrides: Any) -> Settings:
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
        ai_api_key="sk-test-key",
        extractor=extractor,
    )
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


class FakeClient:
    """A ProviderClient that returns scripted texts and remembers every request."""

    provider = "openai"
    model = "model-x"

    def __init__(self, replies: list[str | Exception], latency_ms: int = 5) -> None:
        self._replies = list(replies)
        self._latency_ms = latency_ms
        self.requests: list[dict[str, Any]] = []

    def complete_json(self, *, prompt, images, media_types, schema=None) -> RawModelOutput:
        self.requests.append(
            {"prompt": prompt, "images": list(images), "media_types": list(media_types), "schema": schema}
        )
        reply = self._replies.pop(0) if len(self._replies) > 1 else self._replies[0]
        if isinstance(reply, Exception):
            raise reply
        return RawModelOutput(
            text=reply,
            provider=self.provider,
            model=self.model,
            latency_ms=self._latency_ms,
            input_hash="h",
        )


# ------------------------------------------------------------------------ AIExtractor


def test_ai_extract_returns_validated_result_and_reader_facts():
    client = FakeClient([VALID_REPLY], latency_ms=7)
    outcome = AIExtractor(client).extract([ImageInput(png_bytes(), "image/png", "a.png")])

    assert isinstance(outcome, ExtractionOutcome)
    assert outcome.reader == "ai"
    assert (outcome.provider, outcome.model) == ("openai", "model-x")
    assert outcome.latency_ms == 7
    assert outcome.result.bill_number == "TI/26-27/0555"
    assert outcome.result.total == Decimal("14771.00")
    assert outcome.result.lines[0].amount == Decimal("1416.00")
    assert isinstance(AIExtractor(client), Extractor)


def test_ai_sends_the_extraction_prompt_schema_and_media_type():
    client = FakeClient([VALID_REPLY])
    AIExtractor(client).extract([ImageInput(png_bytes(), "image/png", "a.png")])

    [request] = client.requests
    assert request["prompt"] == build_extraction_prompt()
    assert request["media_types"] == ["image/png"]
    assert request["schema"] == extraction_json_schema()
    assert "$ref" not in json.dumps(request["schema"])
    assert "total" in request["schema"]["properties"]


def test_ai_resizes_large_photos_and_turns_pdf_pages_into_images():
    import fitz

    client = FakeClient([VALID_REPLY])
    AIExtractor(client).extract([ImageInput(png_bytes(3000, 1000), "image/png", "big.png")])
    with Image.open(io.BytesIO(client.requests[0]["images"][0])) as sent:
        assert max(sent.size) == 2000

    document = fitz.open()
    document.new_page()
    document.new_page()
    pdf = document.tobytes()
    client = FakeClient([VALID_REPLY])
    AIExtractor(client).extract([ImageInput(pdf, "application/pdf", "bill.pdf")])
    assert client.requests[0]["media_types"] == ["image/png", "image/png"]


def test_ai_strips_code_fences():
    client = FakeClient([f"```json\n{VALID_REPLY}\n```"])
    outcome = AIExtractor(client).extract([ImageInput(png_bytes(), "image/png")])
    assert outcome.result.bill_number == "TI/26-27/0555"


def test_ai_retries_once_on_invalid_json_and_adds_up_latency():
    client = FakeClient(["not json at all", VALID_REPLY], latency_ms=4)
    outcome = AIExtractor(client).extract([ImageInput(png_bytes(), "image/png")])
    assert len(client.requests) == 2
    assert client.requests[0] == client.requests[1]
    assert outcome.latency_ms == 8


def test_ai_fails_after_second_invalid_reply_with_a_clear_message():
    client = FakeClient(["nope", '{"total": "abc"}'])
    with pytest.raises(ExtractionParseError, match=UNREADABLE_MESSAGE):
        AIExtractor(client).extract([ImageInput(png_bytes(), "image/png")])
    assert len(client.requests) == 2


def test_ai_provider_failure_propagates_with_its_safe_message():
    failure = ProviderCallError("The AI provider timed out.", attempts=3, retryable=True)
    with pytest.raises(ProviderCallError, match="timed out"):
        AIExtractor(FakeClient([failure])).extract([ImageInput(png_bytes(), "image/png")])


def test_ai_reread_asks_only_for_the_named_fields():
    client = FakeClient([json.dumps({"total": "14771.00"})])
    outcome = AIExtractor(client).reread([ImageInput(png_bytes(), "image/png")], ["total"])

    prompt = client.requests[0]["prompt"]
    assert "- total" in prompt and prompt != build_extraction_prompt()
    assert outcome.result.total == Decimal("14771.00")
    assert outcome.result.bill_number is None
    assert outcome.reader == "ai"


def test_ai_calls_are_logged_through_the_factory_client_and_never_include_the_key():
    """A real factory client around a fake SDK writes one record per call (requirement 5.13)."""
    reply = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=VALID_REPLY))])
    sdk = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: reply))
    )
    records: list[ModelCallRecord] = []
    settings = make_settings("ai")
    extractor = create_extractor(
        settings, client=build_client(settings, on_call=records.append, sdk_client=sdk)
    )
    outcome = extractor.extract([ImageInput(png_bytes(), "image/png")])

    assert outcome.result.total == Decimal("14771.00")
    [record] = records
    assert record.ok and record.raw_output == VALID_REPLY and record.model == "model-x"
    assert "sk-test-key" not in repr(record)


# ---------------------------------------------------------------------- ReplayExtractor


def saved(stem: str) -> ExtractionResult:
    return ExtractionResult.model_validate_json((REPLAY_DIR / f"{stem}.json").read_text("utf-8"))


@pytest.mark.parametrize("stem", [MAIN, FAULTY, TYPO])
def test_replay_returns_the_saved_result_by_file_name(stem):
    outcome = ReplayExtractor().extract([ImageInput(b"different bytes", "image/png", f"{stem}.png")])
    assert outcome.result == saved(stem)
    assert (outcome.reader, outcome.provider, outcome.model) == ("replay", None, None)
    assert outcome.latency_ms >= 0


def test_replay_known_values():
    main = ReplayExtractor().extract([sample_image(MAIN)]).result
    faulty = ReplayExtractor().extract([sample_image(FAULTY)]).result
    typo = ReplayExtractor().extract([sample_image(TYPO)]).result
    assert main.total == Decimal("14771.00") and main.bill_number == "TI/26-27/0555"
    assert faulty.total == Decimal("15271.00") and faulty.bill_number == "TI/26-27/0556"
    assert typo.supplier_gstin == "1OQLHFO3278C3ZJ"


def test_replay_matches_by_hash_when_the_name_is_unrelated():
    image = sample_image(FAULTY, filename="IMG_20261003_1.png")
    assert ReplayExtractor().extract([image]).result == saved(FAULTY)
    nameless = ImageInput(image.data, "image/png", None)
    assert ReplayExtractor().extract([nameless]).result == saved(FAULTY)


def test_replay_hash_wins_over_a_misleading_name():
    image = sample_image(FAULTY, filename=f"{MAIN}.png")
    assert ReplayExtractor().extract([image]).result == saved(FAULTY)


def test_replay_falls_back_to_the_name_when_bytes_differ_from_the_manifest():
    """PNG bytes differ between machines. The same name still finds the saved result."""
    other_machine_bytes = png_bytes(123, 45)
    assert hashlib.sha256(other_machine_bytes).hexdigest() not in json.loads(
        (REPLAY_DIR / MANIFEST_NAME).read_text("utf-8")
    )["files"]
    outcome = ReplayExtractor().extract([ImageInput(other_machine_bytes, "image/png", f"{MAIN}.png")])
    assert outcome.result == saved(MAIN)


def test_replay_without_a_manifest_still_matches_by_name(tmp_path):
    (tmp_path / "a.json").write_text(VALID_REPLY, encoding="utf-8")
    outcome = ReplayExtractor(tmp_path).extract([ImageInput(b"x", "image/png", "a.png")])
    assert outcome.result.bill_number == "TI/26-27/0555"


def test_replay_manifest_in_a_custom_folder(tmp_path):
    (tmp_path / "saved.json").write_text(VALID_REPLY, encoding="utf-8")
    data = b"some image bytes"
    digest = hashlib.sha256(data).hexdigest()
    (tmp_path / MANIFEST_NAME).write_text(
        json.dumps({"version": 1, "files": {digest.upper(): "saved.json"}}), encoding="utf-8"
    )
    outcome = ReplayExtractor(tmp_path).extract([ImageInput(data, "image/jpeg", "photo.jpg")])
    assert outcome.result.total == Decimal("14771.00")


def test_replay_unknown_file_is_a_clear_error():
    with pytest.raises(ReplayNotFoundError, match="no saved result"):
        ReplayExtractor().extract([ImageInput(b"x", "image/png", "some_other_bill.png")])
    with pytest.raises(ReplayNotFoundError):
        ReplayExtractor().extract([ImageInput(b"x", "image/png", None)])
    with pytest.raises(ReplayNotFoundError):
        ReplayExtractor().extract([])


def test_replay_never_reads_outside_its_folder(tmp_path):
    folder = tmp_path / "replay"
    folder.mkdir()
    (tmp_path / "secret.json").write_text(VALID_REPLY, encoding="utf-8")
    for name in ("../secret.png", "..\\secret.png", "/secret.png", "..", "."):
        with pytest.raises(ReplayNotFoundError):
            ReplayExtractor(folder).extract([ImageInput(b"x", "image/png", name)])


def test_replay_does_not_serve_the_manifest_as_a_result():
    with pytest.raises(ReplayNotFoundError):
        ReplayExtractor().extract([ImageInput(b"x", "image/png", "manifest.png")])


def test_replay_broken_saved_file_is_a_replay_error(tmp_path):
    (tmp_path / "bad.json").write_text('{"total": "abc"}', encoding="utf-8")
    with pytest.raises(ReplayError, match="bad.json"):
        ReplayExtractor(tmp_path).extract([ImageInput(b"x", "image/png", "bad.png")])
    (tmp_path / MANIFEST_NAME).write_text("not json", encoding="utf-8")
    with pytest.raises(ReplayError, match="manifest"):
        ReplayExtractor(tmp_path).extract([ImageInput(b"x", "image/png", "bad.png")])


def test_replay_makes_no_network_call(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("network used")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    extractor = ReplayExtractor()
    assert extractor.extract([sample_image(MAIN)]).result == saved(MAIN)
    assert extractor.reread([sample_image(MAIN)], ["total"]).result.total == Decimal("14771.00")


def test_replay_reread_keeps_only_the_named_fields():
    result = ReplayExtractor().reread([sample_image(FAULTY)], ["total", "lines[1].amount", "bogus"]).result
    full = saved(FAULTY)
    assert result.total == full.total
    assert result.bill_number is None and result.igst is None
    assert len(result.lines) == len(full.lines)
    assert result.lines[1].amount == full.lines[1].amount
    assert result.lines[1].name is None
    assert all(line.amount is None for i, line in enumerate(result.lines) if i != 1)


def test_restrict_to_fields_whole_lines_and_empty_selection():
    full = saved(MAIN)
    assert restrict_to_fields(full, ["lines"]).lines == full.lines
    assert restrict_to_fields(full, ["lines[0]"]).lines[0] == full.lines[0]
    assert restrict_to_fields(full, ["lines[0]"]).lines[1].name is None
    assert restrict_to_fields(full, []) == ExtractionResult()


def test_replay_name_for():
    assert replay_name_for("bill_TI-26-27-0555.png") == "bill_TI-26-27-0555.json"
    assert replay_name_for("C:\\scans\\x.JPG") == "x.json"
    assert replay_name_for("dir/x.y.png") == "x.y.json"
    assert replay_name_for("") is None and replay_name_for(None) is None


# ----------------------------------------------------- the manifest next to the images


def test_committed_manifest_matches_the_sample_images():
    manifest = json.loads((REPLAY_DIR / MANIFEST_NAME).read_text("utf-8"))
    images = sorted(SAMPLE_DIR.glob("*.png"))
    assert images
    assert manifest == build_manifest(images)
    for image in images:
        assert (REPLAY_DIR / f"{image.stem}.json").is_file()


def test_every_sample_image_is_found_by_its_bytes_alone():
    for image in SAMPLE_DIR.glob("*.png"):
        outcome = ReplayExtractor().extract([ImageInput(image.read_bytes(), "image/png", "upload")])
        assert outcome.result == saved(image.stem)


# ------------------------------------------------------------------------- selection


def test_selection_follows_the_extractor_setting():
    assert isinstance(create_extractor(make_settings("replay", ai_api_key=None)), ReplayExtractor)
    ai = create_extractor(make_settings("ai"))
    assert isinstance(ai, AIExtractor) and ai.name == "ai"
    assert create_extractor(make_settings("replay")).name == "replay"


def test_replay_selection_builds_no_provider_client(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("provider client built")

    monkeypatch.setattr(selection, "build_client", boom)
    assert isinstance(create_extractor(make_settings("replay", ai_api_key=None)), ReplayExtractor)


def test_ai_selection_with_unusable_provider_settings_is_a_config_error():
    settings = make_settings("ai")
    settings.ai_api_key = None
    with pytest.raises(ProviderConfigError, match="AI_API_KEY"):
        create_extractor(settings)


def test_ocr_selection_says_it_is_not_available_yet():
    with pytest.raises(ExtractorUnavailableError, match="EXTRACTOR=ocr"):
        create_extractor(make_settings("ocr", ai_api_key=None))


def test_record_reader_copies_reader_provider_and_model():
    bill = SimpleNamespace(reader=None, provider=None, model=None)
    ai = ExtractionOutcome(
        result=ExtractionResult(), reader="ai", provider="anthropic", model="m1", latency_ms=1
    )
    record_reader(bill, ai)
    assert (bill.reader, bill.provider, bill.model) == ("ai", "anthropic", "m1")

    replayed = ReplayExtractor().extract([sample_image(MAIN)])
    record_reader(bill, replayed)
    assert (bill.reader, bill.provider, bill.model) == ("replay", None, None)

