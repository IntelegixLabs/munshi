"""Exports: the purchase register CSV and the Tally import XML (requirements 17.3 to 17.5).

Posted bills only, one shop only (``posted_bills_for_period`` filters by shop). Bill text is
untrusted, so CSV cells that start with a formula character are prefixed with a quote, and the XML
is built with ElementTree, which escapes text. Money is ``Decimal``.
"""

from __future__ import annotations

import csv
import io
import re
import xml.etree.ElementTree as ET
from decimal import Decimal

from sqlalchemy.orm import Session

from app.services.books import UNKNOWN_SUPPLIER, ZERO, PostedBill, bill_credit, bill_tax, money, posted_bills_for_period

REGISTER_COLUMNS = [
    "Bill Number",
    "Bill Date",
    "Supplier",
    "Supplier GSTIN",
    "Bill Type",
    "Taxable Value",
    "CGST",
    "SGST",
    "IGST",
    "Total Tax",
    "Round Off",
    "Total",
    "Eligible Credit",
]

PURCHASE_LEDGER = "Purchases"
ROUND_OFF_LEDGER = "Round Off"
INPUT_LEDGERS = (("cgst", "Input CGST"), ("sgst", "Input SGST"), ("igst", "Input IGST"))

_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
_XML_BAD = re.compile("[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def csv_safe(value: object) -> str:
    """Text cell for a CSV: a cell starting with = + - @ (or tab or CR) gets a leading quote so a
    spreadsheet cannot run it as a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA_START) else text


def _supplier_name(pb: PostedBill) -> str:
    return pb.supplier.name if pb.supplier else UNKNOWN_SUPPLIER


def register_csv(db: Session, shop_id: int, period: str) -> str:
    """The purchase register: one row per posted bill."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(REGISTER_COLUMNS)
    for pb in posted_bills_for_period(db, shop_id, period):
        b = pb.bill
        writer.writerow(
            [
                csv_safe(b.bill_number),
                b.bill_date.isoformat() if b.bill_date else "",
                csv_safe(_supplier_name(pb)),
                csv_safe(b.supplier_gstin or (pb.supplier.gstin if pb.supplier else "")),
                csv_safe(b.bill_type),
                money(b.taxable_value),
                money(b.cgst),
                money(b.sgst),
                money(b.igst),
                bill_tax(b),
                money(b.round_off),
                money(b.total),
                bill_credit(b),
            ]
        )
    return out.getvalue()


def voucher_entries(pb: PostedBill) -> list[tuple[str, Decimal, bool]]:
    """Ledger entries (name, positive amount, is_debit) of one purchase voucher. The supplier is
    credited with the bill total. Debits are the purchase, the input tax ledgers and the round-off
    ledger. The round-off entry is whatever is left between the total and taxable plus tax (the
    bill's round off, plus any bill discount or other charge), so debits always equal credits."""
    b = pb.bill
    total, taxable = money(b.total), money(b.taxable_value)
    entries: list[tuple[str, Decimal, bool]] = [(_supplier_name(pb), total, False)]
    entries.append((PURCHASE_LEDGER, taxable, True))
    tax = ZERO
    for attr, name in INPUT_LEDGERS:
        amount = money(getattr(b, attr))
        if amount:
            entries.append((name, amount, True))
            tax += amount
    diff = total - taxable - tax
    if diff:
        entries.append((ROUND_OFF_LEDGER, abs(diff), diff > 0))
    return entries


def _clean(text: str) -> str:
    return _XML_BAD.sub("", text)


def tally_xml(db: Session, shop_id: int, period: str) -> bytes:
    """Tally import XML: one purchase voucher per posted bill."""
    root = ET.Element("ENVELOPE")
    header = ET.SubElement(root, "HEADER")
    ET.SubElement(header, "TALLYREQUEST").text = "Import Data"
    body = ET.SubElement(root, "BODY")
    importdata = ET.SubElement(body, "IMPORTDATA")
    desc = ET.SubElement(importdata, "REQUESTDESC")
    ET.SubElement(desc, "REPORTNAME").text = "Vouchers"
    data = ET.SubElement(importdata, "REQUESTDATA")
    for pb in posted_bills_for_period(db, shop_id, period):
        b = pb.bill
        msg = ET.SubElement(data, "TALLYMESSAGE", {"xmlns:UDF": "TallyUDF"})
        v = ET.SubElement(msg, "VOUCHER", {"VCHTYPE": "Purchase", "ACTION": "Create", "OBJVIEW": "Accounting Voucher View"})
        ET.SubElement(v, "DATE").text = b.bill_date.strftime("%Y%m%d") if b.bill_date else ""
        ET.SubElement(v, "VOUCHERTYPENAME").text = "Purchase"
        ET.SubElement(v, "VOUCHERNUMBER").text = _clean(b.bill_number or str(b.id))
        ET.SubElement(v, "REFERENCE").text = _clean(b.bill_number or "")
        ET.SubElement(v, "PARTYLEDGERNAME").text = _clean(_supplier_name(pb))
        ET.SubElement(v, "NARRATION").text = _clean(f"Munshi bill {b.bill_number or b.id}")
        for name, amount, is_debit in voucher_entries(pb):
            e = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
            ET.SubElement(e, "LEDGERNAME").text = _clean(name)
            # Tally: a debit is "deemed positive" and carries a negative amount.
            ET.SubElement(e, "ISDEEMEDPOSITIVE").text = "Yes" if is_debit else "No"
            ET.SubElement(e, "AMOUNT").text = str(-amount if is_debit else amount)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
