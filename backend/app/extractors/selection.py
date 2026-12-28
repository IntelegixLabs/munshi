"""Pick the reader named by ``EXTRACTOR`` and record which reader made a bill (requirement 6).

* ``EXTRACTOR=ai``     -> ``AIExtractor`` on a client built by ``provider_factory.build_client``.
* ``EXTRACTOR=replay`` -> ``ReplayExtractor`` (no network, no API key).
* ``EXTRACTOR=ocr``    -> ``OcrExtractor`` from ``app.extractors.ocr_extractor`` once that module
  exists (Phase 8). Until then selecting it raises ``ExtractorUnavailableError``.

``record_reader`` copies ``reader``, ``provider`` and ``model`` from an outcome onto a bill
(requirement 6.12). OCR and replay leave provider and model empty, so the UI never shows them
as Patram output (requirement 6.14).
"""

from __future__ import annotations

from typing import Any

from app.config import Settings
from app.extractors.ai_extractor import AIExtractor
from app.extractors.base import ExtractionOutcome, Extractor
from app.extractors.provider_factory import ModelCallSink, ProviderClient, build_client
from app.extractors.replay_extractor import ReplayExtractor


class ExtractorUnavailableError(Exception):
    """The reader named by ``EXTRACTOR`` is not available in this build."""


def create_extractor(
    settings: Settings,
    *,
    on_call: ModelCallSink | None = None,
    client: ProviderClient | None = None,
) -> Extractor:
    """Build the reader for ``settings.extractor``.

    ``on_call`` receives a ``ModelCallRecord`` for every provider call. Pass
    ``DbModelCallRecorder(shop_id, bill_id)`` to write ``model_calls`` rows. ``client`` replaces
    the provider client (used by tests). ``ProviderConfigError`` is raised for ``ai`` when the
    provider settings cannot build a client.
    """
    choice = settings.extractor
    if choice == "ai":
        return AIExtractor(client if client is not None else build_client(settings, on_call=on_call))
    if choice == "replay":
        return ReplayExtractor()
    if choice == "ocr":
        try:
            from app.extractors.ocr_extractor import OcrExtractor
        except ModuleNotFoundError as exc:
            if exc.name != "app.extractors.ocr_extractor":
                raise
            raise ExtractorUnavailableError(
                "EXTRACTOR=ocr is not available yet. Use EXTRACTOR=ai or EXTRACTOR=replay."
            ) from None
        return OcrExtractor()
    raise ExtractorUnavailableError(f"Unknown EXTRACTOR {choice!r}. Use ai, ocr or replay.")


def record_reader(bill: Any, outcome: ExtractionOutcome) -> None:
    """Store the reader, provider and model that produced a bill (``bills.reader`` and friends)."""
    bill.reader = outcome.reader
    bill.provider = outcome.provider
    bill.model = outcome.model
