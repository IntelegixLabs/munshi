"""Request and response shapes of the stock, reorder and item alias routes (requirement 21)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

SaleQty = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=3)]


class StockItemOut(BaseModel):
    item_id: int
    name: str
    unit: str | None
    quantity: Decimal
    reorder_level: Decimal | None
    low_stock: bool
    expiry: date | None  # earliest known expiry of what was received
    near_expiry: bool  # expiry within 30 days (an expired item is also near expiry)
    expired: bool


class StockOut(BaseModel):
    today: date
    items: list[StockItemOut]


class SaleLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: int
    qty: SaleQty


class SaleIn(BaseModel):
    """Quick taps in ``lines``, or a CSV text with columns ``item,qty`` (item is a name)."""

    model_config = ConfigDict(extra="forbid")
    lines: list[SaleLine] = Field(default_factory=list, max_length=500)
    csv: Annotated[str, StringConstraints(max_length=200_000)] | None = None


class SaleMoveOut(BaseModel):
    item_id: int
    name: str
    sold: Decimal
    quantity: Decimal  # stock on hand after the sale


class SaleOut(BaseModel):
    moves: list[SaleMoveOut]


class ReorderItemOut(BaseModel):
    item_id: int
    name: str
    unit: str | None
    quantity: Decimal
    reorder_level: Decimal
    suggested_qty: Decimal  # twice the reorder level minus stock on hand


class ReorderGroupOut(BaseModel):
    party_id: int | None
    supplier_name: str | None
    supplier_phone: str | None
    items: list[ReorderItemOut]
    message: str  # in the supplier's language
    message_en: str
    message_hi: str
    whatsapp_url: str | None  # None when the supplier has no phone


class ReorderOut(BaseModel):
    groups: list[ReorderGroupOut]


class AliasProposalOut(BaseModel):
    name: str  # the spelling on the bill
    suggested_item_id: int
    suggested_item_name: str
    similarity: Decimal
    bill_ids: list[int]


class AliasProposalsOut(BaseModel):
    proposals: list[AliasProposalOut]


class AliasConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    item_id: int


class AliasConfirmOut(BaseModel):
    item_id: int
    alias_norm: str
    lines_linked: int
