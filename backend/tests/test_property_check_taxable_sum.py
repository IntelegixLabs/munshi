"""Property test for the taxable sum check (requirement 9.9)."""
from __future__ import annotations

from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from app.rules.checks import taxable_sum
from app.schemas.extraction import ExtractionResult, LineItem

# Feature: munshi-app, Property 19: Taxable sum
# **Validates: Requirements 9.9**

PAISA = Decimal("0.01")


def money(paise: int) -> Decimal:
    return Decimal(paise).scaleb(-2)


# Amounts in whole paise, so every value is a valid printed money amount.
_amount = st.integers(min_value=0, max_value=10_000_000).map(money)
_optional_amount = st.none() | _amount
_lines = st.lists(_amount, min_size=1, max_size=8)

# 0 means "taxable value matches"; any other value is a difference in paise.
_delta = st.one_of(
    st.just(0),
    st.integers(min_value=-50_000, max_value=50_000),
)


def _build(amounts, discount, charges, taxable) -> ExtractionResult:
    return ExtractionResult(
        lines=[LineItem(amount=a) for a in amounts],
        bill_discount=discount,
        other_charges=charges,
        taxable_value=taxable,
    )


@settings(max_examples=200, deadline=None)
@given(
    amounts=_lines,
    discount=_optional_amount,
    charges=_optional_amount,
    delta=_delta,
)
def test_taxable_sum_passes_iff_lines_less_discount_plus_charges_equal_taxable_value(
    amounts, discount, charges, delta
):
    expected = sum(amounts, Decimal("0")) - (discount or Decimal("0")) + (charges or Decimal("0"))
    taxable = expected + money(delta)
    outcome = taxable_sum(_build(amounts, discount, charges, taxable))

    assert outcome.check == "taxable_sum"
    if delta == 0:
        assert outcome.passed
        assert not outcome.skipped
        assert outcome.field is None and outcome.reason_en is None and outcome.reason_hi is None
    else:
        assert not outcome.passed
        assert outcome.field == "taxable_value"
        assert outcome.reason_en and outcome.reason_hi
        assert outcome.params["expected"] == expected.quantize(PAISA)
        assert outcome.params["actual"] == taxable.quantize(PAISA)


@settings(max_examples=100, deadline=None)
@given(
    amounts=st.lists(_optional_amount, min_size=1, max_size=8),
    taxable=_optional_amount,
)
def test_taxable_sum_fails_when_an_input_is_unreadable(amounts, taxable):
    if all(a is not None for a in amounts) and taxable is not None:
        return  # fully readable inputs are covered by the property above
    outcome = taxable_sum(_build(amounts, None, None, taxable))
    assert not outcome.passed
    assert outcome.message_key == "taxable_sum.unreadable"
    assert outcome.reason_en and outcome.reason_hi


def test_taxable_sum_fails_with_no_lines():
    outcome = taxable_sum(_build([], None, None, Decimal("100.00")))
    assert not outcome.passed and outcome.message_key == "taxable_sum.unreadable"
