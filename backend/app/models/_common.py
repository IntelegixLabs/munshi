"""Shared column types and helpers for the models."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Numeric, func
from sqlalchemy.orm import MappedColumn, mapped_column

# Requirement 3.1: money is DECIMAL(14,2), quantity is DECIMAL(12,3).
MONEY = Numeric(14, 2)
QUANTITY = Numeric(12, 3)
# GST rate in percent (for example 5.00, 18.00).
PERCENT = Numeric(5, 2)

# Primary and foreign keys share one type so MySQL accepts every foreign key.
ID_TYPE = BigInteger


def pk() -> MappedColumn[int]:
    return mapped_column(ID_TYPE, primary_key=True, autoincrement=True)


def shop_id_column() -> MappedColumn[int]:
    """The tenant column on every business table (requirement 3.3), indexed."""
    return mapped_column(ID_TYPE, ForeignKey("shops.id"), nullable=False, index=True)


def fk(target: str, *, nullable: bool = True, ondelete: str | None = None) -> MappedColumn[int]:
    """A foreign key column. ``target`` is ``table.column``."""
    return mapped_column(ID_TYPE, ForeignKey(target, ondelete=ondelete), nullable=nullable)


def created_now() -> MappedColumn[datetime]:
    """A timestamp the database fills in when the row is inserted."""
    return mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())


def check_in(table: str, column: str, values: Sequence[str]) -> CheckConstraint:
    """A named CHECK that limits ``column`` to ``values``.

    MySQL 8 enforces CHECK constraints. A NULL passes, so nullable columns stay nullable.
    """
    allowed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=f"ck_{table}_{column}")


# Allowed values, shared between the models and the tests.
USER_ROLES = ("owner", "accountant")
LANGUAGES = ("en", "hi")
PARTY_KINDS = ("supplier", "customer")
REGISTRATIONS = ("regular", "composition", "unregistered")
MSME_CLASSES = ("none", "micro", "small", "medium")
ACTIVITIES = ("trader", "manufacturer", "service")
BILL_TYPES = ("tax_invoice", "bill_of_supply", "kacha")
BILL_STATUSES = ("processing", "needs_review", "posted", "rejected", "failed")
READERS = ("ai", "ocr", "replay")
STOCK_MOVE_KINDS = ("receipt", "sale", "adjust")
DISPUTE_KINDS = ("short", "damage", "extra", "missing_invoice")
GSTR2B_SOURCES = ("json", "csv")
MATCH_BUCKETS = ("matched", "mismatch", "in_books_only", "in_2b_only")
IMS_SUGGESTIONS = ("accept", "pending", "reject")
ACTION_TYPES = (
    "pay_overdue",
    "credit_at_risk",
    "open_dispute",
    "price_rise",
    "collect_udhaar",
    "low_stock",
    "review_bill",
)
ACTION_STATUSES = ("open", "done", "dismissed")
