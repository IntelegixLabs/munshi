"""Example tests for the individual checks (task 5.6).

Requirements: 9.2, 9.3, 9.4, 9.5, 9.6, 9.8, 9.9, 9.10, 9.11, 9.12, 9.13, 9.14, 9.15, 9.20.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.rules import checks
from app.rules.checks import CheckOutcome, ExistingBillKey, ShopContext
from app.rules.gst_rates import GstRateRow
from app.schemas.extraction import ExtractionResult, LineItem

D = Decimal
REPLAY = Path(__file__).resolve().parents[1] / "seeds" / "sample_bills" / "replay"
SHOP = ShopContext(gstin="36RUCPK1142D2ZQ")
TODAY = date(2026, 11, 15)


def load(name: str) -> ExtractionResult:
    return ExtractionResult.model_validate(json.loads((REPLAY / name).read_text(encoding="utf-8")))


@pytest.fixture
def main_bill() -> ExtractionResult:
    return load("bill_TI-26-27-0555.json")


@pytest.fixture
def faulty_bill() -> ExtractionResult:
    return load("bill_TI-26-27-0556.json")


def run_all(e: ExtractionResult, existing: list[ExistingBillKey] | None = None) -> list[CheckOutcome]:
    return [
        checks.buyer_gstin(e, SHOP),
        checks.tax_type(e, SHOP),
        checks.line_math(e),
        checks.taxable_sum(e),
        checks.tax_rate(e),
        checks.total_math(e),
        checks.bill_number(e),
        checks.future_date(e, TODAY),
        checks.duplicate(e, existing or []),
    ]


def assert_bilingual(outcome: CheckOutcome) -> None:
    assert not outcome.passed and outcome.field and outcome.message_key
    assert outcome.reason_en and outcome.reason_hi
    assert any("\u0900" <= ch <= "\u097f" for ch in outcome.reason_hi)


# ---- sample bills -------------------------------------------------------------------------


def test_main_bill_passes_every_check(main_bill: ExtractionResult) -> None:
    for outcome in run_all(main_bill):
        assert outcome.passed and not outcome.skipped, outcome
        assert outcome.reason_en is None and outcome.field is None


def test_faulty_bill_fails_total_math_on_total(faulty_bill: ExtractionResult) -> None:
    outcome = checks.total_math(faulty_bill)
    assert_bilingual(outcome)
    assert outcome.field == "total"
    assert outcome.params == {"expected": D("14771.00"), "actual": D("15271.00")}
    assert "₹15,271.00" in (outcome.reason_en or "")
    failed = [o.check for o in run_all(faulty_bill) if not o.passed]
    assert failed == ["total_math"]


# ---- buyer_gstin --------------------------------------------------------------------------


def test_buyer_gstin_mismatch_and_missing(main_bill: ExtractionResult) -> None:
    other = main_bill.model_copy(update={"buyer_gstin": "10QLHFO3278C3ZJ"})
    outcome = checks.buyer_gstin(other, SHOP)
    assert_bilingual(outcome)
    assert outcome.field == "buyer_gstin" and outcome.message_key == "buyer_gstin.mismatch"
    missing = checks.buyer_gstin(main_bill.model_copy(update={"buyer_gstin": None}), SHOP)
    assert missing.message_key == "buyer_gstin.missing"
    assert_bilingual(missing)


def test_buyer_gstin_ignores_case_and_spaces(main_bill: ExtractionResult) -> None:
    padded = main_bill.model_copy(update={"buyer_gstin": " 36rucpk1142d2zq "})
    assert checks.buyer_gstin(padded, SHOP).passed


# ---- tax_type -----------------------------------------------------------------------------


def test_tax_type_different_state_rejects_cgst_sgst(main_bill: ExtractionResult) -> None:
    bad = main_bill.model_copy(update={"igst": None, "cgst": D("351.70"), "sgst": D("351.70")})
    outcome = checks.tax_type(bad, SHOP)
    assert_bilingual(outcome)
    assert outcome.message_key == "tax_type.igst_expected" and outcome.field == "cgst"


def test_tax_type_same_state_rejects_igst(main_bill: ExtractionResult) -> None:
    same_state = main_bill.model_copy(update={"supplier_gstin": "36QLHFO3278C3ZJ"})
    outcome = checks.tax_type(same_state, SHOP)
    assert_bilingual(outcome)
    assert outcome.message_key == "tax_type.cgst_sgst_expected" and outcome.field == "igst"
    fixed = same_state.model_copy(update={"igst": None, "cgst": D("351.70"), "sgst": D("351.70")})
    assert checks.tax_type(fixed, SHOP).passed


def test_tax_type_flags_place_of_supply_exception(main_bill: ExtractionResult) -> None:
    for update in (
        {"supplier_gstin": "97QLHFO3278C3ZJ"},
        {"supplier_name": "Om Sai SEZ Traders"},
    ):
        outcome = checks.tax_type(main_bill.model_copy(update=update), SHOP)
        assert_bilingual(outcome)
        assert outcome.message_key == "tax_type.place_of_supply_review"


def test_tax_type_skipped_without_supplier_state(main_bill: ExtractionResult) -> None:
    outcome = checks.tax_type(main_bill.model_copy(update={"supplier_gstin": None}), SHOP)
    assert outcome.passed and outcome.skipped


# ---- line_math ----------------------------------------------------------------------------


def _one_line(**kw: object) -> ExtractionResult:
    return ExtractionResult(lines=[LineItem(**kw)])  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("amount", "ok"),
    [("1416.00", True), ("1416.01", True), ("1415.99", True), ("1416.02", False), ("1415.98", False)],
)
def test_line_math_tolerance_boundary(amount: str, ok: bool) -> None:
    e = _one_line(quantity=D("12"), rate=D("118"), amount=D(amount))
    assert checks.line_math(e).passed is ok


def test_line_math_uses_discount_and_reports_line_and_field() -> None:
    e = ExtractionResult(
        lines=[
            LineItem(quantity=D("2"), rate=D("10"), discount=D("1"), amount=D("19")),
            LineItem(quantity=D("3"), rate=D("10"), discount=D("1"), amount=D("30")),
        ]
    )
    outcome = checks.line_math(e)
    assert_bilingual(outcome)
    assert outcome.field == "lines[1].amount"
    assert outcome.params["line"] == 2 and outcome.params["expected"] == D("29")


def test_line_math_incomplete_line_fails() -> None:
    outcome = checks.line_math(_one_line(quantity=D("1"), amount=D("5")))
    assert_bilingual(outcome)
    assert outcome.message_key == "line_math.incomplete" and outcome.field == "lines[0].rate"


# ---- taxable_sum --------------------------------------------------------------------------


def test_taxable_sum_with_discount_and_charges(main_bill: ExtractionResult) -> None:
    e = main_bill.model_copy(
        update={"bill_discount": D("68.00"), "other_charges": D("100.00"), "taxable_value": D("14100.00")}
    )
    assert checks.taxable_sum(e).passed


def test_taxable_sum_is_exact_to_the_paisa(main_bill: ExtractionResult) -> None:
    outcome = checks.taxable_sum(main_bill.model_copy(update={"taxable_value": D("14068.01")}))
    assert_bilingual(outcome)
    assert outcome.field == "taxable_value"
    assert outcome.params == {"expected": D("14068.00"), "actual": D("14068.01")}


def test_taxable_sum_unreadable_fails(main_bill: ExtractionResult) -> None:
    outcome = checks.taxable_sum(main_bill.model_copy(update={"taxable_value": None}))
    assert_bilingual(outcome)
    assert outcome.message_key == "taxable_sum.unreadable"


# ---- tax_rate -----------------------------------------------------------------------------


@pytest.mark.parametrize(("igst", "ok"), [("703.40", True), ("703.45", True), ("703.35", True), ("703.46", False), ("0", False)])
def test_tax_rate_tolerance(main_bill: ExtractionResult, igst: str, ok: bool) -> None:
    assert checks.tax_rate(main_bill.model_copy(update={"igst": D(igst)})).passed is ok


def test_tax_rate_failure_names_tax_field(main_bill: ExtractionResult) -> None:
    outcome = checks.tax_rate(main_bill.model_copy(update={"igst": D("800")}))
    assert_bilingual(outcome)
    assert outcome.field == "igst"
    assert outcome.params["rate"] == D("5") and outcome.params["expected"] == D("703.40")


def test_tax_rate_two_groups_sums_expected_tax() -> None:
    e = ExtractionResult(
        lines=[
            LineItem(quantity=D("1"), rate=D("100"), amount=D("100"), gst_rate=D("5")),
            LineItem(quantity=D("1"), rate=D("200"), amount=D("200"), gst_rate=D("18")),
        ],
        taxable_value=D("300"),
        igst=D("41.00"),
    )
    assert checks.tax_rate(e).passed
    assert not checks.tax_rate(e.model_copy(update={"igst": D("42")})).passed


def test_tax_rate_uses_rate_table_when_rate_not_printed(main_bill: ExtractionResult) -> None:
    lines = [line.model_copy(update={"gst_rate": None}) for line in main_bill.lines]
    e = main_bill.model_copy(update={"lines": lines})
    missing = checks.tax_rate(e)
    assert_bilingual(missing)
    assert missing.message_key == "tax_rate.missing_rate" and missing.field == "lines[0].gst_rate"
    table = [
        GstRateRow(category="pulses", hsn_prefix=p, rate=D("5"), effective_from=date(2025, 1, 1))
        for p in ("0713", "1701", "1101", "1514")
    ]
    assert checks.tax_rate(e, table).passed


# ---- total_math ---------------------------------------------------------------------------


def test_total_math_exact_to_the_paisa(main_bill: ExtractionResult) -> None:
    assert checks.total_math(main_bill).passed
    assert not checks.total_math(main_bill.model_copy(update={"total": D("14771.01")})).passed


def test_total_math_round_off_limit() -> None:
    def bill(round_off: str, total: str) -> ExtractionResult:
        return ExtractionResult(taxable_value=D("100"), igst=D("5"), round_off=D(round_off), total=D(total))

    assert checks.total_math(bill("1", "106")).passed
    assert checks.total_math(bill("-1", "104")).passed
    too_big = checks.total_math(bill("1.01", "106.01"))
    assert_bilingual(too_big)
    assert too_big.field == "round_off" and too_big.message_key == "total_math.round_off_too_large"


def test_total_math_missing_round_off_is_zero_and_missing_total_fails() -> None:
    assert checks.total_math(ExtractionResult(taxable_value=D("100"), igst=D("5"), total=D("105"))).passed
    outcome = checks.total_math(ExtractionResult(taxable_value=D("100"), igst=D("5")))
    assert_bilingual(outcome)
    assert outcome.field == "total"


# ---- bill_number and future_date ----------------------------------------------------------


@pytest.mark.parametrize(("number", "ok"), [("TI/26-27/0555", True), ("A7", True), ("ABC", False), ("---", False)])
def test_bill_number_needs_a_digit(number: str, ok: bool) -> None:
    outcome = checks.bill_number(ExtractionResult(bill_number=number))
    assert outcome.passed is ok
    if not ok:
        assert_bilingual(outcome)
        assert outcome.field == "bill_number"


def test_bill_number_missing_fails() -> None:
    assert_bilingual(checks.bill_number(ExtractionResult()))


def test_future_date() -> None:
    assert checks.future_date(ExtractionResult(bill_date=TODAY), TODAY).passed
    assert checks.future_date(ExtractionResult(bill_date=date(2026, 11, 14)), TODAY).passed
    outcome = checks.future_date(ExtractionResult(bill_date=date(2026, 11, 16)), TODAY)
    assert_bilingual(outcome)
    assert outcome.field == "bill_date"
    assert "16-11-2026" in (outcome.reason_en or "")
    assert_bilingual(checks.future_date(ExtractionResult(), TODAY))


# ---- duplicate ----------------------------------------------------------------------------

OM_SAI = "10QLHFO3278C3ZJ"


def key(number: str, year: str = "2026-27", gstin: str | None = OM_SAI, name: str | None = None) -> ExistingBillKey:
    return ExistingBillKey(supplier_gstin=gstin, supplier_name=name, bill_number=number, financial_year=year)


def test_duplicate_matches_normalised_number_same_supplier_and_year(main_bill: ExtractionResult) -> None:
    for existing in ("TI/26-27/0555", "ti 26-27 0555", "TI26270555"):
        outcome = checks.duplicate(main_bill, [key(existing)])
        assert_bilingual(outcome)
        assert outcome.field == "bill_number"
        assert outcome.params["financial_year"] == "2026-27"


def test_duplicate_ignores_other_supplier_number_or_year(main_bill: ExtractionResult) -> None:
    assert checks.duplicate(main_bill, [key("TI/26-27/0555", gstin="36RUCPK1142D2ZQ")]).passed
    assert checks.duplicate(main_bill, [key("TI/26-27/0556")]).passed
    assert checks.duplicate(main_bill, [key("TI/26-27/0555", year="2025-26")]).passed
    assert checks.duplicate(main_bill, []).passed


def test_duplicate_financial_year_boundary() -> None:
    e = ExtractionResult(supplier_gstin=OM_SAI, bill_number="12", bill_date=date(2027, 3, 31))
    assert not checks.duplicate(e, [key("12", year="2026-27")]).passed
    e_next = e.model_copy(update={"bill_date": date(2027, 4, 1)})
    assert checks.duplicate(e_next, [key("12", year="2026-27")]).passed


def test_duplicate_falls_back_to_supplier_name_without_gstin() -> None:
    e = ExtractionResult(supplier_name="Om  Sai Provisions", bill_number="9", bill_date=date(2026, 10, 3))
    assert not checks.duplicate(e, [key("9", gstin=None, name="om sai provisions")]).passed
    assert checks.duplicate(e, [key("9", gstin=None, name="Other Shop")]).passed


def test_duplicate_skipped_when_identity_unreadable() -> None:
    assert checks.duplicate(ExtractionResult(supplier_gstin=OM_SAI), [key("1")]).skipped


def test_normalise_bill_number() -> None:
    assert checks.normalise_bill_number("TI/26-27/0555") == "TI26270555"
    assert checks.normalise_bill_number(" 0055 ") == "55"
    assert checks.normalise_bill_number("000") == "0"
