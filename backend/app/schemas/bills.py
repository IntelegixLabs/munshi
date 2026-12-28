"""Request and response shapes of the bill routes (requirements 7, 10, 12)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.extraction import ExtractionResult, LineItem

BillStatus = Literal["processing", "needs_review", "posted", "rejected", "failed"]

BillSource = Literal["camera", "upload"]

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class BillUpdate(ExtractionResult):
    """Fields the user changed on the review screen.

    Only the fields that are sent change. ``null`` clears a field. Anything else in the body
    (for example ``check_results`` or ``status``) is ignored: the server decides the check
    results by running the checks again (requirement 10.9).
    """

    lines: list[LineItem] | None = None  # sending ``lines`` replaces every line


class OverrideItem(BaseModel):
    """One failed check the user accepts, with the reason that is recorded in the audit log."""

    model_config = ConfigDict(extra="forbid")

    check: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    reason: Reason


class PostRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    override: list[OverrideItem] = Field(default_factory=list, max_length=20)


class TitleUpdate(BaseModel):
    """The name the user gave the bill. Blank or null removes it, so the default name shows."""

    model_config = ConfigDict(extra="forbid")

    title: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=120)] = None


class RejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Reason | None = None


class BillLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str | None
    hsn: str | None
    quantity: Decimal | None
    unit: str | None
    rate: Decimal | None
    discount: Decimal | None
    amount: Decimal | None
    gst_rate: Decimal | None
    mrp: Decimal | None
    expiry: date | None


class CheckResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    check: str
    passed: bool
    skipped: bool
    field: str | None
    reason_en: str | None
    reason_hi: str | None
    detail: Any | None = None


class BillSummary(BaseModel):
    """One row of the bill list."""

    id: int
    status: BillStatus
    title: str | None = None
    source: BillSource = "upload"
    bill_type: str | None
    bill_number: str | None
    bill_date: date | None
    supplier_name: str | None
    total: Decimal | None
    reader: str | None
    provider: str | None
    model: str | None
    failure_message: str | None
    failed_check_count: int
    created_at: datetime


class BillOut(BaseModel):
    """A bill with everything the review screen needs."""

    id: int
    status: BillStatus
    title: str | None = None
    source: BillSource = "upload"
    # "pdf" or "image": what the stored original is. A PDF has a saved first-page picture too.
    file_kind: Literal["pdf", "image"] = "image"
    bill_type: str | None
    party_id: int | None
    supplier_name: str | None
    bill_number: str | None
    bill_date: date | None
    financial_year: str | None
    supplier_gstin: str | None
    buyer_gstin: str | None
    taxable_value: Decimal | None
    cgst: Decimal | None
    sgst: Decimal | None
    igst: Decimal | None
    round_off: Decimal | None
    total: Decimal | None
    bill_discount: Decimal | None
    other_charges: Decimal | None
    credit_eligible: bool
    reader: str | None
    provider: str | None
    model: str | None
    failure_message: str | None
    file_hash: str
    file_url: str
    created_at: datetime
    posted_at: datetime | None
    lines: list[BillLineOut]
    check_results: list[CheckResultOut]
    failed_checks: list[str]
    can_post: bool  # needs_review and every check passes
    duplicate_of: int | None  # the existing bill when the duplicate check failed


class RereadOut(BillOut):
    reread_attempted: bool
    kept: Literal["original", "reread"] | None = None


class UploadError(BaseModel):
    filename: str
    status_code: int
    detail: str
    code: str
    existing_bill_id: int | None = None


class UploadOut(BaseModel):
    bills: list[BillSummary]
    errors: list[UploadError]
