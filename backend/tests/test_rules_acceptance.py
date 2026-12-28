"""Acceptance-style example tests for the rules engine (task 5.19).

Each test names the requirement it covers. They go through ``run_checks`` and the replay sample
bills, as the pipeline does.

Requirements: 8.9, 9.3, 9.7, 9.18, 9.19, 9.20, 11.5.
"""

from __future__ import annotations

import ast
import json
import socket
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.rules import gstin
from app.rules.checks import CheckOutcome, ExistingBillKey, ShopContext
from app.rules.engine import GST_ONLY_CHECKS, apply_gstin_fix, failing_checks, run_checks
from app.rules.messages import CHECK_IDS, MESSAGES
from app.rules.place_of_supply import DEFAULT_EXCEPTIONS
from app.schemas.extraction import ExtractionResult

D = Decimal
BACKEND = Path(__file__).resolve().parents[1]
REPLAY = BACKEND / "seeds" / "sample_bills" / "replay"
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


@pytest.fixture
def typo_bill() -> ExtractionResult:
    return load("bill_TI-26-27-0555_gstin_typo.json")


def run(e: ExtractionResult, **kwargs) -> dict[str, CheckOutcome]:
    existing = kwargs.pop("existing", [])
    outcomes = run_checks(e, SHOP, existing, [], TODAY, **kwargs)
    assert [o.check for o in outcomes] == list(CHECK_IDS)
    return {o.check: o for o in outcomes}


def has_devanagari(text: str | None) -> bool:
    return bool(text) and any("\u0900" <= ch <= "\u097f" for ch in text)


