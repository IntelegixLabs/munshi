"""Match posted books against GSTR-2B entries (requirements 15.6 to 15.13).

Pure functions, Decimal only. The caller passes the posted, credit-eligible bills of the shop
for the period as ``BookBill`` values and the parsed or stored GSTR-2B entries. Entries may be
``Gstr2bEntry`` values or database rows. Anything with the same attributes works, and the very
same objects come back in the result, so the caller can read ``entry.id`` when saving.

Every input lands in exactly one bucket:

* ``matched``       same GSTIN and normalised number, same date, every amount within 1.00
* ``mismatch``      same key, but the date or an amount differs (``diff`` names the fields)
* ``in_books_only`` a bill with no entry (this is the credit at risk)
* ``in_2b_only``    an entry with no bill
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Iterable, Sequence

from app.calc.debit_note import whatsapp_link
from app.calc.normalise import normalise_bill_number

TOLERANCE = Decimal("1.00")
_ZERO = Decimal("0.00")
_CENT = Decimal("0.01")
AMOUNT_FIELDS = ("taxable_value", "igst", "cgst", "sgst", "total")


@dataclass(frozen=True)
class BookBill:
    """A posted bill as the matcher sees it. Amounts are Decimal rupees."""

    bill_id: int
    supplier_gstin: str
    bill_number: str
    bill_date: date
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    total: Decimal
    credit_eligible: bool = True
    supplier_name: str = ""
    supplier_phone: str | None = None

    @property
    def tax(self) -> Decimal:
        return self.igst + self.cgst + self.sgst


@dataclass(frozen=True)
class MatchPair:
    """A bill and an entry that share the key. ``diff`` is empty for ``matched``."""

    bill: BookBill
    entry: Any
    bucket: str  # "matched" or "mismatch"
    diff: dict[str, dict[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class SupplierMessage:
    """Ready message for one supplier whose bills are missing from GSTR-2B."""

    supplier_gstin: str
    supplier_name: str
    supplier_phone: str | None
    bill_numbers: tuple[str, ...]
    credit_at_risk: Decimal
    message_en: str
    message_hi: str
    whatsapp_link_en: str | None
    whatsapp_link_hi: str | None


@dataclass(frozen=True)
class MatchResult:
    matched: list[MatchPair]
    mismatch: list[MatchPair]
    in_books_only: list[BookBill]
    in_2b_only: list[Any]
    credit_at_risk: Decimal
    supplier_messages: list[SupplierMessage]


def amounts_equal(a: Decimal, b: Decimal) -> bool:
    """Two amounts are equal when they differ by at most 1.00 (requirement 15.8)."""
    return abs(a - b) <= TOLERANCE


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(_CENT, ROUND_HALF_UP)


def _key(gstin: str, number: str) -> tuple[str, str]:
    return (gstin.strip().upper(), normalise_bill_number(number))


def compare(bill: BookBill, entry: Any) -> dict[str, dict[str, str]]:
    """Return the fields that differ between a bill and an entry. Empty means they agree."""
    diff: dict[str, dict[str, str]] = {}
    if bill.bill_date != entry.bill_date:
        diff["bill_date"] = {
            "books": bill.bill_date.isoformat(),
            "gstr2b": entry.bill_date.isoformat(),
        }
    for name in AMOUNT_FIELDS:
        books, reported = getattr(bill, name), getattr(entry, name)
        if not amounts_equal(books, reported):
            diff[name] = {
                "books": str(_money(books)),
                "gstr2b": str(_money(reported)),
                "difference": str(_money(reported - books)),
            }
    return diff


def credit_at_risk(bills: Iterable[BookBill]) -> Decimal:
    """Sum of the tax (IGST + CGST + SGST) of the credit-eligible bills given."""
    return _money(sum((b.tax for b in bills if b.credit_eligible), _ZERO))


def match(bills: Sequence[BookBill], entries: Sequence[Any]) -> MatchResult:
    """Place every bill and every entry in exactly one bucket."""
    pending: dict[tuple[str, str], list[Any]] = defaultdict(list)
    for entry in entries:
        pending[_key(entry.supplier_gstin, entry.bill_number)].append(entry)

    matched: list[MatchPair] = []
    mismatch: list[MatchPair] = []
    in_books_only: list[BookBill] = []

    for bill in bills:
        candidates = pending.get(_key(bill.supplier_gstin, bill.bill_number))
        if not candidates:
            in_books_only.append(bill)
            continue
        # Prefer a candidate that agrees fully, else take the first one.
        chosen = next((c for c in candidates if not compare(bill, c)), candidates[0])
        candidates.remove(chosen)
        diff = compare(bill, chosen)
        if diff:
            mismatch.append(MatchPair(bill, chosen, "mismatch", diff))
        else:
            matched.append(MatchPair(bill, chosen, "matched"))

    # Keep input order for the entries that nobody claimed.
    claimed = {id(p.entry) for p in matched} | {id(p.entry) for p in mismatch}
    in_2b_only = [e for e in entries if id(e) not in claimed]

    return MatchResult(
        matched=matched,
        mismatch=mismatch,
        in_books_only=in_books_only,
        in_2b_only=in_2b_only,
        credit_at_risk=credit_at_risk(in_books_only),
        supplier_messages=supplier_messages(in_books_only),
    )


def _fmt(amount: Decimal) -> str:
    return f"₹{_money(amount):,.2f}"


def supplier_messages(in_books_only: Iterable[BookBill], period: str | None = None) -> list[SupplierMessage]:
    """One English and Hindi message per supplier with credit-eligible bills missing from 2B."""
    groups: dict[str, list[BookBill]] = defaultdict(list)
    for bill in in_books_only:
        if bill.credit_eligible:
            groups[bill.supplier_gstin].append(bill)

    out: list[SupplierMessage] = []
    for gstin, group in groups.items():
        first = group[0]
        name = next((b.supplier_name for b in group if b.supplier_name), "") or gstin
        phone = next((b.supplier_phone for b in group if b.supplier_phone), None)
        numbers = tuple(b.bill_number for b in group)
        risk = credit_at_risk(group)
        listing = ", ".join(numbers)
        when = f" ({period})" if period else ""
        en = (
            f"Hello {name},\n"
            f"Your bill(s) {listing} do not show in my GSTR-2B{when}. "
            f"My tax credit of {_fmt(risk)} is held up. "
            "Please file them in your GSTR-1 so they reach my GSTR-2B. Thank you."
        )
        hi = (
            f"नमस्ते {name},\n"
            f"आपका बिल {listing} मेरे GSTR-2B{when} में नहीं दिख रहा। "
            f"मेरा {_fmt(risk)} का टैक्स क्रेडिट रुका हुआ है। "
            "कृपया इसे अपने GSTR-1 में भरें ताकि यह मेरे GSTR-2B में आ जाए। धन्यवाद।"
        )
        out.append(
            SupplierMessage(
                supplier_gstin=first.supplier_gstin,
                supplier_name=name,
                supplier_phone=phone,
                bill_numbers=numbers,
                credit_at_risk=risk,
                message_en=en,
                message_hi=hi,
                whatsapp_link_en=whatsapp_link(phone, en) if phone else None,
                whatsapp_link_hi=whatsapp_link(phone, hi) if phone else None,
            )
        )
    return out
