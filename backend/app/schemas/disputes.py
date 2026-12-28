"""Request and response shapes of the delivery and dispute routes (requirements 13, 14)."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

DisputeKind = Literal["short", "damage", "extra", "missing_invoice"]
DisputeStatus = Literal["open", "sent", "resolved", "rejected"]

Qty = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=3)]
Money = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


# ---- delivery -------------------------------------------------------------------------------


class DeliveryLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bill_line_id: int
    received_qty: Qty
    damaged_qty: Qty = Decimal("0")


class DeliveryIn(BaseModel):
    """Lines left out count as fully received and undamaged."""

    model_config = ConfigDict(extra="forbid")

    lines: list[DeliveryLineIn] = Field(min_length=1)


class DeliveryLineOut(BaseModel):
    bill_line_id: int
    name: str | None
    billed_qty: Decimal
    received_qty: Decimal
    damaged_qty: Decimal


# ---- disputes -------------------------------------------------------------------------------


class DisputeItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    quantity: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=3)]
    unit: Annotated[str, StringConstraints(strip_whitespace=True, max_length=16)] = ""
    # Optional. Used only to work out the amount when the body has no ``amount``.
    rate: Money | None = None
    gst_rate: Annotated[Decimal, Field(ge=0, le=100)] | None = None


class DisputeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bill_id: int
    kind: DisputeKind
    items: list[DisputeItem] = Field(min_length=1)
    amount: Money | None = None
    note: Note | None = None


class DisputeUpdate(BaseModel):
    """Only the fields that are sent change."""

    model_config = ConfigDict(extra="forbid")

    status: DisputeStatus | None = None
    note: Note | None = None
    settled_amount: Money | None = None


class DisputeItemOut(BaseModel):
    name: str
    quantity: Decimal
    unit: str = ""


class DisputeOut(BaseModel):
    id: int
    bill_id: int
    bill_number: str | None
    bill_total: Decimal | None
    party_id: int | None
    supplier_name: str | None
    supplier_phone: str | None
    kind: DisputeKind
    status: str
    amount: Decimal
    settled_amount: Decimal | None
    note: str | None
    items: list[DisputeItemOut]
    photo_urls: list[str]
    debit_note_en: str
    debit_note_hi: str
    # Opens WhatsApp with the debit note in the supplier's language. null when the supplier has
    # no phone number. The user taps send; nothing is sent from here.
    whatsapp_url: str | None
    # Bill total minus the open and settled short and damage disputes of this bill, never below 0.
    suggested_pay: Decimal | None


class DeliveryOut(BaseModel):
    bill_id: int
    bill_total: Decimal | None  # unchanged by the delivery
    lines: list[DeliveryLineOut]
    disputes: list[DisputeOut]
    dispute_total: Decimal
    suggested_pay: Decimal | None
