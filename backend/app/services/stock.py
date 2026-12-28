"""Stock on hand, sales, reorder list and item aliases (requirement 21).

Stock on hand is the sum of signed ``stock_moves`` per item. Receipts are added by the delivery
service (positive), sales are stored here as negative moves. Nothing here commits.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from difflib import SequenceMatcher

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.calc.debit_note import whatsapp_link
from app.models import Bill, BillLine, Item, ItemAlias, Party, StockMove

ZERO = Decimal("0")
_QTY = Decimal("0.001")
NEAR_EXPIRY_DAYS = 30
PROPOSAL_THRESHOLD = Decimal("0.75")


class StockError(Exception):
    """A stock request that cannot be applied. ``detail`` is the JSON body of the response."""

    def __init__(self, status_code: int, detail: dict) -> None:
        super().__init__(detail.get("message", ""))
        self.status_code = status_code
        self.detail = detail


def norm_name(name: str | None) -> str:
    """Lower case, punctuation removed, spaces collapsed. The key of ``item_aliases``."""
    return " ".join(re.sub(r"[^\w\s]", " ", (name or "").lower()).split())[:255]


def _q(value: Decimal) -> Decimal:
    return value.quantize(_QTY, ROUND_HALF_UP)


# ---- lookups ----------------------------------------------------------------------------------


def stock_levels(session: Session, shop_id: int, item_ids: list[int] | None = None) -> dict[int, Decimal]:
    query = select(StockMove.item_id, func.coalesce(func.sum(StockMove.qty), 0)).where(
        StockMove.shop_id == shop_id
    )
    if item_ids is not None:
        query = query.where(StockMove.item_id.in_(item_ids))
    return {i: _q(Decimal(q)) for i, q in session.execute(query.group_by(StockMove.item_id))}


def earliest_expiry(session: Session, shop_id: int) -> dict[int, date]:
    rows = session.execute(
        select(StockMove.item_id, func.min(StockMove.expiry))
        .where(StockMove.shop_id == shop_id, StockMove.kind == "receipt", StockMove.expiry.is_not(None))
        .group_by(StockMove.item_id)
    )
    return {i: e for i, e in rows}


def resolve_item(session: Session, shop_id: int, name: str | None) -> Item | None:
    """The item a bill spelling stands for: by item name, then by confirmed alias."""
    key = norm_name(name)
    if not key:
        return None
    items = list(session.scalars(select(Item).where(Item.shop_id == shop_id).order_by(Item.id)))
    for item in items:
        if norm_name(item.name) == key:
            return item
    alias = session.scalars(
        select(ItemAlias).where(ItemAlias.shop_id == shop_id, ItemAlias.alias_norm == key)
    ).first()
    if alias is not None:
        return next((i for i in items if i.id == alias.item_id), None)
    return None


# ---- stock list -------------------------------------------------------------------------------


def stock_list(session: Session, shop_id: int, today: date) -> list[dict]:
    items = list(session.scalars(select(Item).where(Item.shop_id == shop_id).order_by(Item.name, Item.id)))
    levels = stock_levels(session, shop_id)
    expiries = earliest_expiry(session, shop_id)
    out = []
    for item in items:
        qty = levels.get(item.id, ZERO)
        expiry = expiries.get(item.id) if qty > 0 else None
        out.append(
            {
                "item_id": item.id,
                "name": item.name,
                "unit": item.unit,
                "quantity": qty,
                "reorder_level": item.reorder_level,
                "low_stock": item.reorder_level is not None and qty <= item.reorder_level,
                "expiry": expiry,
                "near_expiry": expiry is not None and expiry <= today + timedelta(days=NEAR_EXPIRY_DAYS),
                "expired": expiry is not None and expiry < today,
            }
        )
    return out


# ---- sales ------------------------------------------------------------------------------------


def parse_sales_csv(session: Session, shop_id: int, text: str) -> dict[int, Decimal]:
    """Rows of ``item,qty`` (header row optional) summed per item id. Unknown names are an error."""
    wanted: dict[int, Decimal] = {}
    unknown: list[str] = []
    for n, row in enumerate(csv.reader(io.StringIO(text.lstrip("\ufeff"))), start=1):
        cells = [c.strip() for c in row]
        if len(cells) < 2 or not any(cells):
            continue
        try:
            qty = Decimal(cells[1].replace(",", ""))
        except InvalidOperation:
            if n == 1:  # header
                continue
            raise StockError(422, {"code": "bad_csv", "message": f"Row {n}: the quantity is not a number."})
        if not qty.is_finite() or qty <= 0:
            raise StockError(422, {"code": "bad_csv", "message": f"Row {n}: the quantity must be more than zero."})
        item = resolve_item(session, shop_id, cells[0])
        if item is None:
            unknown.append(cells[0])
            continue
        wanted[item.id] = wanted.get(item.id, ZERO) + qty
    if unknown:
        raise StockError(
            422, {"code": "unknown_items", "message": "Some items are not known: " + ", ".join(unknown), "names": unknown}
        )
    return wanted


def record_sales(session: Session, shop_id: int, wanted: dict[int, Decimal]) -> list[dict]:
    """Add one negative move per item. If any item would go below zero, nothing is written."""
    if not wanted:
        raise StockError(422, {"code": "no_lines", "message": "Add at least one item sold."})
    ids = sorted(wanted)
    items = {
        i.id: i
        for i in session.scalars(
            select(Item).where(Item.shop_id == shop_id, Item.id.in_(ids)).with_for_update()
        )
    }
    missing = [i for i in ids if i not in items]
    if missing:
        raise StockError(404, {"code": "not_found", "message": "Item not found."})
    levels = stock_levels(session, shop_id, ids)
    shortages = [
        {
            "item_id": i,
            "name": items[i].name,
            "requested": str(_q(wanted[i])),
            "available": str(max(levels.get(i, ZERO), ZERO)),
        }
        for i in ids
        if _q(wanted[i]) > levels.get(i, ZERO)
    ]
    if shortages:
        first = shortages[0]
        raise StockError(
            422,
            {
                "code": "insufficient_stock",
                "message": f"Only {first['available']} of {first['name']} in stock. Nothing was saved.",
                "shortages": shortages,
            },
        )
    out = []
    for i in ids:
        qty = _q(wanted[i])
        session.add(StockMove(shop_id=shop_id, item_id=i, qty=-qty, kind="sale"))
        out.append({"item_id": i, "name": items[i].name, "sold": qty, "quantity": levels.get(i, ZERO) - qty})
    session.flush()
    return out


# ---- reorder ----------------------------------------------------------------------------------


def _message(lang: str, supplier: str | None, rows: list[dict]) -> str:
    lines = [f"- {r['name']}: {r['suggested_qty'].normalize():f} {r['unit'] or ''}".rstrip() for r in rows]
    if lang == "hi":
        head = f"नमस्ते {supplier}," if supplier else "नमस्ते,"
        return "\n".join([head, "कृपया ये माल भेज दीजिए:", *lines, "धन्यवाद।"])
    head = f"Hello {supplier}," if supplier else "Hello,"
    return "\n".join([head, "Please send the following:", *lines, "Thank you."])


def reorder_groups(session: Session, shop_id: int) -> list[dict]:
    """Low-stock items grouped by supplier (preferred supplier, else the supplier of the last receipt)."""
    levels = stock_levels(session, shop_id)
    low = [
        i
        for i in session.scalars(select(Item).where(Item.shop_id == shop_id).order_by(Item.name, Item.id))
        if i.reorder_level is not None and levels.get(i.id, ZERO) <= i.reorder_level
    ]
    last_party: dict[int, int | None] = {}
    if low:
        rows = session.execute(
            select(StockMove.item_id, Bill.party_id)
            .join(Bill, Bill.id == StockMove.bill_id)
            .where(
                StockMove.shop_id == shop_id,
                StockMove.kind == "receipt",
                StockMove.item_id.in_([i.id for i in low]),
            )
            .order_by(StockMove.id)
        )
        last_party = {i: p for i, p in rows}  # the latest receipt wins
    grouped: dict[int | None, list[dict]] = {}
    for item in low:
        qty = levels.get(item.id, ZERO)
        party_id = item.preferred_party_id or last_party.get(item.id)
        grouped.setdefault(party_id, []).append(
            {
                "item_id": item.id,
                "name": item.name,
                "unit": item.unit,
                "quantity": qty,
                "reorder_level": item.reorder_level,
                "suggested_qty": _q(max(item.reorder_level * 2 - qty, Decimal("1"))),
            }
        )
    parties = {
        p.id: p
        for p in session.scalars(select(Party).where(Party.shop_id == shop_id, Party.id.in_([k for k in grouped if k])))
    } if any(grouped) else {}
    groups = []
    for party_id, rows in sorted(grouped.items(), key=lambda kv: (kv[0] is None, kv[0] or 0)):
        party = parties.get(party_id) if party_id else None
        en, hi = _message("en", party.name if party else None, rows), _message("hi", party.name if party else None, rows)
        message = hi if party is not None and party.language == "hi" else en
        phone = party.phone if party and party.phone and party.phone.strip() else None
        groups.append(
            {
                "party_id": party.id if party else None,
                "supplier_name": party.name if party else None,
                "supplier_phone": phone,
                "items": rows,
                "message": message,
                "message_en": en,
                "message_hi": hi,
                "whatsapp_url": whatsapp_link(phone, message) if phone else None,
            }
        )
    return groups


# ---- aliases ----------------------------------------------------------------------------------


def alias_proposals(session: Session, shop_id: int) -> list[dict]:
    """Bill line names with no item yet that look like an existing item. Proposed until confirmed."""
    items = list(session.scalars(select(Item).where(Item.shop_id == shop_id).order_by(Item.id)))
    known = {norm_name(i.name) for i in items}
    known |= {a for (a,) in session.execute(select(ItemAlias.alias_norm).where(ItemAlias.shop_id == shop_id))}
    lines = session.execute(
        select(BillLine.name, BillLine.bill_id)
        .join(Bill, Bill.id == BillLine.bill_id)
        .where(
            BillLine.shop_id == shop_id,
            BillLine.item_id.is_(None),
            Bill.status.in_(("needs_review", "posted")),
        )
        .order_by(BillLine.id)
    )
    seen: dict[str, dict] = {}
    for name, bill_id in lines:
        key = norm_name(name)
        if not key or key in known:
            continue
        entry = seen.setdefault(key, {"name": name.strip(), "bill_ids": []})
        if bill_id not in entry["bill_ids"]:
            entry["bill_ids"].append(bill_id)
    out = []
    for key, entry in seen.items():
        best, score = None, ZERO
        for item in items:
            ratio = Decimal(str(round(SequenceMatcher(None, key, norm_name(item.name)).ratio(), 2)))
            if ratio > score:
                best, score = item, ratio
        if best is not None and score >= PROPOSAL_THRESHOLD:
            out.append(
                {
                    "name": entry["name"],
                    "suggested_item_id": best.id,
                    "suggested_item_name": best.name,
                    "similarity": score,
                    "bill_ids": entry["bill_ids"],
                }
            )
    return out


def confirm_alias(session: Session, shop_id: int, name: str, item_id: int) -> tuple[str, int]:
    """Remember ``name`` as another spelling of ``item_id`` and link unmatched bill lines to it."""
    item = session.scalars(select(Item).where(Item.id == item_id, Item.shop_id == shop_id)).first()
    if item is None:
        raise StockError(404, {"code": "not_found", "message": "Item not found."})
    key = norm_name(name)
    if not key:
        raise StockError(422, {"code": "bad_name", "message": "The name is empty."})
    existing = resolve_item(session, shop_id, name)
    if existing is not None and existing.id != item.id:
        raise StockError(409, {"code": "alias_taken", "message": "This spelling already belongs to another item."})
    alias = session.scalars(
        select(ItemAlias).where(
            ItemAlias.shop_id == shop_id, ItemAlias.item_id == item.id, ItemAlias.alias_norm == key
        )
    ).first()
    if alias is None and norm_name(item.name) != key:
        alias = ItemAlias(shop_id=shop_id, item_id=item.id, alias_norm=key)
        session.add(alias)
    linked = 0
    for line in session.scalars(
        select(BillLine).where(BillLine.shop_id == shop_id, BillLine.item_id.is_(None))
    ):
        if norm_name(line.name) == key:
            line.item_id = item.id
            linked += 1
    session.flush()
    return key, linked
