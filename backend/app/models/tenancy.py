"""Shops, users and parties."""

from __future__ import annotations

from sqlalchemy import Boolean, Index, Integer, String, false, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._common import (
    ACTIVITIES,
    LANGUAGES,
    MSME_CLASSES,
    PARTY_KINDS,
    REGISTRATIONS,
    USER_ROLES,
    check_in,
    pk,
    shop_id_column,
)


class Shop(Base):
    __tablename__ = "shops"

    id: Mapped[int] = pk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        check_in("users", "role", USER_ROLES),
        check_in("users", "language", LANGUAGES),
    )

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    language: Mapped[str] = mapped_column(String(2), nullable=False, server_default="en")


class Party(Base):
    """A supplier or a customer of the shop."""

    __tablename__ = "parties"
    __table_args__ = (
        check_in("parties", "kind", PARTY_KINDS),
        check_in("parties", "registration", REGISTRATIONS),
        check_in("parties", "msme_class", MSME_CLASSES),
        check_in("parties", "activity", ACTIVITIES),
        check_in("parties", "language", LANGUAGES),
        Index("ix_parties_shop_id_gstin", "shop_id", "gstin"),
    )

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    registration: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="regular"
    )
    msme_class: Mapped[str] = mapped_column(String(8), nullable=False, server_default="none")
    activity: Mapped[str] = mapped_column(String(16), nullable=False, server_default="trader")
    credit_days: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    written_agreement: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    agreed_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    language: Mapped[str] = mapped_column(String(2), nullable=False, server_default="en")
