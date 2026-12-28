"""Request and response shapes of the udhaar routes (requirement 20)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

CreditMoney = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]


class CreditSaleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    party_id: int
    amount: CreditMoney
    sold_on: date | None = None  # defaults to today (app.clock)


class CustomerPaymentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: CreditMoney
    paid_on: date | None = None  # defaults to today; cannot be in the future
    mode: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] | None = None


class CreditSaleOut(BaseModel):
    id: int
    party_id: int
    customer_name: str
    amount: Decimal
    paid_amount: Decimal
    open_amount: Decimal
    sold_on: date
    age_days: int
    band: str  # 0-30, 31-60, 61-90 or 90+


class ReminderOut(BaseModel):
    lang: str
    text: str
    whatsapp_link: str | None  # None when the customer has no phone number


class CustomerUdhaarOut(BaseModel):
    party_id: int
    name: str
    phone: str | None
    language: str
    open_total: Decimal
    bands: dict[str, Decimal]  # keys 0-30, 31-60, 61-90, 90+
    reminder: ReminderOut


class UdhaarSummaryOut(BaseModel):
    today: date
    total_open: Decimal
    bands: dict[str, Decimal]
    customers: list[CustomerUdhaarOut]  # customers with an open amount, largest first
