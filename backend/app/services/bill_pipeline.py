"""The bill pipeline: read a bill, check it, retry what failed once, then post or send it for review.

Requirements 5.12, 7.1, 7.7, 7.8, 7.9, 7.12 and 10.1 to 10.7.

Two entry points
----------------
* ``register_upload`` runs inside the upload request. It blocks a file that the shop already has
  (same SHA-256, requirement 7.12), creates the ``processing`` bill and writes the audit entry.
* ``run_bill_pipeline`` is what the route schedules with ``BackgroundTasks.add_task`` (7.7). It
  opens its own session, builds the reader named by ``EXTRACTOR`` and calls ``process_bill``.

``process_bill`` holds the logic and takes everything it needs as arguments (session, extractor,
storage, today), so tests inject fakes. It never raises. Whatever goes wrong ends as a ``failed``
bill with a message that is safe to show. The message and the audit entries never contain the API
key, provider text or file contents.

Steps
-----
1. Read the stored file and call ``extractor.extract`` (5.12: a failure here sets ``failed``).
2. ``run_checks``. A type-fixed supplier GSTIN is applied to the stored result (8.9, 8.10).
3. When a check fails, call ``extractor.reread`` once for only the fields behind the failing
   checks (10.1), merge the answer into the first result and run every check again (10.2).
4. ``choose_result`` keeps the reread only when it fails fewer checks (10.3, 10.4).
5. All checks pass: ``posted`` (7.8, 10.7). Otherwise ``needs_review`` with the failing field and
   the reason in English and Hindi stored in ``check_results`` (7.9, 10.5, 10.6).

A reread that raises does not fail the bill. The first reading is kept.

Duplicates
----------
* Same file: allowed. Each upload is stored under its own name and gets its own bill. The upload
  audit entry names an earlier bill with the same hash (``same_file_as``). Nothing is refused.
* Same supplier, bill number and financial year: the ``duplicate`` check. The failing check names
  the existing bill. The database key ``uq_bills_duplicate_bill`` would refuse a second live bill
  with the same supplier, number and year, so a bill that duplicates another is stored without a
  ``party_id`` and goes to ``needs_review``. The user then rejects it.

Not done here: price history, actions and stock moves (later phases) and the bill routes (7.7).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app import clock
from app.config import Settings, get_settings
from app.db import get_sessionmaker
from app.extractors.base import Extractor, ImageInput
from app.extractors.imaging import ImageError
from app.extractors.parsing import ExtractionParseError
from app.extractors.provider_factory import (
    DbModelCallRecorder,
    ProviderCallError,
    ProviderConfigError,
)
from app.extractors.replay_extractor import ReplayError
from app.extractors.selection import ExtractorUnavailableError, create_extractor, record_reader
from app.models import Bill, BillLine, CheckResult, GstRate, Party, Shop
from app.rules import financial_year as fy
from app.rules import gstin as gstin_rules
from app.rules.checks import (
    CheckOutcome,
    ExistingBillKey,
    ShopContext,
    normalise_bill_number,
)
from app.rules.checks import duplicate as duplicate_check
from app.rules.engine import (
    apply_gstin_fix,
    failing_checks,
    fields_to_reread,
    is_non_gst_purchase,
    run_checks,
)
from app.schemas.extraction import ExtractionResult, LineItem
from app.services.audit import record_audit_for
from app.services.price_watch import record_prices
from app.storage.files import FileStorage
from app.storage.upload_validator import ValidatedFile

logger = logging.getLogger(__name__)

ChosenResult = Literal["original", "reread"]

MSG_UNREADABLE = "Reader returned unreadable data."
MSG_FILE_MISSING = "The stored file could not be found."
MSG_NOT_SET_UP = "The reader is not set up. Check the AI settings."
MSG_GENERIC_READ = "The bill could not be read. Try again."
MSG_GENERIC_SAVE = "The bill could not be saved. Try again."

_MEDIA_TYPES = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "pdf": "application/pdf"}

# Column widths of ``bills`` and ``bill_lines``. A reader can return longer text than a column holds.
_W_BILL_NUMBER = 64
_W_GSTIN = 15
_W_NAME = 255
_W_SUPPLIER_NAME = 200
_W_SHORT = 16


# ---- pure decisions ----------------------------------------------------------------------


def choose_result(original_failures: int, reread_failures: int) -> ChosenResult:
    """Keep the reread only when it fails strictly fewer checks than the original (10.3, 10.4).

    Equal counts keep the original, and so does a reread with more failures.
    """
    return "reread" if reread_failures < original_failures else "original"


def _merge_line(base: LineItem, fresh: LineItem, names: Iterable[str]) -> LineItem:
    update = {n: getattr(fresh, n) for n in names if getattr(fresh, n, None) is not None}
    return base.model_copy(update=update)


def merge_reread(
    original: ExtractionResult, reread: ExtractionResult, fields: Sequence[str]
) -> ExtractionResult:
    """Put the reread values of the asked-for ``fields`` into ``original``.

    A reader that is asked for some fields returns every other field as ``None`` (see
    ``Extractor.reread``), so the checks must not run on the reread alone. Only the named fields
    are taken. A field the reread could not read (``None``) keeps its first value. Names are the
    ones from ``fields_to_reread``: ``total``, ``lines``, ``lines[2]`` and ``lines[2].amount``.
    A line is merged only when the reread has a line at the same position.
    """
    top = set(ExtractionResult.model_fields) - {"lines"}
    update: dict[str, Any] = {}
    lines = list(original.lines)
    line_names = set(LineItem.model_fields)

    for name in fields:
        if name in top:
            value = getattr(reread, name)
            if value is not None:
                update[name] = value
        elif name == "lines":
            if reread.lines:
                lines = [
                    _merge_line(old, new, line_names) for old, new in zip(lines, reread.lines)
                ] + lines[len(reread.lines) :]
        elif name.startswith("lines["):
            head, _, tail = name.partition(".")
            try:
                index = int(head[len("lines[") : -1])
            except ValueError:
                continue
            if not (0 <= index < len(lines) and index < len(reread.lines)):
                continue
            wanted = line_names if not tail else ({tail} & line_names)
            lines[index] = _merge_line(lines[index], reread.lines[index], wanted)
    update["lines"] = lines
    return original.model_copy(update=update)


# ---- upload ------------------------------------------------------------------------------


def find_duplicate_file(session: Session, shop_id: int, file_hash: str) -> Bill | None:
    """The oldest bill of the shop with this file hash that is not rejected.

    Only used to note in the audit log that a file was uploaded before. It never blocks.
    """
    query = select(Bill).where(
        Bill.shop_id == shop_id, Bill.file_hash == file_hash, Bill.status != "rejected"
    )
    return session.scalars(query.order_by(Bill.id).limit(1)).first()


def register_upload(
    session: Session,
    shop_id: int,
    user_id: int | None,
    validated: ValidatedFile,
    stored_path: str,
    *,
    source: str = "upload",
    preview_path: str | None = None,
) -> Bill:
    """Create the ``processing`` bill for a stored file.

    The caller validates and stores the file first (``upload_validator.validate`` and
    ``FileStorage.save``), commits, then schedules ``run_bill_pipeline``. The same file can be
    uploaded again: it is stored under its own name and gets its own bill, and the audit entry
    names the earlier bill (``same_file_as``). A second copy of the same invoice is stopped later
    by the ``duplicate`` check on supplier, bill number and year, not here.
    """
    earlier = find_duplicate_file(session, shop_id, validated.sha256)

    bill = Bill(
        shop_id=shop_id,
        status="processing",
        file_path=stored_path,
        source=source,
        preview_path=preview_path,
        file_hash=validated.sha256,
    )
    session.add(bill)
    session.flush()
    record_audit_for(
        session,
        shop_id,
        user_id,
        "bill.upload",
        "bill",
        bill.id,
        {
            "file_hash": validated.sha256,
            "size": validated.size,
            "content_type": validated.content_type,
            "source": source,
            **({"same_file_as": earlier.id} if earlier is not None else {}),
        },
    )
    session.commit()
    return bill


# ---- result ------------------------------------------------------------------------------


@dataclass
class PipelineResult:
    """What ``process_bill`` did. ``status`` is the bill status afterwards."""

    bill_id: int
    status: str
    failed_checks: list[str] = field(default_factory=list)
    reread_attempted: bool = False
    kept: ChosenResult | None = None  # which reading was kept when a reread ran
    message: str | None = None


# ---- helpers: database -------------------------------------------------------------------


def _fit(value: str | None, width: int) -> str | None:
    return None if value is None else value[:width]


def _clean(value: str | None) -> str:
    return (value or "").strip().upper()


def _resolve_supplier(session: Session, shop_id: int, extraction: ExtractionResult) -> Party | None:
    """The shop's supplier for this bill: by GSTIN (a type-fixed GSTIN counts), else by name."""
    raw = _clean(extraction.supplier_gstin)
    candidates: list[str] = []
    if raw:
        candidates.append(raw)
        if not gstin_rules.is_valid(raw):
            fix = gstin_rules.propose_fix(raw)
            if fix.status == "type_fixed" and fix.fixed:
                candidates.append(fix.fixed)
    base = select(Party).where(Party.shop_id == shop_id, Party.kind == "supplier")
    for candidate in candidates:
        found = session.scalars(base.where(Party.gstin == candidate).order_by(Party.id).limit(1)).first()
        if found is not None:
            return found
    name = " ".join((extraction.supplier_name or "").casefold().split())
    if name:
        query = base.where(func.lower(Party.name) == name).order_by(Party.id).limit(1)
        return session.scalars(query).first()
    return None


