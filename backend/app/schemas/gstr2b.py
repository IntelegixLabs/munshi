"""Response shapes of the GSTR-2B routes (requirements 15 and 16)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel


class BookBillOut(BaseModel):
    bill_id: int
    supplier_gstin: str
    supplier_name: str
    bill_number: str
    bill_date: date
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    total: Decimal
    tax: Decimal
    credit_eligible: bool


class EntryOut(BaseModel):
    id: int | None
    supplier_gstin: str
    bill_number: str
    bill_date: date
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    total: Decimal


class ImsOut(BaseModel):
    suggestion: Literal["accept", "pending", "reject"]
    reason: str


class MatchPairOut(BaseModel):
    bill: BookBillOut
    entry: EntryOut
    # Empty for matched. For mismatch: {"bill_date": {"books", "gstr2b"}, "igst": {"books", "gstr2b", "difference"}, ...}
    diff: dict[str, dict[str, str]]
    ims: ImsOut


class In2bOnlyOut(BaseModel):
    entry: EntryOut
    ims: ImsOut


class BucketsOut(BaseModel):
    matched: list[MatchPairOut]
    mismatch: list[MatchPairOut]
    in_books_only: list[BookBillOut]
    in_2b_only: list[In2bOnlyOut]


class BucketCounts(BaseModel):
    matched: int
    mismatch: int
    in_books_only: int
    in_2b_only: int


class SupplierMessageOut(BaseModel):
    supplier_gstin: str
    supplier_name: str
    supplier_phone: str | None
    bill_numbers: list[str]
    credit_at_risk: Decimal
    message_en: str
    message_hi: str
    whatsapp_link_en: str | None  # null when the supplier has no phone
    whatsapp_link_hi: str | None


class ImsWarningOut(BaseModel):
    """Requirement 16.4. ``applies`` is true when any record is mismatch or in_2b_only."""

    applies: bool
    count: int
    text_en: str
    text_hi: str


class MatchesOut(BaseModel):
    period: str
    uploaded: bool  # false when nothing was uploaded for the period (the empty state)
    source: Literal["json", "csv"] | None
    uploaded_at: datetime | None
    entry_count: int
    buckets: BucketsOut
    counts: BucketCounts
    credit_at_risk: Decimal
    supplier_messages: list[SupplierMessageOut]
    ims_untouched_warning: ImsWarningOut
    portal_note: str
