"""Property test for GSTIN validity (requirements 8.1, 8.2, 8.3, 8.4)."""

from __future__ import annotations

import re

from hypothesis import given, settings
from hypothesis import strategies as st

from app.rules import gstin

# Feature: munshi-app, Property 13: GSTIN validity matches the reference model
# **Validates: Requirements 8.1, 8.2, 8.3, 8.4**

# ---------------------------------------------------------------------------
# Independent reference model (deliberately not sharing code with the app).
# ---------------------------------------------------------------------------

_DIGITS = "0123456789"
_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_VALUE = {c: v for v, c in enumerate(_DIGITS + _UPPER)}
_SYMBOL = {v: c for c, v in _VALUE.items()}

_REF_RE = re.compile(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]")


def _ref_check(prefix14: str) -> str:
    """Mod-36 GSTIN checksum: weights 1,2,1,2,..., digit-sum in base 36."""
    total = 0
    for pos, ch in enumerate(prefix14):
        weight = 2 if pos % 2 else 1
        quotient, remainder = divmod(_VALUE[ch] * weight, 36)
        total += quotient + remainder
    return _SYMBOL[-total % 36]


def _ref_valid(text: str) -> bool:
    return _REF_RE.fullmatch(text) is not None and _ref_check(text[:14]) == text[14]


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

_letter = st.sampled_from(_UPPER)
_nonzero_alnum = st.sampled_from(_DIGITS[1:] + _UPPER)
_alnum = st.sampled_from(_DIGITS + _UPPER)


@st.composite
def _prefix14(draw: st.DrawFn) -> str:
    """A 14-character prefix that follows the GSTIN structure."""
    parts = [
        draw(st.text(_DIGITS, min_size=2, max_size=2)),
        draw(st.text(_UPPER, min_size=5, max_size=5)),
        draw(st.text(_DIGITS, min_size=4, max_size=4)),
        draw(_letter),
        draw(_nonzero_alnum),
        "Z",
    ]
    return "".join(parts)


_structured = _prefix14()

# Arbitrary text, biased towards the GSTIN alphabet and length so that near
# misses are common, plus full unicode (non-ASCII digits, newlines).
_near_alphabet = st.text(_DIGITS + _UPPER + "oi -\n", min_size=13, max_size=16)
_any_text = st.one_of(st.text(max_size=20), _near_alphabet)


@settings(max_examples=100, deadline=None)
@given(prefix=_structured)
def test_property_13_correct_check_char_is_valid(prefix: str) -> None:
    # Feature: munshi-app, Property 13: GSTIN validity matches the reference model
    expected = _ref_check(prefix)
    assert gstin.check_char(prefix) == expected
    assert gstin.is_valid(prefix + expected) is True
    assert _ref_valid(prefix + expected) is True


@settings(max_examples=100, deadline=None)
@given(prefix=_structured, other=_alnum)
def test_property_13_other_check_char_is_invalid(prefix: str, other: str) -> None:
    # Feature: munshi-app, Property 13: GSTIN validity matches the reference model
    candidate = prefix + other
    expected = other == _ref_check(prefix)
    assert gstin.is_valid(candidate) is expected
    assert _ref_valid(candidate) is expected


@settings(max_examples=100, deadline=None)
@given(
    prefix=_structured,
    index=st.integers(min_value=0, max_value=14),
    replacement=st.characters(),
)
def test_property_13_single_character_corruption_matches_reference(
    prefix: str, index: int, replacement: str
) -> None:
    # Feature: munshi-app, Property 13: GSTIN validity matches the reference model
    valid = prefix + _ref_check(prefix)
    mutated = valid[:index] + replacement + valid[index + 1 :]
    assert gstin.is_valid(mutated) == _ref_valid(mutated)


@settings(max_examples=100, deadline=None)
@given(text=_any_text)
def test_property_13_arbitrary_text_matches_reference(text: str) -> None:
    # Feature: munshi-app, Property 13: GSTIN validity matches the reference model
    assert gstin.is_valid(text) == _ref_valid(text)


@settings(max_examples=100, deadline=None)
@given(prefix=_structured, suffix=st.sampled_from(["\n", " ", "\u0661", "\uff11"]))
def test_property_13_trailing_or_unicode_noise_is_invalid(prefix: str, suffix: str) -> None:
    # Feature: munshi-app, Property 13: GSTIN validity matches the reference model
    full = prefix + _ref_check(prefix)
    assert gstin.is_valid(full + suffix) is False
    # Unicode digits in a digit-only position must not satisfy the pattern.
    swapped = "\u0661" + full[1:]
    assert gstin.is_valid(swapped) is False


def test_property_13_known_examples() -> None:
    # Feature: munshi-app, Property 13: GSTIN validity matches the reference model
    assert gstin.is_valid("27AAPFU0939F1ZV") is True
    assert gstin.is_valid("27AAPFU0939F1ZX") is False
    assert gstin.is_valid("") is False
    assert gstin.is_valid("27AAPFU0939F1Z") is False