def _existing_keys(
    session: Session, shop_id: int, exclude_bill_id: int, extraction: ExtractionResult
) -> list[tuple[int, ExistingBillKey]]:
    """Bills of the same shop and financial year that are not rejected, as ``duplicate`` keys."""
    if extraction.bill_date is None:
        return []
    year = fy.financial_year(extraction.bill_date)
    rows = session.execute(
        select(Bill, Party.name)
        .outerjoin(Party, Party.id == Bill.party_id)
        .where(
            Bill.shop_id == shop_id,
            Bill.id != exclude_bill_id,
            Bill.status != "rejected",
            Bill.financial_year == year,
            Bill.bill_number.is_not(None),
        )
        .order_by(Bill.id)
    ).all()
    return [
        (
            bill.id,
            ExistingBillKey(
                supplier_gstin=bill.supplier_gstin,
                supplier_name=name,
                bill_number=bill.bill_number or "",
                financial_year=year,
            ),
        )
        for bill, name in rows
    ]


def _find_duplicate_bill(
    extraction: ExtractionResult, keys: Sequence[tuple[int, ExistingBillKey]]
) -> int | None:
    """Id of the first existing bill that the ``duplicate`` check matches, or ``None``."""
    for bill_id, key in keys:
        if not duplicate_check(extraction, [key]).passed:
            return bill_id
    return None


