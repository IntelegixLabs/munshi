"""Books service: the monthly purchase report (requirements 11.4, 17.1, 17.2).

Only posted bills count. Money is ``Decimal`` with two places. The totals by GST rate and by
supplier are built by splitting each bill's own figures, so they always add up to the overall
totals. ``posted_bills_for_period`` is reused by the exports.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Bill, BillLine, Party

ZERO = Decimal("0.00")
_CENT = Decimal("0.01")
_PERIOD = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
UNKNOWN_SUPPLIER = "Unknown supplier"


def valid_period(period: str) -> bool:
    return bool(_PERIOD.match(period or ""))


def period_range(period: str) -> tuple[date, date]:
    """First day of the month and first day of the next month. Raises ``ValueError``."""
    m = _PERIOD.match(period or "")
    if not m:
        raise ValueError("Period must look like 2026-10 (YYYY-MM).")
    year, month = int(m.group(1)), int(m.group(2))
    nxt = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return date(year, month, 1), nxt


def money(value: Decimal | int | str | None) -> Decimal:
    return Decimal(value if value is not None else 0).quantize(_CENT, rounding=ROUND_HALF_UP)


@dataclass
class PostedBill:
    bill: Bill
    lines: list[BillLine]
    supplier: Party | None


def posted_bills_for_period(db: Session, shop_id: int, period: str) -> list[PostedBill]:
    """Posted bills of the shop dated in ``period`` (YYYY-MM), oldest first, with lines and supplier.
    Never returns another shop's data."""
    start, end = period_range(period)
    bills = list(
        db.scalars(
            select(Bill)
            .where(
                Bill.shop_id == shop_id,
                Bill.status == "posted",
                Bill.bill_date >= start,
                Bill.bill_date < end,
            )
            .order_by(Bill.bill_date, Bill.id)
        )
    )
    if not bills:
        return []
    ids = [b.id for b in bills]
    lines_by_bill: dict[int, list[BillLine]] = {i: [] for i in ids}
    for line in db.scalars(
        select(BillLine).where(BillLine.shop_id == shop_id, BillLine.bill_id.in_(ids)).order_by(BillLine.id)
    ):
        lines_by_bill[line.bill_id].append(line)
    party_ids = {b.party_id for b in bills if b.party_id is not None}
    parties = {}
    if party_ids:
        parties = {
            p.id: p for p in db.scalars(select(Party).where(Party.shop_id == shop_id, Party.id.in_(party_ids)))
        }
    return [PostedBill(b, lines_by_bill[b.id], parties.get(b.party_id)) for b in bills]


def bill_tax(bill: Bill) -> Decimal:
    return money(bill.cgst) + money(bill.sgst) + money(bill.igst)


def bill_credit(bill: Bill) -> Decimal:
    """Eligible tax credit of a bill. A non-GST purchase carries none (requirement 11.4)."""
    if bill.bill_type == "non_gst" or not bill.credit_eligible:
        return ZERO
    return bill_tax(bill)


