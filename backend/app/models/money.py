"""Payments, customer credit sales and ranked actions."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Date, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._common import (
    ACTION_STATUSES,
    ACTION_TYPES,
    MONEY,
    check_in,
    fk,
    pk,
    shop_id_column,
)


class Payment(Base):
    """A payment against a bill. Part payments are several rows for one bill."""

    __tablename__ = "payments"

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    bill_id: Mapped[int] = fk("bills.id", nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    paid_on: Mapped[date] = mapped_column(Date, nullable=False)
    # How the payment was made (for example cash, upi or bank). Not constrained here.
    mode: Mapped[str | None] = mapped_column(String(32), nullable=True)


class CreditSale(Base):
    """Goods the shop sold to a customer on credit (udhaar)."""

    __tablename__ = "credit_sales"

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    party_id: Mapped[int] = fk("parties.id", nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    paid_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default="0.00")
    sold_on: Mapped[date] = mapped_column(Date, nullable=False)


class Action(Base):
    """A ranked item on the Today screen.

    ``source_key`` (type plus source id) makes the upsert idempotent. ``money_key``
    identifies the underlying rupees, so the headline counts them once.
    """

    __tablename__ = "actions"
    __table_args__ = (
        check_in("actions", "type", ACTION_TYPES),
        check_in("actions", "status", ACTION_STATUSES),
        UniqueConstraint("shop_id", "source_key", name="uq_actions_shop_id_source_key"),
    )

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_key: Mapped[str] = mapped_column(String(128), nullable=False)
    money_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="open")
    reason_key: Mapped[str] = mapped_column(String(64), nullable=False)
    params_json: Mapped[Any | None] = mapped_column(JSON, nullable=True)