@dataclass
class _Evaluation:
    """One extraction, checked."""

    extraction: ExtractionResult  # with a type-fixed supplier GSTIN applied
    outcomes: list[CheckOutcome]
    supplier: Party | None
    duplicate_of: int | None
    non_gst: bool

    @property
    def failures(self) -> list[CheckOutcome]:
        return failing_checks(self.outcomes)


def _evaluate(
    session: Session,
    bill: Bill,
    extraction: ExtractionResult,
    shop: ShopContext,
    rates: Sequence[GstRate],
    today: date,
) -> _Evaluation:
    supplier = _resolve_supplier(session, bill.shop_id, extraction)
    keys = _existing_keys(session, bill.shop_id, bill.id, extraction)
    outcomes = run_checks(
        extraction,
        shop,
        [key for _, key in keys],
        rates,
        today,
        bill_type=extraction.bill_type or bill.bill_type,
        supplier_registration=supplier.registration if supplier else None,
    )
    fixed = apply_gstin_fix(extraction, outcomes)
    duplicate_of = _find_duplicate_bill(fixed, keys)
    kind = fixed.bill_type or bill.bill_type
    return _Evaluation(
        extraction=fixed,
        outcomes=outcomes,
        supplier=supplier,
        duplicate_of=duplicate_of,
        non_gst=is_non_gst_purchase(kind, supplier.registration if supplier else None),
    )


