"""Property test for the line math check (requirement 9.8).

``line_math`` passes if and only if ``abs(quantity * rate - discount - amount) <= 0.01`` for
every line, with a missing discount counted as zero. The boundary at exactly 0.01 passes and
0.02 fails.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.rules.checks import line_math
from app.schemas.extraction import ExtractionResult, LineItem

# Feature: munshi-app, Property 18: Line math tolerance
# **Validates: Requirements 9.8**

TOLERANCE = Decimal("0.01")
MILLI = Decimal("0.001")

quantities = st.integers(1, 10_000_000).map(lambda n: Decimal(n) / 1000)  # up to 3 places
rates = st.integers(0, 10_000_000).map(lambda n: Decimal(n) / 100)  # 2 places
discounts = st.none() | st.integers(0, 1_000_000).map(lambda n: Decimal(n) / 100)
# Offsets in thousandths of a rupee. -30..30 covers the 0.01 and 0.02 boundaries on both sides.
offsets = st.integers(-30, 30).map(lambda n: n * MILLI)


def _expected(q: Decimal, r: Decimal, d: Decimal | None) -> Decimal:
    return q * r - (d if d is not None else Decimal(0))


def _oracle(q: Decimal, r: Decimal, d: Decimal | None, amount: Decimal) -> bool:
    return abs(_expected(q, r, d) - amount) <= TOLERANCE


def _extraction(*lines: tuple[Decimal, Decimal, Decimal | None, Decimal]) -> ExtractionResult:
    return ExtractionResult(
        lines=[
            LineItem(quantity=q, rate=r, discount=d, amount=a) for q, r, d, a in lines
        ]
    )


@settings(max_examples=200, deadline=None)
@given(q=quantities, r=rates, d=discounts, offset=offsets)
def test_line_math_matches_tolerance_rule_near_the_boundary(q, r, d, offset) -> None:
    amount = _expected(q, r, d) + offset
    outcome = line_math(_extraction((q, r, d, amount)))
    assert outcome.check == "line_math"
    assert outcome.passed is _oracle(q, r, d, amount)
    if not outcome.passed:
        assert outcome.field == "lines[0].amount"
        assert outcome.reason_en and outcome.reason_hi


@settings(max_examples=100, deadline=None)
@given(
    q=quantities,
    r=rates,
    d=discounts,
    amount=st.integers(-100_000_000, 100_000_000).map(lambda n: Decimal(n) / 100),
)
def test_line_math_matches_tolerance_rule_for_arbitrary_amounts(q, r, d, amount) -> None:
    assert line_math(_extraction((q, r, d, amount))).passed is _oracle(q, r, d, amount)


@settings(max_examples=100, deadline=None)
@given(q=quantities, r=rates, d=discounts, sign=st.sampled_from([1, -1]))
def test_exactly_one_paisa_passes_and_two_paise_fail(q, r, d, sign) -> None:
    exact = _expected(q, r, d)
    assert line_math(_extraction((q, r, d, exact + sign * Decimal("0.01")))).passed
    assert not line_math(_extraction((q, r, d, exact + sign * Decimal("0.02")))).passed
    assert line_math(_extraction((q, r, d, exact))).passed


@settings(max_examples=100, deadline=None)
@given(
    lines=st.lists(st.tuples(quantities, rates, discounts, offsets), min_size=1, max_size=5)
)
def test_bill_passes_iff_every_line_passes(lines) -> None:
    built = [(q, r, d, _expected(q, r, d) + off) for q, r, d, off in lines]
    outcome = line_math(_extraction(*built))
    failing = [i for i, (q, r, d, a) in enumerate(built) if not _oracle(q, r, d, a)]
    assert outcome.passed is (not failing)
    if failing:
        # The first failing line is the one reported.
        assert outcome.field == f"lines[{failing[0]}].amount"


@pytest.mark.parametrize(
    ("quantity", "rate", "discount", "amount", "ok"),
    [
        ("10", "20.00", None, "200.00", True),
        ("10", "20.00", None, "200.01", True),  # exactly 0.01 above
        ("10", "20.00", None, "199.99", True),  # exactly 0.01 below
        ("10", "20.00", None, "200.02", False),  # exactly 0.02 above
        ("10", "20.00", None, "199.98", False),  # exactly 0.02 below
        ("10", "20.00", "5.00", "195.01", True),
        ("10", "20.00", "5.00", "195.02", False),
        ("2.500", "3.33", None, "8.33", True),  # 8.325 is 0.005 from 8.33
        ("2.500", "3.33", None, "8.34", False),  # 8.325 is 0.015 from 8.34
    ],
)
def test_line_math_boundary_examples(quantity, rate, discount, amount, ok) -> None:
    d = Decimal(discount) if discount is not None else None
    e = _extraction((Decimal(quantity), Decimal(rate), d, Decimal(amount)))
    assert line_math(e).passed is ok
