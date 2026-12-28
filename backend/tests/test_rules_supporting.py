"""Unit tests for the supporting rule modules (task 5.5).

Requirements: 9.7, 9.16, 9.17, 9.20.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.rules import financial_year as fy
from app.rules import messages
from app.rules.gst_rates import GstRateRow, rate_for
from app.rules.place_of_supply import DEFAULT_EXCEPTIONS, PlaceOfSupplyException, find_exception

D = Decimal


# ---- financial year (9.16) ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 4, 1), "2026-27"),
        (date(2027, 3, 31), "2026-27"),
        (date(2027, 4, 1), "2027-28"),
        (date(2026, 3, 31), "2025-26"),
        (date(2026, 10, 3), "2026-27"),
        (date(2099, 5, 1), "2099-00"),
    ],
)
def test_financial_year_runs_april_to_march(day: date, expected: str) -> None:
    assert fy.financial_year(day) == expected


def test_short_label_and_bounds() -> None:
    assert fy.short_label("2026-27") == "26-27"
    assert fy.bounds("2026-27") == (date(2026, 4, 1), date(2027, 3, 31))


@pytest.mark.parametrize("bad", ["26-27", "2026-28", "2026/27", ""])
def test_bad_label_rejected(bad: str) -> None:
    assert not fy.is_valid_label(bad)
    with pytest.raises(ValueError):
        fy.short_label(bad)


# ---- GST rates (9.17) ---------------------------------------------------------------------

TABLE = [
    GstRateRow("Pulses (pre-packed)", D("0.00"), date(2017, 7, 1), hsn_prefix="0713"),
    GstRateRow("Pulses (pre-packed)", D("5.00"), date(2022, 7, 18), hsn_prefix="0713"),
    GstRateRow("Sugar", D("5.00"), date(2017, 7, 1), hsn_prefix="1701"),
    GstRateRow("Sugar", D("12.00"), date(2030, 1, 1), hsn_prefix="1701", effective_to=date(2030, 12, 31)),
    GstRateRow("Sugar fine", D("18.00"), date(2017, 7, 1), hsn_prefix="170199"),
]


def test_rate_for_uses_latest_effective_from_not_after_date() -> None:
    assert rate_for(TABLE, "07131010", date(2022, 7, 17)).rate == D("0.00")
    assert rate_for(TABLE, "07131010", date(2022, 7, 18)).rate == D("5.00")
    assert rate_for(TABLE, "07131010", date(2026, 10, 3)).rate == D("5.00")


def test_rate_for_before_any_row_or_unknown_key_is_none() -> None:
    assert rate_for(TABLE, "07131010", date(2017, 6, 30)) is None
    assert rate_for(TABLE, "9999", date(2026, 10, 3)) is None
    assert rate_for(TABLE, "", date(2026, 10, 3)) is None


def test_rate_for_respects_effective_to_and_prefers_longer_prefix() -> None:
    assert rate_for(TABLE, "1701", date(2031, 1, 1)).rate == D("5.00")
    assert rate_for(TABLE, "170199", date(2026, 1, 1)).rate == D("18.00")
    assert rate_for(TABLE, "170111", date(2026, 1, 1)).rate == D("5.00")


def test_rate_for_matches_category_and_mappings() -> None:
    rows = [{"category": "Mustard oil", "hsn_prefix": None, "rate": D("5.00"), "effective_from": date(2017, 7, 1)}]
    assert rate_for(rows, "mustard OIL", date(2026, 1, 1))["rate"] == D("5.00")


# ---- place of supply (9.7) ----------------------------------------------------------------


def test_no_exception_for_ordinary_bill() -> None:
    assert find_exception("10QLHFO3278C3ZJ", "36RUCPK1142D2ZQ", ["Om Sai Provisions", "Moong Dal"]) is None


def test_exception_by_state_code_and_keyword() -> None:
    assert find_exception("97ABCDE1234F1Z5", "36RUCPK1142D2ZQ").key == "special_state_code"
    assert find_exception("10QLHFO3278C3ZJ", "36RUCPK1142D2ZQ", ["Supply to SEZ unit"]).key == "sez"
    assert find_exception("10QLHFO3278C3ZJ", "36RUCPK1142D2ZQ", ["Imported dates"]) is None


def test_exception_list_is_configurable() -> None:
    custom = (PlaceOfSupplyException("x", "an x case", "x मामला", keywords=("moong",)),)
    assert find_exception("10QLHFO3278C3ZJ", "36RUCPK1142D2ZQ", ["Moong Dal"], custom).key == "x"
    assert find_exception("97ABCDE1234F1Z5", "36RUCPK1142D2ZQ", [], custom) is None
    assert DEFAULT_EXCEPTIONS


# ---- messages (9.20) ----------------------------------------------------------------------

SAMPLE_PARAMS = {
    "label": "supplier",
    "gstin": "10QLHFO3278C3ZJ",
    "expected": D("15270.00"),
    "actual": D("15271.00"),
    "original": "1OQLHFO3278C3ZJ",
    "fixed": "10QLHFO3278C3ZJ",
    "shop_gstin": "36RUCPK1142D2ZQ",
    "supplier_state": "10",
    "buyer_state": "36",
    "description_en": "an SEZ supply",
    "description_hi": "SEZ आपूर्ति",
    "line": 2,
    "quantity": D("12"),
    "rate": D("5.00"),
    "discount": D("0"),
    "taxable": D("1344.00"),
    "round_off": D("1.50"),
    "bill_number": "TI/ABC",
    "bill_date": date(2026, 12, 1),
    "today": date(2026, 11, 15),
    "financial_year": "2026-27",
}


def test_every_check_has_messages_and_every_message_has_both_languages() -> None:
    prefixes = {key.split(".")[0] for key in messages.MESSAGES}
    assert prefixes == set(messages.CHECK_IDS)
    for key, message in messages.MESSAGES.items():
        assert message.en.strip() and message.hi.strip(), key
        en, hi = messages.render_both(key, SAMPLE_PARAMS)
        assert en.strip() and hi.strip(), key
        assert "{" not in en and "{" not in hi, key
        assert any("\u0900" <= ch <= "\u097f" for ch in hi), key


def test_money_and_percent_formatting() -> None:
    assert messages.format_inr(D("14771")) == "₹14,771.00"
    assert messages.format_inr(D("1234567.5")) == "₹12,34,567.50"
    assert messages.format_inr(D("-0.2")) == "-₹0.20"
    assert messages.format_percent(D("5.00")) == "5%"
    assert messages.format_percent(D("2.50")) == "2.5%"


def test_total_math_reason_for_faulty_sample_bill() -> None:
    en, hi = messages.render_both("total_math.mismatch", {"expected": D("15270.00"), "actual": D("15271.00")})
    assert "₹15,270.00" in en and "₹15,271.00" in en
    assert "₹15,270.00" in hi and "₹15,271.00" in hi


def test_party_label_is_translated_and_unknown_key_or_param_raises() -> None:
    en, hi = messages.render_both("gstin_checksum.missing", {"label": "buyer"})
    assert "buyer" in en and "खरीदार" in hi
    with pytest.raises(KeyError):
        messages.render("nope.nothing", {}, "en")
    with pytest.raises(KeyError):
        messages.render("duplicate.exists", {"bill_number": "1"}, "en")
