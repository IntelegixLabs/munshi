"""The OCR reader: RapidOCR on CPU plus keyword and pattern rules (requirements 6.6, 6.14, 28.1).

``OcrExtractor`` reads printed text from the bill image and copies what it finds into the same
``ExtractionResult`` shape the AI reader returns. It is a fallback reader with no network call.

Rules it follows:

* It copies printed values only. It never calculates a total, a tax or a line amount.
* A field it cannot find stays ``None``. A value that is not a clean number is dropped.
* ``provider`` and ``model`` are ``None`` and ``reader`` is ``"ocr"``, so the UI never shows its
  output as Patram (requirement 6.14).

The rules suit simple tabular tax invoices such as the sample bills. Handwritten or unusual
layouts give many empty fields, which the review screen shows for the user to fill in.
"""

from __future__ import annotations

import io
import re
import time
from collections.abc import Iterable
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.extractors.base import ExtractionOutcome, ImageInput
from app.extractors.imaging import prepare_images
from app.extractors.replay_extractor import restrict_to_fields
from app.schemas.extraction import ExtractionResult, LineItem

_GSTIN = re.compile(r"\b(\d{2}[A-Z0-9]{10}\d[A-Z0-9][A-Z0-9])\b")
_GSTIN_LOOSE = re.compile(r"\b(\d{2}[A-Z0-9]{13})\b")
_DATE = re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b")
_NUMBER = re.compile(r"^-?\d[\d,]*(?:\.\d+)?$")
_UNITS = {"kg", "g", "l", "ltr", "ml", "pcs", "pc", "nos", "box", "pkt", "doz", "bag", "mtr"}
_HSN = re.compile(r"^\d{4,8}$")
_BILL_NO_LABEL = re.compile(
    r"(?:invoice|bill|inv)\s*(?:no|number|#)\.?\s*[:\-]?\s*(.+)$", re.IGNORECASE
)


class OcrUnavailableError(Exception):
    """RapidOCR is not installed. The message is safe to show to the user."""


