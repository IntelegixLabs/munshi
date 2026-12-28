"""Parser for the GSTR-2B JSON downloaded from the GST portal (requirements 15.1, 15.2).

Shape follows public documentation: ``data.docdata.b2b[]`` holds one object per
supplier (``ctin``) with ``inv[]``. Each invoice has ``inum``, ``dt``, optionally
``val``, and line items under ``itms[]`` (or ``items[]``), whose tax values may be
wrapped in ``itm_det``. Tax keys are accepted as ``iamt/camt/samt`` or
``igst/cgst/sgst``. Isolated here so it can be swapped when a real file is available.
"""
from __future__ import annotations

import json
from decimal import Decimal

from .common import (
    Gstr2bEntry,
    Gstr2bParseError,
    clean_text,
    decode_content,
    parse_date,
    parse_money,
)

_ZERO = Decimal("0")


def _tax(item: dict, keys: tuple[str, ...], where: str) -> Decimal:
    for key in keys:
        if key in item and item[key] is not None:
            return parse_money(item[key], f"{key}, {where}")
    return _ZERO


def parse_gstr2b_json(content: bytes | str) -> list[Gstr2bEntry]:
    text = decode_content(content)
    try:
        doc = json.loads(text, parse_float=Decimal, parse_int=Decimal)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise Gstr2bParseError(f"File is not valid JSON: {exc}") from exc

    try:
        b2b = doc["data"]["docdata"]["b2b"]
    except (KeyError, TypeError) as exc:
        raise Gstr2bParseError("JSON structure is wrong: expected data.docdata.b2b") from exc
    if not isinstance(b2b, list):
        raise Gstr2bParseError("JSON structure is wrong: data.docdata.b2b must be a list")

    entries: list[Gstr2bEntry] = []
    for s_idx, supplier in enumerate(b2b):
        s_where = f"b2b[{s_idx}]"
        if not isinstance(supplier, dict):
            raise Gstr2bParseError(f"JSON structure is wrong: {s_where} must be an object")
        gstin = clean_text(supplier.get("ctin"), "ctin (supplier GSTIN)", s_where).upper()
        invoices = supplier.get("inv")
        if not isinstance(invoices, list):
            raise Gstr2bParseError(f"JSON structure is wrong: {s_where}.inv must be a list")
        for i_idx, inv in enumerate(invoices):
            where = f"{s_where}.inv[{i_idx}]"
            if not isinstance(inv, dict):
                raise Gstr2bParseError(f"JSON structure is wrong: {where} must be an object")
            number = clean_text(inv.get("inum"), "inum (bill number)", where)
            bill_date = parse_date(inv.get("dt"), where)
            items = inv.get("itms", inv.get("items"))
            if not isinstance(items, list):
                raise Gstr2bParseError(f"JSON structure is wrong: {where}.itms must be a list")
            txval = igst = cgst = sgst = _ZERO
            for t_idx, item in enumerate(items):
                i_where = f"{where}.itms[{t_idx}]"
                if not isinstance(item, dict):
                    raise Gstr2bParseError(f"JSON structure is wrong: {i_where} must be an object")
                det = item.get("itm_det", item)
                if not isinstance(det, dict):
                    raise Gstr2bParseError(f"JSON structure is wrong: {i_where}.itm_det must be an object")
                txval += _tax(det, ("txval",), i_where)
                igst += _tax(det, ("iamt", "igst"), i_where)
                cgst += _tax(det, ("camt", "cgst"), i_where)
                sgst += _tax(det, ("samt", "sgst"), i_where)
            if inv.get("val") is not None:
                total = parse_money(inv["val"], f"val, {where}")
            else:
                total = txval + igst + cgst + sgst
            entries.append(
                Gstr2bEntry(
                    supplier_gstin=gstin,
                    bill_number=number,
                    bill_date=bill_date,
                    taxable_value=txval,
                    igst=igst,
                    cgst=cgst,
                    sgst=sgst,
                    total=total,
                )
            )
    return entries
