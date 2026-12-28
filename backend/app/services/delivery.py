"""Delivery check and disputes (Requirements 13, 14, 21.1).

``record_delivery`` stores what arrived for each bill line and does three things with it:

* adds a ``receipt`` stock move for the received quantity (never the billed quantity),
* creates one dispute per kind for the bill (``short``, ``damage``, ``extra``), each with a
  draft debit note,
* leaves the bill, its lines and its totals as printed.

Nothing here commits. The route commits, so the delivery, the stock moves, the disputes and the
audit entry are saved together or not at all.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.calc.debit_note import DebitNoteData, DebitNoteItem, render, whatsapp_link
from app.calc.dispute_amount import dispute_amount, pay_after_dispute
from app.models import Bill, BillLine, Delivery, Dispute, Item, Party, StockMove
from app.repositories.disputes import DisputeRepository
from app.schemas.disputes import (
    DeliveryIn,
    DeliveryLineOut,
    DeliveryOut,
    DisputeItemOut,
    DisputeOut,
)

ZERO = Decimal("0")
_QTY = Decimal("0.001")
_PAISA = Decimal("0.01")

DELIVERY_BILL_STATUSES = ("needs_review", "posted")
# Statuses of a dispute whose amount still reduces what the shop pays.
_OPEN_STATUSES = ("open", "sent")
# Kinds that reduce the payment. An extra supply does not.
_DEDUCTING_KINDS = ("short", "damage")


class DeliveryError(Exception):
    """A delivery request that cannot be applied. ``status_code`` is the HTTP status."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _q(value: Decimal | None) -> Decimal:
    return (value if value is not None else ZERO).quantize(_QTY, ROUND_HALF_UP)


@dataclass
class _Group:
    items: list[dict[str, Any]] = field(default_factory=list)
    amount: Decimal = ZERO


# ---- debit note and response helpers --------------------------------------------------------


def _note_items(items: list[dict[str, Any]]) -> list[DebitNoteItem]:
    return [
        DebitNoteItem(
            name=i["name"], quantity=Decimal(str(i["quantity"])), unit=i.get("unit") or ""
        )
        for i in items
    ]


def debit_note_data(
    dispute: Dispute, bill: Bill, party: Party | None, items: list[dict[str, Any]]
) -> DebitNoteData:
    return DebitNoteData(
        supplier_name=party.name if party else "Supplier",
        bill_number=bill.bill_number or f"#{bill.id}",
        items=_note_items(items),
        amount=dispute.amount,
        kind=dispute.kind,
    )


def suggested_pay(bill: Bill, disputes: list[Dispute]) -> Decimal | None:
    """Bill total minus the short and damage disputes still open or already settled."""
    if bill.total is None:
        return None
    deducted = ZERO
    for d in disputes:
        if d.kind not in _DEDUCTING_KINDS:
            continue
        if d.status in _OPEN_STATUSES:
            deducted += d.amount
        elif d.status == "resolved":
            deducted += d.settled_amount if d.settled_amount is not None else d.amount
    return pay_after_dispute(bill.total, deducted)


def dispute_out(
    repo: DisputeRepository,
    dispute: Dispute,
    bill: Bill,
    photo_url: Any,
    bill_disputes: list[Dispute] | None = None,
) -> DisputeOut:
    """The dispute with its debit note in both languages and a ready WhatsApp link."""
    party = repo.party(dispute.party_id)
    items = list(dispute.items_json or [])
    data = debit_note_data(dispute, bill, party, items)
    en, hi = render(data, "en"), render(data, "hi")
    url = None
    if party is not None and party.phone and party.phone.strip():
        url = whatsapp_link(party.phone, hi if party.language == "hi" else en)
    siblings = bill_disputes if bill_disputes is not None else list(repo.for_bill(bill.id))
    return DisputeOut(
        id=dispute.id,
        bill_id=dispute.bill_id,
        bill_number=bill.bill_number,
        bill_total=bill.total,
        party_id=dispute.party_id,
        supplier_name=party.name if party else None,
        supplier_phone=party.phone if party else None,
        kind=dispute.kind,  # type: ignore[arg-type]
        status=dispute.status,
        amount=dispute.amount,
        settled_amount=dispute.settled_amount,
        note=dispute.note,
        items=[
            DisputeItemOut(name=i["name"], quantity=Decimal(str(i["quantity"])), unit=i.get("unit") or "")
            for i in items
        ],
        photo_urls=[photo_url(dispute.id, n) for n in range(len(dispute.photo_paths or []))],
        debit_note_en=en,
        debit_note_hi=hi,
        whatsapp_url=url,
        suggested_pay=suggested_pay(bill, siblings),
    )


def new_dispute(
    repo: DisputeRepository,
    bill: Bill,
    kind: str,
    amount: Decimal,
    items: list[dict[str, Any]],
    note: str | None = None,
) -> Dispute:
    """Create a dispute with its draft English debit note text."""
    dispute = repo.add(
        bill_id=bill.id,
        party_id=bill.party_id,
        kind=kind,
        status="open",
        amount=amount.quantize(_PAISA, ROUND_HALF_UP),
        note=note,
        items_json=[{**i, "quantity": str(i["quantity"])} for i in items],
        photo_paths=[],
    )
    party = repo.party(bill.party_id)
    dispute.debit_note_text = render(debit_note_data(dispute, bill, party, items), "en")
    return dispute


