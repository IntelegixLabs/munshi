"""Request and answer of the voice assistant (requirement 23)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, StringConstraints


class AskIn(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    lang: Literal["en", "hi"] | None = None  # answer language; defaults to the question's script


class AskOut(BaseModel):
    intent: str | None  # null when the question is not supported
    answer_en: str
    answer_hi: str
    answer: str  # in the requested language
    lang: Literal["en", "hi"]
    data: dict[str, Any]  # the numbers the answer was built from (money as strings)
