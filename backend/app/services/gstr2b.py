"""GSTR-2B service: store an upload, match it against posted books, build the response.

Matching is live. ``matches`` rows are saved at upload time as a snapshot for the period.
"""

from __future__ import annotations

import calendar
import re
from datetime import date
from decimal import Decimal
from typing import Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.calc.matching import BookBill, MatchResult, match, supplier_messages
from app.gstr2b_parser import Gstr2bEntry as ParsedEntry
from app.models import Bill, Gstr2bEntry, Gstr2bUpload, Match, Party
from app.rules.checks import normalise_bill_number
from app.schemas import gstr2b as s
from app.services.ims import ImsItem, suggest_for_result

PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
PORTAL_NOTE = (
    "You act on the GST portal. Munshi only suggests and does not file anything on the GST portal."
)
IMS_WARNING_EN = (
    "On the GST portal, an IMS record you do not touch is treated as accepted. "
    "Review the records below that do not match your books before the return is filed."
)
IMS_WARNING_HI = (
    "GST पोर्टल पर जिस IMS रिकॉर्ड पर आप कुछ नहीं करते, उसे स्वीकार किया हुआ माना जाता है। "
    "रिटर्न भरने से पहले नीचे के गलत रिकॉर्ड देख लें।"
)


def valid_period(period: str) -> bool:
    return bool(PERIOD_RE.match(period))


def period_range(period: str) -> tuple[date, date]:
    year, month = int(period[:4]), int(period[5:])
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def entry_problem(e: ParsedEntry) -> str | None:
    """Reject values that would not fit the columns, naming the problem."""
    if len(e.supplier_gstin) != 15:
        return f"Supplier GSTIN {e.supplier_gstin!r} must be 15 characters"
    if len(e.bill_number) > 64:
        return f"Bill number {e.bill_number[:20]!r}... is longer than 64 characters"
    return None


def books_for_period(db: Session, shop_id: int, period: str) -> list[BookBill]:
    first, last = period_range(period)
    rows = db.execute(
        select(Bill, Party)
        .outerjoin(Party, Party.id == Bill.party_id)
        .where(
            Bill.shop_id == shop_id,
            Bill.status == "posted",
            Bill.bill_date >= first,
            Bill.bill_date <= last,
            Bill.supplier_gstin.is_not(None),
            Bill.bill_number.is_not(None),
        )
        .order_by(Bill.bill_date, Bill.id)
    ).all()
    zero = Decimal("0.00")
    return [
        BookBill(
            bill_id=b.id,
            supplier_gstin=b.supplier_gstin,
            bill_number=b.bill_number,
            bill_date=b.bill_date,
            taxable_value=b.taxable_value or zero,
            igst=b.igst or zero,
            cgst=b.cgst or zero,
            sgst=b.sgst or zero,
            total=b.total or zero,
            credit_eligible=bool(b.credit_eligible),
            supplier_name=(p.name if p else "") or "",
            supplier_phone=p.phone if p else None,
        )
        for b, p in rows
    ]


def latest_upload(db: Session, shop_id: int, period: str) -> Gstr2bUpload | None:
    return db.scalars(
        select(Gstr2bUpload)
        .where(Gstr2bUpload.shop_id == shop_id, Gstr2bUpload.period == period)
        .order_by(Gstr2bUpload.id.desc())
    ).first()


def store_upload(
    db: Session, shop_id: int, period: str, source: str, file_hash: str, entries: Sequence[ParsedEntry]
) -> Gstr2bUpload:
    """Replace the period's upload, entries and matches. The caller commits."""
    old = list(db.scalars(select(Gstr2bUpload.id).where(Gstr2bUpload.shop_id == shop_id, Gstr2bUpload.period == period)))
    db.execute(delete(Match).where(Match.shop_id == shop_id, Match.period == period))
    if old:
        db.execute(delete(Gstr2bEntry).where(Gstr2bEntry.upload_id.in_(old)))
        db.execute(delete(Gstr2bUpload).where(Gstr2bUpload.id.in_(old)))
    upload = Gstr2bUpload(shop_id=shop_id, period=period, source=source, file_hash=file_hash)
    db.add(upload)
    db.flush()
    db.add_all(
        Gstr2bEntry(
            shop_id=shop_id,
            upload_id=upload.id,
            supplier_gstin=e.supplier_gstin,
            bill_number=e.bill_number,
            bill_number_norm=normalise_bill_number(e.bill_number),
            bill_date=e.bill_date,
            taxable_value=e.taxable_value,
            igst=e.igst,
            cgst=e.cgst,
            sgst=e.sgst,
            total=e.total,
        )
        for e in entries
    )
    db.flush()
    return upload