# ---- items and stock ------------------------------------------------------------------------


def _item_for_line(session: Session, shop_id: int, line: BillLine) -> Item:
    """The item a bill line stands for. A line with no item is matched by name, or gets a new item.

    The stock service (Requirement 21.7) can later map a bill spelling to another item.
    """
    if line.item_id is not None:
        item = session.scalars(
            select(Item).where(Item.id == line.item_id, Item.shop_id == shop_id)
        ).first()
        if item is not None:
            return item
    name = (line.name or "").strip() or "Unnamed item"
    item = session.scalars(
        select(Item).where(Item.shop_id == shop_id, func.lower(Item.name) == name.lower())
    ).first()
    if item is None:  # a spelling the user confirmed as another name of an item (Requirement 21.8)
        from app.services.stock import resolve_item

        item = resolve_item(session, shop_id, name)
    if item is None:
        item = Item(shop_id=shop_id, name=name[:255], unit=line.unit, mrp=line.mrp)
        session.add(item)
        session.flush()
    line.item_id = item.id
    return item


# ---- delivery -------------------------------------------------------------------------------


def record_delivery(
    session: Session, shop_id: int, bill: Bill, body: DeliveryIn
) -> tuple[list[Delivery], list[Dispute]]:
    """Store the delivery of ``bill``, add stock and create the disputes. Does not commit."""
    repo = DisputeRepository(session, shop_id)
    if bill.status not in DELIVERY_BILL_STATUSES:
        raise DeliveryError(409, f"A bill that is {bill.status} cannot have a delivery.")
    if repo.deliveries(bill.id):
        raise DeliveryError(409, "The delivery of this bill is already recorded.")

    lines = list(
        session.scalars(
            select(BillLine)
            .where(BillLine.bill_id == bill.id, BillLine.shop_id == shop_id)
            .order_by(BillLine.id)
        )
    )
    by_id = {line.id: line for line in lines}
    given: dict[int, Any] = {}
    for row in body.lines:
        if row.bill_line_id not in by_id:
            raise DeliveryError(422, f"Line {row.bill_line_id} is not a line of this bill.")
        if row.bill_line_id in given:
            raise DeliveryError(422, f"Line {row.bill_line_id} is listed twice.")
        given[row.bill_line_id] = row

    groups: dict[str, _Group] = {"short": _Group(), "damage": _Group(), "extra": _Group()}
    deliveries: list[Delivery] = []

    for line in lines:
        billed = _q(line.quantity)
        row = given.get(line.id)
        received = _q(row.received_qty) if row else billed
        damaged = _q(row.damaged_qty) if row else ZERO
        rate = line.rate if line.rate is not None else ZERO
        gst = line.gst_rate if line.gst_rate is not None else ZERO
        name = line.name or "Item"

        delivery = Delivery(
            shop_id=shop_id,
            bill_id=bill.id,
            bill_line_id=line.id,
            billed_qty=billed,
            received_qty=received,
            damaged_qty=damaged,
        )
        session.add(delivery)
        deliveries.append(delivery)

        if received > 0:  # Requirement 13.4 and 21.1: stock grows by what arrived
            item = _item_for_line(session, shop_id, line)
            session.add(
                StockMove(
                    shop_id=shop_id,
                    item_id=item.id,
                    qty=received,
                    kind="receipt",
                    bill_id=bill.id,
                    expiry=line.expiry,
                )
            )

        for kind, qty in (
            ("short", billed - received if received < billed else ZERO),
            ("damage", damaged),
            ("extra", received - billed if received > billed else ZERO),
        ):
            if qty > 0:
                group = groups[kind]
                group.items.append({"name": name, "quantity": qty, "unit": line.unit or ""})
                group.amount += dispute_amount(qty, rate, gst)

    session.flush()
    disputes = [
        new_dispute(repo, bill, kind, group.amount, group.items)
        for kind, group in groups.items()
        if group.items
    ]
    session.flush()
    return deliveries, disputes


def delivery_out(
    session: Session,
    shop_id: int,
    bill: Bill,
    deliveries: list[Delivery],
    disputes: list[Dispute],
    photo_url: Any,
) -> DeliveryOut:
    repo = DisputeRepository(session, shop_id)
    names = {
        line.id: line.name
        for line in session.scalars(
            select(BillLine).where(BillLine.bill_id == bill.id, BillLine.shop_id == shop_id)
        )
    }
    all_disputes = list(repo.for_bill(bill.id))
    dispute_total = sum(
        (d.amount for d in disputes if d.kind in _DEDUCTING_KINDS), ZERO
    ).quantize(_PAISA, ROUND_HALF_UP)
    return DeliveryOut(
        bill_id=bill.id,
        bill_total=bill.total,
        lines=[
            DeliveryLineOut(
                bill_line_id=d.bill_line_id,
                name=names.get(d.bill_line_id),
                billed_qty=d.billed_qty,
                received_qty=d.received_qty,
                damaged_qty=d.damaged_qty,
            )
            for d in deliveries
        ],
        disputes=[dispute_out(repo, d, bill, photo_url, all_disputes) for d in disputes],
        dispute_total=dispute_total,
        suggested_pay=suggested_pay(bill, all_disputes),
    )
