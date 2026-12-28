"""The Extractor interface shared by the AI, OCR and replay readers (Requirement 6)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from app.schemas.extraction import ExtractionResult

ExtractorName = Literal["ai", "ocr", "replay"]


@dataclass(frozen=True)
class ImageInput:
    """One uploaded image or PDF, as raw bytes."""

    data: bytes
    media_type: str  # "image/jpeg", "image/png" or "application/pdf"
    filename: str | None = None


class ExtractionOutcome(BaseModel):
    """A reader's result with the facts stored on the bill (Requirement 6.12)."""

    result: ExtractionResult
    reader: str
    provider: str | None = None
    model: str | None = None
    latency_ms: int = Field(ge=0)


@runtime_checkable
class Extractor(Protocol):
    name: ExtractorName

    def extract(self, images: list[ImageInput]) -> ExtractionOutcome:
        """Read a whole bill."""
        ...

    def reread(self, images: list[ImageInput], fields: list[str]) -> ExtractionOutcome:
        """Read only the named fields again. Other fields come back as ``None``."""
        ...