def _outcome_detail(outcome: CheckOutcome, existing_bill_id: int | None) -> dict[str, Any]:
    dumped = outcome.model_dump(mode="json")  # Decimal and date become JSON-safe text
    detail: dict[str, Any] = {
        "message_key": dumped["message_key"],
        "params": dumped["params"],
        "fix": dumped["fix"],
    }
    if existing_bill_id is not None and outcome.check == "duplicate" and not outcome.passed:
        detail["existing_bill_id"] = existing_bill_id
    return detail


def _store_check_results(session: Session, bill: Bill, evaluation: _Evaluation) -> None:
    session.execute(delete(CheckResult).where(CheckResult.bill_id == bill.id))
    for outcome in evaluation.outcomes:
        reason_en, reason_hi = outcome.reason_en, outcome.reason_hi
        if outcome.check == "duplicate" and not outcome.passed and evaluation.duplicate_of:
            # Name the existing bill (7.12).
            reason_en = f"{reason_en} Existing bill: #{evaluation.duplicate_of}."
            reason_hi = f"{reason_hi} मौजूदा बिल: #{evaluation.duplicate_of}।"
        session.add(
            CheckResult(
                shop_id=bill.shop_id,
                bill_id=bill.id,
                check=outcome.check,
                passed=outcome.passed,
                skipped=outcome.skipped,
                field=_fit(outcome.field, 64),
                reason_en=reason_en,
                reason_hi=reason_hi,
                detail_json=_outcome_detail(outcome, evaluation.duplicate_of),
            )
        )


def _store_extraction(session: Session, bill: Bill, evaluation: _Evaluation) -> None:
    """Copy the chosen reading onto the bill and replace its lines."""
    e = evaluation.extraction
    bill.bill_type = e.bill_type or bill.bill_type
    bill.bill_number = _fit(e.bill_number, _W_BILL_NUMBER)
    bill.bill_number_norm = (
        _fit(normalise_bill_number(e.bill_number), _W_BILL_NUMBER) if e.bill_number else None
    )
    bill.bill_date = e.bill_date
    bill.financial_year = fy.financial_year(e.bill_date) if e.bill_date else None
    bill.supplier_gstin = _fit(e.supplier_gstin, _W_GSTIN)
    # Keep the name already stored when a re-reading did not find one.
    bill.supplier_name = _fit(e.supplier_name, _W_SUPPLIER_NAME) or bill.supplier_name
    bill.buyer_gstin = _fit(e.buyer_gstin, _W_GSTIN)
    bill.taxable_value = e.taxable_value
    bill.cgst, bill.sgst, bill.igst = e.cgst, e.sgst, e.igst
    bill.round_off = e.round_off
    bill.total = e.total
    bill.bill_discount = e.bill_discount
    bill.other_charges = e.other_charges
    # A bill that duplicates another stays without a supplier, so the unique key is not hit.
    bill.party_id = None if evaluation.duplicate_of is not None else (
        evaluation.supplier.id if evaluation.supplier else None
    )

    session.execute(delete(BillLine).where(BillLine.bill_id == bill.id))
    for line in e.lines:
        session.add(
            BillLine(
                shop_id=bill.shop_id,
                bill_id=bill.id,
                name=_fit(line.name, _W_NAME),
                hsn=_fit(line.hsn, _W_SHORT),
                quantity=line.quantity,
                unit=_fit(line.unit, _W_SHORT),
                rate=line.rate,
                discount=line.discount,
                amount=line.amount,
                gst_rate=line.gst_rate,
                mrp=line.mrp,
                expiry=line.expiry,
            )
        )


def _ensure_supplier(session: Session, user_id: int | None, bill: Bill, evaluation: _Evaluation) -> None:
    """A bill that posts needs a supplier. Create the party when the shop has none yet."""
    if bill.party_id is not None:
        return
    e = evaluation.extraction
    name = (e.supplier_name or e.supplier_gstin or "").strip()
    if not name:
        return
    party = Party(
        shop_id=bill.shop_id,
        kind="supplier",
        name=name[:200],
        gstin=_fit(e.supplier_gstin, _W_GSTIN),
        registration="unregistered" if evaluation.non_gst and not e.supplier_gstin else "regular",
    )
    session.add(party)
    session.flush()
    bill.party_id = party.id
    record_audit_for(
        session,
        bill.shop_id,
        user_id,
        "party.create",
        "party",
        party.id,
        {"source": "bill_pipeline", "bill_id": bill.id},
    )


