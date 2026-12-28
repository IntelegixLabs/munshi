"""Pay calendar rows and payments of a shop (requirement 19).

``calendar_item`` is the one place that turns a bill, its supplier and its paid amount into due
date, overdue flag, 180-day date and legal alerts. Other code (the Today actions) should call it.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.calc.due_dates import (
    days_overdue,
    due_date,
    is_overdue,
    itc_alert_active,
    itc_reversal_date,
    open_amount,
)
from app.calc.msme import msme_applies, msme_citation, msme_deadline
from app.models import Bill, Party, Payment
from app.schemas.payments import LegalAlert, PayCalendarItem

_ZERO = Decimal("0.00")


def paid_by_bill(session: Session, shop_id: int, bill_ids: Sequence[int] | None = None) -> dict[int, Decimal]:
    """Sum of payments per bill id (all bills of the shop when ``bill_ids`` is ``None``)."""
    query = (
        select(Payment.bill_id, func.sum(Payment.amount))
        .where(Payment.shop_id == shop_id)
        .group_by(Payment.bill_id)
    )
    if bill_ids is not None:
        if not bill_ids:
            return {}
        query = query.where(Payment.bill_id.in_(list(bill_ids)))
    return {bill_id: Decimal(total) for bill_id, total in session.execute(query)}


def legal_alerts(bill: Bill, party: Party | None, open_amt: Decimal, today: date) -> list[LegalAlert]:
    alerts: list[LegalAlert] = []
    if bill.bill_date is None or open_amt <= _ZERO:
        return alerts
    if itc_alert_active(today, bill.bill_date, open_amt):
        alerts.append(
            LegalAlert(
                kind="itc_reversal",
                on_date=itc_reversal_date(bill.bill_date),
                overdue=True,
                citation=None,
            )
        )
    if party is not None and msme_applies(party.msme_class, party.activity):
        # Acceptance of the goods is taken as the bill date (the delivery record has no date).
        deadline = msme_deadline(bill.bill_date, party.written_agreement, party.agreed_days)
        alerts.append(
            LegalAlert(
                kind="msme",
                on_date=deadline,
                overdue=today > deadline,
                citation=msme_citation(today),
            )
        )
    return alerts


def calendar_item(bill: Bill, party: Party | None, paid: Decimal, today: date) -> PayCalendarItem:
    """``bill`` must have a ``bill_date`` and a ``total`` (posted bills do)."""
    assert bill.bill_date is not None
    open_amt = open_amount(bill.total, paid)
    credit_days = party.credit_days if party is not None else 0
    due = due_date(bill.bill_date, credit_days)
    return PayCalendarItem(
        bill_id=bill.id,
        bill_number=bill.bill_number,
        party_id=bill.party_id,
        supplier_name=party.name if party is not None else None,
        bill_date=bill.bill_date,
        total=Decimal(bill.total or 0),
        paid=paid,
        open_amount=open_amt,
        credit_days=credit_days,
        due_date=due,
        overdue=is_overdue(today, due, open_amt),
        days_overdue=days_overdue(today, due, open_amt),
        itc_reversal_date=itc_reversal_date(bill.bill_date),
        alerts=legal_alerts(bill, party, open_amt, today),
    )


def pay_calendar(
    session: Session, shop_id: int, today: date, include_paid: bool = False
) -> tuple[list[PayCalendarItem], Decimal, Decimal, int]:
    """Items sorted by due date, then total open, total overdue and overdue count."""
    rows = session.execute(
        select(Bill, Party)
        .outerjoin(Party, Party.id == Bill.party_id)
        .where(
            Bill.shop_id == shop_id,
            Bill.status == "posted",
            Bill.bill_date.is_not(None),
            Bill.total.is_not(None),
        )
    ).all()
    paid = paid_by_bill(session, shop_id, [b.id for b, _ in rows])
    items = [calendar_item(b, p, paid.get(b.id, _ZERO), today) for b, p in rows]
    if not include_paid:
        items = [i for i in items if i.open_amount > _ZERO]
    items.sort(key=lambda i: (i.due_date, i.bill_id))
    total_open = sum((i.open_amount for i in items), _ZERO)
    overdue = [i for i in items if i.overdue]
    return items, total_open, sum((i.open_amount for i in overdue), _ZERO), len(overdue)
