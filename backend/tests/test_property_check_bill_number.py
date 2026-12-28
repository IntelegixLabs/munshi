"""Property test for the bill number check (requirement 9.13)."""
from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from app.rules.checks import bill_number
from app.schemas.extraction import ExtractionResult

# Feature: munshi-app, Property 22: Bill number needs a digit
# **Validates: Requirements 9.13**

ASCII_DIGITS = "0123456789"

# Non-ASCII decimal digits (Devanagari, Arabic-Indic, fullwidth) must not count as digits.
_NON_ASCII_DIGITS = "०१२३४५६७८९٠١٢٣٤٥٦٧٨٩０１２３４５６７８９"

# Text with no ASCII digit: letters, punctuation, whitespace and non-ASCII digits.
_digit_free_char = st.one_of(
    st.characters(
        blacklist_characters=ASCII_DIGITS,
        blacklist_categories=("Cs",),
    ),
    st.sampled_from(list(_NON_ASCII_DIGITS)),
    st.sampled_from(list("/-. ABCXYZabc")),
)
_digit_free = st.text(alphabet=_digit_free_char, max_size=20)


def _check(number: str | None):
    return bill_number(ExtractionResult(bill_number=number))


@settings(max_examples=200, deadline=None)
@given(prefix=_digit_free, digit=st.sampled_from(list(ASCII_DIGITS)), suffix=_digit_free)
def test_bill_number_with_an_ascii_digit_passes(prefix, digit, suffix):
    outcome = _check(prefix + digit + suffix)

    assert outcome.check == "bill_number"
    assert outcome.passed
    assert not outcome.skipped
    assert outcome.field is None and outcome.reason_en is None and outcome.reason_hi is None


@settings(max_examples=200, deadline=None)
@given(number=_digit_free)
def test_bill_number_without_an_ascii_digit_fails(number):
    outcome = _check(number)

    assert outcome.check == "bill_number"
    assert not outcome.passed
    assert outcome.field == "bill_number"
    assert outcome.reason_en and outcome.reason_hi


@settings(max_examples=100, deadline=None)
@given(number=st.text(max_size=20))
def test_bill_number_passes_iff_present_and_contains_an_ascii_digit(number):
    outcome = _check(number)

    expected = any(ch in ASCII_DIGITS for ch in number)
    assert outcome.passed is expected
    if not expected:
        assert outcome.field == "bill_number"
        assert outcome.reason_en and outcome.reason_hi


def test_missing_bill_number_fails_with_bilingual_reason():
    outcome = _check(None)

    assert not outcome.passed
    assert outcome.field == "bill_number"
    assert outcome.reason_en and outcome.reason_hi
