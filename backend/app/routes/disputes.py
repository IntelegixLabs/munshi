"""Delivery check, disputes and dispute photos.

Requirements 13.2 to 13.7, 13.12, 14.2, 14.3, 14.4, 14.6 and 21.1.

* Reads are open to every signed-in user of the shop. Writes need the owner role.
* Every query goes through a shop-scoped repository, so another shop's bill or dispute is a
  ``404``.
* Nothing is sent to a supplier. ``whatsapp_url`` only opens WhatsApp with the text filled in.
* Photos are private. They are stored with the upload validator and served only by
  ``GET /disputes/{id}/photos/{index}`` after the shop check.
"""

from __future__ import annotations

import logging
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.deps import current_user, require_owner
from app.calc.dispute_amount import dispute_amount
from app.models import User
from app.repositories.bills import BillRepository
from app.repositories.disputes import DisputeRepository
from app.schemas.disputes import (
    DeliveryIn,
    DeliveryOut,
    DisputeCreate,
    DisputeOut,
    DisputeStatus,
    DisputeUpdate,
)
from app.services import delivery as svc
from app.services.audit import record_audit
from app.storage.files import FileStorage, get_file_storage
from app.storage.upload_validator import UploadRejected, validate

logger = logging.getLogger(__name__)

bill_delivery_router = APIRouter(prefix="/bills", tags=["delivery"])
router = APIRouter(prefix="/disputes", tags=["disputes"])

MAX_PHOTOS_PER_DISPUTE = 10
_PHOTO_MEDIA = {"jpg": "image/jpeg", "png": "image/png"}
_PAISA = Decimal("0.01")


def _photo_url(request: Request):
    def build(dispute_id: int, index: int) -> str:
        return request.app.url_path_for("dispute_photo", dispute_id=dispute_id, index=index)

    return build


def _out(request: Request, repo: DisputeRepository, session: Session, dispute: Any) -> DisputeOut:
    bill = BillRepository(session, repo.shop_id).get_required(dispute.bill_id)
    return svc.dispute_out(repo, dispute, bill, _photo_url(request))


# ---- delivery (13.2 to 13.7, 21.1) ------------------------------------------------------------


