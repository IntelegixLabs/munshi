"""GSTR-2B uploads, entries and match results."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Date, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._common import (
    GSTR2B_SOURCES,
    IMS_SUGGESTIONS,
    MATCH_BUCKETS,
    MONEY,
    check_in,
    created_now,
    fk,
    pk,
    shop_id_column,
)


class Gstr2bUpload(Base):
    __tablename__ = "gstr2b_uploads"
    __table_args__ = (check_in("gstr2b_uploads", "source", GSTR2B_SOURCES),)

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    # Return period as YYYY-MM.
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    source: Mapped[str] = mapped_column(String(4), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    uploaded_at: Mapped[datetime] = created_now()


class Gstr2bEntry(Base):
    __tablename__ = "gstr2b_entries"
    __table_args__ = (
        Index("ix_gstr2b_entries_shop_id_supplier_gstin_bill_number_norm", "shop_id", "supplier_gstin", "bill_number_norm"),
    )

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    upload_id: Mapped[int] = fk("gstr2b_uploads.id", nullable=False, ondelete="CASCADE")
    supplier_gstin: Mapped[str] = mapped_column(String(15), nullable=False)
    bill_number: Mapped[str] = mapped_column(String(64), nullable=False)
    bill_number_norm: Mapped[str] = mapped_column(String(64), nullable=False)
    bill_date: Mapped[date] = mapped_column(Date, nullable=False)
    taxable_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default="0.00")
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default="0.00")
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default="0.00")
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        check_in("matches", "bucket", MATCH_BUCKETS),
        check_in("matches", "ims_suggestion", IMS_SUGGESTIONS),
        Index("ix_matches_shop_id_period", "shop_id", "period"),
    )

    id: Mapped[int] = pk()
    shop_id: Mapped[int] = shop_id_column()
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    bill_id: Mapped[int | None] = fk("bills.id")
    entry_id: Mapped[int | None] = fk("gstr2b_entries.id", ondelete="CASCADE")
    bucket: Mapped[str] = mapped_column(String(16), nullable=False)
    diff_json: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    ims_suggestion: Mapped[str | None] = mapped_column(String(8), nullable=True)
    ims_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