def run_match(db: Session, shop_id: int, period: str, upload: Gstr2bUpload) -> tuple[MatchResult, list[ImsItem]]:
    entries = list(
        db.scalars(select(Gstr2bEntry).where(Gstr2bEntry.upload_id == upload.id).order_by(Gstr2bEntry.id))
    )
    result = match(books_for_period(db, shop_id, period), entries)
    return result, suggest_for_result(result)


def save_matches(db: Session, shop_id: int, period: str, result: MatchResult, items: list[ImsItem]) -> None:
    ims = {id(i.entry): i for i in items}
    for pair in (*result.matched, *result.mismatch):
        i = ims[id(pair.entry)]
        db.add(
            Match(
                shop_id=shop_id, period=period, bill_id=pair.bill.bill_id, entry_id=pair.entry.id,
                bucket=pair.bucket, diff_json=pair.diff or None,
                ims_suggestion=i.suggestion, ims_reason=i.reason,
            )
        )
    for bill in result.in_books_only:
        db.add(Match(shop_id=shop_id, period=period, bill_id=bill.bill_id, bucket="in_books_only"))
    for entry in result.in_2b_only:
        i = ims[id(entry)]
        db.add(
            Match(
                shop_id=shop_id, period=period, entry_id=entry.id, bucket="in_2b_only",
                ims_suggestion=i.suggestion, ims_reason=i.reason,
            )
        )
    db.flush()


def _bill_out(b: BookBill) -> s.BookBillOut:
    return s.BookBillOut(
        bill_id=b.bill_id, supplier_gstin=b.supplier_gstin, supplier_name=b.supplier_name or b.supplier_gstin,
        bill_number=b.bill_number, bill_date=b.bill_date, taxable_value=b.taxable_value, igst=b.igst,
        cgst=b.cgst, sgst=b.sgst, total=b.total, tax=b.tax, credit_eligible=b.credit_eligible,
    )


def _entry_out(e) -> s.EntryOut:
    return s.EntryOut(
        id=getattr(e, "id", None), supplier_gstin=e.supplier_gstin, bill_number=e.bill_number,
        bill_date=e.bill_date, taxable_value=e.taxable_value, igst=e.igst, cgst=e.cgst, sgst=e.sgst,
        total=e.total,
    )


def build_response(period: str, upload: Gstr2bUpload | None, result: MatchResult | None, items: list[ImsItem], entry_count: int) -> s.MatchesOut:
    ims = {id(i.entry): s.ImsOut(suggestion=i.suggestion, reason=i.reason) for i in items}
    if result is None:
        buckets = s.BucketsOut(matched=[], mismatch=[], in_books_only=[], in_2b_only=[])
        messages: list = []
        risk = Decimal("0.00")
    else:
        def pairs(ps):
            return [
                s.MatchPairOut(bill=_bill_out(p.bill), entry=_entry_out(p.entry), diff=p.diff, ims=ims[id(p.entry)])
                for p in ps
            ]

        buckets = s.BucketsOut(
            matched=pairs(result.matched),
            mismatch=pairs(result.mismatch),
            in_books_only=[_bill_out(b) for b in result.in_books_only],
            in_2b_only=[s.In2bOnlyOut(entry=_entry_out(e), ims=ims[id(e)]) for e in result.in_2b_only],
        )
        messages = [
            s.SupplierMessageOut(**{**m.__dict__, "bill_numbers": list(m.bill_numbers)})
            for m in supplier_messages(result.in_books_only, period)
        ]
        risk = result.credit_at_risk
    counts = s.BucketCounts(
        matched=len(buckets.matched), mismatch=len(buckets.mismatch),
        in_books_only=len(buckets.in_books_only), in_2b_only=len(buckets.in_2b_only),
    )
    wrong = counts.mismatch + counts.in_2b_only
    return s.MatchesOut(
        period=period,
        uploaded=upload is not None,
        source=upload.source if upload else None,
        uploaded_at=upload.uploaded_at if upload else None,
        entry_count=entry_count,
        buckets=buckets,
        counts=counts,
        credit_at_risk=risk,
        supplier_messages=messages,
        ims_untouched_warning=s.ImsWarningOut(
            applies=wrong > 0, count=wrong, text_en=IMS_WARNING_EN, text_hi=IMS_WARNING_HI
        ),
        portal_note=PORTAL_NOTE,
    )
