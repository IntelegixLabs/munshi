"""Request and response shapes of the payment and pay-calendar routes (requirement 19)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

PaymentMoney = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]


class PaymentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bill_id: int
    amount: PaymentMoney
    paid_on: date | None = None  # defaults to today (app.clock)
    mode: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] | None = None


class PaymentOut(BaseModel):
    id: int
    bill_id: int
    amount: Decimal
    paid_on: date
    mode: str | None
    bill_total: Decimal
    open_amount: Decimal  # open amount of the bill after this payment (for a POST) or now (for a GET)


class LegalAlert(BaseModel):
    kind: Literal["itc_reversal", "msme"]
    on_date: date  # itc_reversal: the 180-day date. msme: the payment deadline.
    overdue: bool  # itc_reversal: always true (only shown once reached). msme: today is past the deadline.
    citation: str | None  # msme only: the section to cite, chosen by today's date
    disclaimer: str = "Check with your accountant"


class PayCalendarItem(BaseModel):
    bill_id: int
    bill_number: str | None
    party_id: int | None
    supplier_name: str | None
    bill_date: date
    total: Decimal
    paid: Decimal
    open_amount: Decimal
    credit_days: int
    due_date: date
    overdue: bool
    days_overdue: int
    itc_reversal_date: date
    alerts: list[LegalAlert]


class PayCalendarOut(BaseModel):
    today: date
    items: list[PayCalendarItem]  # sorted by due date, then bill id
    total_open: Decimal
    total_overdue: Decimal
    overdue_count: int
