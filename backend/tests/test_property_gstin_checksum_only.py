"""Property test for checksum-only GSTIN fixes (requirements 8.7, 8.8).

A GSTIN where the only candidate that passes the checksum is a swap the position
rule does not justify must never be changed automatically. ``propose_fix`` must
report ``checksum_only``, return the original text untouched, and keep the
suggestion in ``candidate``.
"""
from __future__ import annotations

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from app.rules.gstin import (
    CHARSET,
    DIGIT_ONLY_POSITIONS,
    LETTER_ONLY_POSITIONS,
    check_char,
    is_valid,
    propose_fix,
)

# Feature: munshi-app, Property 15: Checksum-only fixes are never auto-applied
# **Validates: Requirements 8.7, 8.8**

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
DIGITS = "0123456789"
ENTITY_CHARS = "123456789" + LETTERS
FLIP = {"O": "0", "0": "O", "I": "1", "1": "I"}
# Letter-only positions that hold a free letter (position 13 is always Z).
FREE_LETTER_POSITIONS = (2, 3, 4, 5, 6, 11)
FREE_DIGIT_POSITIONS = (0, 1, 7, 8, 9, 10)


@st.composite
def _prefix(draw) -> list[str]:
    """First 14 characters of a pattern-valid GSTIN, as a mutable list."""
    state = draw(st.text(DIGITS, min_size=2, max_size=2))
    pan_letters = draw(st.text(LETTERS, min_size=5, max_size=5))
    pan_digits = draw(st.text(DIGITS, min_size=4, max_size=4))
    pan_check = draw(st.sampled_from(LETTERS))
    entity = draw(st.sampled_from(ENTITY_CHARS))
    return list(state + pan_letters + pan_digits + pan_check + entity + "Z")


@st.composite
def _swap_at_entity(draw) -> str:
    """Valid GSTIN with a confusable entity character, flipped to the other glyph."""
    chars = draw(_prefix())
    chars[12] = draw(st.sampled_from("1IO"))
    check = check_char("".join(chars))
    chars[12] = FLIP[chars[12]]
    return "".join(chars) + check


@st.composite
def _swap_at_check_char(draw) -> str:
    """Valid GSTIN whose check character is 0/1/O/I, flipped to the other glyph."""
    chars = draw(_prefix())
    target = draw(st.sampled_from("01OI"))
    for entity in ENTITY_CHARS:
        chars[12] = entity
        if check_char("".join(chars)) == target:
            return "".join(chars) + FLIP[target]
    assume(False)  # the needed entity value would be 0, which the pattern forbids
    return ""


@st.composite
def _wrong_type_digit_position(draw) -> str:
    """Checksum holds only if a digit-only position carries the letter O or I.

    The text has the digit there, which the position rule accepts, so only the
    checksum points at the letter.
    """
    chars = draw(_prefix())
    pos = draw(st.sampled_from(FREE_DIGIT_POSITIONS))
    digit = draw(st.sampled_from("01"))
    chars[pos] = FLIP[digit]
    check = check_char("".join(chars))
    chars[pos] = digit
    return "".join(chars) + check


@st.composite
def _wrong_type_letter_position(draw) -> str:
    """Checksum holds only if a letter-only position carries the digit 0 or 1."""
    chars = draw(_prefix())
    pos = draw(st.sampled_from(FREE_LETTER_POSITIONS))
    letter = draw(st.sampled_from("OI"))
    chars[pos] = FLIP[letter]
    check = check_char("".join(chars))
    chars[pos] = letter
    return "".join(chars) + check


unjustified_swaps = st.one_of(
    _swap_at_entity(),
    _swap_at_check_char(),
    _wrong_type_digit_position(),
    _wrong_type_letter_position(),
)


def _typed_variant(g: str) -> str:
    """Independent restatement of the position rule, used only as an oracle."""
    out = []
    for i, ch in enumerate(g):
        if i in DIGIT_ONLY_POSITIONS and ch in "OI":
            ch = FLIP[ch]
        elif i in LETTER_ONLY_POSITIONS and ch in "01":
            ch = FLIP[ch]
        out.append(ch)
    return "".join(out)


@settings(max_examples=100, deadline=None)
@given(text=unjustified_swaps)
def test_property_15_checksum_only_fixes_are_never_auto_applied(text: str) -> None:
    # Feature: munshi-app, Property 15: Checksum-only fixes are never auto-applied
    assert len(text) == 15 and all(ch in CHARSET for ch in text)
    # The position rule cannot repair the text, and the text is not already valid.
    assume(not is_valid(text))
    assume(not is_valid(_typed_variant(text)))

    result = propose_fix(text)

    # Never a type fix, and never an applied change.
    assert result.status != "type_fixed"
    assert result.status == "checksum_only"
    applied = result.status == "type_fixed" and result.fixed != result.original
    assert not applied
    assert result.original == text
    assert result.fixed == text
    assert not is_valid(result.fixed)

    # The suggestion is kept apart from the text and passes only the checksum.
    assert result.candidate is not None
    assert result.candidate != text
    assert len(result.candidate) == 15
    assert check_char(result.candidate[:14]) == result.candidate[14]

    # Repeating the call keeps the text unchanged.
    again = propose_fix(result.fixed)
    assert again.fixed == text
    assert again.status == "checksum_only"
