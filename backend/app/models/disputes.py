"""Deliveries, disputes and supplier links."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._common import (
    DISPUTE_KINDS,
    MONEY,
    QUANTITY,
    check_in,
    fk,
    pk,
    shop_id_column,
)


class Delivery(Base):
    """What was billed, received and damaged for one bill line."""

    __tablename__ = "deliveries"

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    bill_id: Mapped[int] = fk("bills.id", nullable=False)
    bill_line_id: Mapped[int] = fk("bill_lines.id", nullable=False)
    billed_qty: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    received_qty: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    damaged_qty: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False, server_default="0.000")


class Dispute(Base):
    __tablename__ = "disputes"
    __table_args__ = (check_in("disputes", "kind", DISPUTE_KINDS),)

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    bill_id: Mapped[int] = fk("bills.id", nullable=False)
    party_id: Mapped[int | None] = fk("parties.id")
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # The set of statuses is decided by the dispute service (Phase 5), so it is not
    # constrained here.
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="open")
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default="0.00")
    settled_amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    debit_note_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # JSON list of {"name", "quantity", "unit"} that the debit note lists.
    items_json: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    # JSON list of private storage paths.
    photo_paths: Mapped[Any | None] = mapped_column(JSON, nullable=True)


class DisputeLink(Base):
    """A shareable supplier link. Only the SHA-256 of the token is stored."""

    __tablename__ = "dispute_links"

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    dispute_id: Mapped[int] = fk("disputes.id", nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    response_json: Mapped[Any | None] = mapped_column(JSON, nullable=True)
