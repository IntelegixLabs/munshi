"""Supplier link (Requirement 22).

* ``POST|GET|DELETE /disputes/{id}/link`` and ``GET /disputes/{id}/credit-notes/{index}`` are for
  signed-in users of the shop. Create and revoke need the owner role.
* ``GET|POST /public/disputes/{token}`` need no login. The token is the only key. It is random
  (``secrets.token_urlsafe(32)``) and only its SHA-256 is stored. An unknown, expired or revoked
  token gives the same ``404``. The response holds only that dispute: its items, amount, debit
  note, status and the supplier's own earlier replies. No other dispute, bill, shop or party data.
* Supplier actions are ``accept`` (the dispute is resolved at its full amount), ``reply`` (text,
  stored as data, escaped by the page) and ``credit_note`` (JPG, PNG or PDF through the same
  upload validator, kept in private storage and fetched back only by the owner route).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.config import Settings, get_settings
from app.db import get_db
from app.deps import current_user, require_owner
from app.models import Dispute, DisputeLink, User
from app.repositories.disputes import DisputeRepository
from app.services.audit import record_audit, record_audit_for
from app.services.delivery import debit_note_data
from app.calc.debit_note import render
from app.storage.files import FileStorage, get_file_storage
from app.storage.upload_validator import UploadRejected, validate
from app.repositories.bills import BillRepository

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/disputes", tags=["supplier-link"])
public_router = APIRouter(prefix="/public", tags=["public"])

LINK_DAYS = 7
MAX_REPLY_CHARS = 1000
MAX_RESPONSES_PER_LINK = 30
_OPEN = ("open", "sent")
_MEDIA = {"jpg": "image/jpeg", "png": "image/png", "pdf": "application/pdf"}
_PAISA = Decimal("0.01")


# ---- token helpers --------------------------------------------------------------------------


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found")


def _is_active(link: DisputeLink) -> bool:
    return link.revoked_at is None and clock.today() <= link.expires_at.date()


def _link_for_token(db: Session, token: str) -> DisputeLink:
    """The live link for a token. Unknown, expired and revoked tokens all raise the same 404."""
    if not token or len(token) > 128 or not token.isascii():
        raise _not_found()
    digest = hash_token(token)
    link = db.scalars(select(DisputeLink).where(DisputeLink.token_hash == digest)).first()
    if link is None or not hmac.compare_digest(link.token_hash, digest) or not _is_active(link):
        raise _not_found()
    return link


def _links(db: Session, shop_id: int, dispute_id: int) -> list[DisputeLink]:
    return list(
        db.scalars(
            select(DisputeLink)
            .where(DisputeLink.shop_id == shop_id, DisputeLink.dispute_id == dispute_id)
            .order_by(DisputeLink.id)
        ).all()
    )


def _all_responses(links: list[DisputeLink]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for link in links:
        out.extend(link.response_json or [])
    return out


# ---- schemas --------------------------------------------------------------------------------


class LinkCreated(BaseModel):
    token: str  # shown once; only its hash is stored
    url: str
    expires_at: datetime


class SupplierResponseOut(BaseModel):
    at: datetime
    action: str
    text: str | None = None
    credit_note_url: str | None = None


class LinkStatus(BaseModel):
    active: bool
    expires_at: datetime | None = None
    responses: list[SupplierResponseOut]


class PublicItem(BaseModel):
    name: str
    quantity: Decimal
    unit: str = ""


class PublicReply(BaseModel):
    at: datetime
    action: str
    text: str | None = None
    has_file: bool = False


class PublicDispute(BaseModel):
    supplier_name: str | None
    bill_number: str | None
    kind: str
    status: str
    amount: Decimal
    items: list[PublicItem]
    debit_note_en: str
    debit_note_hi: str
    language: str
    expires_at: datetime
    can_respond: bool
    replies: list[PublicReply]


# ---- owner routes (22.1, 22.2) --------------------------------------------------------------


@router.post("/{dispute_id}/link", response_model=LinkCreated, status_code=status.HTTP_201_CREATED)
def create_link(
    dispute_id: int,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> LinkCreated:
    """Make a supplier link. The raw token and URL are returned once. An earlier live link of
    this dispute is revoked."""
    dispute = DisputeRepository(db, user.shop_id).get_required(dispute_id)
    if dispute.status not in _OPEN:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="This dispute is already closed.")
    today = clock.today()
    for old in _links(db, user.shop_id, dispute.id):
        if _is_active(old):
            old.revoked_at = datetime.combine(today, time.min)
    token = secrets.token_urlsafe(32)
    expires_at = datetime.combine(today + timedelta(days=LINK_DAYS), time(23, 59, 59))
    link = DisputeLink(
        shop_id=user.shop_id,
        dispute_id=dispute.id,
        token_hash=hash_token(token),
        expires_at=expires_at,
        response_json=[],
    )
    db.add(link)
    db.flush()
    record_audit(db, user, "supplier_link.create", "dispute", dispute.id, {"link_id": link.id})
    db.commit()
    origin = (settings.cors_origins[0] if settings.cors_origins else "").rstrip("/")
    return LinkCreated(token=token, url=f"{origin}/s/{token}", expires_at=expires_at)


@router.delete("/{dispute_id}/link")
def revoke_link(
    dispute_id: int,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    dispute = DisputeRepository(db, user.shop_id).get_required(dispute_id)
    live = [link for link in _links(db, user.shop_id, dispute.id) if _is_active(link)]
    if not live:
        raise _not_found()
    now = datetime.combine(clock.today(), time.min)
    for link in live:
        link.revoked_at = now
    record_audit(db, user, "supplier_link.revoke", "dispute", dispute.id, {"links": len(live)})
    db.commit()
    return {"revoked": True}


@router.get("/{dispute_id}/link", response_model=LinkStatus)
def link_status(
    dispute_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> LinkStatus:
    """Is there a live link, and what did the supplier answer. The link itself is not shown again."""
    dispute = DisputeRepository(db, user.shop_id).get_required(dispute_id)
    links = _links(db, user.shop_id, dispute.id)
    live = [link for link in links if _is_active(link)]
    responses: list[SupplierResponseOut] = []
    n_files = 0
    for r in _all_responses(links):
        url = None
        if r.get("file"):
            url = f"/api/v1/disputes/{dispute.id}/credit-notes/{n_files}"
            n_files += 1
        responses.append(
            SupplierResponseOut(at=r["at"], action=r["action"], text=r.get("text"), credit_note_url=url)
        )
    return LinkStatus(
        active=bool(live),
        expires_at=live[-1].expires_at if live else None,
        responses=responses,
    )


@router.get("/{dispute_id}/credit-notes/{index}", name="dispute_credit_note")
def get_credit_note(
    dispute_id: int,
    index: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    storage: FileStorage = Depends(get_file_storage),
) -> Response:
    """A credit note the supplier attached, only for a user of the dispute's shop."""
    dispute = DisputeRepository(db, user.shop_id).get_required(dispute_id)
    files = [r["file"] for r in _all_responses(_links(db, user.shop_id, dispute.id)) if r.get("file")]
    if index < 0 or index >= len(files):
        raise _not_found()
    path = files[index]
    media_type = _MEDIA.get(path.rsplit(".", 1)[-1].lower())
    if media_type is None or path.split("/", 1)[0] != str(user.shop_id):
        raise _not_found()
    try:
        data = storage.read(path)
    except OSError:
        raise _not_found() from None
    return Response(
        content=data,
        media_type=media_type,
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


# ---- public routes (22.3 to 22.7) -----------------------------------------------------------


def _public_view(db: Session, link: DisputeLink) -> PublicDispute:
    repo = DisputeRepository(db, link.shop_id)
    dispute: Dispute = repo.get_required(link.dispute_id)
    bill = BillRepository(db, link.shop_id).get_required(dispute.bill_id)
    party = repo.party(dispute.party_id)
    items = list(dispute.items_json or [])
    data = debit_note_data(dispute, bill, party, items)
    return PublicDispute(
        supplier_name=party.name if party else None,
        bill_number=bill.bill_number,
        kind=dispute.kind,
        status=dispute.status,
        amount=dispute.amount,
        items=[
            PublicItem(name=i["name"], quantity=Decimal(str(i["quantity"])), unit=i.get("unit") or "")
            for i in items
        ],
        debit_note_en=render(data, "en"),
        debit_note_hi=render(data, "hi"),
        language="hi" if party is not None and party.language == "hi" else "en",
        expires_at=link.expires_at,
        can_respond=dispute.status in _OPEN,
        replies=[
            PublicReply(
                at=r["at"], action=r["action"], text=r.get("text"), has_file=bool(r.get("file"))
            )
            for r in (link.response_json or [])
        ],
    )


@public_router.get("/disputes/{token}", response_model=PublicDispute)
def public_get(token: str, db: Session = Depends(get_db)) -> PublicDispute:
    return _public_view(db, _link_for_token(db, token))


@public_router.post("/disputes/{token}", response_model=PublicDispute)
def public_post(
    token: str,
    action: Annotated[Literal["accept", "reply", "credit_note"], Form()],
    text: Annotated[str | None, Form(max_length=MAX_REPLY_CHARS * 2)] = None,
    file: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    storage: FileStorage = Depends(get_file_storage),
) -> PublicDispute:
    link = _link_for_token(db, token)
    dispute: Dispute = DisputeRepository(db, link.shop_id).get_required(link.dispute_id)
    if dispute.status not in _OPEN:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="This dispute is already closed.")
    responses = list(link.response_json or [])
    if len(responses) >= MAX_RESPONSES_PER_LINK:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Too many answers on this link.")
    clean = (text or "").strip()
    if len(clean) > MAX_REPLY_CHARS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The reply is too long.")
    entry: dict[str, Any] = {"at": datetime.combine(clock.today(), time.min).isoformat(), "action": action}
    audit: dict[str, Any] = {"action": action, "link_id": link.id}

    if action == "reply":
        if not clean:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Write a reply.")
        entry["text"] = clean
        audit["chars"] = len(clean)
    elif action == "credit_note":
        if file is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Attach a file.")
        data = file.file.read(settings.max_upload_bytes + 1)
        try:
            validated = validate((file.filename or "credit-note")[:255], data, settings.max_upload_bytes)
        except UploadRejected as exc:
            code = (
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
                if exc.code == UploadRejected.TOO_LARGE
                else status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
            )
            raise HTTPException(code, detail=exc.message) from None
        if validated.extension not in _MEDIA:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Attach a JPG, PNG or PDF file."
            )
        try:
            stored = storage.save(link.shop_id, validated, data)
        except OSError:
            logger.error("Could not store a credit note for shop %s", link.shop_id)
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR, detail="The file could not be stored."
            ) from None
        entry["file"] = stored.path
        if clean:
            entry["text"] = clean
        audit["file"] = stored.sha256
    else:  # accept: the supplier agrees to the full amount
        dispute.status = "resolved"
        dispute.settled_amount = dispute.amount.quantize(_PAISA)

    link.response_json = [*responses, entry]  # new list, so the JSON change is saved
    record_audit_for(db, link.shop_id, None, f"supplier.{action}", "dispute", dispute.id, audit)
    db.commit()
    return _public_view(db, link)
