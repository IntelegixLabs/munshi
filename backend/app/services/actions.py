"""Ranked actions for the Today screen (requirement 24).

``rebuild`` upserts ``actions`` rows by ``source_key`` (type plus source id), so running it again
never duplicates a card. ``money_key`` names the underlying rupees: an overdue bill and a dispute
on the same bill share ``bill:<id>``, so ``headline`` counts that money once.
``rank`` and ``headline`` are pure and work on any object with the action fields.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.calc import ageing
from app.calc.debit_note import whatsapp_link
from app.models import Action, Bill, BillLine, CreditSale, Dispute, Match, Party, Shop
from app.schemas.actions import ActionLink, ActionOut, Text2
from app.services.pay_calendar import pay_calendar
from app.services.price_watch import backfill_prices, price_changes
from app.services.stock import stock_list

_ZERO = Decimal("0.00")
_PAISA = Decimal("0.01")
_OPEN_DISPUTE = ("open", "sent")
# Types this service builds. Open rows of these types that no longer apply are removed.
MANAGED_TYPES = ("pay_overdue", "credit_at_risk", "open_dispute", "review_bill",
                 "price_rise", "collect_udhaar", "low_stock")
# A customer is chased once part of their open udhaar is older than this many days (the 31-60 band and up).
UDHAAR_OVERDUE_DAYS = 30

_KIND_EN = {"short": "Short delivery", "damage": "Damaged goods", "extra": "Extra goods",
            "missing_invoice": "Missing invoice"}
_KIND_HI = {"short": "कम माल मिला", "damage": "माल खराब निकला", "extra": "ज़्यादा माल आया",
            "missing_invoice": "बिल नहीं मिला"}


# ---- pure helpers -----------------------------------------------------------------------------


def rank(actions: Iterable[Any]) -> list[Any]:
    """Amount descending, then deadline ascending. No amount or no deadline sorts last."""

    def key(a: Any) -> tuple[Any, ...]:
        has_amount = a.amount is not None
        amount = Decimal(a.amount) if has_amount else _ZERO
        return (not has_amount, -amount, a.due_date is None, a.due_date or date.max, getattr(a, "id", 0) or 0)

    return sorted(actions, key=key)


def headline(actions: Iterable[Any]) -> Decimal:
    """Sum of one amount per ``money_key`` among open actions that carry an amount.

    Several actions on the same money count its largest amount once. An action without a
    ``money_key`` counts on its own.
    """
    per_key: dict[str, Decimal] = {}
    for n, a in enumerate(actions):
        if a.status != "open" or a.amount is None:
            continue
        key = a.money_key or f"_own:{getattr(a, 'source_key', None) or getattr(a, 'id', None) or n}:{n}"
        amount = Decimal(a.amount)
        if key not in per_key or amount > per_key[key]:
            per_key[key] = amount
    return sum(per_key.values(), _ZERO)


# ---- text -------------------------------------------------------------------------------------


import re as _re


def _rs(amount: Decimal | None) -> str:
    """Format money with Indian comma grouping. Drops .00 but keeps up to two decimal places.

    Examples: 1180 -> ₹1,180  |  1180.50 -> ₹1,180.50  |  253030 -> ₹2,53,030
    """
    value = Decimal(amount or 0).quantize(Decimal("0.01"))
    sign = "-" if value < 0 else ""
    abs_val = abs(value)
    int_part = str(int(abs_val))
    frac = abs_val - int(abs_val)
    # Indian grouping: last 3 digits, then pairs from the right.
    if len(int_part) > 3:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        rest_grouped = _re.sub(r"\B(?=(\d{2})+(?!\d))", ",", rest)
        grouped = f"{rest_grouped},{last3}"
    else:
        grouped = int_part
    frac_str = ""
    if frac:
        # Keep both paise digits when non-zero, but drop if exactly .00.
        paise = f"{frac:.2f}"[2:]  # always "XX"
        if paise != "00":
            frac_str = f".{paise}"
    return f"{sign}₹{grouped}{frac_str}"


def _texts(type_: str, amount: Decimal | None, p: dict[str, Any]) -> tuple[Text2, Text2]:
    who = p.get("supplier_name") or "supplier"
    no = p.get("bill_number") or f"#{p.get('bill_id', '')}"
    if type_ == "pay_overdue":
        days = p.get("days_overdue", 0)
        return (
            Text2(en=f"Pay {who}", hi=f"{who} को भुगतान करें"),
            Text2(en=f"Bill {no}: {_rs(amount)} is {days} days overdue.",
                  hi=f"बिल {no}: {_rs(amount)} का भुगतान {days} दिन से बाकी है।"),
        )
    if type_ == "credit_at_risk":
        return (
            Text2(en=f"GST credit at risk: {who}", hi=f"GST क्रेडिट खतरे में: {who}"),
            Text2(en=f"Bill {no} is not in GSTR-2B. {_rs(amount)} of credit may be lost. Ask the supplier to file it.",
                  hi=f"बिल {no} GSTR-2B में नहीं है। {_rs(amount)} का क्रेडिट जा सकता है। सप्लायर से दाखिल करवाएँ।"),
        )
    if type_ == "open_dispute":
        kind = p.get("kind", "short")
        return (
            Text2(en=f"Dispute with {who}: {_KIND_EN.get(kind, kind)}",
                  hi=f"{who} से विवाद: {_KIND_HI.get(kind, kind)}"),
            Text2(en=f"Bill {no}: {_rs(amount)} is still in dispute.",
                  hi=f"बिल {no}: {_rs(amount)} पर विवाद अभी बाकी है।"),
        )
    if type_ == "price_rise":
        name, unit = p.get("item_name") or "Item", p.get("unit") or "unit"
        old, new, diff = Decimal(p.get("previous_rate", 0)), Decimal(p.get("new_rate", 0)), Decimal(p.get("difference", 0))
        qty = p.get("quantity")
        extra_en = f"On {Decimal(qty).normalize():f} {unit} that is {_rs(amount)} more." if qty and amount is not None else ""
        extra_hi = f"{Decimal(qty).normalize():f} {unit} पर यह {_rs(amount)} ज़्यादा है।" if qty and amount is not None else ""
        return (
            Text2(en=f"{name} rate went up by {_rs(diff)}/{unit}", hi=f"{name} का रेट {_rs(diff)}/{unit} बढ़ा"),
            Text2(en=f"{name} now costs {_rs(new)}/{unit}, was {_rs(old)}.\n{extra_en}".rstrip("\n"),
                  hi=f"{name} अब {_rs(new)}/{unit} है, पहले {_rs(old)} था।\n{extra_hi}".rstrip("\n")),
        )
    if type_ == "collect_udhaar":
        who = p.get("customer_name") or "customer"
        days = p.get("oldest_days", 0)
        return (
            Text2(en=f"Collect from {who}", hi=f"{who} से वसूली करें"),
            Text2(en=f"{_rs(amount)} is pending for more than {UDHAAR_OVERDUE_DAYS} days (oldest {days} days).",
                  hi=f"{_rs(amount)} {UDHAAR_OVERDUE_DAYS} दिन से ज़्यादा से बाकी है (सबसे पुराना {days} दिन)।"),
        )
    if type_ == "low_stock":
        name, unit = p.get("item_name") or "Item", p.get("unit") or ""
        qty, level = Decimal(p.get("quantity", 0)), Decimal(p.get("reorder_level", 0))
        return (
            Text2(en=f"Low stock: {name}", hi=f"स्टॉक कम: {name}"),
            Text2(en=f"Only {qty.normalize():f} {unit} left. Reorder level is {level.normalize():f}.".replace("  ", " "),
                  hi=f"सिर्फ़ {qty.normalize():f} {unit} बचा है। रीऑर्डर लेवल {level.normalize():f} है।".replace("  ", " ")),
        )
    return (  # review_bill
        Text2(en="Check this bill", hi="यह बिल जाँचें"),
        Text2(en=f"Bill {no} from {who} needs a look before it goes into your books.",
              hi=f"{who} के बिल {no} को किताबों में जाने से पहले जाँचना है।"),
    )


def _link(type_: str, p: dict[str, Any]) -> ActionLink:
    if type_ == "open_dispute":
        return ActionLink(target="dispute", id=p.get("dispute_id"), route=f"/disputes/{p.get('dispute_id')}")
    if type_ == "pay_overdue":
        return ActionLink(target="bill", id=p.get("bill_id"), route="/pay-calendar")
    if type_ == "price_rise":
        return ActionLink(target="route", id=p.get("item_id"), route="/price-watch")
    if type_ == "collect_udhaar":
        return ActionLink(target="route", id=p.get("party_id"), route="/udhaar")
    if type_ == "low_stock":
        return ActionLink(target="route", id=p.get("item_id"), route="/stock")
    if p.get("bill_id") is not None:
        return ActionLink(target="bill", id=p["bill_id"], route=f"/bills/{p['bill_id']}")
    return ActionLink(target="route", id=None, route="/")


def to_out(a: Action) -> ActionOut:
    p = dict(a.params_json or {})
    title, message = _texts(a.type, a.amount, p)
    return ActionOut(
        id=a.id, type=a.type, status=a.status, title=title, message=message,  # type: ignore[arg-type]
        amount=a.amount, due_date=a.due_date, money_key=a.money_key,
        bill_number=p.get("bill_number"),
        link=_link(a.type, p), whatsapp_url=p.get("whatsapp_url"),
    )


# ---- building ---------------------------------------------------------------------------------


def _row(type_: str, source_id: int | str, money_key: str | None, amount: Decimal | None,
         due: date | None, params: dict[str, Any]) -> dict[str, Any]:
    if amount is not None:
        amount = Decimal(amount).quantize(_PAISA)
    return {"type": type_, "source_key": f"{type_}:{source_id}", "money_key": money_key,
            "amount": amount, "due_date": due, "reason_key": type_, "params_json": params}


def _wa(party: Party | None, text: str | None) -> str | None:
    if party is None or not party.phone or not text:
        return None
    return whatsapp_link(party.phone, text)


def _desired(session: Session, shop_id: int, today: date) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    # Overdue payments (the open amount of a posted bill past its due date).
    items, _, _, _ = pay_calendar(session, shop_id, today)
    for i in items:
        if i.overdue:
            out.append(_row("pay_overdue", i.bill_id, f"bill:{i.bill_id}", i.open_amount, i.due_date, {
                "bill_id": i.bill_id, "party_id": i.party_id, "supplier_name": i.supplier_name,
                "bill_number": i.bill_number, "days_overdue": i.days_overdue}))

    # Credit at risk: a posted bill that only the books have, never matched in any period.
    seen_ok = set(session.scalars(select(Match.bill_id).where(
        Match.shop_id == shop_id, Match.bucket.in_(("matched", "mismatch")), Match.bill_id.is_not(None))))
    rows = session.execute(
        select(Bill, Party).join(Match, Match.bill_id == Bill.id)
        .outerjoin(Party, Party.id == Bill.party_id)
        .where(Match.shop_id == shop_id, Match.bucket == "in_books_only", Bill.shop_id == shop_id,
               Bill.status == "posted").order_by(Bill.id)).all()
    done: set[int] = set()
    for bill, party in rows:
        if bill.id in done or bill.id in seen_ok:
            continue
        done.add(bill.id)
        tax = sum((Decimal(v or 0) for v in (bill.cgst, bill.sgst, bill.igst)), _ZERO)
        if tax <= _ZERO:
            continue
        lang = party.language if party is not None else "en"
        no = bill.bill_number or f"#{bill.id}"
        text = (f"नमस्ते, आपका बिल {no} ({bill.bill_date}) मेरे GSTR-2B में नहीं दिख रहा। कृपया GSTR-1 में दाखिल करें।"
                if lang == "hi" else
                f"Hello, your bill {no} dated {bill.bill_date} does not show in my GSTR-2B. Please file it in your GSTR-1.")
        out.append(_row("credit_at_risk", bill.id, f"itc:{bill.id}", tax, None, {
            "bill_id": bill.id, "party_id": bill.party_id, "supplier_name": party.name if party else None,
            "bill_number": bill.bill_number, "whatsapp_url": _wa(party, text)}))

    # Open disputes.
    disputes = session.execute(
        select(Dispute, Bill, Party).join(Bill, Bill.id == Dispute.bill_id)
        .outerjoin(Party, Party.id == Bill.party_id)
        .where(Dispute.shop_id == shop_id, Dispute.status.in_(_OPEN_DISPUTE)).order_by(Dispute.id)).all()
    for d, bill, party in disputes:
        out.append(_row("open_dispute", d.id, f"bill:{d.bill_id}", d.amount, None, {
            "dispute_id": d.id, "bill_id": d.bill_id, "party_id": d.party_id or bill.party_id,
            "supplier_name": party.name if party else None, "bill_number": bill.bill_number,
            "kind": d.kind, "whatsapp_url": _wa(party, d.debit_note_text)}))

    # Bills in Needs a look.
    reviews = session.execute(
        select(Bill, Party).outerjoin(Party, Party.id == Bill.party_id)
        .where(Bill.shop_id == shop_id, Bill.status == "needs_review").order_by(Bill.id)).all()
    for bill, party in reviews:
        total = Decimal(bill.total) if bill.total is not None else None
        out.append(_row("review_bill", bill.id, f"bill:{bill.id}" if total else None, total, None, {
            "bill_id": bill.id, "party_id": bill.party_id,
            "supplier_name": party.name if party else None, "bill_number": bill.bill_number}))
    out.extend(_price_rises(session, shop_id))
    out.extend(_overdue_customers(session, shop_id, today))
    out.extend(_low_stock(session, shop_id, today))
    return out


def _price_rises(session: Session, shop_id: int) -> list[dict[str, Any]]:
    """One card per item whose latest rate is higher than the one before. The amount is the extra
    cost on the quantity of the latest bill (``None`` when that quantity is not known)."""
    backfill_prices(session, shop_id)
    out: list[dict[str, Any]] = []
    for c in price_changes(session, shop_id):
        if c.direction != "up":
            continue
        qty = None
        if c.bill_id is not None:
            lines = session.scalars(select(BillLine).where(
                BillLine.shop_id == shop_id, BillLine.bill_id == c.bill_id).order_by(BillLine.id))
            for line in lines:
                if line.quantity is not None and (line.item_id == c.item_id
                                                  or (line.name or "").strip().lower() == c.item_name.strip().lower()):
                    qty = Decimal(line.quantity)
                    break
        amount = Decimal(c.difference) * qty if qty is not None else None
        # The bill id is in the key, so a later rise on the same item is a new card even if an
        # earlier one was dismissed.
        out.append(_row("price_rise", f"{c.item_id}:{c.bill_id}", f"price:{c.item_id}", amount, None, {
            "item_id": c.item_id, "item_name": c.item_name, "unit": c.unit, "bill_id": c.bill_id,
            "supplier_name": c.supplier_name, "previous_rate": str(c.previous_rate),
            "new_rate": str(c.new_rate), "difference": str(c.difference),
            "quantity": str(qty) if qty is not None else None}))
    return out


def _overdue_customers(session: Session, shop_id: int, today: date) -> list[dict[str, Any]]:
    """Customers with open udhaar older than ``UDHAAR_OVERDUE_DAYS``. The amount is that old part."""
    shop = session.get(Shop, shop_id)
    shop_name = shop.name if shop else ""
    rows = session.execute(
        select(CreditSale, Party).join(Party, Party.id == CreditSale.party_id)
        .where(CreditSale.shop_id == shop_id, CreditSale.amount > CreditSale.paid_amount)
        .order_by(CreditSale.id)).all()
    grouped: dict[int, tuple[Party, list[tuple[Decimal, date]]]] = {}
    for sale, party in rows:
        grouped.setdefault(party.id, (party, []))[1].append(
            (Decimal(sale.amount) - Decimal(sale.paid_amount or 0), sale.sold_on))
    out: list[dict[str, Any]] = []
    for party, items in grouped.values():
        old = [(a, d) for a, d in items if ageing.age_days(d, today) > UDHAAR_OVERDUE_DAYS]
        if not old:
            continue
        amount = sum((a for a, _ in old), _ZERO)
        text = ageing.reminder_text(party.name, shop_name, amount, party.language)
        out.append(_row("collect_udhaar", party.id, f"cust:{party.id}", amount, None, {
            "party_id": party.id, "customer_name": party.name,
            "oldest_days": max(ageing.age_days(d, today) for _, d in old),
            "whatsapp_url": _wa(party, text)}))
    return out


def _low_stock(session: Session, shop_id: int, today: date) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in stock_list(session, shop_id, today):
        if r["low_stock"]:
            out.append(_row("low_stock", r["item_id"], None, None, None, {
                "item_id": r["item_id"], "item_name": r["name"], "unit": r["unit"],
                "quantity": str(r["quantity"]), "reorder_level": str(r["reorder_level"])}))
    return out


def rebuild(session: Session, shop_id: int, today: date) -> None:
    """Upsert the shop's actions. Open rows that no longer apply are deleted. Done and dismissed
    rows are never reopened or removed. Does not commit."""
    desired = {r["source_key"]: r for r in _desired(session, shop_id, today)}
    existing = {a.source_key: a for a in session.scalars(select(Action).where(Action.shop_id == shop_id))}
    for key, row in desired.items():
        current = existing.get(key)
        if current is None:
            session.add(Action(shop_id=shop_id, status="open", **row))
        elif current.status == "open":
            for field in ("money_key", "amount", "due_date", "reason_key", "params_json"):
                setattr(current, field, row[field])
    stale = [a.id for k, a in existing.items()
             if k not in desired and a.status == "open" and a.type in MANAGED_TYPES]
    if stale:
        session.execute(delete(Action).where(Action.shop_id == shop_id, Action.id.in_(stale)))
    session.flush()


def open_actions(session: Session, shop_id: int) -> list[Action]:
    rows = session.scalars(select(Action).where(Action.shop_id == shop_id, Action.status == "open")).all()
    return rank(rows)


def today_view(session: Session, shop_id: int, today: date) -> tuple[Decimal, list[Action]]:
    rebuild(session, shop_id, today)
    actions = open_actions(session, shop_id)
    return headline(actions), actions


def set_status(session: Session, shop_id: int, action_id: int, status: str) -> Action | None:
    """Set ``done`` or ``dismissed`` on an open action. ``None`` when the action is not this shop's."""
    action = session.scalar(select(Action).where(Action.shop_id == shop_id, Action.id == action_id)
                            .with_for_update())
    if action is None:
        return None
    if action.status == "open":
        action.status = status
    return action
