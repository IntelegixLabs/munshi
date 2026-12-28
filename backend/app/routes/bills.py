"""Bill routes: upload, list, read, file, edit, reread, post and reject.

Requirements 7.1, 7.10, 10.8 to 10.11, 12.6 and 26.1.

* Reads (``GET``) are open to every signed-in user of the shop. Everything that changes a bill
  needs the owner role, so an accountant can look but not touch.
* Every query goes through ``BillRepository``, so another shop's bill looks like a missing one
  (``404``).
* The server owns the check results. A body can carry field values, never check results: the
  checks run again on the stored bill for every edit, reread and post.
* The bill file is private. ``GET /bills/{id}/file`` checks the shop and returns the bytes.

Status rules
------------
``needs_review`` bills can be edited, reread, posted and rejected. A ``failed`` bill can be
retried (``reread`` starts the whole pipeline again) or rejected. Any other status gives ``409``.

Posting
-------
``POST /bills/{id}/post`` runs every check again. When all pass, the bill is posted. When some
fail, it answers ``422`` with the failed checks, unless the body has ``override: [{check, reason}]``
that covers every failed check. Each override writes a ``bill.override`` audit entry with the user,
the check, the reason and every failed check (the entry carries the time). A bill that duplicates
another bill (same supplier, bill number and financial year) is never posted: it answers ``409``
and names the other bill. The user rejects it, or edits the number if it was misread.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.deps import current_user, require_owner
from app.extractors.base import Extractor
from app.extractors.imaging import ImageError, pdf_first_page
from app.extractors.provider_factory import DbModelCallRecorder
from app.extractors.selection import create_extractor, record_reader
from app.models import Bill, BillLine, CheckResult, ModelCall, User
from app.repositories.bills import BillRepository
from app.rules.engine import fields_to_reread
from app.schemas.bills import (
    BillLineOut,
    BillOut,
    BillSource,
    BillStatus,
    BillSummary,
    BillUpdate,
    CheckResultOut,
    PostRequest,
    RejectRequest,
    RereadOut,
    TitleUpdate,
    UploadError,
    UploadOut,
)
from app.schemas.extraction import ExtractionResult
from app.services import bill_pipeline as bp
from app.services import price_watch
from app.services.audit import record_audit
from app.storage.files import FileStorage, get_file_storage
from app.storage.upload_validator import UploadRejected, validate

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/bills", tags=["bills"])

MAX_FILES_PER_UPLOAD = 20

_UPLOAD_STATUS = {
    UploadRejected.UNSUPPORTED_TYPE: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    UploadRejected.EXTENSION_MISMATCH: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    UploadRejected.TOO_LARGE: status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
}
_FILE_MEDIA = {"jpg": "image/jpeg", "png": "image/png", "pdf": "application/pdf"}

ReaderFactory = Callable[[Settings, int, int], Extractor]


# ---- dependencies (tests replace the last two) --------------------------------------------


def bill_repository(
    user: User = Depends(current_user), db: Session = Depends(get_db)
) -> BillRepository:
    return BillRepository(db, user.shop_id)


def default_reader_factory(settings: Settings, shop_id: int, bill_id: int) -> Extractor:
    """The reader named by ``EXTRACTOR``, logging provider calls to ``model_calls``."""
    return create_extractor(settings, on_call=DbModelCallRecorder(shop_id, bill_id))


def get_reader_factory() -> ReaderFactory:
    return default_reader_factory


def get_pipeline_runner() -> Callable[..., Any]:
    """What the upload route schedules as a background task."""
    return bp.run_bill_pipeline


# ---- helpers --------------------------------------------------------------------------------


def _conflict(message: str, **extra: Any) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail={"message": message, **extra})


def _require_status(bill: Bill, allowed: tuple[str, ...], action: str) -> None:
    if bill.status not in allowed:
        raise _conflict(
            f"A bill that is {bill.status} cannot be {action}.", status=bill.status
        )


def _failed_rows(results: Any) -> list[CheckResult]:
    return [r for r in results if not r.passed and not r.skipped]


def _failed_detail(outcomes: Any, overridden: set[str] | None = None) -> list[dict[str, Any]]:
    return [
        {
            "check": o.check,
            "field": o.field,
            "reason_en": o.reason_en,
            "reason_hi": o.reason_hi,
            "overridden": bool(overridden and o.check in overridden),
        }
        for o in outcomes
    ]


def _summary(bill: Bill, supplier_name: str | None, failed_count: int) -> BillSummary:
    return BillSummary(
        id=bill.id,
        status=bill.status,  # type: ignore[arg-type]
        title=bill.title,
        source=bill.source,  # type: ignore[arg-type]
        bill_type=bill.bill_type,
        bill_number=bill.bill_number,
        bill_date=bill.bill_date,
        supplier_name=supplier_name,
        total=bill.total,
        reader=bill.reader,
        provider=bill.provider,
        model=bill.model,
        failure_message=bill.failure_message,
        failed_check_count=failed_count,
        created_at=bill.created_at,
    )


def _bill_out(request: Request, repo: BillRepository, bill: Bill) -> BillOut:
    return BillOut(**_bill_fields(request, repo, bill))


def _bill_fields(request: Request, repo: BillRepository, bill: Bill) -> dict[str, Any]:
    results = repo.check_results(bill.id)
    failed = _failed_rows(results)
    duplicate_of = None
    for row in failed:
        if row.check == "duplicate" and isinstance(row.detail_json, dict):
            duplicate_of = row.detail_json.get("existing_bill_id")
    return {
        "id": bill.id,
        "status": bill.status,
        "title": bill.title,
        "source": bill.source,
        "file_kind": "pdf" if bill.file_path.lower().endswith(".pdf") else "image",
        "bill_type": bill.bill_type,
        "party_id": bill.party_id,
        "supplier_name": repo.supplier_name(bill),
        "bill_number": bill.bill_number,
        "bill_date": bill.bill_date,
        "financial_year": bill.financial_year,
        "supplier_gstin": bill.supplier_gstin,
        "buyer_gstin": bill.buyer_gstin,
        "taxable_value": bill.taxable_value,
        "cgst": bill.cgst,
        "sgst": bill.sgst,
        "igst": bill.igst,
        "round_off": bill.round_off,
        "total": bill.total,
        "bill_discount": bill.bill_discount,
        "other_charges": bill.other_charges,
        "credit_eligible": bool(bill.credit_eligible),
        "reader": bill.reader,
        "provider": bill.provider,
        "model": bill.model,
        "failure_message": bill.failure_message,
        "file_hash": bill.file_hash,
        "file_url": request.app.url_path_for("bill_file", bill_id=bill.id),
        "created_at": bill.created_at,
        "posted_at": bill.posted_at,
        "lines": [BillLineOut.model_validate(line) for line in repo.lines(bill.id)],
        "check_results": [
            CheckResultOut(
                check=r.check,
                passed=r.passed,
                skipped=r.skipped,
                field=r.field,
                reason_en=r.reason_en,
                reason_hi=r.reason_hi,
                detail=r.detail_json,
            )
            for r in results
        ],
        "failed_checks": [r.check for r in failed],
        "can_post": bill.status == "needs_review" and not failed,
        "duplicate_of": duplicate_of,
    }


def _stored_paths(bill: Bill) -> list[str]:
    """The stored files of a bill: the original (photo or PDF) and the saved picture of a PDF."""
    return [p for p in (bill.file_path, bill.preview_path) if p]


def _remove_files(
    db: Session, storage: FileStorage, shop_id: int, bill_id: int, paths: list[str]
) -> None:
    """Delete stored files once their bill is gone or rejected.

    New files are never shared, but a file saved by an older version was named by its content, so
    another bill of this shop may share it. That file stays.
    """
    for path in paths:
        still_used = db.scalar(
            select(func.count()).select_from(Bill).where(
                Bill.shop_id == shop_id,
                Bill.id != bill_id,
                (Bill.file_path == path) | (Bill.preview_path == path),
            )
        )
        if not still_used:
            storage.delete(path)


def _stored_name(bill: Bill) -> str:
    """The name of the stored file. The user's own file name is not kept, so a reread passes this.

    The replay reader matches by the SHA-256 of the bytes first, so the name does not matter to it.
    """
    return PurePosixPath(bill.file_path).name


# ---- upload (7.1) -----------------------------------------------------------------------------


@router.post("", response_model=UploadOut, status_code=status.HTTP_201_CREATED)
def upload_bills(
    background: BackgroundTasks,
    files: list[UploadFile] = File(...),
    source: BillSource = Form("upload"),
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    storage: FileStorage = Depends(get_file_storage),
    runner: Callable[..., Any] = Depends(get_pipeline_runner),
) -> Any:
    """Create one ``processing`` bill per accepted file and read each in the background.

    Files are handled one by one. A refused file (type or size) is listed in ``errors`` and does
    not stop the others. When no file is accepted the answer carries the status of the first
    refusal: ``415`` (type), ``413`` (size) or ``500`` (could not be stored). Every file is
    renamed on storage, so uploading the same file again is accepted and gets its own bill.
    """
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Upload at most {MAX_FILES_PER_UPLOAD} files at a time.",
        )

    accepted: list[Bill] = []
    errors: list[UploadError] = []

    for upload in files:
        shown = (upload.filename or "upload")[:255]
        data = upload.file.read(settings.max_upload_bytes + 1)  # one byte more shows "too large"
        try:
            validated = validate(shown, data, settings.max_upload_bytes)
        except UploadRejected as exc:
            errors.append(
                UploadError(
                    filename=shown,
                    status_code=_UPLOAD_STATUS.get(exc.code, status.HTTP_415_UNSUPPORTED_MEDIA_TYPE),
                    detail=exc.message,
                    code=exc.code,
                )
            )
            continue
        try:
            stored = storage.save(user.shop_id, validated, data)
        except OSError:
            logger.error("Could not store an uploaded file for shop %s", user.shop_id)
            errors.append(
                UploadError(
                    filename=shown,
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="The file could not be stored. Try again.",
                    code="storage_error",
                )
            )
            continue
        # A PDF is kept with a picture of its first page, so the screen never needs a PDF viewer.
        preview_path = None
        if validated.extension == "pdf":
            try:
                preview_path = storage.save_derived(
                    user.shop_id, "png", pdf_first_page(data).data
                )
            except (ImageError, OSError):
                # The bill is still read and kept. The picture is made again when it is asked for.
                logger.warning("Could not save the first-page picture of a PDF for shop %s", user.shop_id)
        bill = bp.register_upload(
            db, user.shop_id, user.id, validated, stored.path, source=source, preview_path=preview_path
        )
        accepted.append(bill)
        # The bill is saved. Schedule its reading now, so a later file cannot lose it.
        background.add_task(runner, bill.id, user.shop_id, user.id, validated.filename)

    if not accepted:
        first = errors[0]
        return JSONResponse(
            status_code=first.status_code,
            content={"detail": first.detail, "errors": [e.model_dump() for e in errors]},
        )
    return UploadOut(bills=[_summary(b, None, 0) for b in accepted], errors=errors)


# ---- read (7.1, 12.1) -------------------------------------------------------------------------


@router.get("", response_model=list[BillSummary])
def list_bills(
    status_filter: BillStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    repo: BillRepository = Depends(bill_repository),
) -> list[BillSummary]:
    rows = repo.list_bills(status_filter, limit=limit, offset=offset)
    counts = repo.failed_check_counts([bill.id for bill, _ in rows])
    return [_summary(bill, name, counts.get(bill.id, 0)) for bill, name in rows]


@router.get("/{bill_id}", response_model=BillOut)
def get_bill(
    bill_id: int, request: Request, repo: BillRepository = Depends(bill_repository)
) -> BillOut:
    return _bill_out(request, repo, repo.get_required(bill_id))


@router.get("/{bill_id}/file", name="bill_file")
def get_bill_file(
    bill_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    storage: FileStorage = Depends(get_file_storage),
) -> Response:
    """The stored file, only for a user of the bill's shop (7.10, 26.1)."""
    bill = BillRepository(db, user.shop_id).get_required(bill_id)  # 404 for another shop
    extension = bill.file_path.rsplit(".", 1)[-1].lower()
    media_type = _FILE_MEDIA.get(extension)
    # The stored path starts with the shop id. A path that does not is never served.
    if media_type is None or bill.file_path.split("/", 1)[0] != str(user.shop_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found")
    try:
        data = storage.read(bill.file_path)
    except OSError:  # FileNotFoundError is an OSError
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found") from None
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": f'inline; filename="bill-{bill.id}.{extension}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{bill_id}/preview", name="bill_preview")
def get_bill_preview(
    bill_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    storage: FileStorage = Depends(get_file_storage),
) -> Response:
    """The bill as one picture: page 1 of a PDF as a PNG, or the photo itself.

    A phone may have no PDF viewer, and the first page is all the screen needs, even for a bill
    of many pages. The same shop check as the file itself.
    """
    bill = BillRepository(db, user.shop_id).get_required(bill_id)  # 404 for another shop
    extension = bill.file_path.rsplit(".", 1)[-1].lower()
    media_type = _FILE_MEDIA.get(extension)
    if media_type is None or bill.file_path.split("/", 1)[0] != str(user.shop_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found")
    saved = None
    if bill.preview_path and bill.preview_path.split("/", 1)[0] == str(user.shop_id):
        try:
            saved = storage.read(bill.preview_path)
        except OSError:
            saved = None
    if saved is not None:
        data, media_type, extension = saved, "image/png", "png"
    else:
        try:
            data = storage.read(bill.file_path)
        except OSError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found") from None
    if saved is None and extension == "pdf":
        try:
            page = pdf_first_page(data)
        except ImageError:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The PDF cannot be shown."
            ) from None
        data, media_type, extension = page.data, page.media_type, "png"
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": f'inline; filename="bill-{bill.id}-preview.{extension}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ---- edit (10.9) ------------------------------------------------------------------------------


@router.patch("/{bill_id}", response_model=BillOut)
def update_bill(
    bill_id: int,
    body: BillUpdate,
    request: Request,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BillOut:
    """Apply the edited fields and run every check again on the server.

    The bill stays ``needs_review``. When every check passes the screen offers Post
    (``can_post`` is true). A check result in the body is ignored.
    """
    repo = BillRepository(db, user.shop_id)
    bill = repo.get_required_for_update(bill_id)
    _require_status(bill, ("needs_review",), "edited")

    changes: dict[str, Any] = {
        name: getattr(body, name)
        for name in body.model_fields_set
        if name in ExtractionResult.model_fields
    }
    if changes.get("lines", []) is None:
        del changes["lines"]
    edited = bp.extraction_from_bill(db, bill).model_copy(update=changes)

    evaluation = bp.evaluate_extraction(db, bill, edited, settings=settings)
    bp.save_evaluation(db, bill, evaluation)
    # A supplier name the user typed for a supplier the shop does not know yet creates the party.
    if (
        (changes.get("supplier_name") or "").strip()
        and evaluation.supplier is None
        and evaluation.duplicate_of is None
    ):
        bp.ensure_supplier(db, user.id, bill, evaluation)
    record_audit(
        db,
        user,
        "bill.edit",
        "bill",
        bill.id,
        {"fields": sorted(changes), "failed_checks": [o.check for o in evaluation.failures]},
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _conflict("Another bill of this supplier has the same bill number and year.") from None
    return _bill_out(request, repo, bill)


# ---- title and discard ------------------------------------------------------------------------


@router.patch("/{bill_id}/title", response_model=BillOut)
def update_title(
    bill_id: int,
    body: TitleUpdate,
    request: Request,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> BillOut:
    """Set the bill's name. A blank name removes it, so the default name shows again.

    The name is a label only, so any status may change it. No check runs again.
    """
    repo = BillRepository(db, user.shop_id)
    bill = repo.get_required_for_update(bill_id)
    bill.title = body.title or None
    record_audit(db, user, "bill.title", "bill", bill.id, {"title": bill.title})
    db.commit()
    return _bill_out(request, repo, bill)


@router.delete("/{bill_id}", status_code=status.HTTP_204_NO_CONTENT)
def discard_bill(
    bill_id: int,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
    storage: FileStorage = Depends(get_file_storage),
) -> Response:
    """Delete a bill that was read badly, with its lines, checks, model logs, file and picture.

    Only ``failed`` and ``needs_review`` bills can go. A bill still being read or already posted
    or rejected is kept (``409``). The audit log keeps one entry that says the bill was discarded,
    without any of its content.
    """
    repo = BillRepository(db, user.shop_id)
    bill = repo.get_required_for_update(bill_id)
    _require_status(bill, ("failed", "needs_review"), "discarded")

    paths = _stored_paths(bill)
    previous = bill.status
    db.execute(delete(CheckResult).where(CheckResult.bill_id == bill.id))
    db.execute(delete(BillLine).where(BillLine.bill_id == bill.id))
    db.execute(delete(ModelCall).where(ModelCall.bill_id == bill.id))
    db.delete(bill)
    record_audit(db, user, "bill.discard", "bill", bill_id, {"from_status": previous})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _conflict("This bill is already used elsewhere, so it cannot be discarded.") from None

    _remove_files(db, storage, user.shop_id, bill_id, paths)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- reread (10.8) ----------------------------------------------------------------------------


@router.post("/{bill_id}/reread", response_model=RereadOut)
def reread_bill(
    bill_id: int,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    storage: FileStorage = Depends(get_file_storage),
    reader_factory: ReaderFactory = Depends(get_reader_factory),
    runner: Callable[..., Any] = Depends(get_pipeline_runner),
) -> RereadOut:
    """Read the failing fields again and run every check again.

    * ``failed`` bill (Retry): the whole pipeline starts again in the background. The answer is
      ``202`` with the bill ``processing``.
    * ``needs_review`` bill: one reread of only the fields behind failing checks, merged into the
      stored values. The reread is kept only when it fails fewer checks (10.3, 10.4). The bill
      stays ``needs_review``. A reader error answers ``502`` and changes nothing.
    """
    repo = BillRepository(db, user.shop_id)
    bill = repo.get_required_for_update(bill_id)
    _require_status(bill, ("failed", "needs_review"), "read again")

    if bill.status == "failed":
        bill.status = "processing"
        bill.failure_message = None
        record_audit(db, user, "bill.retry", "bill", bill.id, {"from_status": "failed"})
        db.commit()
        background.add_task(runner, bill.id, user.shop_id, user.id, _stored_name(bill))
        response.status_code = status.HTTP_202_ACCEPTED
        return RereadOut(**_bill_fields(request, repo, bill), reread_attempted=False, kept=None)

    first = bp.evaluate_extraction(db, bill, bp.extraction_from_bill(db, bill), settings=settings)
    fields = fields_to_reread(first.outcomes) if first.failures else []
    if not fields:
        bp.save_check_results(db, bill, first)
        db.commit()
        return RereadOut(**_bill_fields(request, repo, bill), reread_attempted=False, kept=None)

    try:
        reader = reader_factory(settings, user.shop_id, bill.id)
        outcome = reader.reread([bp.image_for_bill(storage, bill, _stored_name(bill))], fields)
    except FileNotFoundError:
        db.rollback()
        raise _conflict(bp.MSG_FILE_MISSING) from None
    except Exception as exc:
        db.rollback()
        logger.error("Reread failed for bill %s: %s", bill_id, type(exc).__name__)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail=bp.failure_message_for(exc)
        ) from None

    merged = bp.merge_reread(first.extraction, outcome.result, fields)
    second = bp.evaluate_extraction(db, bill, merged, settings=settings)
    kept = bp.choose_result(len(first.failures), len(second.failures))
    if kept == "reread":
        bp.save_evaluation(db, bill, second)
        record_reader(bill, outcome)
    else:
        bp.save_check_results(db, bill, first)
    record_audit(
        db,
        user,
        "bill.reread",
        "bill",
        bill.id,
        {
            "via": "user",
            "fields": fields,
            "original_failures": len(first.failures),
            "reread_failures": len(second.failures),
            "kept": kept,
        },
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _conflict("Another bill of this supplier has the same bill number and year.") from None
    return RereadOut(**_bill_fields(request, repo, bill), reread_attempted=True, kept=kept)


# ---- post (10.10, 10.11) ----------------------------------------------------------------------


@router.post("/{bill_id}/post", response_model=BillOut)
def post_bill(
    bill_id: int,
    request: Request,
    body: PostRequest | None = None,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BillOut:
    """Post a ``needs_review`` bill to the books.

    The checks run again on the stored bill. A failed check refuses the post with ``422`` unless
    ``override`` names it with a reason. Every override is written to the audit log.
    """
    repo = BillRepository(db, user.shop_id)
    bill = repo.get_required_for_update(bill_id)
    _require_status(bill, ("needs_review",), "posted")
    overrides = {o.check: o.reason for o in (body.override if body else [])}

    evaluation = bp.evaluate_extraction(db, bill, bp.extraction_from_bill(db, bill), settings=settings)
    failures = evaluation.failures

    if evaluation.duplicate_of is not None:
        raise _conflict(
            f"This bill has the same supplier, bill number and year as bill #{evaluation.duplicate_of}. "
            "Reject it, or correct the bill number.",
            existing_bill_id=evaluation.duplicate_of,
            failed_checks=_failed_detail(failures),
        )

    uncovered = [o for o in failures if o.check not in overrides]
    if uncovered:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "Some checks failed. Fix the bill, or override each failed check with a reason.",
                "failed_checks": _failed_detail(failures, set(overrides)),
            },
        )

    applied = {o.check: overrides[o.check] for o in failures}
    bp.save_check_results(db, bill, evaluation)
    bp.ensure_supplier(db, user.id, bill, evaluation)
    if bill.party_id is None:
        db.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "A bill needs a supplier name or GSTIN before it can be posted.",
                "code": "supplier_missing",
            },
        )

    if applied:
        for row in repo.check_results(bill.id):
            if row.check in applied:
                row.detail_json = {
                    **(row.detail_json or {}),
                    "override": {"reason": applied[row.check], "user_id": user.id},
                }

    bill.status = "posted"
    bill.posted_at = func.now()
    bill.credit_eligible = not evaluation.non_gst
    bill.failure_message = None
    price_watch.record_prices(db, user.shop_id, bill)  # Requirement 18.1
    failed_ids = [o.check for o in failures]
    record_audit(
        db,
        user,
        "bill.post",
        "bill",
        bill.id,
        {
            "via": "user",
            "reader": bill.reader,
            "provider": bill.provider,
            "model": bill.model,
            "credit_eligible": bill.credit_eligible,
            "overridden_checks": sorted(applied),
        },
    )
    for outcome in failures:
        record_audit(
            db,
            user,
            "bill.override",
            "bill",
            bill.id,
            {
                "check": outcome.check,
                "field": outcome.field,
                "reason": applied[outcome.check],
                "failed_checks": failed_ids,
            },
        )
    db.commit()
    db.refresh(bill)
    return _bill_out(request, repo, bill)


# ---- reject (12.6) ----------------------------------------------------------------------------


@router.post("/{bill_id}/reject", response_model=BillOut)
def reject_bill(
    bill_id: int,
    request: Request,
    body: RejectRequest | None = None,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> BillOut:
    """Set a ``needs_review`` or ``failed`` bill to ``rejected``.

    The bill stays, with its PDF and picture, so it can still be looked at. A rejected bill never
    blocks a re-upload.
    """
    repo = BillRepository(db, user.shop_id)
    bill = repo.get_required_for_update(bill_id)
    _require_status(bill, ("needs_review", "failed"), "rejected")
    previous = bill.status
    bill.status = "rejected"
    bill.posted_at = None
    bill.credit_eligible = False
    record_audit(
        db,
        user,
        "bill.reject",
        "bill",
        bill.id,
        {"from_status": previous, "reason": body.reason if body else None},
    )
    db.commit()
    return _bill_out(request, repo, bill)