class OcrExtractor:
    """Reads a bill with RapidOCR and simple rules. Provider and model stay empty."""

    name = "ocr"

    def __init__(self) -> None:
        self._engine: Any = None

    # ------------------------------------------------------------------ public

    def extract(self, images: list[ImageInput]) -> ExtractionOutcome:
        started = time.perf_counter()
        return self._outcome(self._read(images), started)

    def reread(self, images: list[ImageInput], fields: Iterable[str]) -> ExtractionOutcome:
        """Read the bill and keep only the named fields. Others come back as ``None``."""
        started = time.perf_counter()
        return self._outcome(restrict_to_fields(self._read(images), fields), started)

    # ------------------------------------------------------------------ internals

    def _outcome(self, result: ExtractionResult, started: float) -> ExtractionOutcome:
        return ExtractionOutcome(
            result=result,
            reader=self.name,
            provider=None,
            model=None,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    def _get_engine(self) -> Any:
        if self._engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError:
                raise OcrUnavailableError(
                    "The OCR reader is not installed (rapidocr-onnxruntime)."
                ) from None
            self._engine = RapidOCR()
        return self._engine

    def _read(self, images: list[ImageInput]) -> ExtractionResult:
        rows: list[list[str]] = []
        for image in prepare_images(images):
            rows.extend(self._ocr_rows(image))
        return parse_rows(rows)

    def _ocr_rows(self, image: ImageInput) -> list[list[str]]:
        import numpy as np
        from PIL import Image

        with Image.open(io.BytesIO(image.data)) as opened:
            array = np.array(opened.convert("RGB"))
        found, _ = self._get_engine()(array)
        boxes = []
        for box, text, _score in found or []:
            xs = [point[0] for point in box]
            ys = [point[1] for point in box]
            boxes.append((min(xs), sum(ys) / len(ys), max(ys) - min(ys), str(text).strip()))
        return group_rows(boxes)


# ---------------------------------------------------------------------- layout


def group_rows(boxes: list[tuple[float, float, float, str]]) -> list[list[str]]:
    """Group ``(left, centre_y, height, text)`` boxes into text rows, left to right."""
    rows: list[list[tuple[float, float, float, str]]] = []
    for box in sorted(boxes, key=lambda b: b[1]):
        if rows:
            last = rows[-1]
            mean_y = sum(b[1] for b in last) / len(last)
            if abs(box[1] - mean_y) <= max(8.0, 0.5 * max(box[2], last[0][2])):
                last.append(box)
                continue
        rows.append([box])
    return [[b[3] for b in sorted(row, key=lambda b: b[0]) if b[3]] for row in rows]


# ---------------------------------------------------------------------- rules


def _number(text: str) -> Decimal | None:
    cleaned = text.strip().replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
    if not _NUMBER.match(cleaned):
        return None
    try:
        return Decimal(cleaned.replace(",", ""))
    except InvalidOperation:
        return None


def _last_number(row: list[str]) -> Decimal | None:
    for cell in reversed(row):
        value = _number(cell)
        if value is not None:
            return value
        match = re.search(r"-?\d[\d,]*\.\d{1,2}$", cell)
        if match:
            return _number(match.group(0))
    return None


def _parse_date(text: str) -> date | None:
    for match in _DATE.finditer(text):
        day, month, year = (int(part) for part in match.groups())
        try:
            return date(year, month, day)
        except ValueError:
            continue
    return None


def _gstins(rows: list[list[str]]) -> tuple[str | None, str | None]:
    """Supplier GSTIN is the first one printed. The buyer GSTIN follows a 'Buyer' label."""
    supplier: str | None = None
    buyer: str | None = None
    for row in rows:
        line = " ".join(row).upper()
        match = _GSTIN.search(line.replace(" ", "")) or _GSTIN_LOOSE.search(line)
        if not match:
            continue
        if "BUYER" in line or "BILL TO" in line or "RECIPIENT" in line:
            buyer = buyer or match.group(1)
        elif supplier is None:
            supplier = match.group(1)
    return supplier, buyer


def _line_from_row(row: list[str]) -> LineItem | None:
    """A table row looks like: [Sr] name HSN qty+unit rate [gst%] amount. Copy what is there."""
    cells = list(row)
    if len(cells) < 4:
        return None
    # Serial number, if printed as its own cell.
    if re.fullmatch(r"\d{1,2}", cells[0]) and len(cells) > 1 and not _number(cells[1]):
        cells = cells[1:]
    name = cells[0]
    if _number(name) is not None or not re.search(r"[A-Za-z]", name):
        return None
    amount = _last_number(cells)
    if amount is None:
        return None

    hsn: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    rate: Decimal | None = None
    gst_rate: Decimal | None = None
    plain_numbers: list[Decimal] = []

    for cell in cells[1:-1] if len(cells) > 2 else []:
        text = cell.strip()
        qty_unit = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([A-Za-z]+)", text)
        pct = re.fullmatch(r"(\d+(?:\.\d+)?)\s*%", text)
        if pct:
            gst_rate = Decimal(pct.group(1))
        elif qty_unit and qty_unit.group(2).lower() in _UNITS:
            quantity, unit = Decimal(qty_unit.group(1)), qty_unit.group(2)
        elif hsn is None and _HSN.match(text) and "." not in text:
            hsn = text
        else:
            value = _number(text)
            if value is not None:
                plain_numbers.append(value)
    if plain_numbers:
        rate = plain_numbers[0]
    return LineItem(
        name=name,
        hsn=hsn,
        quantity=quantity,
        unit=unit,
        rate=rate,
        amount=amount,
        gst_rate=gst_rate,
    )


def parse_rows(rows: list[list[str]]) -> ExtractionResult:
    """Apply the keyword and pattern rules to OCR text rows."""
    data: dict[str, Any] = {}
    flat = [" ".join(row) for row in rows]
    upper = "\n".join(flat).upper()

    if "TAX INVOICE" in upper:
        data["bill_type"] = "tax_invoice"
    elif "BILL OF SUPPLY" in upper:
        data["bill_type"] = "bill_of_supply"

    supplier, buyer = _gstins(rows)
    data["supplier_gstin"] = supplier
    data["buyer_gstin"] = buyer

    # Supplier name: the first row that is mostly letters and is not a label.
    for row in rows[:4]:
        text = " ".join(row).strip()
        if len(text) >= 3 and re.search(r"[A-Za-z]{3}", text) and ":" not in text:
            if not re.search(r"invoice|bill of supply|gstin", text, re.IGNORECASE):
                data["supplier_name"] = text  # copied as printed
                break

    header_end = 0
    for index, row in enumerate(rows):
        text = " ".join(row)
        if data.get("bill_number") is None:
            match = _BILL_NO_LABEL.search(text)
            if match and not re.search(r"gstin", text, re.IGNORECASE):
                value = match.group(1).strip().split()[0] if match.group(1).strip() else ""
                if value:
                    data["bill_number"] = value
        if data.get("bill_date") is None:
            for cell in row:
                if re.search(r"date", cell, re.IGNORECASE):
                    data["bill_date"] = _parse_date(cell)
                    break
        if any(cell.strip().lower() == "hsn" for cell in row):
            header_end = index + 1

    # Table rows run from the header until the first totals keyword.
    lines: list[LineItem] = []
    totals_start = len(rows)
    for index in range(header_end, len(rows)):
        text = " ".join(rows[index]).lower()
        if re.search(r"taxable|sub\s*total|total|igst|cgst|sgst", text):
            totals_start = index
            break
        line = _line_from_row(rows[index])
        if line is not None:
            lines.append(line)
    data["lines"] = lines

    for row in rows[totals_start:]:
        text = " ".join(row).lower()
        value = _last_number(row)
        if value is None:
            continue
        if "taxable" in text:
            data["taxable_value"] = value
        elif "igst" in text:
            data["igst"] = value
        elif "cgst" in text:
            data["cgst"] = value
        elif "sgst" in text:
            data["sgst"] = value
        elif "round" in text:
            data["round_off"] = value
        elif "discount" in text:
            data["bill_discount"] = value
        elif re.search(r"\b(grand\s*)?total\b", text) and "taxable" not in text:
            data["total"] = value
    return ExtractionResult(**data)
