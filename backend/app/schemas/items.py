"""Item and price watch schemas (Requirement 18)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
Quantity = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=3)]


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    unit: str | None
    mrp: Decimal | None
    selling_price: Decimal | None
    reorder_level: Decimal | None
    preferred_party_id: int | None


class ItemUpdate(BaseModel):
    """Fields to change. Fields left out stay as they are. An explicit null clears a field
    (except ``name``)."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)] | None = None
    unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16)] | None = None
    mrp: Money | None = None
    selling_price: Money | None = None
    reorder_level: Quantity | None = None
    preferred_party_id: int | None = None

    _CLEARABLE: ClassVar[frozenset[str]] = frozenset(
        {"unit", "mrp", "selling_price", "reorder_level", "preferred_party_id"}
    )

    @model_validator(mode="after")
    def _no_null_name(self) -> "ItemUpdate":
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null")
        return self

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


class PricePointOut(BaseModel):
    id: int
    item_id: int
    rate: Decimal
    on_date: date
    party_id: int | None
    supplier_name: str | None
    bill_id: int | None
    bill_number: str | None


class MarginEffect(BaseModel):
    """What the new cost does to the margin at the item's current selling price."""

    selling_price: Decimal
    old_margin_percent: Decimal | None
    new_margin_percent: Decimal | None
    margin_lost_per_unit: Decimal  # new rate minus old rate, taken out of the margin


class PriceChangeOut(BaseModel):
    item_id: int
    item_name: str
    unit: str | None
    supplier_id: int | None
    supplier_name: str | None
    previous_supplier_name: str | None
    previous_rate: Decimal
    new_rate: Decimal
    difference: Decimal
    percent: Decimal | None
    direction: Literal["up", "down"]
    changed_on: date
    previous_on: date
    bill_id: int | None
    bill_number: str | None
    mrp: Decimal | None
    selling_price: Decimal | None
    margin: MarginEffect | None
    suggested_selling_price: Decimal | None
    capped_at_mrp: bool
