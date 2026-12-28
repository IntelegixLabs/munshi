"""Response shapes for the monthly report (requirement 17.1). Money is a ``Decimal`` with two
places, serialised as a JSON string."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel


class ReportRow(BaseModel):
    bill_count: int
    taxable_value: Decimal
    tax: Decimal
    eligible_credit: Decimal
    total: Decimal


class RateRow(ReportRow):
    gst_rate: Decimal | None  # null for lines without a rate


class SupplierRow(ReportRow):
    supplier_id: int | None
    supplier_name: str


class MonthlyReportOut(BaseModel):
    period: str
    bill_count: int
    total_purchases: Decimal
    taxable_value: Decimal
    total_tax: Decimal
    eligible_credit: Decimal
    by_gst_rate: list[RateRow]
    by_supplier: list[SupplierRow]
