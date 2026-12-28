"""Property test for reread result selection (requirements 10.3, 10.4).

The pipeline keeps the reread only when it fails strictly fewer checks (``choose_result``). The
reread is merged into the first reading with ``merge_reread``, which copies only the fields that
were asked for.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from app.schemas.extraction import ExtractionResult, LineItem
from app.services.bill_pipeline import choose_result, merge_reread

# Feature: munshi-app, Property 26: Reread result selection
# **Validates: Requirements 10.3, 10.4**

_SETTINGS = settings(max_examples=100, deadline=None)

_TOP_FIELDS = sorted(set(ExtractionResult.model_fields) - {"lines"})
_LINE_FIELDS = sorted(LineItem.model_fields)

# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

_counts = st.integers(min_value=0, max_value=50)

_money = st.one_of(
    st.none(),
    st.decimals(min_value=0, max_value=10**6, places=2, allow_nan=False, allow_infinity=False),
)
_text = st.one_of(st.none(), st.text(alphabet="ABCXYZ019/- ", min_size=1, max_size=12).map(str.strip).filter(bool))
_date = st.one_of(st.none(), st.dates(min_value=date(2020, 1, 1), max_value=date(2030, 12, 31)))


@st.composite
def _lines(draw) -> LineItem:
    return LineItem(
        name=draw(_text),
        hsn=draw(_text),
        quantity=draw(_money),
        unit=draw(_text),
        rate=draw(_money),
        discount=draw(_money),
        amount=draw(_money),
        gst_rate=draw(_money),
        mrp=draw(_money),
        expiry=draw(_date),
    )


@st.composite
def _extractions(draw) -> ExtractionResult:
    return ExtractionResult(
        bill_type=draw(st.sampled_from([None, "tax_invoice", "bill_of_supply", "kacha"])),
        supplier_name=draw(_text),
        supplier_gstin=draw(_text),
        buyer_gstin=draw(_text),
        bill_number=draw(_text),
        bill_date=draw(_date),
        lines=draw(st.lists(_lines(), max_size=5)),
        bill_discount=draw(_money),
        other_charges=draw(_money),
        taxable_value=draw(_money),
        cgst=draw(_money),
        sgst=draw(_money),
        igst=draw(_money),
        round_off=draw(_money),
        total=draw(_money),
    )


# ---------------------------------------------------------------------------
# choose_result
# ---------------------------------------------------------------------------


@_SETTINGS
@given(original=_counts, reread=_counts)
def test_reread_kept_only_when_strictly_fewer_failures(original: int, reread: int) -> None:
    expected = "reread" if reread < original else "original"
    assert choose_result(original, reread) == expected


@_SETTINGS
@given(original=_counts, extra=_counts)
def test_original_kept_when_reread_is_equal_or_worse(original: int, extra: int) -> None:
    # Equal counts (extra == 0) and more failures (extra > 0) both keep the original.
    assert choose_result(original, original + extra) == "original"


@_SETTINGS
@given(original=st.integers(min_value=1, max_value=50), data=st.data())
def test_reread_kept_when_it_fixes_at_least_one_check(original: int, data: st.DataObject) -> None:
    reread = data.draw(st.integers(min_value=0, max_value=original - 1))
    assert choose_result(original, reread) == "reread"


# ---------------------------------------------------------------------------
# merge_reread
# ---------------------------------------------------------------------------


@_SETTINGS
@given(original=_extractions(), reread=_extractions(), fields=st.lists(st.sampled_from(_TOP_FIELDS), unique=True))
def test_merge_copies_only_requested_top_level_fields(
    original: ExtractionResult, reread: ExtractionResult, fields: list[str]
) -> None:
    before = original.model_copy(deep=True)
    merged = merge_reread(original, reread, fields)

    for name in _TOP_FIELDS:
        if name in fields:
            new = getattr(reread, name)
            expected = new if new is not None else getattr(original, name)
        else:
            expected = getattr(original, name)
        assert getattr(merged, name) == expected, name
    assert merged.lines == original.lines
    assert original == before  # the first reading is not changed in place


@_SETTINGS
@given(original=_extractions(), reread=_extractions())
def test_merge_with_no_fields_keeps_the_original(original: ExtractionResult, reread: ExtractionResult) -> None:
    assert merge_reread(original, reread, []) == original


@_SETTINGS
@given(original=_extractions(), reread=_extractions(), data=st.data())
def test_merge_of_one_line_field_changes_only_that_value(
    original: ExtractionResult, reread: ExtractionResult, data: st.DataObject
) -> None:
    assume(original.lines and reread.lines)
    limit = min(len(original.lines), len(reread.lines)) - 1
    index = data.draw(st.integers(min_value=0, max_value=limit))
    field = data.draw(st.sampled_from(_LINE_FIELDS))

    merged = merge_reread(original, reread, [f"lines[{index}].{field}"])

    assert len(merged.lines) == len(original.lines)
    for i, (old, new) in enumerate(zip(original.lines, merged.lines)):
        for name in _LINE_FIELDS:
            if i == index and name == field:
                fresh = getattr(reread.lines[i], name)
                expected = fresh if fresh is not None else getattr(old, name)
            else:
                expected = getattr(old, name)
            assert getattr(new, name) == expected, (i, name)
    for name in _TOP_FIELDS:
        assert getattr(merged, name) == getattr(original, name), name


@_SETTINGS
@given(original=_extractions(), reread=_extractions(), data=st.data())
def test_merge_of_a_whole_line_leaves_other_lines_alone(
    original: ExtractionResult, reread: ExtractionResult, data: st.DataObject
) -> None:
    assume(original.lines and reread.lines)
    limit = min(len(original.lines), len(reread.lines)) - 1
    index = data.draw(st.integers(min_value=0, max_value=limit))

    merged = merge_reread(original, reread, [f"lines[{index}]"])

    for i, (old, new) in enumerate(zip(original.lines, merged.lines)):
        if i != index:
            assert new == old, i
    for name in _LINE_FIELDS:
        fresh = getattr(reread.lines[index], name)
        expected = fresh if fresh is not None else getattr(original.lines[index], name)
        assert getattr(merged.lines[index], name) == expected, name


def test_merge_example_total_only() -> None:
    original = ExtractionResult(total=Decimal("15271.00"), bill_number="TI/26-27/0556", cgst=Decimal("10"))
    reread = ExtractionResult(total=Decimal("15217.00"))
    merged = merge_reread(original, reread, ["total"])
    assert merged.total == Decimal("15217.00")
    assert merged.bill_number == "TI/26-27/0556"
    assert merged.cgst == Decimal("10")
