"""Unit tests for ``run_checks``, non-GST handling and the Reread field map (task 5.7).

Requirements: 8.9, 8.10, 9.1, 9.20, 11.2, 11.3, 11.4, 11.5.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.rules import gstin
from app.rules.checks import CheckOutcome, ExistingBillKey, ShopContext
from app.rules.engine import (
    GST_ONLY_CHECKS,
    RECHECK_FIELDS,
    apply_gstin_fix,
    failing_checks,
    fields_to_reread,
    gstin_checksum,
    is_non_gst_purchase,
    run_checks,
)
from app.rules.messages import CHECK_IDS
from app.schemas.extraction import ExtractionResult

D = Decimal
REPLAY = Path(__file__).resolve().parents[1] / "seeds" / "sample_bills" / "replay"
SHOP = ShopContext(gstin="36RUCPK1142D2ZQ")
TODAY = date(2026, 11, 15)
STILL_RUN = ("line_math", "taxable_sum", "total_math", "bill_number", "future_date", "duplicate")


def load(name: str) -> ExtractionResult:
    return ExtractionResult.model_validate(json.loads((REPLAY / name).read_text(encoding="utf-8")))


@pytest.fixture
def main_bill() -> ExtractionResult:
    return load("bill_TI-26-27-0555.json")


@pytest.fixture
def faulty_bill() -> ExtractionResult:
    return load("bill_TI-26-27-0556.json")


@pytest.fixture
def typo_bill() -> ExtractionResult:
    return load("bill_TI-26-27-0555_gstin_typo.json")


def run(e: ExtractionResult, **kwargs) -> dict[str, CheckOutcome]:
    outcomes = run_checks(e, SHOP, kwargs.pop("existing", []), kwargs.pop("rates", []), TODAY, **kwargs)
    assert [o.check for o in outcomes] == list(CHECK_IDS)
    return {o.check: o for o in outcomes}


# ---- run_checks on GST purchases ----------------------------------------------------------


def test_main_bill_passes_every_check(main_bill: ExtractionResult) -> None:
    outcomes = run(main_bill)
    for outcome in outcomes.values():
        assert outcome.passed and not outcome.skipped and outcome.fix is None, outcome


def test_faulty_bill_fails_only_total_math(faulty_bill: ExtractionResult) -> None:
    outcomes = run(faulty_bill)
    assert [o.check for o in failing_checks(outcomes.values())] == ["total_math"]
    assert outcomes["total_math"].field == "total"
    assert outcomes["total_math"].reason_en and outcomes["total_math"].reason_hi


def test_duplicate_is_found_through_run_checks(main_bill: ExtractionResult) -> None:
    existing = [
        ExistingBillKey(
            supplier_gstin=main_bill.supplier_gstin,
            supplier_name=main_bill.supplier_name,
            bill_number="TI/26-27/0555",
            financial_year="2026-27",
        )
    ]
    outcomes = run(main_bill, existing=existing)
    assert not outcomes["duplicate"].passed
    assert [o.check for o in failing_checks(outcomes.values())] == ["duplicate"]


def test_bill_type_argument_overrides_extraction(main_bill: ExtractionResult) -> None:
    outcomes = run(main_bill, bill_type="kacha")
    assert all(outcomes[c].skipped for c in GST_ONLY_CHECKS)


# ---- gstin_checksum and the fix record ----------------------------------------------------


def test_type_fixed_gstin_passes_with_a_recorded_fix(typo_bill: ExtractionResult) -> None:
    outcomes = run(typo_bill)
    outcome = outcomes["gstin_checksum"]
    assert outcome.passed and not outcome.skipped
    assert outcome.fix is not None
    assert outcome.fix.original == "1OQLHFO3278C3ZJ"
    assert outcome.fix.fixed == "10QLHFO3278C3ZJ"
    assert outcome.fix.reason
    assert outcome.reason_en and "10QLHFO3278C3ZJ" in outcome.reason_en
    assert outcome.reason_hi and "10QLHFO3278C3ZJ" in outcome.reason_hi
    # The other checks ran on the fixed GSTIN, so the bill passes and the stored copy is fixed.
    assert not failing_checks(outcomes.values())
    fixed = apply_gstin_fix(typo_bill, outcome)
    assert fixed.supplier_gstin == "10QLHFO3278C3ZJ"
    assert typo_bill.supplier_gstin == "1OQLHFO3278C3ZJ"  # the input is not mutated
    assert apply_gstin_fix(typo_bill, list(outcomes.values())).supplier_gstin == "10QLHFO3278C3ZJ"


def test_apply_gstin_fix_returns_same_object_when_nothing_to_apply(main_bill: ExtractionResult) -> None:
    outcomes = run(main_bill)
    assert apply_gstin_fix(main_bill, outcomes.values()) is main_bill


def _checksum_only_gstin() -> str:
    """A GSTIN whose only checksum-passing variant is not justified by character position."""
    base = "36RUCPK1142D2Z"
    # Letter 'O' at position 12 (digit-or-letter) with a wrong check character, so that swapping
    # O/0 there passes the checksum but no position rule supports the change.
    for first14 in (base[:12] + "O" + "Z", base[:12] + "0" + "Z"):
        for wrong in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            candidate = first14 + wrong
            if gstin.is_valid(candidate):
                continue
            if gstin.propose_fix(candidate).status == "checksum_only":
                return candidate
    raise AssertionError("no checksum_only sample found")


def test_checksum_only_is_never_applied_and_fails(main_bill: ExtractionResult) -> None:
    bad = _checksum_only_gstin()
    e = main_bill.model_copy(update={"supplier_gstin": bad})
    assert gstin.propose_fix(bad).status == "checksum_only"
    outcome = run(e)["gstin_checksum"]
    assert not outcome.passed and outcome.fix is None
    assert outcome.field == "supplier_gstin"
    assert outcome.reason_en and outcome.reason_hi
    assert apply_gstin_fix(e, outcome) is e
    assert e.supplier_gstin == bad


def test_bad_format_missing_and_bad_checksum_fail(main_bill: ExtractionResult) -> None:
    short = gstin_checksum(main_bill.model_copy(update={"supplier_gstin": "36RUCPK1142D"}))
    assert not short.passed and short.message_key == "gstin_checksum.bad_format"

    missing = gstin_checksum(main_bill.model_copy(update={"supplier_gstin": None}))
    assert not missing.passed and missing.message_key == "gstin_checksum.missing"

    valid = main_bill.supplier_gstin or ""
    wrong_last = valid[:14] + ("A" if valid[14] != "A" else "B")
    bad = gstin_checksum(main_bill.model_copy(update={"supplier_gstin": wrong_last}))
    assert not bad.passed and bad.message_key == "gstin_checksum.bad_checksum"
    assert bad.params["expected"] == valid[14]
    assert bad.reason_en and bad.reason_hi


# ---- non-GST purchases (Property 28 inputs) -----------------------------------------------


@pytest.mark.parametrize(
    ("bill_type", "registration", "expected"),
    [
        ("tax_invoice", "regular", False),
        ("tax_invoice", None, False),
        (None, None, False),
        ("bill_of_supply", "regular", True),
        ("kacha", None, True),
        ("tax_invoice", "unregistered", True),
        ("tax_invoice", "composition", True),
    ],
)
def test_is_non_gst_purchase(bill_type, registration, expected) -> None:
    assert is_non_gst_purchase(bill_type, registration) is expected


@pytest.mark.parametrize(
    ("bill_type", "registration"),
    [
        ("kacha", None),
        ("bill_of_supply", "regular"),
        ("tax_invoice", "unregistered"),
        ("tax_invoice", "composition"),
    ],
)
def test_non_gst_skips_gst_checks_and_still_runs_the_rest(
    faulty_bill: ExtractionResult, bill_type: str, registration: str | None
) -> None:
    # Break the GSTINs and the tax type too: they must not be reported for a non-GST purchase.
    e = faulty_bill.model_copy(update={"supplier_gstin": "garbage", "buyer_gstin": "other"})
    outcomes = run(e, bill_type=bill_type, supplier_registration=registration)
    for check in GST_ONLY_CHECKS:
        assert outcomes[check].skipped and outcomes[check].passed
        assert outcomes[check].reason_en is None and outcomes[check].fix is None
    for check in STILL_RUN:
        assert not outcomes[check].skipped
    # total_math still catches the faulty total.
    assert not outcomes["total_math"].passed
    assert [o.check for o in failing_checks(outcomes.values())] == ["total_math"]


def test_non_gst_duplicate_and_bill_number_still_run(main_bill: ExtractionResult) -> None:
    e = main_bill.model_copy(update={"bill_number": "ABC", "supplier_gstin": None})
    existing = [
        ExistingBillKey(
            supplier_gstin=None,
            supplier_name=main_bill.supplier_name,
            bill_number="ABC",
            financial_year="2026-27",
        )
    ]
    outcomes = run(e, bill_type="kacha", existing=existing)
    assert not outcomes["bill_number"].passed
    assert outcomes["gstin_checksum"].skipped
    # A kacha bill with a missing supplier GSTIN is not reported as a GSTIN failure.
    assert failing_checks(outcomes.values())[0].check == "bill_number"


def test_non_gst_future_date_still_runs(main_bill: ExtractionResult) -> None:
    e = main_bill.model_copy(update={"bill_date": date(2026, 12, 1)})
    outcomes = run(e, supplier_registration="unregistered")
    assert not outcomes["future_date"].passed


# ---- Reread field map ---------------------------------------------------------------------


def test_recheck_map_covers_every_check_with_clean_field_names() -> None:
    from app.extractors.prompts import clean_field_names

    assert set(RECHECK_FIELDS) == set(CHECK_IDS)
    for check, fields in RECHECK_FIELDS.items():
        assert list(fields) == clean_field_names(fields), check
        for name in fields:
            assert name in ExtractionResult.model_fields, (check, name)


def test_fields_to_reread_for_total_math(faulty_bill: ExtractionResult) -> None:
    fields = fields_to_reread(run_checks(faulty_bill, SHOP, [], [], TODAY))
    assert fields == list(RECHECK_FIELDS["total_math"])
    assert "total" in fields


def test_fields_to_reread_adds_the_failing_line(main_bill: ExtractionResult) -> None:
    lines = list(main_bill.lines)
    lines[2] = lines[2].model_copy(update={"amount": D("999.00")})
    e = main_bill.model_copy(update={"lines": lines})
    outcomes = run_checks(e, SHOP, [], [], TODAY)
    failed = {o.check for o in failing_checks(outcomes)}
    assert "line_math" in failed
    fields = fields_to_reread(outcomes)
    for name in ("quantity", "rate", "discount", "amount"):
        assert f"lines[2].{name}" in fields
    assert len(fields) == len(set(fields))


def test_fields_to_reread_ignores_passing_and_skipped(main_bill: ExtractionResult) -> None:
    assert fields_to_reread(run_checks(main_bill, SHOP, [], [], TODAY)) == []
    skipped = run_checks(main_bill, SHOP, [], [], TODAY, bill_type="kacha")
    assert fields_to_reread(skipped) == []


def test_fields_to_reread_for_gstin_failure(main_bill: ExtractionResult) -> None:
    e = main_bill.model_copy(update={"supplier_gstin": "36RUCPK1142D"})
    fields = fields_to_reread(run_checks(e, SHOP, [], [], TODAY))
    assert "supplier_gstin" in fields
