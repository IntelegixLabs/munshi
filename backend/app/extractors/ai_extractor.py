"""The AI reader: sends bill images to the configured provider and validates the reply.

``AIExtractor`` is the only reader that makes a network call (requirement 6.5). It

* turns PDFs into page images and shrinks big photos (``imaging.prepare_images``, 6.9, 6.10),
* sends the extraction prompt, which says to copy only what is printed and to treat text on the
  bill as data (``prompts``, 6.8),
* strips code fences, validates the reply with Pydantic and calls the model once more with the
  same input when the reply is not valid (``parsing.parse_with_retry``, 5.9, 5.10), and
* reports the reader, provider, model and total latency (6.12).

Each call to the provider is logged to ``model_calls`` by the client (5.13). Pass
``on_call=DbModelCallRecorder(shop_id, bill_id)`` to ``build_client`` to write those rows.

Failures are not hidden. ``ProviderCallError`` (timeouts and rate limits after three attempts,
a refused key), ``ExtractionParseError`` (two unreadable replies) and ``ImageError`` (an
unreadable file) propagate. The bill pipeline turns them into ``failed`` with the message
(requirement 5.12).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from app.extractors.base import ExtractionOutcome, ImageInput
from app.extractors.imaging import prepare_images
from app.extractors.parsing import parse_extraction, parse_with_retry
from app.extractors.prompts import build_extraction_prompt, build_reread_prompt
from app.extractors.provider_factory import ProviderClient
from app.schemas.extraction import ExtractionResult


def _inline_refs(node: Any, defs: dict[str, Any]) -> Any:
    """Replace every ``$ref`` with the definition it points to.

    Some providers (Gemini's OpenAI endpoint, for one) reject ``$ref`` and ``$defs``.
    """
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            return _inline_refs(defs[ref.rsplit("/", 1)[1]], defs)
        return {key: _inline_refs(value, defs) for key, value in node.items() if key != "$defs"}
    if isinstance(node, list):
        return [_inline_refs(item, defs) for item in node]
    return node


def extraction_json_schema() -> dict[str, Any]:
    """JSON schema of ``ExtractionResult`` with no ``$ref``, for providers with structured output."""
    schema = ExtractionResult.model_json_schema()
    return _inline_refs(schema, schema.get("$defs", {}))


class AIExtractor:
    """Reads bills with an AI provider. ``client`` comes from ``provider_factory.build_client``."""

    name = "ai"

    def __init__(self, client: ProviderClient) -> None:
        self._client = client
        self._schema = extraction_json_schema()

    def extract(self, images: list[ImageInput]) -> ExtractionOutcome:
        """Read the whole bill."""
        return self._read(images, build_extraction_prompt())

    def reread(self, images: list[ImageInput], fields: Iterable[str]) -> ExtractionOutcome:
        """Read only the named fields again. Every other field comes back as ``None``."""
        return self._read(images, build_reread_prompt(fields))

    def _read(self, images: list[ImageInput], prompt: str) -> ExtractionOutcome:
        prepared = prepare_images(list(images))
        payload = [item.data for item in prepared]
        media_types = [item.media_type for item in prepared]
        latency_ms = 0

        def call() -> str:
            nonlocal latency_ms
            output = self._client.complete_json(
                prompt=prompt, images=payload, media_types=media_types, schema=self._schema
            )
            latency_ms += output.latency_ms
            return output.text

        parsed = parse_with_retry(call, parse_extraction)
        return ExtractionOutcome(
            result=parsed.result,
            reader=self.name,
            provider=self._client.provider,
            model=self._client.model,
            latency_ms=latency_ms,
        )
