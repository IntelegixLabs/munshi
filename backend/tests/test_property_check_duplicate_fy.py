"""Property test for the duplicate check and the financial year (task 5.16).

Feature: munshi-app, Property 24: Duplicate detection and financial year

A bill is a duplicate if and only if an existing non-rejected bill has the same supplier, the
same normalised bill number and the same financial year. The financial year of a date runs from
1 April to 31 March. The caller of ``duplicate`` passes non-rejected bills only, so the
"non-rejected" part is modelled by what the ``existing`` list contains.

The oracles below are written separately from the code under test.

**Validates: Requirements 9.15, 9.16**
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from hypothesis import given, settings
from hypothesis import strategies as st

from app.rules import financial_year as fy
from app.rules.checks import ExistingBillKey, duplicate, normalise_bill_number
from app.schemas.extraction import ExtractionResult

PBT = settings(max_examples=200, deadline=None)

GSTINS = ["27AABCU9603R1ZX", "27AAACB1234C1Z5", "29AABCU9603R1ZV"]
BASES = ["TI2627555", "555", "INV9", "A1B2", "0007", "X"]


# ---- independent oracles --------------------------------------------------------------------


def oracle_fy(d: date) -> str:
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def oracle_norm(text: str) -> str:
    squeezed = re.sub(r"[\s\-/]", "", text.upper())
    return squeezed.lstrip("0") or ("0" if squeezed else "")


# ---- strategies -----------------------------------------------------------------------------

dates = st.dates(min_value=date(1990, 1, 1), max_value=date(2099, 12, 31))

# Dates on and around the 1 April and 31 March boundaries, for a handful of years.
boundary_dates = st.builds(
    lambda year, month_day, delta: date(year, *month_day) + timedelta(days=delta),
    st.integers(2000, 2090),
    st.sampled_from([(3, 31), (4, 1)]),
    st.integers(-1, 1),
)

# A spelling of ``base`` that normalises to the same value: any case, separators, leading zeros.
separators = st.sampled_from(["", " ", "-", "/", " - ", "//"])


@st.composite
def spelling(draw: st.DrawFn, base: str) -> str:
    body = "".join(ch + draw(separators) for ch in base)
    body = body.lower() if draw(st.booleans()) else body
    return draw(st.sampled_from(["", "0", "000"])) + draw(separators) + body


raw_numbers = st.sampled_from(BASES).flatmap(spelling)


@st.composite
def existing_key(draw: st.DrawFn, anchor: date) -> ExistingBillKey:
    """A bill on file, near ``anchor`` in supplier, number and year so that matches are common."""
    year_date = anchor + timedelta(days=draw(st.sampled_from([0, 0, 1, -1, 31, -31, 365, -365])))
    return ExistingBillKey(
        supplier_gstin=draw(st.sampled_from(GSTINS)),
        supplier_name=None,
        bill_number=draw(raw_numbers),
        financial_year=oracle_fy(year_date),
    )


# ---- financial year -------------------------------------------------------------------------


@PBT
@given(d=dates)
def test_financial_year_follows_the_1_april_rule(d: date) -> None:
    """Feature: munshi-app, Property 24: Duplicate detection and financial year.

    **Validates: Requirements 9.16**
    """
    label = fy.financial_year(d)
    assert label == oracle_fy(d)
    assert fy.is_valid_label(label)
    first, last = fy.bounds(label)
    assert first <= d <= last
    assert (first.month, first.day) == (4, 1)
    assert (last.month, last.day) == (3, 31)
    assert last.year == first.year + 1


@PBT
@given(d=boundary_dates)
def test_financial_year_changes_exactly_at_the_boundary(d: date) -> None:
    """Feature: munshi-app, Property 24: Duplicate detection and financial year.

    **Validates: Requirements 9.16**
    """
    assert fy.financial_year(d) == oracle_fy(d)
    if (d.month, d.day) == (3, 31):
        assert fy.financial_year(d + timedelta(days=1)) != fy.financial_year(d)
    if (d.month, d.day) == (4, 1):
        assert fy.financial_year(d - timedelta(days=1)) != fy.financial_year(d)


# ---- normalisation --------------------------------------------------------------------------


@PBT
@given(base=st.sampled_from(BASES), data=st.data())
def test_spellings_of_a_bill_number_normalise_equal(base: str, data: st.DataObject) -> None:
    """Feature: munshi-app, Property 24: Duplicate detection and financial year.

    **Validates: Requirements 9.15**
    """
    variant = data.draw(spelling(base))
    assert normalise_bill_number(variant) == normalise_bill_number(base)
    assert normalise_bill_number(variant) == oracle_norm(base)


# ---- duplicate ------------------------------------------------------------------------------


@PBT
@given(
    supplier=st.sampled_from(GSTINS),
    number=raw_numbers,
    bill_date=dates,
    data=st.data(),
)
def test_duplicate_iff_same_supplier_number_and_financial_year(
    supplier: str, number: str, bill_date: date, data: st.DataObject
) -> None:
    """Feature: munshi-app, Property 24: Duplicate detection and financial year.

    **Validates: Requirements 9.15, 9.16**
    """
    existing = data.draw(st.lists(existing_key(bill_date), max_size=6))
    extraction = ExtractionResult(
        supplier_gstin=supplier, bill_number=number, bill_date=bill_date
    )

    expected = any(
        key.supplier_gstin == supplier
        and oracle_norm(key.bill_number) == oracle_norm(number)
        and key.financial_year == oracle_fy(bill_date)
        for key in existing
    )
    outcome = duplicate(extraction, existing)

    assert outcome.check == "duplicate"
    assert outcome.passed is (not expected)
    if expected:
        assert outcome.field == "bill_number"
        assert outcome.params["financial_year"] == oracle_fy(bill_date)
        assert outcome.reason_en and outcome.reason_hi


@PBT
@given(
    supplier=st.sampled_from(GSTINS),
    number=raw_numbers,
    other_spelling=st.data(),
    start=st.integers(2000, 2090),
    offset_a=st.integers(0, 364),
    offset_b=st.integers(0, 364),
)
def test_same_bill_is_a_duplicate_within_a_year_and_not_across_years(
    supplier: str,
    number: str,
    other_spelling: st.DataObject,
    start: int,
    offset_a: int,
    offset_b: int,
) -> None:
    """Feature: munshi-app, Property 24: Duplicate detection and financial year.

    **Validates: Requirements 9.15, 9.16**
    """
    year_start = date(start, 4, 1)
    date_a = year_start + timedelta(days=offset_a)  # inside the financial year starting in `start`
    date_b = year_start + timedelta(days=offset_b)
    next_year_date = date(start + 1, 4, 1) + timedelta(days=offset_b)
    previous_year_date = date(start - 1, 4, 1) + timedelta(days=offset_b)

    # Another spelling of the same number, on file under the financial year of ``date_b``.
    base = other_spelling.draw(st.sampled_from(BASES))
    first = ExtractionResult(supplier_gstin=supplier, bill_number=base, bill_date=date_a)
    second = ExtractionResult(
        supplier_gstin=supplier,
        bill_number=other_spelling.draw(spelling(base)),
        bill_date=date_b,
    )
    on_file = [
        ExistingBillKey(
            supplier_gstin=supplier,
            supplier_name=None,
            bill_number=base,
            financial_year=fy.financial_year(date_a),
        )
    ]

    assert not duplicate(second, on_file).passed  # same supplier, number, financial year
    for other_date in (next_year_date, previous_year_date):
        moved = second.model_copy(update={"bill_date": other_date})
        assert duplicate(moved, on_file).passed  # a different financial year is a new bill
    assert first.bill_date is not None


@PBT
@given(
    supplier=st.sampled_from(GSTINS),
    number=raw_numbers,
    bill_date=dates,
    other_supplier=st.sampled_from(GSTINS),
)
def test_other_supplier_or_other_number_is_not_a_duplicate(
    supplier: str, number: str, bill_date: date, other_supplier: str
) -> None:
    """Feature: munshi-app, Property 24: Duplicate detection and financial year.

    **Validates: Requirements 9.15**
    """
    extraction = ExtractionResult(supplier_gstin=supplier, bill_number=number, bill_date=bill_date)
    year = oracle_fy(bill_date)
    other_number = number + "9"  # a longer number never normalises to the same value
    existing = [
        ExistingBillKey(
            supplier_gstin=other_supplier, supplier_name=None, bill_number=number, financial_year=year
        ),
        ExistingBillKey(
            supplier_gstin=supplier, supplier_name=None, bill_number=other_number, financial_year=year
        ),
    ]
    expect_duplicate = other_supplier == supplier
    assert duplicate(extraction, existing).passed is (not expect_duplicate)
    assert duplicate(extraction, []).passed


@PBT
@given(
    name=st.sampled_from(["Tirupati Traders", "Om Sai Agency", "ABC Pharma"]),
    number=raw_numbers,
    bill_date=dates,
    data=st.data(),
)
def test_supplier_name_is_used_when_a_gstin_is_missing(
    name: str, number: str, bill_date: date, data: st.DataObject
) -> None:
    """Feature: munshi-app, Property 24: Duplicate detection and financial year.

    **Validates: Requirements 9.15**
    """
    printed = data.draw(
        st.sampled_from([name, name.upper(), name.lower(), "  " + name.replace(" ", "   ") + " "])
    )
    extraction = ExtractionResult(supplier_name=printed, bill_number=number, bill_date=bill_date)
    on_file = ExistingBillKey(
        supplier_gstin=None,
        supplier_name=name,
        bill_number=number,
        financial_year=oracle_fy(bill_date),
    )
    assert not duplicate(extraction, [on_file]).passed
    other = on_file.__class__(
        supplier_gstin=None,
        supplier_name="Someone Else",
        bill_number=number,
        financial_year=oracle_fy(bill_date),
    )
    assert duplicate(extraction, [other]).passed
