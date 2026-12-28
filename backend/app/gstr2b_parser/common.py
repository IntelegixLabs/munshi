"""Shared types and helpers for the GSTR-2B parsers."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation


class Gstr2bParseError(Exception):
    """Raised when an uploaded GSTR-2B file cannot be read. The message names the problem."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Gstr2bEntry:
    """One supplier invoice reported in GSTR-2B. All money fields are Decimal rupees."""

    supplier_gstin: str
    bill_number: str
    bill_date: date
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    total: Decimal


_DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d")


def decode_content(content: bytes | str) -> str:
    if isinstance(content, str):
        return content
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise Gstr2bParseError("File is not valid UTF-8 text") from exc


def parse_date(value: object, where: str) -> date:
    text = str(value).strip() if value is not None else ""
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise Gstr2bParseError(f"Invalid date {text!r} in {where}; expected DD-MM-YYYY or YYYY-MM-DD")


def parse_money(value: object, where: str) -> Decimal:
    if isinstance(value, float):
        value = repr(value)
    text = str(value).strip().replace(",", "") if value is not None else ""
    if text == "":
        raise Gstr2bParseError(f"Missing amount in {where}")
    try:
        amount = Decimal(text)
    except InvalidOperation as exc:
        raise Gstr2bParseError(f"Invalid amount {text!r} in {where}") from exc
    if not amount.is_finite():
        raise Gstr2bParseError(f"Invalid amount {text!r} in {where}")
    return amount


def clean_text(value: object, field: str, where: str) -> str:
    text = str(value).strip() if value is not None else ""
    if not text:
        raise Gstr2bParseError(f"Missing {field} in {where}")
    return text
