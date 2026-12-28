"""Property test for the total math check (requirements 9.11, 9.12)."""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.rules.checks import total_math
from app.schemas.extraction import ExtractionResult

# Feature: munshi-app, Property 21: Total math and round-off limit
# **Validates: Requirements 9.11, 9.12**

REPLAY = Path(__file__).resolve().parents[1] / "seeds" / "sample_bills" / "replay"
ZERO = Decimal("0")
PAISA = Decimal("0.01")


def money(paise: int) -> Decimal:
    return Decimal(paise).scaleb(-2)


# Amounts in whole paise, so every value is a valid printed money amount.
_taxable = st.integers(min_value=0, max_value=10_000_000).map(money)
_tax = st.none() | st.integers(min_value=0, max_value=2_000_000).map(money)
# Round off from -2.50 to +2.50, which crosses the +/-1.00 limit on both sides.
_round_off = st.none() | st.integers(min_value=-250, max_value=250).map(money)
# 0 means "total matches"; any other value is a difference in paise.
_delta = st.one_of(st.just(0), st.integers(min_value=-50_000, max_value=50_000))


def _build(taxable, cgst, sgst, igst, round_off, total) -> ExtractionResult:
    return ExtractionResult(
        taxable_value=taxable, cgst=cgst, sgst=sgst, igst=igst, round_off=round_off, total=total
    )


def _load(name: str) -> ExtractionResult:
    return ExtractionResult.model_validate(json.loads((REPLAY / name).read_text(encoding="utf-8")))


@settings(max_examples=300, deadline=None)
@given(taxable=_taxable, cgst=_tax, sgst=_tax, igst=_tax, round_off=_round_off, delta=_delta)
# Round off exactly at the limit passes, one paisa beyond it fails.
@example(taxable=money(1_000_000), cgst=None, sgst=None, igst=None, round_off=money(100), delta=0)
@example(taxable=money(1_000_000), cgst=None, sgst=None, igst=None, round_off=money(-100), delta=0)
@example(taxable=money(1_000_000), cgst=None, sgst=None, igst=None, round_off=money(101), delta=0)
@example(taxable=money(1_000_000), cgst=None, sgst=None, igst=None, round_off=money(-101), delta=0)
# Sum wrong and round off too large: the sum is reported.
@example(taxable=money(1_000_000), cgst=None, sgst=None, igst=None, round_off=money(250), delta=500)
def test_total_math_passes_iff_sum_is_exact_and_round_off_within_one(
    taxable, cgst, sgst, igst, round_off, delta
):
    tax = sum((t for t in (cgst, sgst, igst) if t is not None), ZERO)
    ro = round_off if round_off is not None else ZERO
    exact_total = taxable + tax + ro
    total = exact_total + money(delta)
    outcome = total_math(_build(taxable, cgst, sgst, igst, round_off, total))

    assert outcome.check == "total_math"
    should_pass = delta == 0 and abs(ro) <= Decimal("1")
    assert outcome.passed == should_pass
    if should_pass:
        assert not outcome.skipped
        assert outcome.field is None and outcome.reason_en is None and outcome.reason_hi is None
    else:
        assert outcome.reason_en and outcome.reason_hi
        if delta != 0:
            assert outcome.field == "total"
            assert outcome.message_key == "total_math.mismatch"
            assert outcome.params["expected"] == exact_total.quantize(PAISA)
            assert outcome.params["actual"] == total.quantize(PAISA)
        else:
            assert outcome.field == "round_off"
            assert outcome.message_key == "total_math.round_off_too_large"


@settings(max_examples=100, deadline=None)
@given(
    taxable=st.none() | _taxable,
    total=st.none() | _taxable,
    round_off=_round_off,
)
def test_total_math_fails_when_taxable_value_or_total_is_unreadable(taxable, total, round_off):
    if taxable is not None and total is not None:
        return  # fully readable inputs are covered by the property above
    outcome = total_math(_build(taxable, None, None, None, round_off, total))
    assert not outcome.passed
    assert outcome.message_key == "total_math.unreadable"
    assert outcome.field == ("taxable_value" if taxable is None else "total")
    assert outcome.reason_en and outcome.reason_hi


def test_bill_0555_total_of_14771_passes():
    outcome = total_math(_load("bill_TI-26-27-0555.json"))
    assert outcome.passed and not outcome.skipped
    assert _load("bill_TI-26-27-0555.json").total == Decimal("14771.00")


def test_bill_0556_total_of_15271_fails_on_total():
    outcome = total_math(_load("bill_TI-26-27-0556.json"))
    assert not outcome.passed
    assert outcome.field == "total"
    assert outcome.params == {"expected": Decimal("14771.00"), "actual": Decimal("15271.00")}
    assert outcome.reason_en and outcome.reason_hi