# ---- failure messages --------------------------------------------------------------------


def failure_message_for(exc: BaseException) -> str:
    """Text for ``bills.failure_message``. Only fixed texts and messages known to be safe."""
    if isinstance(exc, ProviderCallError):
        return exc.message
    if isinstance(exc, ExtractionParseError):
        return MSG_UNREADABLE
    if isinstance(exc, (ImageError, ReplayError)):
        return str(exc)
    if isinstance(exc, (ProviderConfigError, ExtractorUnavailableError)):
        return MSG_NOT_SET_UP
    return MSG_GENERIC_READ


def _mark_failed(
    session: Session, bill: Bill, user_id: int | None, message: str, *, cause: str
) -> PipelineResult:
    """Set ``failed`` with a message and write the audit entry. The bill keeps no half result."""
    bill.status = "failed"
    bill.failure_message = message
    bill.posted_at = None
    record_audit_for(
        session,
        bill.shop_id,
        user_id,
        "bill.fail",
        "bill",
        bill.id,
        {"message": message, "cause": cause},
    )
    session.commit()
    return PipelineResult(bill.id, "failed", message=message)


# ---- the pipeline ------------------------------------------------------------------------


def _image_for(storage: FileStorage, bill: Bill, filename: str | None) -> ImageInput:
    data = storage.read(bill.file_path)
    extension = bill.file_path.rsplit(".", 1)[-1].lower()
    media_type = _MEDIA_TYPES.get(extension, "application/octet-stream")
    return ImageInput(data=data, media_type=media_type, filename=filename)


def process_bill(
    session: Session,
    bill_id: int,
    shop_id: int,
    extractor: Extractor,
    storage: FileStorage,
    *,
    user_id: int | None = None,
    filename: str | None = None,
    today: date | None = None,
    settings: Settings | None = None,
) -> PipelineResult:
    """Run the whole pipeline for one ``processing`` bill. Never raises.

    ``today`` defaults to ``clock.today(settings)``. ``filename`` is the name the user uploaded
    (the replay reader can match on it). A bill that is not ``processing`` is left alone.
    """
    bill = session.scalars(select(Bill).where(Bill.id == bill_id, Bill.shop_id == shop_id)).first()
    if bill is None:
        return PipelineResult(bill_id, "missing", message="Bill not found.")
    if bill.status != "processing":
        return PipelineResult(bill.id, bill.status)
    try:
        return _run(session, bill, extractor, storage, user_id, filename, today, settings)
    except Exception as exc:  # the background task must end in a clean state
        session.rollback()
        logger.error("Bill pipeline failed for bill %s: %s", bill_id, type(exc).__name__)
        try:
            bill = session.scalars(select(Bill).where(Bill.id == bill_id, Bill.shop_id == shop_id)).one()
            return _mark_failed(
                session, bill, user_id, MSG_GENERIC_SAVE, cause=type(exc).__name__
            )
        except Exception as inner:
            session.rollback()
            logger.error("Could not mark bill %s as failed: %s", bill_id, type(inner).__name__)
            return PipelineResult(bill_id, "processing", message=MSG_GENERIC_SAVE)


