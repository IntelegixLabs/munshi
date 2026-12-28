"""Items, aliases, stock moves and price history."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._common import (
    MONEY,
    QUANTITY,
    STOCK_MOVE_KINDS,
    check_in,
    created_now,
    fk,
    pk,
    shop_id_column,
)


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (Index("ix_items_shop_id_name", "shop_id", "name"),)

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    mrp: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    selling_price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    reorder_level: Mapped[Decimal | None] = mapped_column(QUANTITY, nullable=True)
    preferred_party_id: Mapped[int | None] = fk("parties.id")


class ItemAlias(Base):
    """A normalised bill spelling that maps to an item."""

    __tablename__ = "item_aliases"
    __table_args__ = (
        UniqueConstraint("shop_id", "item_id", "alias_norm", name="uq_item_aliases_shop_item_alias"),
    )

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    item_id: Mapped[int] = fk("items.id", nullable=False)
    alias_norm: Mapped[str] = mapped_column(String(255), nullable=False)


class StockMove(Base):
    """A signed quantity change. Stock on hand is the sum of moves per item."""

    __tablename__ = "stock_moves"
    __table_args__ = (
        check_in("stock_moves", "kind", STOCK_MOVE_KINDS),
        Index("ix_stock_moves_shop_id_item_id", "shop_id", "item_id"),
    )

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    item_id: Mapped[int] = fk("items.id", nullable=False)
    qty: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    bill_id: Mapped[int | None] = fk("bills.id")
    expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    at: Mapped[datetime] = created_now()


class PriceHistory(Base):
    __tablename__ = "price_history"
    __table_args__ = (Index("ix_price_history_shop_id_item_id_on_date", "shop_id", "item_id", "on_date"),)

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    item_id: Mapped[int] = fk("items.id", nullable=False)
    party_id: Mapped[int | None] = fk("parties.id")
    bill_id: Mapped[int | None] = fk("bills.id")
    rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    on_date: Mapped[date] = mapped_column(Date, nullable=False)
