"""IMS suggestions for GSTR-2B records (requirements 16.1 to 16.3).

Munshi only suggests. The user acts on the GST portal and nothing is filed from here.
Values are lowercase to match ``matches.ims_suggestion``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from app.calc.matching import MatchResult

ACCEPT = "accept"
PENDING = "pending"
REJECT = "reject"

_FIELD_LABELS = {
    "bill_date": "date",
    "taxable_value": "taxable value",
    "igst": "IGST",
    "cgst": "CGST",
    "sgst": "SGST",
    "total": "total",
}


@dataclass(frozen=True)
class ImsSuggestion:
    suggestion: str  # accept, pending or reject
    reason: str


@dataclass(frozen=True)
class ImsItem:
    """The suggestion for one GSTR-2B entry. ``entry`` is the object from the match result."""

    entry: Any
    bucket: str
    suggestion: str
    reason: str


def _describe_diff(diff: Mapping[str, Mapping[str, str]] | None) -> str:
    if not diff:
        return "Your bill and the GSTR-2B record differ."
    parts = []
    for name, values in diff.items():
        label = _FIELD_LABELS.get(name, name)
        parts.append(f"{label}: books {values.get('books')}, GSTR-2B {values.get('gstr2b')}")
    return "Differs from your bill. " + "; ".join(parts) + "."


def suggest(bucket: str, diff: Mapping[str, Mapping[str, str]] | None = None) -> ImsSuggestion | None:
    """Suggestion for a bucket. ``in_books_only`` has no GSTR-2B record, so it returns ``None``."""
    if bucket == "matched":
        return ImsSuggestion(ACCEPT, "Matches your posted bill: same number, date and amounts.")
    if bucket == "mismatch":
        return ImsSuggestion(PENDING, _describe_diff(diff))
    if bucket == "in_2b_only":
        return ImsSuggestion(REJECT, "No posted bill in your books supports this record.")
    return None


def suggest_for_result(result: MatchResult) -> list[ImsItem]:
    """One suggestion per GSTR-2B entry in the result (matched, mismatch, in_2b_only)."""
    items: list[ImsItem] = []
    for pair in (*result.matched, *result.mismatch):
        s = suggest(pair.bucket, pair.diff)
        assert s is not None
        items.append(ImsItem(pair.entry, pair.bucket, s.suggestion, s.reason))
    for entry in result.in_2b_only:
        s = suggest("in_2b_only")
        assert s is not None
        items.append(ImsItem(entry, "in_2b_only", s.suggestion, s.reason))
    return items