def _run(
    session: Session,
    bill: Bill,
    extractor: Extractor,
    storage: FileStorage,
    user_id: int | None,
    filename: str | None,
    today: date | None,
    settings: Settings | None,
) -> PipelineResult:
    try:
        images = [_image_for(storage, bill, filename)]
    except (FileNotFoundError, OSError):
        return _mark_failed(session, bill, user_id, MSG_FILE_MISSING, cause="file_missing")

    # 1. Read. Nothing is written before this call, so no database lock is held while it runs.
    try:
        first_outcome = extractor.extract(images)
    except Exception as exc:
        return _mark_failed(
            session, bill, user_id, failure_message_for(exc), cause=type(exc).__name__
        )
    record_reader(bill, first_outcome)

    shop_row = session.get(Shop, bill.shop_id)
    shop = ShopContext(gstin=(shop_row.gstin if shop_row else None) or "")
    rates = list(session.scalars(select(GstRate)))
    day = today if today is not None else clock.today(settings)

    # 2. Check.
    first = _evaluate(session, bill, first_outcome.result, shop, rates, day)
    chosen = first
    result = PipelineResult(bill.id, "processing")
    reread_detail: dict[str, Any] | None = None

    # 3. Reread once, on only the failing fields (10.1, 10.2).
    if first.failures:
        fields = fields_to_reread(first.outcomes)
        if fields:
            result.reread_attempted = True
            try:
                reread_outcome = extractor.reread(images, fields)
            except Exception as exc:
                reread_detail = {"fields": fields, "error": type(exc).__name__}
            else:
                merged = merge_reread(first.extraction, reread_outcome.result, fields)
                second = _evaluate(session, bill, merged, shop, rates, day)
                # 4. Keep the reading with fewer failures (10.3, 10.4).
                result.kept = choose_result(len(first.failures), len(second.failures))
                reread_detail = {
                    "fields": fields,
                    "original_failures": len(first.failures),
                    "reread_failures": len(second.failures),
                    "kept": result.kept,
                }
                if result.kept == "reread":
                    chosen = second

    # 5. Store and route.
    _store_extraction(session, bill, chosen)
    _store_check_results(session, bill, chosen)
    bill.failure_message = None

    if reread_detail is not None:
        record_audit_for(session, bill.shop_id, user_id, "bill.reread", "bill", bill.id, reread_detail)
    for outcome in chosen.outcomes:
        if outcome.fix is not None:
            record_audit_for(
                session,
                bill.shop_id,
                user_id,
                "bill.gstin_fix",
                "bill",
                bill.id,
                {"original": outcome.fix.original, "fixed": outcome.fix.fixed, "reason": outcome.fix.reason},
            )

    failed_ids = [o.check for o in chosen.failures]
    reader_detail = {"reader": bill.reader, "provider": bill.provider, "model": bill.model}
    if chosen.duplicate_of is not None:
        record_audit_for(
            session,
            bill.shop_id,
            user_id,
            "bill.duplicate_blocked",
            "bill",
            bill.id,
            {"reason": "same_supplier_number_year", "existing_bill_id": chosen.duplicate_of},
        )

    if not failed_ids:
        _ensure_supplier(session, user_id, bill, chosen)
        bill.status = "posted"
        bill.posted_at = func.now()
        bill.credit_eligible = not chosen.non_gst
        record_prices(session, bill.shop_id, bill)  # Requirement 18.1
        record_audit_for(
            session,
            bill.shop_id,
            user_id,
            "bill.post",
            "bill",
            bill.id,
            {**reader_detail, "credit_eligible": bill.credit_eligible},
        )
    else:
        bill.status = "needs_review"
        bill.credit_eligible = False
        record_audit_for(
            session,
            bill.shop_id,
            user_id,
            "bill.needs_review",
            "bill",
            bill.id,
            {**reader_detail, "failed_checks": failed_ids},
        )
    session.commit()
    result.status = bill.status
    result.failed_checks = failed_ids
    return result


# ---- review support (used by the bill routes, task 7.7) ----------------------------------

Evaluation = _Evaluation


