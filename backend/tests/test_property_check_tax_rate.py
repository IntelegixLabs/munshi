"""Property test for the tax rate check (requirement 9.10)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from fractions import Fraction

from hypothesis import assume, example, given, settings
from hypothesis import strategies as st

from app.rules.checks import TAX_RATE_TOLERANCE, tax_rate
from app.rules.gst_rates import GstRateRow
from app.schemas.extraction import ExtractionResult, LineItem

# Feature: munshi-app, Property 20: Tax rate tolerance per group
# **Validates: Requirements 9.10**

RATES = [0, 3, 5, 12, 18, 28]
TOLERANCE_PAISE = 5  # ₹0.05 per rate group


def money(paise: int) -> Decimal:
    return Decimal(paise).scaleb(-2)


def _bill(lines, taxable, tax_paise, split) -> ExtractionResult:
    """Build a bill whose printed tax is ``tax_paise``, split across the tax fields as drawn."""
    tax = money(max(tax_paise, 0))
    if split == "igst":
        parts = {"igst": tax}
    else:
        half = (tax / 2).quantize(Decimal("0.01"))
        parts = {"cgst": half, "sgst": tax - half}
    return ExtractionResult(lines=lines, taxable_value=taxable, **parts)


_split = st.sampled_from(["igst", "cgst_sgst"])


# ---- exact boundaries, one to four rate groups, whole-rupee amounts -----------------------


@st.composite
def _exact_bill(draw):
    """Lines in 1..4 distinct rate groups, whole-rupee amounts, no bill discount.

    With whole-rupee amounts and whole-percent rates the expected tax is a whole number of paise,
    so a printed tax that differs by exactly 5 paise per group sits exactly on the boundary.
    """
    rates = draw(st.lists(st.sampled_from(RATES), min_size=1, max_size=4, unique=True))
    lines, expected_paise = [], 0
    for rate in rates:
        for rupees in draw(st.lists(st.integers(min_value=0, max_value=200_000), min_size=1, max_size=3)):
            lines.append(LineItem(amount=money(rupees * 100), gst_rate=Decimal(rate)))
            expected_paise += rupees * rate  # rupees*100 paise * rate / 100
    n_groups = len(rates)
    limit = TOLERANCE_PAISE * n_groups
    delta = draw(
        st.one_of(
            st.integers(min_value=-limit - 3, max_value=limit + 3),
            st.sampled_from([-limit - 1, -limit, -limit + 1, 0, limit - 1, limit, limit + 1]),
        )
    )
    return lines, expected_paise, n_groups, delta


@settings(max_examples=300, deadline=None)
@given(bill=_exact_bill(), split=_split)
@example(bill=([LineItem(amount=Decimal("100.00"), gst_rate=Decimal(5))], 500, 1, 5), split="igst")
@example(bill=([LineItem(amount=Decimal("100.00"), gst_rate=Decimal(5))], 500, 1, 6), split="igst")
@example(bill=([LineItem(amount=Decimal("100.00"), gst_rate=Decimal(5))], 500, 1, -5), split="cgst_sgst")
@example(bill=([LineItem(amount=Decimal("100.00"), gst_rate=Decimal(5))], 500, 1, -6), split="cgst_sgst")
def test_tax_rate_tolerance_is_five_paise_per_group(bill, split):
    lines, expected_paise, n_groups, delta = bill
    taxable = sum((line.amount for line in lines), Decimal("0"))
    actual_paise = expected_paise + delta
    assume(actual_paise >= 0)

    outcome = tax_rate(_bill(lines, taxable, actual_paise, split))

    assert outcome.check == "tax_rate"
    if abs(delta) <= TOLERANCE_PAISE * n_groups:
        assert outcome.passed and not outcome.skipped
        assert outcome.field is None and outcome.reason_en is None and outcome.reason_hi is None
    else:
        assert not outcome.passed
        assert outcome.message_key == "tax_rate.mismatch"
        assert outcome.field in {"igst", "cgst", "sgst"}
        assert outcome.reason_en and outcome.reason_hi
        assert outcome.params["expected"] == money(expected_paise)
        assert outcome.params["actual"] == money(actual_paise)


# ---- any amounts, a bill discount spread across groups ------------------------------------


def _reference_expected_tax(group_amounts: dict[int, int], taxable_paise: int) -> Fraction:
    """Expected tax in rupees by exact fractions: scale each group to the printed taxable value."""
    lines_total = sum(group_amounts.values())
    return sum(
        (Fraction(paise * taxable_paise, lines_total) * rate / 10_000 for rate, paise in group_amounts.items()),
        Fraction(0),
    )


@st.composite
def _discounted_bill(draw):
    rates = draw(st.lists(st.sampled_from(RATES), min_size=1, max_size=4, unique=True))
    lines, groups = [], {}
    for rate in rates:
        for paise in draw(st.lists(st.integers(min_value=0, max_value=5_000_000), min_size=1, max_size=3)):
            lines.append(LineItem(amount=money(paise), gst_rate=Decimal(rate)))
            groups[rate] = groups.get(rate, 0) + paise
    lines_total = sum(groups.values())
    assume(lines_total > 0)
    discount = draw(st.integers(min_value=0, max_value=lines_total))
    charges = draw(st.integers(min_value=0, max_value=100_000))
    taxable_paise = lines_total - discount + charges
    expected = _reference_expected_tax(groups, taxable_paise)
    limit = TOLERANCE_PAISE * len(groups)
    delta = draw(st.integers(min_value=-limit - 4, max_value=limit + 4))
    actual_paise = max(round(expected * 100) + delta, 0)
    return lines, groups, discount, charges, taxable_paise, expected, actual_paise


@settings(max_examples=300, deadline=None)
@given(bill=_discounted_bill(), split=_split)
def test_tax_rate_spreads_bill_discount_and_charges_over_groups(bill, split):
    lines, groups, discount, charges, taxable_paise, expected, actual_paise = bill
    diff = abs(Fraction(actual_paise, 100) - expected)
    allowed = Fraction(TAX_RATE_TOLERANCE) * len(groups)
    # Skip the few cases within 1e-9 of the boundary, where Decimal division error could matter.
    assume(abs(diff - allowed) > Fraction(1, 10**9))

    extraction = _bill(lines, money(taxable_paise), actual_paise, split)
    extraction = extraction.model_copy(
        update={"bill_discount": money(discount), "other_charges": money(charges)}
    )
    outcome = tax_rate(extraction)

    assert outcome.passed == (diff <= allowed)
    if not outcome.passed:
        assert outcome.message_key == "tax_rate.mismatch"
        assert outcome.reason_en and outcome.reason_hi


# ---- rate comes from the printed rate, else the dated table; unknown rate fails -----------


@settings(max_examples=100, deadline=None)
@given(
    rate=st.sampled_from(RATES),
    rupees=st.integers(min_value=0, max_value=100_000),
    delta=st.integers(min_value=-8, max_value=8),
)
def test_tax_rate_uses_rate_table_when_rate_is_not_printed(rate, rupees, delta):
    expected_paise = rupees * rate
    actual_paise = expected_paise + delta
    assume(actual_paise >= 0)
    taxable = money(rupees * 100)
    printed = _bill([LineItem(amount=taxable, hsn="1511", gst_rate=Decimal(rate))], taxable, actual_paise, "igst")
    unprinted = _bill([LineItem(amount=taxable, hsn="1511")], taxable, actual_paise, "igst")
    unprinted = unprinted.model_copy(update={"bill_date": date(2026, 10, 3)})
    table = [
        GstRateRow(category="oil", rate=Decimal(rate), effective_from=date(2025, 1, 1), hsn_prefix="15"),
        GstRateRow(category="oil", rate=Decimal(28), effective_from=date(2027, 1, 1), hsn_prefix="15"),
    ]

    from_table = tax_rate(unprinted, table)

    assert from_table.passed == tax_rate(printed).passed == (abs(delta) <= TOLERANCE_PAISE)


def test_tax_rate_fails_when_no_rate_is_printed_or_found():
    e = _bill([LineItem(amount=Decimal("100.00"), hsn="1511")], Decimal("100.00"), 500, "igst")
    outcome = tax_rate(e)
    assert not outcome.passed
    assert outcome.message_key == "tax_rate.missing_rate"
    assert outcome.field == "lines[0].gst_rate"
    assert outcome.reason_en and outcome.reason_hi


def test_tax_rate_is_skipped_without_lines():
    outcome = tax_rate(ExtractionResult(lines=[], taxable_value=Decimal("100.00"), igst=Decimal("5.00")))
    assert outcome.passed and outcome.skipped
