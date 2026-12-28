"""The individual accounting checks (requirement 9).

Every check is a pure function. It reads an ``ExtractionResult`` (plus a little context such as
the shop, the rate table, existing bill keys or ``today``) and returns one ``CheckOutcome``.
Nothing here calls a model, touches the network, reads the clock or reads the database. All money
and quantity arithmetic uses ``Decimal``.

``run_checks`` (task 5.7) combines these with ``gstin_checksum``, skips checks for non-GST
purchases and builds the field-to-recheck map.

Conventions
-----------
* A passing check has ``passed=True``. A check that could not be run has ``passed=True`` and
  ``skipped=True`` and carries no reason. Missing input never passes silently: a value the check
  needs is reported as a failure with its own message, unless another check already owns that
  failure (for example, a missing bill date is owned by ``future_date``).
* ``field`` names the extraction field to highlight. Fields of a line are written
  ``lines[<index>].<name>`` with a zero-based index, as in ``lines[2].amount``. The messages show
  the line number one-based.
* ``reason_en`` and ``reason_hi`` come from ``rules/messages.py``. ``params`` keeps the values
  used to build them, so the text can be rendered again later.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import BaseModel, Field

from app.rules import financial_year as fy
from app.rules.gst_rates import rate_for
from app.rules.messages import render_both
from app.rules.place_of_supply import PlaceOfSupplyException, find_exception
from app.schemas.extraction import ExtractionResult

ZERO = Decimal("0")
PAISA = Decimal("0.01")

#: line_math: allowed difference between ``quantity * rate - discount`` and the line amount.
LINE_TOLERANCE = Decimal("0.01")
#: tax_rate: allowed difference per rate group between printed tax and ``taxable * rate / 100``.
TAX_RATE_TOLERANCE = Decimal("0.05")
#: total_math: largest allowed absolute round off.
MAX_ROUND_OFF = Decimal("1")

_DIGITS = frozenset("0123456789")


# ---- result and context types -------------------------------------------------------------


class GstinFix(BaseModel):
    """A GSTIN repair that was applied and must be shown to the user (requirements 8.9, 8.10)."""

    original: str
    fixed: str
    reason: str


class CheckOutcome(BaseModel):
    """Result of one check on one bill."""

    check: str
    passed: bool
    skipped: bool = False
    field: str | None = None
    message_key: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    reason_en: str | None = None
    reason_hi: str | None = None
    fix: GstinFix | None = None


@dataclass(frozen=True)
class ShopContext:
    """The shop that owns the bill, which is the buyer. ``gstin`` is the Shop GSTIN."""

    gstin: str

    @property
    def state_code(self) -> str | None:
        return _state_code(self.gstin)


@dataclass(frozen=True)
class ExistingBillKey:
    """Identity of a bill already on file for the same shop, used by ``duplicate``.

    The caller passes posted and in-review bills only (not rejected ones) and leaves out the bill
    being checked. ``bill_number`` may be raw or already normalised. ``financial_year`` is the
    stored form, ``"2026-27"``.
    """

    supplier_gstin: str | None
    supplier_name: str | None
    bill_number: str
    financial_year: str


# ---- helpers ------------------------------------------------------------------------------


def _passed(check: str) -> CheckOutcome:
    return CheckOutcome(check=check, passed=True)


def _skipped(check: str) -> CheckOutcome:
    return CheckOutcome(check=check, passed=True, skipped=True)


def _failed(check: str, key: str, field: str | None, params: Mapping[str, Any] | None = None) -> CheckOutcome:
    values = dict(params or {})
    en, hi = render_both(key, values)
    return CheckOutcome(
        check=check,
        passed=False,
        field=field,
        message_key=key,
        params=values,
        reason_en=en,
        reason_hi=hi,
    )


def _paisa(value: Decimal) -> Decimal:
    return value.quantize(PAISA, rounding=ROUND_HALF_UP)


def _state_code(gstin: str | None) -> str | None:
    text = (gstin or "").strip()
    if len(text) >= 2 and text[:2].isascii() and text[:2].isdigit():
        return text[:2]
    return None


def _clean_gstin(gstin: str | None) -> str:
    return (gstin or "").strip().upper()


def _total_tax(e: ExtractionResult) -> Decimal:
    return sum((v for v in (e.cgst, e.sgst, e.igst) if v is not None), ZERO)


def _tax_field(e: ExtractionResult) -> str:
    """Field to highlight for a tax amount problem."""
    if e.igst:
        return "igst"
    if e.cgst or e.sgst:
        return "cgst" if e.cgst else "sgst"
    return "igst"


def normalise_bill_number(value: str) -> str:
    """Uppercase, drop spaces, ``-`` and ``/``, then drop leading zeros (requirement 15.7).

    ``"TI/26-27/0555"`` becomes ``"TI26270555"`` and ``"0555"`` becomes ``"555"``.
    """
    text = "".join(ch for ch in value.upper() if not ch.isspace() and ch not in "-/")
    stripped = text.lstrip("0")
    return stripped if stripped or not text else "0"


def _name_key(name: str | None) -> str:
    return " ".join((name or "").casefold().split())


# ---- buyer_gstin (9.4) --------------------------------------------------------------------


def buyer_gstin(extraction: ExtractionResult, shop: ShopContext) -> CheckOutcome:
    """The buyer GSTIN on the bill must equal the Shop GSTIN, or the credit is not eligible."""
    shop_gstin = _clean_gstin(shop.gstin)
    printed = _clean_gstin(extraction.buyer_gstin)
    if not printed:
        return _failed("buyer_gstin", "buyer_gstin.missing", "buyer_gstin", {"shop_gstin": shop_gstin})
    if printed != shop_gstin:
        return _failed(
            "buyer_gstin",
            "buyer_gstin.mismatch",
            "buyer_gstin",
            {"gstin": printed, "shop_gstin": shop_gstin},
        )
    return _passed("buyer_gstin")


# ---- tax_type (9.5, 9.6, 9.7) -------------------------------------------------------------


def tax_type(
    extraction: ExtractionResult,
    shop: ShopContext,
    exceptions: Iterable[PlaceOfSupplyException] | None = None,
) -> CheckOutcome:
    """Same state expects CGST plus SGST, another state expects IGST.

    The supplier state is the first two digits of the supplier GSTIN. The buyer state is the
    shop's state, because the shop is the buyer. When a place-of-supply exception may apply, the
    check fails with a review message instead of judging by state codes alone. When the supplier
    state cannot be read, the check is skipped (``gstin_checksum`` reports the GSTIN).
    """
    supplier_state = _state_code(extraction.supplier_gstin)
    buyer_state = shop.state_code
    if supplier_state is None or buyer_state is None:
        return _skipped("tax_type")

    hints = [extraction.supplier_name or "", *(line.name or "" for line in extraction.lines)]
    found = (
        find_exception(extraction.supplier_gstin, shop.gstin, hints)
        if exceptions is None
        else find_exception(extraction.supplier_gstin, shop.gstin, hints, exceptions)
    )
    if found is not None:
        return _failed(
            "tax_type",
            "tax_type.place_of_supply_review",
            _tax_field(extraction),
            {
                "exception": found.key,
                "description_en": found.description_en,
                "description_hi": found.description_hi,
            },
        )

    params = {"supplier_state": supplier_state, "buyer_state": buyer_state}
    if supplier_state == buyer_state:
        if extraction.igst:
            return _failed("tax_type", "tax_type.cgst_sgst_expected", "igst", params)
    elif extraction.cgst or extraction.sgst:
        return _failed(
            "tax_type", "tax_type.igst_expected", "cgst" if extraction.cgst else "sgst", params
        )
    return _passed("tax_type")


# ---- line_math (9.8) ----------------------------------------------------------------------


def line_math(extraction: ExtractionResult) -> CheckOutcome:
    """For each line, ``quantity * rate - discount`` equals the amount within ₹0.01.

    A missing discount is zero. A line whose quantity, rate or amount is missing cannot be
    checked and fails with the ``incomplete`` message. The first failing line is reported.
    """
    for index, line in enumerate(extraction.lines):
        for name in ("quantity", "rate", "amount"):
            if getattr(line, name) is None:
                return _failed(
                    "line_math",
                    "line_math.incomplete",
                    f"lines[{index}].{name}",
                    {"line": index + 1},
                )
        assert line.quantity is not None and line.rate is not None and line.amount is not None
        discount = line.discount if line.discount is not None else ZERO
        expected = line.quantity * line.rate - discount
        if abs(expected - line.amount) > LINE_TOLERANCE:
            return _failed(
                "line_math",
                "line_math.mismatch",
                f"lines[{index}].amount",
                {
                    "line": index + 1,
                    "quantity": line.quantity,
                    "rate": line.rate,
                    "discount": discount,
                    "expected": expected,
                    "actual": line.amount,
                },
            )
    return _passed("line_math")


# ---- taxable_sum (9.9) --------------------------------------------------------------------


def taxable_sum(extraction: ExtractionResult) -> CheckOutcome:
    """Line amounts, less the bill discount, plus taxable charges, equal the taxable value.

    Compared to the paisa. ``other_charges`` is treated as taxable. Missing lines, a missing line
    amount or a missing taxable value fail with the ``unreadable`` message.
    """
    amounts = [line.amount for line in extraction.lines]
    if not amounts or extraction.taxable_value is None:
        return _failed("taxable_sum", "taxable_sum.unreadable", "taxable_value")
    for index, amount in enumerate(amounts):
        if amount is None:
            return _failed("taxable_sum", "taxable_sum.unreadable", f"lines[{index}].amount")
    expected = (
        sum((a for a in amounts if a is not None), ZERO)
        - (extraction.bill_discount or ZERO)
        + (extraction.other_charges or ZERO)
    )
    expected = _paisa(expected)
    actual = _paisa(extraction.taxable_value)
    if expected != actual:
        return _failed(
            "taxable_sum",
            "taxable_sum.mismatch",
            "taxable_value",
            {"expected": expected, "actual": actual},
        )
    return _passed("taxable_sum")


# ---- tax_rate (9.10, 9.17) ----------------------------------------------------------------


def _row_rate(row: Any) -> Decimal | None:
    value = row.get("rate") if isinstance(row, Mapping) else getattr(row, "rate", None)
    return None if value is None else Decimal(value)


def tax_rate(extraction: ExtractionResult, rates: Iterable[Any] = ()) -> CheckOutcome:
    """Printed tax equals taxable value times the GST rate, within ₹0.05 per rate group.

    Lines are grouped by their printed ``gst_rate``. A line with no printed rate takes the rate in
    force on the bill date from ``rates`` (matched on HSN, requirement 9.17). If neither gives a
    rate the check fails with ``missing_rate``.

    The extraction holds one tax total per bill, not one per rate group. The expected tax is
    therefore summed over the groups and compared with ``cgst + sgst + igst``, with ₹0.05 allowed
    for each group. A bill discount or taxable charge is spread over the groups in proportion to
    their line amounts, so that the groups add up to the printed taxable value. A line with no
    amount adds nothing to its group (``taxable_sum`` and ``line_math`` report it).
    """
    if not extraction.lines:
        return _skipped("tax_rate")

    table = list(rates)
    groups: dict[Decimal, Decimal] = {}
    for index, line in enumerate(extraction.lines):
        rate = line.gst_rate
        if rate is None and extraction.bill_date is not None and line.hsn and table:
            row = rate_for(table, line.hsn, extraction.bill_date)
            rate = _row_rate(row) if row is not None else None
        if rate is None:
            return _failed("tax_rate", "tax_rate.missing_rate", f"lines[{index}].gst_rate")
        groups[rate] = groups.get(rate, ZERO) + (line.amount or ZERO)

    lines_total = sum(groups.values(), ZERO)
    taxable_value = extraction.taxable_value
    if len(groups) == 1:
        (only_rate,) = groups
        base = taxable_value if taxable_value is not None else lines_total
        expected = base * only_rate / 100
        shown_rate = only_rate
    else:
        scale_to = taxable_value if taxable_value is not None else lines_total
        if lines_total == 0 or scale_to == lines_total:
            adjusted = dict(groups)
        else:
            adjusted = {r: g * scale_to / lines_total for r, g in groups.items()}
        expected = sum((g * r / 100 for r, g in adjusted.items()), ZERO)
        base = sum(adjusted.values(), ZERO)
        shown_rate = (expected * 100 / base).quantize(PAISA, rounding=ROUND_HALF_UP) if base else ZERO

    actual = _total_tax(extraction)
    allowed = TAX_RATE_TOLERANCE * len(groups)
    if abs(actual - expected) > allowed:
        return _failed(
            "tax_rate",
            "tax_rate.mismatch",
            _tax_field(extraction),
            {
                "rate": shown_rate,
                "taxable": base,
                "expected": _paisa(expected),
                "actual": actual,
            },
        )
    return _passed("tax_rate")


# ---- total_math (9.11, 9.12) --------------------------------------------------------------


def total_math(extraction: ExtractionResult) -> CheckOutcome:
    """Taxable value plus tax plus round off equals the total to the paisa, and ``|round_off| <= 1``.

    A missing round off is zero and a missing tax component is zero. A missing taxable value or
    total fails with the ``unreadable`` message. If both the sum and the round off are wrong, the
    sum is reported.
    """
    if extraction.taxable_value is None or extraction.total is None:
        field = "taxable_value" if extraction.taxable_value is None else "total"
        return _failed("total_math", "total_math.unreadable", field)
    round_off = extraction.round_off if extraction.round_off is not None else ZERO
    expected = _paisa(extraction.taxable_value + _total_tax(extraction) + round_off)
    actual = _paisa(extraction.total)
    if expected != actual:
        return _failed(
            "total_math", "total_math.mismatch", "total", {"expected": expected, "actual": actual}
        )
    if abs(round_off) > MAX_ROUND_OFF:
        return _failed(
            "total_math", "total_math.round_off_too_large", "round_off", {"round_off": round_off}
        )
    return _passed("total_math")


# ---- bill_number (9.13) -------------------------------------------------------------------


def bill_number(extraction: ExtractionResult) -> CheckOutcome:
    """The bill number must contain at least one digit (0 to 9)."""
    number = extraction.bill_number
    if number is None or not number.strip():
        return _failed("bill_number", "bill_number.missing", "bill_number")
    if not any(ch in _DIGITS for ch in number):
        return _failed("bill_number", "bill_number.no_digit", "bill_number", {"bill_number": number})
    return _passed("bill_number")


# ---- future_date (9.14) -------------------------------------------------------------------


def future_date(extraction: ExtractionResult, today: date) -> CheckOutcome:
    """The bill date must not be after ``today``. Today itself is allowed."""
    bill_date = extraction.bill_date
    if bill_date is None:
        return _failed("future_date", "future_date.missing", "bill_date")
    if bill_date > today:
        return _failed(
            "future_date",
            "future_date.after_today",
            "bill_date",
            {"bill_date": bill_date, "today": today},
        )
    return _passed("future_date")


# ---- duplicate (9.15, 9.16) ---------------------------------------------------------------


def _same_supplier(extraction: ExtractionResult, other: ExistingBillKey) -> bool:
    mine, theirs = _clean_gstin(extraction.supplier_gstin), _clean_gstin(other.supplier_gstin)
    if mine and theirs:
        return mine == theirs
    name = _name_key(extraction.supplier_name)
    return bool(name) and name == _name_key(other.supplier_name)


def duplicate(extraction: ExtractionResult, existing: Iterable[ExistingBillKey]) -> CheckOutcome:
    """Fail when an existing bill has the same supplier, normalised bill number and financial year.

    The financial year comes from the bill date (1 April to 31 March). Suppliers are the same when
    both GSTINs are present and equal, or, if a GSTIN is missing on either side, when the supplier
    names match ignoring case and spacing. The check is skipped when the bill number, bill date or
    supplier is unreadable, because other checks report those.
    """
    number = extraction.bill_number
    if number is None or not number.strip() or extraction.bill_date is None:
        return _skipped("duplicate")
    if not _clean_gstin(extraction.supplier_gstin) and not _name_key(extraction.supplier_name):
        return _skipped("duplicate")

    year = fy.financial_year(extraction.bill_date)
    norm = normalise_bill_number(number)
    for other in existing:
        if (
            other.financial_year == year
            and normalise_bill_number(other.bill_number) == norm
            and _same_supplier(extraction, other)
        ):
            return _failed(
                "duplicate",
                "duplicate.exists",
                "bill_number",
                {"bill_number": number, "financial_year": year},
            )
    return _passed("duplicate")