@bill_delivery_router.post(
    "/{bill_id}/delivery", response_model=DeliveryOut, status_code=status.HTTP_201_CREATED
)
def post_delivery(
    bill_id: int,
    body: DeliveryIn,
    request: Request,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> DeliveryOut:
    """Store received and damaged quantities per line.

    Stock grows by the received quantity. A short, damage or extra dispute with a draft debit
    note is created for each kind that applies. The bill and its totals do not change. A second
    delivery for the same bill answers ``409``.
    """
    bill = BillRepository(db, user.shop_id).get_required_for_update(bill_id)
    try:
        deliveries, disputes = svc.record_delivery(db, user.shop_id, bill, body)
    except svc.DeliveryError as exc:
        db.rollback()
        raise HTTPException(exc.status_code, detail=exc.message) from None
    record_audit(
        db,
        user,
        "delivery.record",
        "bill",
        bill.id,
        {
            "lines": len(deliveries),
            "disputes": [{"id": d.id, "kind": d.kind, "amount": str(d.amount)} for d in disputes],
        },
    )
    for d in disputes:
        record_audit(db, user, "dispute.create", "dispute", d.id, {"kind": d.kind, "via": "delivery"})
    out = svc.delivery_out(db, user.shop_id, bill, deliveries, disputes, _photo_url(request))
    db.commit()
    return out


# ---- disputes (14.2 to 14.4, 14.6) ------------------------------------------------------------


@router.get("", response_model=list[DisputeOut])
def list_disputes(
    request: Request,
    status_filter: DisputeStatus | None = Query(default=None, alias="status"),
    bill_id: int | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[DisputeOut]:
    repo = DisputeRepository(db, user.shop_id)
    bills = BillRepository(db, user.shop_id)
    rows = list(repo.list_disputes(status_filter, bill_id))
    cache: dict[int, tuple[Any, list[Any]]] = {}
    out: list[DisputeOut] = []
    for d in rows:
        if d.bill_id not in cache:
            cache[d.bill_id] = (bills.get_required(d.bill_id), list(repo.for_bill(d.bill_id)))
        bill, siblings = cache[d.bill_id]
        out.append(svc.dispute_out(repo, d, bill, _photo_url(request), siblings))
    return out


@router.get("/{dispute_id}", response_model=DisputeOut)
def get_dispute(
    dispute_id: int,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> DisputeOut:
    repo = DisputeRepository(db, user.shop_id)
    return _out(request, repo, db, repo.get_required(dispute_id))


@router.post("", response_model=DisputeOut, status_code=status.HTTP_201_CREATED)
def create_dispute(
    body: DisputeCreate,
    request: Request,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> DisputeOut:
    """A dispute raised by hand, with a reason (``kind``), items and a note. Photos go to
    ``POST /disputes/{id}/photos``. Without ``amount`` it is the sum of quantity x rate plus GST
    of the items that carry a rate."""
    repo = DisputeRepository(db, user.shop_id)
    bill = BillRepository(db, user.shop_id).get_required(body.bill_id)
    items = [{"name": i.name, "quantity": i.quantity, "unit": i.unit} for i in body.items]
    if body.amount is not None:
        amount = body.amount
    else:
        amount = sum(
            (
                dispute_amount(i.quantity, i.rate, i.gst_rate or Decimal("0"))
                for i in body.items
                if i.rate is not None
            ),
            Decimal("0"),
        )
    dispute = svc.new_dispute(repo, bill, body.kind, Decimal(amount), items, body.note)
    record_audit(
        db, user, "dispute.create", "dispute", dispute.id, {"kind": dispute.kind, "via": "manual"}
    )
    db.commit()
    return _out(request, repo, db, dispute)


@router.patch("/{dispute_id}", response_model=DisputeOut)
def update_dispute(
    dispute_id: int,
    body: DisputeUpdate,
    request: Request,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> DisputeOut:
    """Change the status, the note or the settled amount. A dispute set to ``resolved`` needs a
    settled amount, in this request or saved before (``422`` otherwise)."""
    repo = DisputeRepository(db, user.shop_id)
    dispute = repo.get_required(dispute_id)
    changes = body.model_dump(exclude_unset=True)
    if "settled_amount" in changes and changes["settled_amount"] is not None:
        dispute.settled_amount = changes["settled_amount"].quantize(_PAISA, ROUND_HALF_UP)
    if "status" in changes and changes["status"] is not None:
        dispute.status = changes["status"]
    if "note" in changes:
        dispute.note = changes["note"]
    if dispute.status == "resolved" and dispute.settled_amount is None:
        db.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Give the settled amount to resolve a dispute.",
        )
    record_audit(
        db,
        user,
        "dispute.update",
        "dispute",
        dispute.id,
        {
            "fields": sorted(changes),
            "status": dispute.status,
            "settled_amount": str(dispute.settled_amount) if dispute.settled_amount is not None else None,
        },
    )
    db.commit()
    return _out(request, repo, db, dispute)


# ---- photos (13.12) ---------------------------------------------------------------------------


@router.post(
    "/{dispute_id}/photos", response_model=DisputeOut, status_code=status.HTTP_201_CREATED
)
def upload_dispute_photo(
    dispute_id: int,
    request: Request,
    file: UploadFile = File(...),
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    storage: FileStorage = Depends(get_file_storage),
) -> DisputeOut:
    """Attach a JPG or PNG photo. It goes through the upload validator into private storage."""
    repo = DisputeRepository(db, user.shop_id)
    dispute = repo.get_required(dispute_id)
    paths = list(dispute.photo_paths or [])
    if len(paths) >= MAX_PHOTOS_PER_DISPUTE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"A dispute can have at most {MAX_PHOTOS_PER_DISPUTE} photos.",
        )
    shown = (file.filename or "photo")[:255]
    data = file.file.read(settings.max_upload_bytes + 1)
    try:
        validated = validate(shown, data, settings.max_upload_bytes)
    except UploadRejected as exc:
        code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if exc.code == UploadRejected.TOO_LARGE
            else status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
        )
        raise HTTPException(code, detail=exc.message) from None
    if validated.extension not in _PHOTO_MEDIA:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="A dispute photo must be a JPG or PNG file."
        )
    try:
        stored = storage.save(user.shop_id, validated, data)
    except OSError:
        logger.error("Could not store a dispute photo for shop %s", user.shop_id)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, detail="The photo could not be stored. Try again."
        ) from None
    if stored.path not in paths:
        dispute.photo_paths = [*paths, stored.path]  # new list, so the JSON change is saved
    record_audit(db, user, "dispute.photo", "dispute", dispute.id, {"count": len(dispute.photo_paths)})
    db.commit()
    return _out(request, repo, db, dispute)


@router.get("/{dispute_id}/photos/{index}", name="dispute_photo")
def get_dispute_photo(
    dispute_id: int,
    index: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    storage: FileStorage = Depends(get_file_storage),
) -> Response:
    """A stored photo, only for a user of the dispute's shop (26.1)."""
    dispute = DisputeRepository(db, user.shop_id).get_required(dispute_id)  # 404 for another shop
    paths = dispute.photo_paths or []
    if index < 0 or index >= len(paths):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found")
    path = paths[index]
    media_type = _PHOTO_MEDIA.get(path.rsplit(".", 1)[-1].lower())
    if media_type is None or path.split("/", 1)[0] != str(user.shop_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found")
    try:
        data = storage.read(path)
    except OSError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found") from None
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