def allocate(amount: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Split ``amount`` into paise-exact parts in proportion to ``weights`` (largest remainder),
    so the parts add up to ``amount`` exactly."""
    n = len(weights)
    if n == 0:
        return []
    total_w = sum(weights, Decimal(0))
    if total_w <= 0:
        weights, total_w = [Decimal(1)] * n, Decimal(n)
    cents = int((amount / _CENT).to_integral_value(rounding=ROUND_HALF_UP))
    sign = -1 if cents < 0 else 1
    cents = abs(cents)
    raw = [Decimal(cents) * w / total_w for w in weights]
    floors = [int(r) for r in raw]
    left = cents - sum(floors)
    order = sorted(range(n), key=lambda i: (raw[i] - floors[i], -i), reverse=True)
    for i in order[:left]:
        floors[i] += 1
    return [Decimal(sign * f) * _CENT for f in floors]


@dataclass
class _Bucket:
    bill_count: int = 0
    taxable_value: Decimal = ZERO
    tax: Decimal = ZERO
    eligible_credit: Decimal = ZERO
    total: Decimal = ZERO
    bills: set[int] = field(default_factory=set)

    def add(self, bill_id: int, taxable: Decimal, tax: Decimal, credit: Decimal, total: Decimal) -> None:
        self.bills.add(bill_id)
        self.taxable_value += taxable
        self.tax += tax
        self.eligible_credit += credit
        self.total += total


def _split_by_rate(pb: PostedBill) -> list[tuple[Decimal | None, Decimal, Decimal, Decimal, Decimal]]:
    """Split one bill into (gst_rate, taxable, tax, credit, total) parts, one per line rate."""
    bill = pb.bill
    taxable, tax, total = money(bill.taxable_value), bill_tax(bill), money(bill.total)
    credit_on = bill.bill_type != "non_gst" and bool(bill.credit_eligible)
    sums: dict[Decimal | None, Decimal] = {}
    for line in pb.lines:
        rate = Decimal(line.gst_rate).quantize(Decimal("0.01")) if line.gst_rate is not None else None
        sums[rate] = sums.get(rate, Decimal(0)) + Decimal(line.amount or 0)
    if not sums:
        sums = {None: Decimal(1)}
    rates = sorted(sums, key=lambda r: (r is None, r))
    amounts = [sums[r] for r in rates]
    tax_weights = [a * (r or Decimal(0)) for a, r in zip(amounts, rates)]
    if sum(tax_weights, Decimal(0)) <= 0:
        tax_weights = amounts
    taxable_parts = allocate(taxable, amounts)
    tax_parts = allocate(tax, tax_weights)
    other_parts = allocate(total - taxable - tax, amounts)
    out = []
    for r, t, x, o in zip(rates, taxable_parts, tax_parts, other_parts):
        out.append((r, t, x, x if credit_on else ZERO, t + x + o))
    return out


def monthly_report(db: Session, shop_id: int, period: str) -> dict:
    """The monthly report for ``period`` (YYYY-MM). Posted bills only."""
    posted = posted_bills_for_period(db, shop_id, period)
    by_rate: dict[Decimal | None, _Bucket] = {}
    by_supplier: dict[int | None, tuple[str, _Bucket]] = {}
    totals = _Bucket()
    for pb in posted:
        bill = pb.bill
        totals.add(bill.id, money(bill.taxable_value), bill_tax(bill), bill_credit(bill), money(bill.total))
        for rate, taxable, tax, credit, total in _split_by_rate(pb):
            by_rate.setdefault(rate, _Bucket()).add(bill.id, taxable, tax, credit, total)
        key = pb.supplier.id if pb.supplier else None
        name = pb.supplier.name if pb.supplier else UNKNOWN_SUPPLIER
        by_supplier.setdefault(key, (name, _Bucket()))[1].add(
            bill.id, money(bill.taxable_value), bill_tax(bill), bill_credit(bill), money(bill.total)
        )

    def row(b: _Bucket) -> dict:
        return {
            "bill_count": len(b.bills),
            "taxable_value": b.taxable_value,
            "tax": b.tax,
            "eligible_credit": b.eligible_credit,
            "total": b.total,
        }

    return {
        "period": period,
        "bill_count": len(totals.bills),
        "total_purchases": totals.total,
        "taxable_value": totals.taxable_value,
        "total_tax": totals.tax,
        "eligible_credit": totals.eligible_credit,
        "by_gst_rate": [
            {"gst_rate": r, **row(b)} for r, b in sorted(by_rate.items(), key=lambda kv: (kv[0] is None, kv[0]))
        ],
        "by_supplier": [
            {"supplier_id": k, "supplier_name": n, **row(b)}
            for k, (n, b) in sorted(by_supplier.items(), key=lambda kv: (-kv[1][1].total, kv[1][0]))
        ],
    }
