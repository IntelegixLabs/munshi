"""Property test for GSTIN type fixes (requirements 8.5, 8.6, 8.9, 8.10)."""
from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from app.rules.gstin import (
    DIGIT_ONLY_POSITIONS,
    LETTER_ONLY_POSITIONS,
    check_char,
    is_valid,
    propose_fix,
)

# Feature: munshi-app, Property 14: GSTIN type-fix round trip
# **Validates: Requirements 8.5, 8.6, 8.9, 8.10**

# Positions that may be corrupted. Positions 12 and 14 accept both digits and
# letters, so they are never corrupted. Position 13 is always "Z".
_CORRUPTIBLE = sorted(DIGIT_ONLY_POSITIONS | LETTER_ONLY_POSITIONS - {13})

# Alphabets biased towards the confusable characters so that most generated
# GSTINs have something to corrupt.
_DIGITS = st.sampled_from("0123456789" + "01" * 6)
_LETTERS = st.sampled_from("ABCDEFGHIJKLMNOPQRSTUVWXYZ" + "OI" * 6)
_ENTITY = st.sampled_from("123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ" + "1OI" * 6)

# What a corrupted character looks like for each original character.
_TO_DIGIT_POSITION = {"0": "O", "1": "I"}  # digit-only position: 0 -> O, 1 -> I
_TO_LETTER_POSITION = {"O": "0", "I": "1"}  # letter-only position: O -> 0, I -> 1


@st.composite
def valid_gstins(draw: st.DrawFn) -> str:
    """A GSTIN that matches the pattern and has a correct check character."""
    chars = (
        [draw(_DIGITS) for _ in range(2)]
        + [draw(_LETTERS) for _ in range(5)]
        + [draw(_DIGITS) for _ in range(4)]
        + [draw(_LETTERS)]
        + [draw(_ENTITY), "Z"]
    )
    # Force at least one character that can be corrupted at a corruptible spot.
    pos = draw(st.sampled_from(_CORRUPTIBLE))
    if pos in DIGIT_ONLY_POSITIONS:
        chars[pos] = draw(st.sampled_from("01"))
    else:
        chars[pos] = draw(st.sampled_from("OI"))
    first14 = "".join(chars)
    return first14 + check_char(first14)


@st.composite
def corrupted_pairs(draw: st.DrawFn) -> tuple[str, str, list[int]]:
    """Return (valid GSTIN, corrupted GSTIN, corrupted positions)."""
    valid = draw(valid_gstins())
    swappable = [
        i
        for i in _CORRUPTIBLE
        if (i in DIGIT_ONLY_POSITIONS and valid[i] in _TO_DIGIT_POSITION)
        or (i in LETTER_ONLY_POSITIONS and valid[i] in _TO_LETTER_POSITION)
    ]
    # valid_gstins forces at least one swappable position.
    chosen = draw(
        st.lists(st.sampled_from(swappable), min_size=1, unique=True)
    )
    chars = list(valid)
    for i in chosen:
        table = _TO_DIGIT_POSITION if i in DIGIT_ONLY_POSITIONS else _TO_LETTER_POSITION
        chars[i] = table[valid[i]]
    return valid, "".join(chars), sorted(chosen)


@settings(max_examples=200, deadline=None)
@given(corrupted_pairs())
def test_type_fix_round_trip(pair: tuple[str, str, list[int]]) -> None:
    valid, corrupted, positions = pair
    assert is_valid(valid)
    assert corrupted != valid
    assert not is_valid(corrupted)

    result = propose_fix(corrupted)

    assert result.status == "type_fixed"
    assert result.original == corrupted
    assert result.fixed == valid
    assert is_valid(result.fixed)
    # Positions 12 and 14 are never touched.
    assert result.fixed[12] == corrupted[12]
    assert result.fixed[14] == corrupted[14]
    # The reason records every change (requirement 8.10).
    for i in positions:
        assert f"position {i + 1}: '{corrupted[i]}' read as '{valid[i]}'" in result.reason


def test_example_supplier_gstin_is_type_fixed() -> None:
    result = propose_fix("1OQLHFO3278C3ZJ")

    assert result.status == "type_fixed"
    assert result.original == "1OQLHFO3278C3ZJ"
    assert result.fixed == "10QLHFO3278C3ZJ"
    assert is_valid(result.fixed)
    assert "position 2: 'O' read as '0'" in result.reason
