"""Parser for the eight-column GSTR-2B CSV (requirement 15.3)."""
from __future__ import annotations

import csv
import io

from .common import (
    Gstr2bEntry,
    Gstr2bParseError,
    clean_text,
    decode_content,
    parse_date,
    parse_money,
)

REQUIRED_COLUMNS = (
    "supplier_gstin",
    "bill_number",
    "bill_date",
    "taxable_value",
    "igst",
    "cgst",
    "sgst",
    "total",
)


def parse_gstr2b_csv(content: bytes | str) -> list[Gstr2bEntry]:
    text = decode_content(content)
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""))
        header = [(h or "").strip().lower() for h in (reader.fieldnames or [])]
        if not header:
            raise Gstr2bParseError("CSV file is empty; expected a header row")
        missing = [c for c in REQUIRED_COLUMNS if c not in header]
        if missing:
            raise Gstr2bParseError("CSV is missing required column(s): " + ", ".join(missing))
        reader.fieldnames = header
        entries: list[Gstr2bEntry] = []
        for row in reader:
            line = reader.line_num
            if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
                continue  # blank line
            where = f"CSV line {line}"
            entries.append(
                Gstr2bEntry(
                    supplier_gstin=clean_text(row.get("supplier_gstin"), "supplier_gstin", where).upper(),
                    bill_number=clean_text(row.get("bill_number"), "bill_number", where),
                    bill_date=parse_date(row.get("bill_date"), where),
                    taxable_value=parse_money(row.get("taxable_value"), f"taxable_value, {where}"),
                    igst=parse_money(row.get("igst"), f"igst, {where}"),
                    cgst=parse_money(row.get("cgst"), f"cgst, {where}"),
                    sgst=parse_money(row.get("sgst"), f"sgst, {where}"),
                    total=parse_money(row.get("total"), f"total, {where}"),
                )
            )
        return entries
    except Gstr2bParseError:
        raise
    except csv.Error as exc:
        raise Gstr2bParseError(f"CSV could not be read: {exc}") from exc
