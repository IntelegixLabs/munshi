"""``run_checks``: every check on one bill, plus non-GST handling and the Reread field map.

Requirements 9.1, 9.20, 11.2, 11.3, 11.4, 11.5 and 8.9, 8.10.

Everything here is pure. No model call, no network, no clock (``today`` is passed in), no database.

What ``run_checks`` does
------------------------
1. ``gstin_checksum`` looks at the supplier GSTIN with ``rules/gstin.py``.

   * valid: passes.
   * ``type_fixed`` (an O/0 or I/1 mix-up fixed by character position): passes and carries a
     ``GstinFix`` (original, fixed, reason) so the screen can show it (8.9, 8.10). The other checks
     then run on the fixed GSTIN. Use ``apply_gstin_fix`` to get the stored ``ExtractionResult``.
   * ``checksum_only`` (a change passes the checksum but the position rule does not support it):
     never applied. The check fails, so the pipeline can Reread ``supplier_gstin`` or flag the bill.
   * anything else: fails with a bad format, bad checksum or missing message.

2. ``buyer_gstin``, ``tax_type``, ``line_math``, ``taxable_sum``, ``tax_rate``, ``total_math``,
   ``bill_number``, ``future_date`` and ``duplicate`` from ``rules/checks.py``.

3. For a non-GST purchase (``bill_type`` other than ``tax_invoice``, or an unregistered or
   composition supplier) ``gstin_checksum``, ``buyer_gstin``, ``tax_type`` and ``tax_rate`` come
   back as ``skipped=True`` outcomes. The other checks still run (11.2, 11.3).

Outcomes always come back in the order of ``CHECK_IDS``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from datetime import date
from typing import Any, Literal

from app.rules import checks, gstin
from app.rules.checks import CheckOutcome, ExistingBillKey, GstinFix, ShopContext
from app.rules.messages import CHECK_IDS, render_both
from app.rules.place_of_supply import PlaceOfSupplyException
from app.schemas.extraction import ExtractionResult

SupplierRegistration = Literal["regular", "composition", "unregistered"]

#: Checks that make no sense without GST details (requirement 11.2).
GST_ONLY_CHECKS: tuple[str, ...] = ("gstin_checksum", "buyer_gstin", "tax_type", "tax_rate")

#: Registrations that make a purchase a Non_GST_Purchase (requirement 11.5).
NON_GST_REGISTRATIONS = frozenset({"composition", "unregistered"})

#: Check id -> extraction fields to ask ``reread`` for when that check fails (requirement 10.1).
#: Line fields (``lines[<index>].<name>``) depend on the failing line, so ``fields_to_reread``
#: adds them from the outcome. This table holds only the fields that do not.
RECHECK_FIELDS: dict[str, tuple[str, ...]] = {
    "gstin_checksum": ("supplier_gstin",),
    "buyer_gstin": ("buyer_gstin",),
    "tax_type": ("supplier_gstin", "cgst", "sgst", "igst"),
    "line_math": (),
    "taxable_sum": ("taxable_value", "bill_discount", "other_charges"),
    "tax_rate": ("taxable_value", "cgst", "sgst", "igst"),
    "total_math": ("taxable_value", "cgst", "sgst", "igst", "round_off", "total"),
    "bill_number": ("bill_number",),
    "future_date": ("bill_date",),
    "duplicate": ("bill_number", "bill_date", "supplier_gstin"),
}

_LINE_FIELD = re.compile(r"^lines\[(\d+)\]\.([A-Za-z_]+)$")
_LINE_MATH_FIELDS = ("quantity", "rate", "discount", "amount")


# ---- non-GST purchases --------------------------------------------------------------------


def is_non_gst_purchase(bill_type: str | None, supplier_registration: str | None = None) -> bool:
    """True for a kacha bill, a bill of supply, or a bill from an unregistered or composition supplier.

    An unknown bill type (``None``) is treated as a tax invoice, so nothing is skipped by accident.
    """
    if bill_type is not None and bill_type != "tax_invoice":
        return True
    return (supplier_registration or "regular") in NON_GST_REGISTRATIONS


# ---- gstin_checksum -----------------------------------------------------------------------


def _clean(value: str | None) -> str:
    return (value or "").strip().upper()


def _gstin_failure(key: str, params: dict[str, Any]) -> CheckOutcome:
    params = {"label": "supplier", **params}
    en, hi = render_both(key, params)
    return CheckOutcome(
        check="gstin_checksum",
        passed=False,
        field="supplier_gstin",
        message_key=key,
        params=params,
        reason_en=en,
        reason_hi=hi,
    )


def gstin_checksum(extraction: ExtractionResult) -> CheckOutcome:
    """Check the supplier GSTIN format and check character, repairing safe type mix-ups.

    See the module docstring for the three possible results. The extraction is not changed.
    """
    text = _clean(extraction.supplier_gstin)
    if not text:
        return _gstin_failure("gstin_checksum.missing", {})
    if gstin.is_valid(text):
        return CheckOutcome(check="gstin_checksum", passed=True)

    fix = gstin.propose_fix(text)
    if fix.status == "type_fixed":
        params = {"label": "supplier", "original": fix.original, "fixed": fix.fixed}
        en, hi = render_both("gstin_checksum.auto_fixed", params)
        return CheckOutcome(
            check="gstin_checksum",
            passed=True,
            field="supplier_gstin",
            message_key="gstin_checksum.auto_fixed",
            params=params,
            reason_en=en,
            reason_hi=hi,
            fix=GstinFix(original=fix.original, fixed=fix.fixed, reason=fix.reason),
        )

    # checksum_only and none both fail. A checksum_only candidate is kept in ``params`` for
    # display or a Reread but is never applied.
    extra: dict[str, Any] = {}
    if fix.status == "checksum_only" and fix.candidate:
        extra["candidate"] = fix.candidate
    if gstin.PATTERN.fullmatch(text) is None:
        return _gstin_failure("gstin_checksum.bad_format", {"gstin": text, **extra})
    return _gstin_failure(
        "gstin_checksum.bad_checksum",
        {"gstin": text, "expected": gstin.check_char(text[:14]), **extra},
    )


def apply_gstin_fix(
    extraction: ExtractionResult, outcomes: CheckOutcome | Iterable[CheckOutcome]
) -> ExtractionResult:
    """Return a copy of ``extraction`` with a ``type_fixed`` supplier GSTIN applied.

    Only an outcome that carries a ``GstinFix`` whose ``original`` is the GSTIN on the bill is
    applied. A ``checksum_only`` result has no fix, so it never changes anything. When there is
    nothing to apply, the same object is returned.
    """
    items = [outcomes] if isinstance(outcomes, CheckOutcome) else list(outcomes)
    current = _clean(extraction.supplier_gstin)
    for outcome in items:
        fix = outcome.fix
        if outcome.check == "gstin_checksum" and fix is not None and fix.original == current:
            return extraction.model_copy(update={"supplier_gstin": fix.fixed})
    return extraction


# ---- run_checks ---------------------------------------------------------------------------


def _skipped(check: str) -> CheckOutcome:
    return CheckOutcome(check=check, passed=True, skipped=True)


def run_checks(
    extraction: ExtractionResult,
    shop: ShopContext,
    existing: Iterable[ExistingBillKey],
    rates: Iterable[Any],
    today: date,
    bill_type: str | None = None,
    supplier_registration: str | None = None,
    exceptions: Iterable[PlaceOfSupplyException] | None = None,
) -> list[CheckOutcome]:
    """Run every check on ``extraction`` and return one outcome per id in ``CHECK_IDS``.

    ``bill_type`` defaults to ``extraction.bill_type``. ``supplier_registration`` is the supplier
    party's ``registration`` (``regular``, ``composition`` or ``unregistered``). A non-GST purchase
    gets skipped outcomes for ``gstin_checksum``, ``buyer_gstin``, ``tax_type`` and ``tax_rate``.
    """
    kind = bill_type if bill_type is not None else extraction.bill_type
    non_gst = is_non_gst_purchase(kind, supplier_registration)

    working = extraction
    gstin_outcome: CheckOutcome | None = None
    if not non_gst:
        gstin_outcome = gstin_checksum(extraction)
        working = apply_gstin_fix(extraction, gstin_outcome)

    existing_keys = list(existing)
    rate_rows = list(rates)

    by_id: dict[str, CheckOutcome] = {
        "line_math": checks.line_math(working),
        "taxable_sum": checks.taxable_sum(working),
        "total_math": checks.total_math(working),
        "bill_number": checks.bill_number(working),
        "future_date": checks.future_date(working, today),
        "duplicate": checks.duplicate(working, existing_keys),
    }
    if non_gst:
        for check_id in GST_ONLY_CHECKS:
            by_id[check_id] = _skipped(check_id)
    else:
        assert gstin_outcome is not None
        by_id["gstin_checksum"] = gstin_outcome
        by_id["buyer_gstin"] = checks.buyer_gstin(working, shop)
        by_id["tax_type"] = checks.tax_type(working, shop, exceptions)
        by_id["tax_rate"] = checks.tax_rate(working, rate_rows)
    return [by_id[check_id] for check_id in CHECK_IDS]


# ---- Reread field map ---------------------------------------------------------------------


def fields_to_reread(outcomes: Sequence[CheckOutcome]) -> list[str]:
    """Extraction fields to pass to ``Extractor.reread`` for the failing checks.

    Skipped and passing outcomes add nothing. Each failing check adds its entries from
    ``RECHECK_FIELDS``. A failing ``line_math`` adds the quantity, rate, discount and amount of the
    failing line, and any other check that names a line field adds that field. Duplicates are
    dropped and the order is stable.
    """
    wanted: dict[str, None] = {}
    for outcome in outcomes:
        if outcome.passed or outcome.skipped:
            continue
        match = _LINE_FIELD.match(outcome.field or "")
        if outcome.check == "line_math" and match:
            for name in _LINE_MATH_FIELDS:
                wanted.setdefault(f"lines[{match.group(1)}].{name}", None)
        elif match:
            wanted.setdefault(outcome.field or "", None)
        for name in RECHECK_FIELDS.get(outcome.check, ()):
            wanted.setdefault(name, None)
    return list(wanted)


def failing_checks(outcomes: Iterable[CheckOutcome]) -> list[CheckOutcome]:
    """Outcomes that failed. A skipped outcome never counts as a failure."""
    return [o for o in outcomes if not o.passed and not o.skipped]
