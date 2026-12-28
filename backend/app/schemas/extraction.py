"""The fixed JSON shape every reader returns (Requirement 6.2, 6.3).

Readers copy what is printed. A value that is missing or unreadable is ``None``.
Money, quantity and rate values arrive as JSON strings (or numbers) and become
``Decimal``. A value that does not parse is a validation error, which makes the
AI extractor retry once (Requirement 5.10).
"""

from __future__ import annotations

import calendar
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

BillType = Literal["tax_invoice", "bill_of_supply", "kacha"]


def _blank_to_none(value: Any) -> Any:
    if isinstance(value, str) and not value.strip():
        return None
    return value


def _parse_decimal(value: Any) -> Decimal | None:
    """Parse a printed number to ``Decimal`` without going through binary floats."""
    value = _blank_to_none(value)
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("a number is expected, not a boolean")
    if isinstance(value, Decimal):
        parsed = value
    elif isinstance(value, int):
        parsed = Decimal(value)
    elif isinstance(value, float):
        parsed = Decimal(repr(value))
    elif isinstance(value, str):
        # Indian bills print "1,23,456.00". Only grouping commas and spaces are dropped.
        text = value.strip().replace(",", "").replace(" ", "")
        try:
            parsed = Decimal(text)
        except InvalidOperation as exc:
            raise ValueError(f"not a number: {value!r}") from exc
    else:
        raise ValueError(f"a number is expected, got {type(value).__name__}")
    if not parsed.is_finite():
        raise ValueError("a finite number is expected")
    return parsed


def _parse_text(value: Any) -> Any:
    value = _blank_to_none(value)
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, Decimal)) and not isinstance(value, bool):
        # Bill numbers and HSN codes are sometimes returned as bare numbers.
        return str(value)
    return value


def _parse_date(value: Any) -> Any:
    return _blank_to_none(value)


_YEAR_MONTH = re.compile(r"^\s*(\d{4})[-/](\d{1,2})\s*$")
_MONTH_YEAR = re.compile(r"^\s*(\d{1,2})[-/](\d{2}|\d{4})\s*$")
_FULL_DATE = re.compile(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*$")


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _parse_expiry(value: Any) -> Any:
    """Read an expiry date. Bills usually print only a month and year (``02/29``).

    Models turn that into a full date and sometimes pick a day that does not exist
    (``2029-02-29``). An expiry that names only a month runs to the end of that month,
    so a day past the end of the month is clamped to the last day instead of failing the
    whole bill. A value that is not a date at all still raises, so the reader retries.
    """
    value = _blank_to_none(value)
    if not isinstance(value, str):
        return value
    text = value.strip()
    if match := _FULL_DATE.match(text):
        year, month, day = (int(part) for part in match.groups())
        if 1 <= month <= 12 and 1 <= year <= 9999 and day >= 1:
            return date(year, month, min(day, calendar.monthrange(year, month)[1]))
        return text
    if match := _YEAR_MONTH.match(text):
        year, month = int(match.group(1)), int(match.group(2))
        return _month_end(year, month) if 1 <= month <= 12 else text
    if match := _MONTH_YEAR.match(text):
        month, year = int(match.group(1)), int(match.group(2))
        if year < 100:
            year += 2000
        return _month_end(year, month) if 1 <= month <= 12 else text
    return text


Money = Annotated[Decimal | None, BeforeValidator(_parse_decimal)]
Text = Annotated[str | None, BeforeValidator(_parse_text)]
OptionalDate = Annotated[date | None, BeforeValidator(_parse_date)]
ExpiryDate = Annotated[date | None, BeforeValidator(_parse_expiry)]


class LineItem(BaseModel):
    """One printed line. Fields the reader could not read stay ``None``."""

    model_config = ConfigDict(extra="ignore")

    name: Text = None
    hsn: Text = None
    quantity: Money = None
    unit: Text = None
    rate: Money = None
    discount: Money = None
    amount: Money = None
    gst_rate: Money = None
    mrp: Money = None
    expiry: ExpiryDate = None


def _lines_default(value: Any) -> Any:
    return [] if value is None else value


class ExtractionResult(BaseModel):
    """What was printed on a bill. Never calculated or corrected by the reader."""

    model_config = ConfigDict(extra="ignore")

    bill_type: BillType | None = None
    supplier_name: Text = None
    supplier_gstin: Text = None
    buyer_gstin: Text = None
    bill_number: Text = None
    bill_date: OptionalDate = None
    lines: Annotated[list[LineItem], BeforeValidator(_lines_default)] = Field(default_factory=list)
    bill_discount: Money = None
    other_charges: Money = None
    taxable_value: Money = None
    cgst: Money = None
    sgst: Money = None
    igst: Money = None
    round_off: Money = None
    total: Money = None
