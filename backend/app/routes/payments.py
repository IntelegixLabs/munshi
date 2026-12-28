"""Payments and the pay calendar (requirement 19).

* ``GET /payments`` and ``GET /pay-calendar`` are open to every signed-in user of the shop.
* ``POST /payments`` needs the owner role and writes an audit entry.
* Another shop's bill or payment is a ``404``.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.calc.due_dates import open_amount
from app.db import get_db
from app.deps import current_user, require_owner
from app.models import Payment, User
from app.repositories.bills import BillRepository
from app.schemas.payments import PayCalendarOut, PaymentCreate, PaymentOut
from app.services import pay_calendar as svc
from app.services.audit import record_audit

router = APIRouter(prefix="/payments", tags=["payments"])
calendar_router = APIRouter(prefix="/pay-calendar", tags=["payments"])


def _out(payment: Payment, total: Decimal, paid: Decimal) -> PaymentOut:
    return PaymentOut(
        id=payment.id,
        bill_id=payment.bill_id,
        amount=payment.amount,
        paid_on=payment.paid_on,
        mode=payment.mode,
        bill_total=total,
        open_amount=open_amount(total, paid),
    )


@router.get("", response_model=list[PaymentOut])
def list_payments(
    bill_id: int | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[PaymentOut]:
    """Payments of the shop, newest first, optionally for one bill. ``open_amount`` is the bill's
    open amount now."""
    bills = BillRepository(db, user.shop_id)
    if bill_id is not None:
        bills.get_required(bill_id)  # 404 for another shop's bill
    query = select(Payment).where(Payment.shop_id == user.shop_id)
    if bill_id is not None:
        query = query.where(Payment.bill_id == bill_id)
    payments = list(db.scalars(query.order_by(Payment.paid_on.desc(), Payment.id.desc())))
    paid = svc.paid_by_bill(db, user.shop_id, sorted({p.bill_id for p in payments}))
    totals = {b: Decimal(bills.get_required(b).total or 0) for b in paid}
    return [_out(p, totals[p.bill_id], paid[p.bill_id]) for p in payments]


@router.post("", response_model=PaymentOut, status_code=status.HTTP_201_CREATED)
def create_payment(
    body: PaymentCreate,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> PaymentOut:
    """Record a payment (part payments allowed). It cannot be more than the open amount (``422``)
    and the bill must be posted (``409``). ``paid_on`` defaults to today and cannot be in the
    future."""
    bill = BillRepository(db, user.shop_id).get_required_for_update(body.bill_id)
    if bill.status != "posted" or bill.total is None:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Only a posted bill can be paid.")
    today = clock.today()
    paid_on = body.paid_on or today
    if paid_on > today:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The payment date cannot be in the future.")
    paid = svc.paid_by_bill(db, user.shop_id, [bill.id]).get(bill.id, Decimal("0.00"))
    if body.amount > open_amount(bill.total, paid):
        db.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The payment is more than the open amount."
        )
    payment = Payment(
        shop_id=user.shop_id, bill_id=bill.id, amount=body.amount, paid_on=paid_on, mode=body.mode
    )
    db.add(payment)
    db.flush()
    record_audit(
        db,
        user,
        "payment.create",
        "payment",
        payment.id,
        {"bill_id": bill.id, "amount": str(body.amount), "paid_on": paid_on.isoformat(), "mode": body.mode},
    )
    out = _out(payment, Decimal(bill.total), paid + body.amount)
    db.commit()
    return out


@calendar_router.get("", response_model=PayCalendarOut)
def get_pay_calendar(
    include_paid: bool = Query(default=False),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> PayCalendarOut:
    """Posted bills with their due date, overdue flag, 180-day date and legal alerts. Only bills
    with an open amount unless ``include_paid=true``."""
    today = clock.today()
    items, total_open, total_overdue, overdue_count = svc.pay_calendar(db, user.shop_id, today, include_paid)
    return PayCalendarOut(
        today=today,
        items=items,
        total_open=total_open,
        total_overdue=total_overdue,
        overdue_count=overdue_count,
    )