@pytest.fixture
def network_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make any attempt to open a socket or resolve a name raise."""

    def refuse(*args, **kwargs):
        raise AssertionError("network access attempted by the rules engine")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "gethostbyname", refuse)


# ---- 9.18: the main sample bill -----------------------------------------------------------


def test_main_bill_0555_passes_every_check(main_bill: ExtractionResult) -> None:
    assert main_bill.bill_number == "TI/26-27/0555"
    outcomes = run(main_bill)
    assert len(outcomes) == 10
    for check, outcome in outcomes.items():
        assert outcome.passed and not outcome.skipped, (check, outcome)
        assert outcome.reason_en is None and outcome.reason_hi is None and outcome.fix is None
    assert failing_checks(outcomes.values()) == []


# ---- 9.19: the faulty sample bill ---------------------------------------------------------


def test_faulty_bill_0556_fails_total_math_on_the_total_field(faulty_bill: ExtractionResult) -> None:
    assert faulty_bill.bill_number == "TI/26-27/0556"
    assert faulty_bill.total == D("15271.00")
    outcomes = run(faulty_bill)
    failed = failing_checks(outcomes.values())
    assert [o.check for o in failed] == ["total_math"]
    outcome = failed[0]
    assert outcome.field == "total"
    assert outcome.params["expected"] == D("14771.00")
    assert outcome.params["actual"] == D("15271.00")
    assert "₹14,771.00" in (outcome.reason_en or "")
    assert "₹15,271.00" in (outcome.reason_hi or "")


# ---- 8.9: GSTIN typo fix ------------------------------------------------------------------


def test_gstin_1OQLHFO3278C3ZJ_is_fixed_to_10QLHFO3278C3ZJ(typo_bill: ExtractionResult) -> None:
    fix = gstin.propose_fix("1OQLHFO3278C3ZJ")
    assert fix.status == "type_fixed"
    assert fix.original == "1OQLHFO3278C3ZJ"
    assert fix.fixed == "10QLHFO3278C3ZJ"
    assert gstin.is_valid("10QLHFO3278C3ZJ")

    # Through the engine: the typo bill passes, the fix is recorded and the stored copy is fixed.
    assert typo_bill.supplier_gstin == "1OQLHFO3278C3ZJ"
    outcomes = run(typo_bill)
    outcome = outcomes["gstin_checksum"]
    assert outcome.passed and outcome.fix is not None
    assert (outcome.fix.original, outcome.fix.fixed) == ("1OQLHFO3278C3ZJ", "10QLHFO3278C3ZJ")
    assert outcome.fix.reason
    assert failing_checks(outcomes.values()) == []
    assert apply_gstin_fix(typo_bill, outcomes.values()).supplier_gstin == "10QLHFO3278C3ZJ"


# ---- 9.20: every failed check has English and Hindi reasons and a field -------------------


def _mutations(main: ExtractionResult) -> dict[str, tuple[dict, dict]]:
    """check id -> (fields to change on the main bill, extra run_checks kwargs)."""
    lines = list(main.lines)
    lines[0] = lines[0].model_copy(update={"amount": D("1417.00")})
    duplicate_key = ExistingBillKey(
        supplier_gstin=main.supplier_gstin,
        supplier_name=main.supplier_name,
        bill_number="TI/26-27/0555",
        financial_year="2026-27",
    )
    return {
        "gstin_checksum": ({"supplier_gstin": "10QLHFO3278C"}, {}),
        "buyer_gstin": ({"buyer_gstin": "27AAPFU0939F1ZV"}, {}),
        "tax_type": ({"igst": None, "cgst": D("351.70"), "sgst": D("351.70")}, {}),
        "line_math": ({"lines": lines}, {}),
        "taxable_sum": ({"taxable_value": D("14069.00")}, {}),
        "tax_rate": ({"igst": D("800.00"), "total": D("14867.60")}, {}),
        "total_math": ({"total": D("15271.00")}, {}),
        "bill_number": ({"bill_number": "TI/ABC"}, {}),
        "future_date": ({"bill_date": date(2026, 12, 1)}, {}),
        "duplicate": ({}, {"existing": [duplicate_key]}),
    }


@pytest.mark.parametrize("check", CHECK_IDS)
def test_every_failed_check_has_english_and_hindi_reasons_and_a_field(
    main_bill: ExtractionResult, check: str
) -> None:
    changes, kwargs = _mutations(main_bill)[check]
    outcome = run(main_bill.model_copy(update=changes), **kwargs)[check]
    assert not outcome.passed and not outcome.skipped, outcome
    assert outcome.reason_en and outcome.reason_en.strip()
    assert outcome.reason_hi and outcome.reason_hi.strip()
    assert has_devanagari(outcome.reason_hi)
    assert not has_devanagari(outcome.reason_en)
    assert outcome.reason_en != outcome.reason_hi
    assert outcome.field and outcome.message_key


def test_every_message_template_exists_in_english_and_hindi() -> None:
    assert MESSAGES
    for key, message in MESSAGES.items():
        assert message.en.strip() and message.hi.strip(), key
        assert has_devanagari(message.hi), key
    # Every check id has at least one message.
    for check in CHECK_IDS:
        assert any(key.startswith(f"{check}.") for key in MESSAGES), check


def test_several_failures_at_once_all_carry_both_reasons(main_bill: ExtractionResult) -> None:
    e = main_bill.model_copy(
        update={"total": D("15271.00"), "bill_number": "ABC", "bill_date": date(2027, 1, 1)}
    )
    failed = failing_checks(run(e).values())
    assert {o.check for o in failed} == {"total_math", "bill_number", "future_date"}
    for outcome in failed:
        assert outcome.reason_en and has_devanagari(outcome.reason_hi) and outcome.field


# ---- 9.3: no model call and no network call -----------------------------------------------


def test_network_block_fixture_really_blocks_sockets(network_blocked: None) -> None:
    with pytest.raises(AssertionError, match="network access"):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    with pytest.raises(AssertionError, match="network access"):
        socket.create_connection(("example.com", 80))


def test_rules_run_with_the_network_blocked(
    network_blocked: None,
    main_bill: ExtractionResult,
    faulty_bill: ExtractionResult,
    typo_bill: ExtractionResult,
) -> None:
    assert failing_checks(run(main_bill).values()) == []
    assert [o.check for o in failing_checks(run(faulty_bill).values())] == ["total_math"]
    assert failing_checks(run(typo_bill).values()) == []
    # Non-GST path and a failing path with every message rendered.
    assert all(run(main_bill, bill_type="kacha")[c].skipped for c in GST_ONLY_CHECKS)
    broken = main_bill.model_copy(update={"supplier_gstin": "bad", "buyer_gstin": None, "total": D("1")})
    assert len(failing_checks(run(broken).values())) >= 3


def test_rules_modules_import_no_network_or_model_library() -> None:
    forbidden = {
        "socket", "http", "urllib", "urllib3", "requests", "httpx", "aiohttp", "openai",
        "anthropic", "google", "huggingface_hub", "sqlalchemy", "app.extractors", "app.providers",
    }  # fmt: skip
    for path in sorted((BACKEND / "app" / "rules").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            for name in names:
                top = name.split(".")[0]
                assert name not in forbidden and top not in forbidden, (path.name, name)


# ---- 9.7: place-of-supply exception -------------------------------------------------------


def test_sez_supplier_is_flagged_for_place_of_supply_review(main_bill: ExtractionResult) -> None:
    e = main_bill.model_copy(update={"supplier_name": "Om Sai Provisions (SEZ Unit)"})
    outcome = run(e)["tax_type"]
    assert not outcome.passed and not outcome.skipped
    assert outcome.message_key == "tax_type.place_of_supply_review"
    assert outcome.params["exception"] == "sez"
    assert outcome.field
    assert outcome.reason_en and has_devanagari(outcome.reason_hi)
    assert "Special Economic Zone" in outcome.reason_en
    # Nothing else is blamed: the flag is on tax_type only.
    assert [o.check for o in failing_checks(run(e).values())] == ["tax_type"]


def test_special_state_code_is_flagged_even_with_igst_charged(main_bill: ExtractionResult) -> None:
    # State code 99 (other territory or centre) is a listed exception.
    e = main_bill.model_copy(update={"supplier_gstin": "99QLHFO3278C3ZJ"})
    outcome = run(e)["tax_type"]
    assert not outcome.passed
    assert outcome.params["exception"] == "special_state_code"


def test_exception_list_is_data_and_can_be_replaced(main_bill: ExtractionResult) -> None:
    e = main_bill.model_copy(update={"supplier_name": "Om Sai SEZ Traders"})
    assert not run(e)["tax_type"].passed
    # With no exceptions configured the usual state rule applies, and IGST across states passes.
    outcomes = run_checks(e, SHOP, [], [], TODAY, exceptions=())
    assert next(o for o in outcomes if o.check == "tax_type").passed
    assert {x.key for x in DEFAULT_EXCEPTIONS} >= {"special_state_code", "sez"}


def test_bill_without_an_exception_is_not_flagged(main_bill: ExtractionResult) -> None:
    assert run(main_bill)["tax_type"].passed


# ---- 11.5: unregistered or composition supplier -------------------------------------------


@pytest.mark.parametrize("registration", ["unregistered", "composition"])
def test_unregistered_or_composition_supplier_is_a_non_gst_purchase(
    main_bill: ExtractionResult, registration: str
) -> None:
    # Even with a broken GSTIN and tax type, the GST-only checks are skipped, not failed.
    e = main_bill.model_copy(
        update={"supplier_gstin": "garbage", "buyer_gstin": None, "igst": None, "cgst": D("1")}
    )
    outcomes = run(e, supplier_registration=registration)
    for check in GST_ONLY_CHECKS:
        assert outcomes[check].skipped and outcomes[check].passed, check
    for check in ("line_math", "taxable_sum", "bill_number", "future_date", "duplicate"):
        assert not outcomes[check].skipped, check
    # The totals no longer add up with the changed tax, and total_math still reports it.
    assert not outcomes["total_math"].passed
