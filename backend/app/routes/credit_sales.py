"""Udhaar khata (requirement 20).

* ``GET /credit-sales`` and ``GET /credit-sales/summary`` are open to every signed-in user.
* ``POST /credit-sales`` and ``POST /credit-sales/{id}/payments`` need the owner role and write
  an audit entry.
* Another shop's customer or credit sale is a ``404``. The reminder link is only built here;
  the user opens it and presses send.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.calc import ageing
from app.calc.debit_note import whatsapp_link
from app.db import get_db
from app.deps import current_user, require_owner
from app.models import CreditSale, Party, Shop, User
from app.repositories.parties import PartyRepository
from app.schemas.credit_sales import (
    CreditSaleCreate,
    CreditSaleOut,
    CustomerPaymentCreate,
    CustomerUdhaarOut,
    ReminderOut,
    UdhaarSummaryOut,
)
from app.services.audit import record_audit

router = APIRouter(prefix="/credit-sales", tags=["udhaar"])

ZERO = Decimal("0.00")


def _out(sale: CreditSale, customer_name: str, today) -> CreditSaleOut:
    open_amount = Decimal(sale.amount) - Decimal(sale.paid_amount or 0)
    days = ageing.age_days(sale.sold_on, today)
    return CreditSaleOut(
        id=sale.id,
        party_id=sale.party_id,
        customer_name=customer_name,
        amount=sale.amount,
        paid_amount=sale.paid_amount,
        open_amount=open_amount,
        sold_on=sale.sold_on,
        age_days=days,
        band=ageing.band_for(days),
    )


def _customer(db: Session, shop_id: int, party_id: int) -> Party:
    party = PartyRepository(db, shop_id).get_required(party_id)  # 404 for another shop
    if party.kind != "customer":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The party is not a customer.")
    return party


@router.get("", response_model=list[CreditSaleOut])
def list_credit_sales(
    party_id: int | None = None,
    open_only: bool = False,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[CreditSaleOut]:
    """Credit sales of the shop, newest first, optionally for one customer or only those with an
    open amount."""
    if party_id is not None:
        PartyRepository(db, user.shop_id).get_required(party_id)
    query = (
        select(CreditSale, Party.name)
        .join(Party, Party.id == CreditSale.party_id)
        .where(CreditSale.shop_id == user.shop_id)
    )
    if party_id is not None:
        query = query.where(CreditSale.party_id == party_id)
    if open_only:
        query = query.where(CreditSale.amount > CreditSale.paid_amount)
    rows = db.execute(query.order_by(CreditSale.sold_on.desc(), CreditSale.id.desc())).all()
    today = clock.today()
    return [_out(sale, name, today) for sale, name in rows]


@router.get("/summary", response_model=UdhaarSummaryOut)
def udhaar_summary(
    user: User = Depends(current_user), db: Session = Depends(get_db)
) -> UdhaarSummaryOut:
    """Open amount by age band for each customer, with a reminder text in the customer's language
    and a ``wa.me`` link (``null`` without a phone). Nothing is sent."""
    today = clock.today()
    shop = db.get(Shop, user.shop_id)
    shop_name = shop.name if shop else ""
    rows = db.execute(
        select(CreditSale, Party)
        .join(Party, Party.id == CreditSale.party_id)
        .where(CreditSale.shop_id == user.shop_id, CreditSale.amount > CreditSale.paid_amount)
    ).all()
    grouped: dict[int, tuple[Party, list[tuple[Decimal, object]]]] = {}
    for sale, party in rows:
        open_amount = Decimal(sale.amount) - Decimal(sale.paid_amount or 0)
        grouped.setdefault(party.id, (party, []))[1].append((open_amount, sale.sold_on))
    customers: list[CustomerUdhaarOut] = []
    for party, items in grouped.values():
        party_bands = ageing.bands(items, today)
        total = sum(party_bands.values(), ZERO)
        text = ageing.reminder_text(party.name, shop_name, total, party.language)
        link = whatsapp_link(party.phone, text) if party.phone else None
        customers.append(
            CustomerUdhaarOut(
                party_id=party.id,
                name=party.name,
                phone=party.phone,
                language=party.language,
                open_total=total,
                bands=party_bands,
                reminder=ReminderOut(lang=party.language, text=text, whatsapp_link=link),
            )
        )
    customers.sort(key=lambda c: (-c.open_total, c.party_id))
    all_bands = {b: sum((c.bands[b] for c in customers), ZERO) for b in ageing.BANDS}
    return UdhaarSummaryOut(
        today=today,
        total_open=sum(all_bands.values(), ZERO),
        bands=all_bands,
        customers=customers,
    )


@router.post("", response_model=CreditSaleOut, status_code=status.HTTP_201_CREATED)
def create_credit_sale(
    body: CreditSaleCreate,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> CreditSaleOut:
    """Record goods sold on credit to a customer. ``sold_on`` defaults to today and cannot be in
    the future (``422``). The party must be a customer of this shop."""
    party = _customer(db, user.shop_id, body.party_id)
    today = clock.today()
    sold_on = body.sold_on or today
    if sold_on > today:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The sale date cannot be in the future.")
    sale = CreditSale(
        shop_id=user.shop_id, party_id=party.id, amount=body.amount, paid_amount=ZERO, sold_on=sold_on
    )
    db.add(sale)
    db.flush()
    record_audit(
        db,
        user,
        "credit_sale.create",
        "credit_sale",
        sale.id,
        {"party_id": party.id, "amount": str(body.amount), "sold_on": sold_on.isoformat()},
    )
    out = _out(sale, party.name, today)
    db.commit()
    return out


@router.post("/{sale_id}/payments", response_model=CreditSaleOut)
def record_customer_payment(
    sale_id: int,
    body: CustomerPaymentCreate,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> CreditSaleOut:
    """Record a customer payment (part payments allowed) against one credit sale. It cannot be
    more than the open amount (``422``). Returns the sale with its new open amount."""
    sale = db.scalars(
        select(CreditSale)
        .where(CreditSale.shop_id == user.shop_id, CreditSale.id == sale_id)
        .with_for_update()
    ).one_or_none()
    if sale is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Credit sale not found.")
    today = clock.today()
    paid_on = body.paid_on or today
    if paid_on > today:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The payment date cannot be in the future.")
    open_amount = Decimal(sale.amount) - Decimal(sale.paid_amount or 0)
    if body.amount > open_amount:
        db.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The payment is more than the open amount."
        )
    sale.paid_amount = Decimal(sale.paid_amount or 0) + body.amount
    db.flush()
    record_audit(
        db,
        user,
        "credit_sale.payment",
        "credit_sale",
        sale.id,
        {"amount": str(body.amount), "paid_on": paid_on.isoformat(), "mode": body.mode},
    )
    party = db.get(Party, sale.party_id)
    out = _out(sale, party.name if party else "", today)
    db.commit()
    return out
