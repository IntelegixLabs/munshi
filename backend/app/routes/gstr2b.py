"""GSTR-2B upload and matching (requirements 15 and 16).

* ``POST /gstr2b`` (owner only): multipart ``file`` + ``period`` (YYYY-MM). A bad file is a
  ``422`` that names the problem and nothing is stored. A new upload replaces the period's data.
* ``GET /gstr2b/{period}/matches`` (any signed-in user of the shop): buckets, credit at risk,
  supplier messages and IMS suggestions, matched live against the posted bills.
"""

from __future__ import annotations

import hashlib

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.deps import current_user, require_owner
from app.gstr2b_parser import Gstr2bParseError, parse_gstr2b_csv, parse_gstr2b_json
from app.models import Gstr2bEntry, User
from app.schemas.gstr2b import MatchesOut
from app.services import gstr2b as svc
from app.services.audit import record_audit

router = APIRouter(prefix="/gstr2b", tags=["gstr2b"])


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail)


def _check_period(period: str) -> None:
    if not svc.valid_period(period):
        raise _unprocessable("Period must look like 2026-10 (YYYY-MM).")


def _source(filename: str | None, data: bytes) -> str:
    """JSON or CSV by file extension, else by the first character of the content."""
    name = (filename or "").lower()
    if name.endswith(".json"):
        return "json"
    if name.endswith(".csv"):
        return "csv"
    head = data.lstrip(b"\xef\xbb\xbf \t\r\n")[:1]
    return "json" if head in (b"{", b"[") else "csv"


@router.post("", response_model=MatchesOut, status_code=status.HTTP_201_CREATED)
def upload_gstr2b(
    period: str = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MatchesOut:
    period = period.strip()
    _check_period(period)
    data = file.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise _unprocessable(f"The file is larger than {settings.max_upload_mb} MB.")
    source = _source(file.filename, data)
    try:
        entries = parse_gstr2b_json(data) if source == "json" else parse_gstr2b_csv(data)
    except Gstr2bParseError as exc:
        raise _unprocessable(exc.message) from None
    if not entries:
        raise _unprocessable("The file has no invoices.")
    for e in entries:
        problem = svc.entry_problem(e)
        if problem:
            raise _unprocessable(problem)

    upload = svc.store_upload(db, user.shop_id, period, source, hashlib.sha256(data).hexdigest(), entries)
    result, items = svc.run_match(db, user.shop_id, period, upload)
    svc.save_matches(db, user.shop_id, period, result, items)
    record_audit(
        db, user, "gstr2b.upload", "gstr2b_upload", upload.id,
        {"period": period, "source": source, "entries": len(entries), "file_hash": upload.file_hash},
    )
    out = svc.build_response(period, upload, result, items, len(entries))
    db.commit()
    return out


@router.get("/{period}/matches", response_model=MatchesOut)
def get_matches(
    period: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> MatchesOut:
    """Matches for the period. ``uploaded`` is false (and the buckets are empty) when no file was
    uploaded for it."""
    _check_period(period)
    upload = svc.latest_upload(db, user.shop_id, period)
    if upload is None:
        return svc.build_response(period, None, None, [], 0)
    result, items = svc.run_match(db, user.shop_id, period, upload)
    count = db.scalar(select(func.count()).select_from(Gstr2bEntry).where(Gstr2bEntry.upload_id == upload.id))
    return svc.build_response(period, upload, result, items, int(count or 0))
