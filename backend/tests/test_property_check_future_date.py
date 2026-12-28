"""Property test for the future date check (task 5.15).

Feature: munshi-app, Property 23: Future date check

**Validates: Requirements 9.14**

For any bill date and any "today", ``future_date`` fails exactly when ``bill_date > today``. A bill
dated today passes. A failure points at ``bill_date`` and carries both an English and a Hindi reason.
"""

from __future__ import annotations

from datetime import date, timedelta

from hypothesis import given, settings
from hypothesis import strategies as st

from app.rules.checks import future_date
from app.schemas.extraction import ExtractionResult

# Keep a margin so that ``today + offset`` never leaves the range of ``date``.
dates = st.dates(min_value=date(1990, 1, 1), max_value=date(2100, 12, 31))


def _bill(bill_date: date) -> ExtractionResult:
    return ExtractionResult(bill_date=bill_date)


def _has_devanagari(text: str) -> bool:
    return any("\u0900" <= ch <= "\u097f" for ch in text)


@settings(max_examples=200, deadline=None)
@given(today=dates, bill_date=dates)
def test_fails_iff_bill_date_is_after_today(today: date, bill_date: date) -> None:
    """Feature: munshi-app, Property 23: Future date check."""
    outcome = future_date(_bill(bill_date), today)

    assert outcome.check == "future_date"
    assert outcome.passed is (not bill_date > today)
    assert not outcome.skipped

    if bill_date > today:
        assert outcome.field == "bill_date"
        assert outcome.message_key == "future_date.after_today"
        assert outcome.reason_en and outcome.reason_hi
        assert _has_devanagari(outcome.reason_hi)
    else:
        assert outcome.field is None
        assert outcome.reason_en is None and outcome.reason_hi is None


@settings(max_examples=200, deadline=None)
@given(today=dates)
def test_bill_dated_today_passes(today: date) -> None:
    """Feature: munshi-app, Property 23: Future date check (boundary: bill_date == today)."""
    assert future_date(_bill(today), today).passed


@settings(max_examples=200, deadline=None)
@given(today=dates, days=st.integers(min_value=1, max_value=4000))
def test_one_or_more_days_after_today_fails(today: date, days: int) -> None:
    """Feature: munshi-app, Property 23: Future date check (bill_date > today)."""
    bill_date = today + timedelta(days=days)
    outcome = future_date(_bill(bill_date), today)
    assert not outcome.passed
    assert outcome.field == "bill_date"


@settings(max_examples=200, deadline=None)
@given(today=dates, days=st.integers(min_value=0, max_value=4000))
def test_today_or_earlier_passes(today: date, days: int) -> None:
    """Feature: munshi-app, Property 23: Future date check (bill_date <= today)."""
    bill_date = today - timedelta(days=days)
    assert future_date(_bill(bill_date), today).passed


@settings(max_examples=100, deadline=None)
@given(today=dates)
def test_missing_bill_date_fails_with_its_own_message(today: date) -> None:
    """Feature: munshi-app, Property 23: Future date check (the missing date is owned by this check)."""
    outcome = future_date(ExtractionResult(), today)
    assert not outcome.passed
    assert outcome.field == "bill_date"
    assert outcome.message_key == "future_date.missing"
