"""Turn model text into an ``ExtractionResult`` (Requirements 5.9, 5.10)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

from pydantic import ValidationError

from app.schemas.extraction import ExtractionResult

UNREADABLE_MESSAGE = "Reader returned unreadable data."

T = TypeVar("T")

_FENCE = re.compile(r"^\s*```[A-Za-z0-9_-]*[ \t]*\r?\n?(.*?)\r?\n?[ \t]*```\s*$", re.DOTALL)


class ExtractionParseError(ValueError):
    """The model text is not a valid ExtractionResult."""


def strip_code_fences(text: str) -> str:
    """Remove one surrounding Markdown code fence, with or without a language tag."""
    match = _FENCE.match(text)
    return (match.group(1) if match else text).strip()


def parse_extraction(text: str) -> ExtractionResult:
    """Strip code fences, parse the JSON and validate it. Raise ``ExtractionParseError``."""
    body = strip_code_fences(text)
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        # Some models add a sentence before or after the object. Keep only the outer braces.
        start, end = body.find("{"), body.rfind("}")
        if start == -1 or end <= start:
            raise ExtractionParseError("The reply is not JSON.") from None
        try:
            data = json.loads(body[start : end + 1])
        except json.JSONDecodeError:
            raise ExtractionParseError("The reply is not valid JSON.") from None
    if not isinstance(data, dict):
        raise ExtractionParseError("The reply must be one JSON object.")
    try:
        return ExtractionResult.model_validate(data)
    except ValidationError as exc:
        # Name the bad fields only. The error text would repeat the bill's own content.
        places = ", ".join(sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()}))
        raise ExtractionParseError(f"The reply does not match the bill shape at: {places}") from exc


@dataclass(frozen=True)
class ParsedReply(Generic[T]):
    result: T
    raw: str  # the text that parsed
    attempts: int  # 1 when the first reply parsed, 2 after the retry


def parse_with_retry(
    call: Callable[[], str],
    parse: Callable[[str], T] = parse_extraction,  # type: ignore[assignment]
) -> ParsedReply[T]:
    """Call the model, parse the reply, and call once more with the same input if parsing fails.

    ``call`` must send the same request each time and return the model text. Errors raised by
    ``call`` itself (timeouts, rate limits) are not caught here: the provider factory owns those
    retries. After the second failed parse this raises ``ExtractionParseError`` with
    ``UNREADABLE_MESSAGE``.
    """
    last_error: ExtractionParseError | None = None
    for attempt in (1, 2):
        raw = call()
        try:
            return ParsedReply(result=parse(raw), raw=raw, attempts=attempt)
        except ExtractionParseError as exc:
            last_error = exc
    raise ExtractionParseError(UNREADABLE_MESSAGE) from last_error
