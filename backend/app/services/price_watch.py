"""Price watch (Requirement 18).

* ``record_prices`` writes one ``price_history`` row per item of a bill when it is posted.
* ``backfill_prices`` does the same for bills that were posted before price watch existed (the
  seeded bill). It only uses lines that already point to an item or whose name matches an item,
  never creates items, and skips a bill and item that already have a row, so it can run on every
  listing.
* ``price_changes`` compares the latest rate of each item with the one before it.

Nothing here commits. The caller commits.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import clock
from app.calc import price_watch as calc
from app.models import Bill, BillLine, Item, Party, PriceHistory
from app.schemas.items import MarginEffect, PriceChangeOut, PricePointOut
from app.services.delivery import _item_for_line  # match an item by name, or create it


def _covered(session: Session, shop_id: int) -> set[tuple[int | None, int]]:
    rows = session.execute(
        select(PriceHistory.bill_id, PriceHistory.item_id).where(PriceHistory.shop_id == shop_id)
    )
    return {(b, i) for b, i in rows}


def record_prices(session: Session, shop_id: int, bill: Bill) -> int:
    """Write a ``price_history`` row for every priced line of ``bill``. Returns rows added."""
    covered = _covered(session, shop_id)
    on_date = bill.bill_date or clock.today()
    lines = session.scalars(
        select(BillLine)
        .where(BillLine.bill_id == bill.id, BillLine.shop_id == shop_id)
        .order_by(BillLine.id)
    )
    added = 0
    for line in lines:
        if line.rate is None or not ((line.name or "").strip() or line.item_id):
            continue
        item = _item_for_line(session, shop_id, line)
        if (bill.id, item.id) in covered:
            continue
        session.add(
            PriceHistory(
                shop_id=shop_id,
                item_id=item.id,
                party_id=bill.party_id,
                bill_id=bill.id,
                rate=line.rate,
                on_date=on_date,
            )
        )
        covered.add((bill.id, item.id))
        added += 1
    session.flush()
    return added


def backfill_prices(session: Session, shop_id: int) -> int:
    """Add the missing ``price_history`` rows of posted bills. Idempotent. Returns rows added."""
    covered = _covered(session, shop_id)
    items_by_name = {
        i.name.strip().lower(): i.id
        for i in session.scalars(select(Item).where(Item.shop_id == shop_id))
    }
    item_ids = set(items_by_name.values())
    rows = session.execute(
        select(BillLine, Bill)
        .join(Bill, Bill.id == BillLine.bill_id)
        .where(
            BillLine.shop_id == shop_id,
            Bill.shop_id == shop_id,
            Bill.status == "posted",
            Bill.bill_date.is_not(None),
            BillLine.rate.is_not(None),
        )
        .order_by(Bill.bill_date, Bill.id, BillLine.id)
    ).all()
    added = 0
    for line, bill in rows:
        item_id = line.item_id if line.item_id in item_ids else None
        if item_id is None:
            item_id = items_by_name.get((line.name or "").strip().lower())
        if item_id is None or (bill.id, item_id) in covered:
            continue
        session.add(
            PriceHistory(
                shop_id=shop_id,
                item_id=item_id,
                party_id=bill.party_id,
                bill_id=bill.id,
                rate=line.rate,
                on_date=bill.bill_date,
            )
        )
        covered.add((bill.id, item_id))
        added += 1
    session.flush()
    return added


def _names(session: Session, shop_id: int, party_ids: set[int | None]) -> dict[int, str]:
    ids = {p for p in party_ids if p is not None}
    if not ids:
        return {}
    return {
        p.id: p.name
        for p in session.scalars(select(Party).where(Party.shop_id == shop_id, Party.id.in_(ids)))
    }


def _bill_numbers(session: Session, shop_id: int, bill_ids: set[int | None]) -> dict[int, str | None]:
    ids = {b for b in bill_ids if b is not None}
    if not ids:
        return {}
    return {
        b.id: b.bill_number
        for b in session.scalars(select(Bill).where(Bill.shop_id == shop_id, Bill.id.in_(ids)))
    }


def item_prices(session: Session, shop_id: int, item_id: int) -> list[PricePointOut]:
    """Price history of one item, newest first, with supplier and bill number."""
    rows = list(
        session.scalars(
            select(PriceHistory)
            .where(PriceHistory.shop_id == shop_id, PriceHistory.item_id == item_id)
            .order_by(PriceHistory.on_date.desc(), PriceHistory.id.desc())
        )
    )
    suppliers = _names(session, shop_id, {r.party_id for r in rows})
    numbers = _bill_numbers(session, shop_id, {r.bill_id for r in rows})
    return [
        PricePointOut(
            id=r.id,
            item_id=r.item_id,
            rate=r.rate,
            on_date=r.on_date,
            party_id=r.party_id,
            supplier_name=suppliers.get(r.party_id) if r.party_id else None,
            bill_id=r.bill_id,
            bill_number=numbers.get(r.bill_id) if r.bill_id else None,
        )
        for r in rows
    ]


def price_changes(session: Session, shop_id: int) -> list[PriceChangeOut]:
    """For each item whose latest rate differs from the one before it: old rate, new rate,
    difference, percent, supplier, margin effect and suggested selling price (rises only).
    Newest change first."""
    history = list(
        session.scalars(
            select(PriceHistory)
            .where(PriceHistory.shop_id == shop_id)
            .order_by(PriceHistory.on_date, func.coalesce(PriceHistory.bill_id, 0), PriceHistory.id)
        )
    )
    by_item: dict[int, list[PriceHistory]] = {}
    for row in history:
        by_item.setdefault(row.item_id, []).append(row)

    items = {
        i.id: i for i in session.scalars(select(Item).where(Item.shop_id == shop_id))
    }
    suppliers = _names(session, shop_id, {r.party_id for r in history})
    numbers = _bill_numbers(session, shop_id, {r.bill_id for r in history})

    out: list[PriceChangeOut] = []
    for item_id, rows in by_item.items():
        item = items.get(item_id)
        if item is None or len(rows) < 2:
            continue
        prev, last = rows[-2], rows[-1]
        if prev.rate == last.rate:
            continue
        diff, pct = calc.change(prev.rate, last.rate)
        up = last.rate > prev.rate

        margin = None
        suggestion = None
        capped = False
        sell = item.selling_price
        if up and sell is not None and sell > 0:
            margin = MarginEffect(
                selling_price=sell,
                old_margin_percent=calc.margin_percent(prev.rate, sell),
                new_margin_percent=calc.margin_percent(last.rate, sell),
                margin_lost_per_unit=diff,
            )
            suggestion = calc.suggest(prev.rate, last.rate, sell, item.mrp)
            uncapped = calc.suggest(prev.rate, last.rate, sell, None)
            capped = bool(
                item.mrp is not None and uncapped is not None and suggestion is not None
                and uncapped > suggestion
            )
        out.append(
            PriceChangeOut(
                item_id=item.id,
                item_name=item.name,
                unit=item.unit,
                supplier_id=last.party_id,
                supplier_name=suppliers.get(last.party_id) if last.party_id else None,
                previous_supplier_name=suppliers.get(prev.party_id) if prev.party_id else None,
                previous_rate=prev.rate,
                new_rate=last.rate,
                difference=diff,
                percent=pct,
                direction="up" if up else "down",
                changed_on=last.on_date,
                previous_on=prev.on_date,
                bill_id=last.bill_id,
                bill_number=numbers.get(last.bill_id) if last.bill_id else None,
                mrp=item.mrp,
                selling_price=sell,
                margin=margin,
                suggested_selling_price=suggestion,
                capped_at_mrp=capped,
            )
        )
    out.sort(key=lambda c: (c.changed_on, c.item_id), reverse=True)
    return out