def extraction_from_bill(session: Session, bill: Bill) -> ExtractionResult:
    """The stored bill as an ``ExtractionResult``, so the checks can run on it again.

    The supplier name comes from the linked party. A bill that has no party (a duplicate, or a
    supplier not known yet) uses the name read from the bill, if there was one.
    """
    party = session.get(Party, bill.party_id) if bill.party_id is not None else None
    rows = session.scalars(
        select(BillLine)
        .where(BillLine.bill_id == bill.id, BillLine.shop_id == bill.shop_id)
        .order_by(BillLine.id)
    ).all()
    return ExtractionResult(
        bill_type=bill.bill_type,
        supplier_name=party.name if party else bill.supplier_name,
        supplier_gstin=bill.supplier_gstin,
        buyer_gstin=bill.buyer_gstin,
        bill_number=bill.bill_number,
        bill_date=bill.bill_date,
        lines=[
            LineItem(
                name=row.name,
                hsn=row.hsn,
                quantity=row.quantity,
                unit=row.unit,
                rate=row.rate,
                discount=row.discount,
                amount=row.amount,
                gst_rate=row.gst_rate,
                mrp=row.mrp,
                expiry=row.expiry,
            )
            for row in rows
        ],
        bill_discount=bill.bill_discount,
        other_charges=bill.other_charges,
        taxable_value=bill.taxable_value,
        cgst=bill.cgst,
        sgst=bill.sgst,
        igst=bill.igst,
        round_off=bill.round_off,
        total=bill.total,
    )


def evaluate_extraction(
    session: Session,
    bill: Bill,
    extraction: ExtractionResult,
    *,
    today: date | None = None,
    settings: Settings | None = None,
) -> Evaluation:
    """Run every check on ``extraction`` for ``bill`` (the bill itself is left out of ``duplicate``)."""
    shop_row = session.get(Shop, bill.shop_id)
    shop = ShopContext(gstin=(shop_row.gstin if shop_row else None) or "")
    rates = list(session.scalars(select(GstRate)))
    day = today if today is not None else clock.today(settings)
    return _evaluate(session, bill, extraction, shop, rates, day)


def save_evaluation(session: Session, bill: Bill, evaluation: Evaluation) -> None:
    """Store the evaluated reading and its check results on the bill. The caller commits."""
    _store_extraction(session, bill, evaluation)
    _store_check_results(session, bill, evaluation)
    bill.failure_message = None


def save_check_results(session: Session, bill: Bill, evaluation: Evaluation) -> None:
    """Replace only the check results of the bill (its fields and lines stay as they are)."""
    _store_check_results(session, bill, evaluation)


def ensure_supplier(
    session: Session, user_id: int | None, bill: Bill, evaluation: Evaluation
) -> None:
    """Link the bill to a supplier party, creating one from the reading when the shop has none."""
    _ensure_supplier(session, user_id, bill, evaluation)


def image_for_bill(storage: FileStorage, bill: Bill, filename: str | None = None) -> ImageInput:
    """The stored file of a bill as reader input."""
    return _image_for(storage, bill, filename)


# ---- background task entry point ---------------------------------------------------------


def run_bill_pipeline(
    bill_id: int,
    shop_id: int,
    user_id: int | None = None,
    filename: str | None = None,
    *,
    session_factory: Callable[[], Session] | sessionmaker[Session] | None = None,
    settings: Settings | None = None,
    storage: FileStorage | None = None,
    extractor: Extractor | None = None,
) -> PipelineResult:
    """The function a route schedules: ``background_tasks.add_task(run_bill_pipeline, ...)``.

    Only ``bill_id`` and ``shop_id`` are needed. The other arguments replace the defaults (the
    process session maker, the settings, ``UPLOAD_DIR`` storage, the reader named by ``EXTRACTOR``)
    and exist for tests. It opens its own session, because the request session is closed by the
    time a background task runs.
    """
    active = settings if settings is not None else get_settings()
    factory = session_factory if session_factory is not None else get_sessionmaker()
    files = storage if storage is not None else FileStorage(active.upload_dir)
    with factory() as session:
        reader = extractor
        if reader is None:
            try:
                reader = create_extractor(active, on_call=DbModelCallRecorder(shop_id, bill_id))
            except (ProviderConfigError, ExtractorUnavailableError) as exc:
                bill = session.scalars(
                    select(Bill).where(Bill.id == bill_id, Bill.shop_id == shop_id)
                ).first()
                if bill is None or bill.status != "processing":
                    return PipelineResult(bill_id, bill.status if bill else "missing")
                return _mark_failed(
                    session, bill, user_id, failure_message_for(exc), cause=type(exc).__name__
                )
        return process_bill(
            session,
            bill_id,
            shop_id,
            reader,
            files,
            user_id=user_id,
            filename=filename,
            settings=active,
        )
