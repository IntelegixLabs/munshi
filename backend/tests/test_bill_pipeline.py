"""Tests for the bill pipeline (task 7.5).

Requirements 5.12, 7.1, 7.7, 7.8, 7.9, 7.12 and 10.1 to 10.7.

Most tests run on in-memory SQLite with the replay reader and the real sample bills, or with a
fake reader. SQLite gets a stand-in for MySQL's ``IF()`` so the generated ``dup_key`` column and
the unique key ``uq_bills_duplicate_bill`` work as they do on MySQL. The last test class runs the
same flow against a real MySQL 8 database and skips when no server is available.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import BigInteger, create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.db import Base
from app.extractors.base import ExtractionOutcome, ImageInput
from app.extractors.parsing import ExtractionParseError
from app.extractors.provider_factory import ProviderCallError
from app.extractors.replay_extractor import ReplayExtractor
from app.models import (
    AuditLog,
    Bill,
    BillLine,
    CheckResult,
    GstRate,
    Item,
    ItemAlias,
    ModelCall,
    Party,
    PriceHistory,
    Shop,
    User,
)
from app.schemas.extraction import ExtractionResult
from app.services import bill_pipeline as bp
from app.storage.files import FileStorage
from app.storage.upload_validator import validate

BACKEND_DIR = Path(__file__).resolve().parents[1]
SAMPLES = BACKEND_DIR / "seeds" / "sample_bills"
REPLAY = SAMPLES / "replay"

SHOP_GSTIN = "36RUCPK1142D2ZQ"
SUPPLIER_GSTIN = "10QLHFO3278C3ZJ"
TODAY = date(2026, 11, 15)
SECRET = "sk-test-SECRET-KEY-1234567890"

MAIN = "bill_TI-26-27-0555"
FAULTY = "bill_TI-26-27-0556"
TYPO = "bill_TI-26-27-0555_gstin_typo"

_TABLES = [
    Shop.__table__,
    User.__table__,
    Party.__table__,
    Bill.__table__,
    BillLine.__table__,
    CheckResult.__table__,
    AuditLog.__table__,
    ModelCall.__table__,
    GstRate.__table__,
    # Posting a bill records prices, which creates items and price history rows.
    Item.__table__,
    ItemAlias.__table__,
    PriceHistory.__table__,
]


@compiles(BigInteger, "sqlite")
def _bigint_as_integer(_type: BigInteger, _compiler: Any, **_kw: Any) -> str:
    """SQLite only auto-numbers a column declared exactly ``INTEGER PRIMARY KEY``."""
    return "INTEGER"


# ---- helpers -----------------------------------------------------------------------------


def load_result(stem: str) -> ExtractionResult:
    return ExtractionResult.model_validate_json((REPLAY / f"{stem}.json").read_text(encoding="utf-8"))


def png_bytes(stem: str, salt: bytes = b"") -> bytes:
    return (SAMPLES / f"{stem}.png").read_bytes() + salt


class FakeExtractor:
    """A reader that returns prepared results and records how it was called."""

    name = "ai"

    def __init__(
        self,
        first: ExtractionResult | None = None,
        reread: ExtractionResult | None = None,
        *,
        extract_error: Exception | None = None,
        reread_error: Exception | None = None,
    ) -> None:
        self.first, self.second = first, reread
        self.extract_error, self.reread_error = extract_error, reread_error
        self.extract_calls = 0
        self.reread_calls: list[list[str]] = []

    def _outcome(self, result: ExtractionResult) -> ExtractionOutcome:
        return ExtractionOutcome(result=result, reader="ai", provider="fake", model="m1", latency_ms=1)

    def extract(self, images: list[ImageInput]) -> ExtractionOutcome:
        self.extract_calls += 1
        if self.extract_error:
            raise self.extract_error
        assert self.first is not None
        return self._outcome(self.first)

    def reread(self, images: list[ImageInput], fields: list[str]) -> ExtractionOutcome:
        self.reread_calls.append(list(fields))
        if self.reread_error:
            raise self.reread_error
        assert self.second is not None
        return self._outcome(self.second)


def seed_shop(session: Session) -> tuple[Shop, User, Party]:
    shop = Shop(name="Lakshmi Kirana", gstin=SHOP_GSTIN, state_code="36")
    session.add(shop)
    session.flush()
    user = User(shop_id=shop.id, username=f"owner{shop.id}", password_hash="x", role="owner")
    supplier = Party(
        shop_id=shop.id, kind="supplier", name="Om Sai Provisions", gstin=SUPPLIER_GSTIN, credit_days=15
    )
    session.add_all([user, supplier])
    session.add(GstRate(category="Pulses", hsn_prefix="0713", rate=Decimal("5"), effective_from=date(2017, 7, 1)))
    session.commit()
    return shop, user, supplier


def upload(session: Session, storage: FileStorage, shop: Shop, user: User, data: bytes, name: str) -> Bill:
    validated = validate(name, data)
    stored = storage.save(shop.id, validated, data)
    return bp.register_upload(session, shop.id, user.id, validated, stored.path)


def run(
    session: Session, bill: Bill, extractor: Any, storage: FileStorage, name: str | None = None
) -> bp.PipelineResult:
    return bp.process_bill(
        session, bill.id, bill.shop_id, extractor, storage, user_id=None, filename=name, today=TODAY
    )


def audit_actions(session: Session, bill_id: int) -> list[str]:
    rows = session.scalars(
        select(AuditLog).where(AuditLog.entity == "bill", AuditLog.entity_id == bill_id).order_by(AuditLog.id)
    )
    return [r.action for r in rows]


def checks_by_id(session: Session, bill_id: int) -> dict[str, CheckResult]:
    return {r.check: r for r in session.scalars(select(CheckResult).where(CheckResult.bill_id == bill_id))}


# ---- SQLite fixture ----------------------------------------------------------------------


@pytest.fixture()
def db() -> Any:
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _add_if(dbapi_connection: Any, _record: Any) -> None:
        # MySQL's IF(), used by the generated column ``dup_key``.
        dbapi_connection.create_function(
            "IF", 3, lambda cond, a, b: a if cond else b, deterministic=True
        )

    Base.metadata.create_all(engine, tables=_TABLES)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        yield session, factory
    engine.dispose()


@pytest.fixture()
def storage(tmp_path: Path) -> FileStorage:
    return FileStorage(tmp_path / "uploads")


# ---- pure functions ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("original", "reread", "expected"),
    [(2, 1, "reread"), (1, 0, "reread"), (1, 1, "original"), (1, 2, "original"), (0, 0, "original")],
)
def test_choose_result_keeps_reread_only_when_strictly_fewer_failures(
    original: int, reread: int, expected: str
) -> None:
    assert bp.choose_result(original, reread) == expected


def test_merge_reread_takes_only_the_asked_fields() -> None:
    first = load_result(FAULTY)
    asked = ExtractionResult(total=Decimal("14771.00"), supplier_name="Somebody Else")
    merged = bp.merge_reread(first, asked, ["total"])
    assert merged.total == Decimal("14771.00")
    assert merged.supplier_name == first.supplier_name  # not asked for
    assert merged.bill_number == first.bill_number  # reread had None, first kept
    assert len(merged.lines) == len(first.lines)


def test_merge_reread_keeps_first_value_when_reread_is_null() -> None:
    first = load_result(FAULTY)
    merged = bp.merge_reread(first, ExtractionResult(), ["total", "igst"])
    assert merged == first


def test_merge_reread_merges_line_fields_by_position() -> None:
    first = load_result(MAIN)
    reread = first.model_copy(
        update={"lines": [first.lines[0].model_copy(update={"amount": Decimal("1")}), *first.lines[1:]]}
    )
    merged = bp.merge_reread(first, reread, ["lines[0].amount"])
    assert merged.lines[0].amount == Decimal("1")
    assert merged.lines[1:] == first.lines[1:]
    # A line the reread does not have is ignored.
    assert bp.merge_reread(first, ExtractionResult(lines=[]), ["lines[3].amount"]).lines == first.lines


# ---- upload and repeated files (7.1) -----------------------------------------------------


def test_register_upload_creates_a_processing_bill_with_hash_and_audit(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    data = png_bytes(MAIN)
    bill = upload(session, storage, shop, user, data, "main.png")
    assert bill.status == "processing"
    assert bill.file_hash == validate("main.png", data).sha256
    assert audit_actions(session, bill.id) == ["bill.upload"]


def test_same_file_again_gets_its_own_bill_and_stored_file(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    first = upload(session, storage, shop, user, png_bytes(MAIN), "main.png")
    second = upload(session, storage, shop, user, png_bytes(MAIN), "again.png")
    assert second.id != first.id and second.status == "processing"
    assert second.file_hash == first.file_hash
    assert second.file_path != first.file_path
    assert storage.read(first.file_path) == storage.read(second.file_path) == png_bytes(MAIN)
    assert len(session.scalars(select(Bill)).all()) == 2
    assert audit_actions(session, second.id) == ["bill.upload"]
    assert "bill.duplicate_blocked" not in audit_actions(session, first.id)


def test_same_file_of_another_shop_or_a_rejected_bill_is_allowed(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    other_shop, other_user, _ = seed_shop(session)
    first = upload(session, storage, shop, user, png_bytes(MAIN), "main.png")
    assert upload(session, storage, other_shop, other_user, png_bytes(MAIN), "main.png").id != first.id
    first.status = "rejected"
    session.commit()
    assert upload(session, storage, shop, user, png_bytes(MAIN), "main.png").status == "processing"


def test_same_file_twice_posts_once_and_the_copy_waits_for_review(db: Any, storage: FileStorage) -> None:
    """No conflict at upload or in storage. The copy is caught by the bill-number check."""
    session, _ = db
    shop, user, supplier = seed_shop(session)
    first = upload(session, storage, shop, user, png_bytes(MAIN), "main.png")
    copy = upload(session, storage, shop, user, png_bytes(MAIN), "main.png")
    assert run(session, first, FakeExtractor(load_result(MAIN)), storage).status == "posted"

    result = run(session, copy, FakeExtractor(load_result(MAIN)), storage)

    assert result.status == "needs_review" and "duplicate" in result.failed_checks
    session.refresh(copy)
    assert copy.party_id is None  # not linked, so the database key is not touched
    assert storage.read(copy.file_path) == png_bytes(MAIN)


# ---- the happy path and review routing (7.8, 7.9, 10.5 to 10.7) --------------------------


def test_main_bill_posts_with_every_check_stored(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(MAIN), f"{MAIN}.png")
    result = run(session, bill, ReplayExtractor(REPLAY), storage, f"{MAIN}.png")

    assert result.status == "posted" and not result.failed_checks and not result.reread_attempted
    session.refresh(bill)
    assert bill.status == "posted"
    assert bill.posted_at is not None
    assert bill.credit_eligible is True
    assert bill.party_id == supplier.id
    assert (bill.reader, bill.provider, bill.model) == ("replay", None, None)
    assert bill.bill_number == "TI/26-27/0555"
    assert bill.bill_number_norm == "TI26270555"
    assert bill.financial_year == "2026-27"
    assert bill.total == load_result(MAIN).total
    assert len(session.scalars(select(BillLine).where(BillLine.bill_id == bill.id)).all()) == 5
    results = checks_by_id(session, bill.id)
    assert len(results) == 10
    assert all(r.passed for r in results.values())
    assert audit_actions(session, bill.id) == ["bill.upload", "bill.post"]


def test_bill_number_norm_matches_the_seed_value(db: Any, storage: FileStorage) -> None:
    from app.rules.checks import normalise_bill_number

    assert normalise_bill_number("TI/26-27/0498") == "TI26270498"


def test_faulty_bill_goes_to_needs_review_with_total_math_on_total(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(FAULTY), f"{FAULTY}.png")
    result = run(session, bill, ReplayExtractor(REPLAY), storage, f"{FAULTY}.png")

    assert result.status == "needs_review"
    assert result.failed_checks == ["total_math"]
    assert result.reread_attempted and result.kept == "original"
    session.refresh(bill)
    assert bill.status == "needs_review" and bill.posted_at is None and bill.credit_eligible is False
    failed = checks_by_id(session, bill.id)["total_math"]
    assert failed.passed is False and failed.field == "total"
    assert failed.reason_en and failed.reason_hi
    assert failed.detail_json["message_key"] == "total_math.mismatch"
    assert audit_actions(session, bill.id) == ["bill.upload", "bill.reread", "bill.needs_review"]


def test_reread_asks_only_for_the_failing_fields_and_runs_once(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(FAULTY), "x.png")
    extractor = FakeExtractor(load_result(FAULTY), load_result(FAULTY))
    run(session, bill, extractor, storage)
    assert extractor.extract_calls == 1
    assert extractor.reread_calls == [["taxable_value", "cgst", "sgst", "igst", "round_off", "total"]]


def test_better_reread_is_kept_and_the_bill_posts(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(FAULTY), "x.png")
    corrected = ExtractionResult(total=Decimal("14771.00"))  # a reread returns only what it was asked
    extractor = FakeExtractor(load_result(FAULTY), corrected)
    result = run(session, bill, extractor, storage)
    assert (result.status, result.kept) == ("posted", "reread")
    session.refresh(bill)
    assert bill.total == Decimal("14771.00")
    assert bill.bill_number == "TI/26-27/0556"  # the rest of the first reading is kept
    assert all(r.passed for r in checks_by_id(session, bill.id).values())


def test_worse_reread_is_discarded(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(FAULTY), "x.png")
    # The reread breaks taxable_value too, so total_math still fails and taxable_sum starts to fail.
    worse = ExtractionResult(taxable_value=Decimal("1.00"), total=Decimal("999.00"))
    result = run(session, bill, FakeExtractor(load_result(FAULTY), worse), storage)
    assert (result.status, result.kept) == ("needs_review", "original")
    session.refresh(bill)
    assert bill.total == Decimal("15271.00") and bill.taxable_value == Decimal("14068.00")


def test_a_reread_that_raises_keeps_the_first_reading(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(FAULTY), "x.png")
    extractor = FakeExtractor(
        load_result(FAULTY), reread_error=ProviderCallError("The AI service timed out.", attempts=3, retryable=True)
    )
    result = run(session, bill, extractor, storage)
    assert result.status == "needs_review" and result.kept is None
    detail = session.scalars(select(AuditLog).where(AuditLog.action == "bill.reread")).one().detail_json
    assert detail["error"] == "ProviderCallError"


def test_type_fixed_gstin_is_applied_and_audited(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(TYPO), f"{TYPO}.png")
    result = run(session, bill, ReplayExtractor(REPLAY), storage, f"{TYPO}.png")
    assert result.status == "posted" and not result.reread_attempted
    session.refresh(bill)
    assert bill.supplier_gstin == SUPPLIER_GSTIN
    assert bill.party_id == supplier.id  # matched through the fixed GSTIN
    fix = session.scalars(select(AuditLog).where(AuditLog.action == "bill.gstin_fix")).one()
    assert fix.detail_json["original"] == "1OQLHFO3278C3ZJ" and fix.detail_json["fixed"] == SUPPLIER_GSTIN
    assert checks_by_id(session, bill.id)["gstin_checksum"].detail_json["fix"]["fixed"] == SUPPLIER_GSTIN


def test_unknown_supplier_is_created_when_the_bill_posts(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, supplier = seed_shop(session)
    session.delete(supplier)
    session.commit()
    bill = upload(session, storage, shop, user, png_bytes(MAIN), "x.png")
    assert run(session, bill, FakeExtractor(load_result(MAIN)), storage).status == "posted"
    session.refresh(bill)
    party = session.get(Party, bill.party_id)
    assert party is not None and party.gstin == SUPPLIER_GSTIN and party.name == "Om Sai Provisions"


def test_a_bill_under_review_keeps_the_shop_name_read_from_it(db: Any, storage: FileStorage) -> None:
    """The supplier party only exists once a bill posts, so the name must live on the bill."""
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    faulty = load_result(MAIN).model_copy(
        update={"supplier_name": "Local Mandi", "supplier_gstin": None, "total": Decimal("1.00")}
    )
    bill = upload(session, storage, shop, user, png_bytes(MAIN), "x.png")
    assert run(session, bill, FakeExtractor(faulty), storage).status == "needs_review"
    session.refresh(bill)
    assert bill.party_id is None and bill.supplier_name == "Local Mandi"
    assert bp.extraction_from_bill(session, bill).supplier_name == "Local Mandi"


def test_non_gst_purchase_posts_without_tax_credit(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    kacha = ExtractionResult.model_validate(
        {
            "bill_type": "kacha",
            "supplier_name": "Local Mandi",
            "bill_number": "12",
            "bill_date": "2026-10-04",
            "lines": [{"name": "Onion", "quantity": "10", "rate": "20", "amount": "200"}],
            "taxable_value": "200",
            "total": "200",
        }
    )
    bill = upload(session, storage, shop, user, png_bytes(MAIN), "x.png")
    assert run(session, bill, FakeExtractor(kacha), storage).status == "posted"
    session.refresh(bill)
    assert bill.credit_eligible is False
    results = checks_by_id(session, bill.id)
    assert all(results[c].skipped for c in ("gstin_checksum", "buyer_gstin", "tax_type", "tax_rate"))


# ---- duplicate by supplier, bill number and financial year (7.12) ------------------------


def test_same_supplier_number_and_year_is_flagged_and_names_the_existing_bill(
    db: Any, storage: FileStorage
) -> None:
    session, _ = db
    shop, user, supplier = seed_shop(session)
    first = upload(session, storage, shop, user, png_bytes(MAIN), "a.png")
    assert run(session, first, FakeExtractor(load_result(MAIN)), storage).status == "posted"

    second = upload(session, storage, shop, user, png_bytes(MAIN, b"other photo"), "b.png")
    # Another photo of the same bill, printed number written differently.
    again = load_result(MAIN).model_copy(update={"bill_number": "TI 26-27/0555"})
    result = run(session, second, FakeExtractor(again), storage)

    assert result.status == "needs_review" and "duplicate" in result.failed_checks
    session.refresh(second)
    assert second.party_id is None  # keeps the database key free
    dup = checks_by_id(session, second.id)["duplicate"]
    assert f"#{first.id}" in dup.reason_en and f"#{first.id}" in dup.reason_hi
    assert dup.detail_json["existing_bill_id"] == first.id
    assert "bill.duplicate_blocked" in audit_actions(session, second.id)
    assert first.party_id == supplier.id


def test_rejected_bill_does_not_block_the_same_bill_number(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    first = upload(session, storage, shop, user, png_bytes(MAIN), "a.png")
    run(session, first, FakeExtractor(load_result(MAIN)), storage)
    first.status = "rejected"
    session.commit()
    second = upload(session, storage, shop, user, png_bytes(MAIN, b"2"), "b.png")
    assert run(session, second, FakeExtractor(load_result(MAIN)), storage).status == "posted"


def test_database_key_refuses_a_second_live_bill_with_the_same_supplier_number_and_year(
    db: Any, storage: FileStorage
) -> None:
    """The pipeline never writes such a pair, because the database would refuse it."""
    session, _ = db
    shop, user, supplier = seed_shop(session)
    first = upload(session, storage, shop, user, png_bytes(MAIN), "a.png")
    run(session, first, FakeExtractor(load_result(MAIN)), storage)
    clone = Bill(
        shop_id=shop.id, party_id=supplier.id, status="needs_review", file_path="x", file_hash="f" * 64,
        bill_number="TI/26-27/0555", bill_number_norm="TI26270555", financial_year="2026-27",
    )
    session.add(clone)
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


# ---- failures (5.12) ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (ProviderCallError("The AI service timed out. Try again.", attempts=3, retryable=True),
         "The AI service timed out. Try again."),
        (ExtractionParseError("raw model text: not json"), "Reader returned unreadable data."),
    ],
)
def test_reader_failure_sets_failed_with_a_clear_message(
    db: Any, storage: FileStorage, error: Exception, message: str
) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(MAIN), "x.png")
    result = run(session, bill, FakeExtractor(extract_error=error), storage)
    assert (result.status, result.message) == ("failed", message)
    session.refresh(bill)
    assert bill.status == "failed" and bill.failure_message == message
    assert checks_by_id(session, bill.id) == {}
    assert audit_actions(session, bill.id) == ["bill.upload", "bill.fail"]


def test_unexpected_error_text_and_secrets_never_reach_the_bill_or_audit(
    db: Any, storage: FileStorage
) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(MAIN), "x.png")
    result = run(session, bill, FakeExtractor(extract_error=RuntimeError(f"401 bad key {SECRET}")), storage)
    assert result.status == "failed"
    stored = [bill.failure_message or "", json.dumps([a.detail_json for a in session.scalars(select(AuditLog))])]
    assert all(SECRET not in text for text in stored)


def test_missing_stored_file_sets_failed(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, _user, _supplier = seed_shop(session)
    bill = Bill(shop_id=shop.id, status="processing", file_path=f"{shop.id}/nope.png", file_hash="a" * 64)
    session.add(bill)
    session.commit()
    result = run(session, bill, FakeExtractor(load_result(MAIN)), storage)
    assert (result.status, result.message) == ("failed", bp.MSG_FILE_MISSING)


def test_database_error_while_saving_ends_in_failed_not_an_exception(
    db: Any, storage: FileStorage, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(MAIN), "x.png")

    def boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(bp, "_store_check_results", boom)
    result = run(session, bill, FakeExtractor(load_result(MAIN)), storage)
    assert (result.status, result.message) == ("failed", bp.MSG_GENERIC_SAVE)
    session.refresh(bill)
    assert bill.status == "failed" and bill.bill_number is None


def test_a_bill_that_is_not_processing_is_left_alone(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(MAIN), "x.png")
    bill.status = "needs_review"
    session.commit()
    extractor = FakeExtractor(load_result(MAIN))
    assert run(session, bill, extractor, storage).status == "needs_review"
    assert extractor.extract_calls == 0


def test_a_bill_of_another_shop_is_not_processed(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    other, _, _ = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(MAIN), "x.png")
    extractor = FakeExtractor(load_result(MAIN))
    result = bp.process_bill(session, bill.id, other.id, extractor, storage, today=TODAY)
    assert result.status == "missing" and extractor.extract_calls == 0


def test_a_retry_replaces_lines_and_check_results(db: Any, storage: FileStorage) -> None:
    session, _ = db
    shop, user, _supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(FAULTY), "x.png")
    assert run(session, bill, FakeExtractor(load_result(FAULTY), load_result(FAULTY)), storage).status == "needs_review"
    bill.status = "processing"  # what the reread route does
    session.commit()
    assert run(session, bill, FakeExtractor(load_result(MAIN)), storage).status == "posted"
    assert len(session.scalars(select(BillLine).where(BillLine.bill_id == bill.id)).all()) == 5
    assert len(checks_by_id(session, bill.id)) == 10
    assert bill.failure_message is None


# ---- background task entry point ---------------------------------------------------------


def _settings(tmp_path: Path, extractor: str) -> Settings:
    return Settings.model_construct(
        extractor=extractor, demo_today=TODAY, upload_dir=tmp_path / "uploads"
    )


def test_run_bill_pipeline_builds_its_own_session_and_reader(
    db: Any, storage: FileStorage, tmp_path: Path
) -> None:
    session, factory = db
    shop, user, _supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(MAIN), f"{MAIN}.png")
    result = bp.run_bill_pipeline(
        bill.id, shop.id, user.id, f"{MAIN}.png",
        session_factory=factory, settings=_settings(tmp_path, "replay"), storage=storage,
    )
    assert result.status == "posted"
    session.refresh(bill)
    assert bill.status == "posted" and bill.reader == "replay"
    assert session.scalars(select(AuditLog).where(AuditLog.action == "bill.post")).one().user_id == user.id


def test_run_bill_pipeline_fails_the_bill_when_the_reader_is_not_available(
    db: Any, storage: FileStorage, tmp_path: Path
) -> None:
    session, factory = db
    shop, user, _supplier = seed_shop(session)
    bill = upload(session, storage, shop, user, png_bytes(MAIN), "x.png")
    result = bp.run_bill_pipeline(
        bill.id, shop.id, user.id,
        session_factory=factory, settings=_settings(tmp_path, "ocr"), storage=storage,
    )
    assert (result.status, result.message) == ("failed", bp.MSG_NOT_SET_UP)
    session.refresh(bill)
    assert bill.status == "failed" and bill.failure_message == bp.MSG_NOT_SET_UP


# ---- MySQL 8 ------------------------------------------------------------------------------


class TestOnMysql:
    """The same flow on a real MySQL 8 database (skips when the server is unavailable)."""

    def test_flow_on_mysql(self, server: Any, tmp_path: Path) -> None:
        from mysql_support import temp_database, upgrade_to_head

        files = FileStorage(tmp_path / "uploads")
        with temp_database(server) as tmp:
            upgrade_to_head(tmp.engine)
            factory = sessionmaker(bind=tmp.engine, expire_on_commit=False)
            with factory() as session:
                shop, user, supplier = seed_shop(session)

                # Main bill posts, with its bill number normalised the way the seed does it.
                main = upload(session, files, shop, user, png_bytes(MAIN), "a.png")
                assert run(session, main, FakeExtractor(load_result(MAIN)), files).status == "posted"
                session.refresh(main)
                assert (main.bill_number_norm, main.financial_year, main.party_id) == (
                    "TI26270555", "2026-27", supplier.id,
                )
                assert main.dup_key == 1 and len(checks_by_id(session, main.id)) == 10

                # Same file again: accepted, stored under its own name.
                again = upload(session, files, shop, user, png_bytes(MAIN), "again.png")
                assert again.file_path != main.file_path and again.status == "processing"

                # Another photo of the same bill: review, no supplier, no key clash.
                second = upload(session, files, shop, user, png_bytes(MAIN, b"2"), "b.png")
                result = run(session, second, FakeExtractor(load_result(MAIN)), files)
                assert result.status == "needs_review" and "duplicate" in result.failed_checks
                session.refresh(second)
                assert second.party_id is None

                # Faulty bill: review with total_math on total, reread asked once.
                faulty = upload(session, files, shop, user, png_bytes(FAULTY), "c.png")
                fake = FakeExtractor(load_result(FAULTY), load_result(FAULTY))
                assert run(session, faulty, fake, files).failed_checks == ["total_math"]
                assert len(fake.reread_calls) == 1
                assert checks_by_id(session, faulty.id)["total_math"].field == "total"

                # The database refuses a second live bill with the same key.
                clone = Bill(
                    shop_id=shop.id, party_id=supplier.id, status="needs_review", file_path="x",
                    file_hash="e" * 64, bill_number="TI/26-27/0555", bill_number_norm="TI26270555",
                    financial_year="2026-27",
                )
                session.add(clone)
                with pytest.raises(IntegrityError):
                    session.flush()
                session.rollback()
