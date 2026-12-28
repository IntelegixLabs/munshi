"""Tests for the bill routes (task 7.7).

Requirements 7.1, 7.10, 10.8 to 10.11, 12.6 and 26.1, and the Error Handling table of the design
(415 and 413 for bad files, 409 for duplicates, 422 on post without an override, 404 for another
shop's records, 403 for accountant writes).

The routes run on in-memory SQLite with the real pipeline, the replay reader and the real sample
bills. Only the sign-in is replaced: a header names the test user. Background tasks run through the
real ``run_bill_pipeline``, as in production, and ``TestClient`` runs them after the response.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import config
from app.config import Settings
from app.db import Base, get_db
from app.deps import current_user
from app.errors import RecordNotFound
from app.extractors.replay_extractor import ReplayExtractor
from app.models import AuditLog, Bill, BillLine, CheckResult, User
from app.routes import bills as bills_routes
from app.schemas.extraction import ExtractionResult
from app.services import bill_pipeline as bp
from app.storage.files import FileStorage, get_file_storage
from test_bill_pipeline import (
    _TABLES,
    FAULTY,
    MAIN,
    REPLAY,
    TODAY,
    FakeExtractor,
    load_result,
    png_bytes,
    seed_shop,
)

URL = "/api/v1/bills"
OWNER = {"X-Test-User": "owner"}
ACCOUNTANT = {"X-Test-User": "accountant"}
STRANGER = {"X-Test-User": "stranger"}


@dataclass
class Env:
    client: TestClient
    factory: sessionmaker[Session]
    storage: FileStorage
    shop_id: int
    state: dict[str, Any]  # "reader" (the reread reader) and "runner_calls"

    def upload(
        self, *files: tuple[str, bytes], headers: dict[str, str] = OWNER, source: str | None = None
    ) -> Any:
        return self.client.post(
            URL,
            files=[("files", (name, data)) for name, data in files],
            data={"source": source} if source else None,
            headers=headers,
        )

    def upload_sample(self, stem: str, headers: dict[str, str] = OWNER) -> int:
        response = self.upload((f"{stem}.png", png_bytes(stem)), headers=headers)
        assert response.status_code == 201, response.text
        return response.json()["bills"][0]["id"]

    def get(self, bill_id: int, headers: dict[str, str] = OWNER) -> dict[str, Any]:
        response = self.client.get(f"{URL}/{bill_id}", headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    def audit(self, action: str) -> list[AuditLog]:
        with self.factory() as session:
            return list(session.scalars(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id)))


@pytest.fixture()
def env(tmp_path: Path) -> Iterator[Env]:
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _add_if(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.create_function("IF", 3, lambda c, a, b: a if c else b, deterministic=True)

    Base.metadata.create_all(engine, tables=_TABLES)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    storage = FileStorage(tmp_path / "uploads")
    settings = Settings.model_construct(extractor="replay", demo_today=TODAY, upload_dir=tmp_path / "uploads")

    with factory() as session:
        shop, owner, _supplier = seed_shop(session)
        owner.username = "owner"
        session.add(User(shop_id=shop.id, username="accountant", password_hash="x", role="accountant"))
        other_shop, other_owner, _ = seed_shop(session)
        other_owner.username = "stranger"
        session.commit()
        shop_id = shop.id

    state: dict[str, Any] = {"reader": None, "runner_calls": [], "run": True}

    def runner(bill_id: int, shop: int, user_id: int | None = None, filename: str | None = None) -> Any:
        state["runner_calls"].append((bill_id, shop, user_id, filename))
        if not state["run"]:
            return None
        return bp.run_bill_pipeline(
            bill_id, shop, user_id, filename,
            session_factory=factory, settings=settings, storage=storage,
            extractor=state["reader"] or ReplayExtractor(REPLAY),
        )

    app = FastAPI()
    app.include_router(bills_routes.router, prefix="/api/v1")

    @app.exception_handler(RecordNotFound)
    async def _not_found(_r: Request, _e: RecordNotFound) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": "Not found"})

    def fake_user(request: Request) -> User:
        with factory() as session:
            user = session.scalars(select(User).where(User.username == request.headers.get("X-Test-User"))).first()
        if user is None:
            from fastapi import HTTPException

            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
        return user

    def fake_db() -> Iterator[Session]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[current_user] = fake_user
    app.dependency_overrides[get_file_storage] = lambda: storage
    app.dependency_overrides[config.get_settings] = lambda: settings
    app.dependency_overrides[bills_routes.get_pipeline_runner] = lambda: runner
    app.dependency_overrides[bills_routes.get_reader_factory] = lambda: (
        lambda _settings, _shop, _bill: state["reader"]
    )

    yield Env(TestClient(app), factory, storage, shop_id, state)
    engine.dispose()


def ids(response: Any) -> list[str]:
    return [item["check"] for item in response.json()["detail"]["failed_checks"]]


# ---- upload (7.1) ---------------------------------------------------------------------------


def test_upload_returns_processing_bills_and_the_pipeline_runs_in_the_background(env: Env) -> None:
    env.state["run"] = False  # the background task is scheduled but does nothing yet
    response = env.upload((f"{MAIN}.png", png_bytes(MAIN)), (f"{FAULTY}.png", png_bytes(FAULTY)))

    assert response.status_code == 201
    body = response.json()
    assert [b["status"] for b in body["bills"]] == ["processing", "processing"] and body["errors"] == []
    assert [c[0] for c in env.state["runner_calls"]] == [b["id"] for b in body["bills"]]
    assert env.state["runner_calls"][0][3] == f"{MAIN}.png"
    assert env.get(body["bills"][0]["id"])["status"] == "processing"  # returned before extraction ended


def test_background_task_posts_the_good_bill_and_sends_the_faulty_one_for_review(env: Env) -> None:
    response = env.upload((f"{MAIN}.png", png_bytes(MAIN)), (f"{FAULTY}.png", png_bytes(FAULTY)))
    main_id, faulty_id = (b["id"] for b in response.json()["bills"])

    assert env.get(main_id)["status"] == "posted"
    faulty = env.get(faulty_id)
    assert faulty["status"] == "needs_review" and faulty["failed_checks"] == ["total_math"]
    assert faulty["can_post"] is False

    listing = env.client.get(URL, headers=OWNER).json()
    assert [(b["id"], b["status"]) for b in listing] == [(faulty_id, "needs_review"), (main_id, "posted")]
    assert listing[0]["failed_check_count"] == 1 and listing[1]["supplier_name"] == "Om Sai Provisions"
    only = env.client.get(URL, params={"status": "needs_review"}, headers=OWNER).json()
    assert [b["id"] for b in only] == [faulty_id]


def test_unsupported_type_is_415_and_nothing_is_stored(env: Env, tmp_path: Path) -> None:
    response = env.upload(("notes.txt", b"hello"))
    assert response.status_code == 415
    assert "JPG, PNG and PDF" in response.json()["detail"]
    with env.factory() as session:
        assert session.scalars(select(Bill)).all() == []
    assert not (tmp_path / "uploads").exists()
    assert env.state["runner_calls"] == []


def test_file_content_must_match_its_name(env: Env) -> None:
    assert env.upload(("fake.png", b"%PDF-1.4 not an image")).status_code == 415


def test_too_large_file_is_413_and_names_the_limit(env: Env) -> None:
    app = env.client.app
    small = Settings.model_construct(extractor="replay", demo_today=TODAY, max_upload_mb=1)
    app.dependency_overrides[config.get_settings] = lambda: small
    response = env.upload(("big.png", png_bytes(MAIN)[:8] + b"\0" * (1024 * 1024)))
    assert response.status_code == 413
    assert "1 MB" in response.json()["detail"]
    assert env.state["runner_calls"] == []


def test_same_file_again_is_accepted_and_stored_under_its_own_name(env: Env) -> None:
    first = env.upload_sample(FAULTY)
    response = env.upload((f"{FAULTY}.png", png_bytes(FAULTY)))
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["errors"] == []
    second = body["bills"][0]["id"]
    assert second != first

    with env.factory() as session:
        one, two = session.get(Bill, first), session.get(Bill, second)
        assert one.file_hash == two.file_hash
        assert one.file_path != two.file_path  # renamed: nothing is shared
        assert FAULTY not in one.file_path and FAULTY not in two.file_path  # the user's name is gone
        paths = (one.file_path, two.file_path)
    for path in paths:
        assert env.storage.read(path) == png_bytes(FAULTY)
    assert any(a.detail_json.get("same_file_as") == first for a in env.audit("bill.upload"))


def test_discarding_one_copy_keeps_the_file_of_the_other(env: Env) -> None:
    first = env.upload_sample(FAULTY)
    second = env.upload_sample(FAULTY)
    with env.factory() as session:
        kept_path = session.get(Bill, first).file_path
        gone_path = session.get(Bill, second).file_path

    assert env.client.delete(f"{URL}/{second}", headers=OWNER).status_code == 204

    assert not env.storage.absolute_path(gone_path).exists()
    assert env.storage.absolute_path(kept_path).is_file()
    assert env.client.get(f"{URL}/{first}/file", headers=OWNER).content == png_bytes(FAULTY)


def test_one_bad_file_does_not_stop_the_others(env: Env) -> None:
    response = env.upload(("bad.txt", b"x"), (f"{MAIN}.png", png_bytes(MAIN)))
    assert response.status_code == 201
    body = response.json()
    assert len(body["bills"]) == 1 and [(e["filename"], e["status_code"]) for e in body["errors"]] == [("bad.txt", 415)]


def test_upload_needs_a_file_and_a_sign_in(env: Env) -> None:
    assert env.client.post(URL, headers=OWNER).status_code == 422
    assert env.client.post(URL, files=[("files", ("a.png", png_bytes(MAIN)))]).status_code == 401


# ---- the file (7.10, 26.1) --------------------------------------------------------------------


def test_file_is_served_to_the_shop_only(env: Env) -> None:
    bill_id = env.upload_sample(MAIN)
    response = env.client.get(f"{URL}/{bill_id}/file", headers=ACCOUNTANT)
    assert response.status_code == 200
    assert response.content == png_bytes(MAIN) and response.headers["content-type"] == "image/png"
    assert "no-store" in response.headers["cache-control"]
    assert env.get(bill_id)["file_url"].endswith(f"/bills/{bill_id}/file")

    assert env.client.get(f"{URL}/{bill_id}/file", headers=STRANGER).status_code == 404
    assert env.client.get(f"{URL}/{bill_id}/file").status_code == 401


def _pdf_bytes() -> bytes:
    import fitz

    document = fitz.open()
    document.new_page(width=300, height=400).insert_text((40, 60), "Tax Invoice")
    return document.tobytes()


def test_pdf_preview_is_page_one_as_a_png_for_the_shop_only(env: Env) -> None:
    response = env.upload(("bill.pdf", _pdf_bytes()))
    assert response.status_code == 201, response.text
    bill_id = response.json()["bills"][0]["id"]

    preview = env.client.get(f"{URL}/{bill_id}/preview", headers=ACCOUNTANT)
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/png"
    assert preview.content.startswith(b"\x89PNG") and "no-store" in preview.headers["cache-control"]

    assert env.client.get(f"{URL}/{bill_id}/preview", headers=STRANGER).status_code == 404
    assert env.client.get(f"{URL}/{bill_id}/preview").status_code == 401


def test_a_photo_bill_previews_as_the_photo(env: Env) -> None:
    bill_id = env.upload_sample(MAIN)
    preview = env.client.get(f"{URL}/{bill_id}/preview", headers=OWNER)
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/png"
    assert preview.content == png_bytes(MAIN)


def test_only_page_one_of_a_long_pdf_is_previewed(env: Env) -> None:
    import io

    import fitz
    from PIL import Image

    document = fitz.open()
    for number in (1, 2, 3):
        document.new_page(width=300, height=400).insert_text((40, 60), f"Page {number}")
    bill_id = env.upload(("long.pdf", document.tobytes())).json()["bills"][0]["id"]

    preview = env.client.get(f"{URL}/{bill_id}/preview", headers=OWNER)
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/png"
    # One picture, in the shape of one page (300 x 400), not three pages stacked.
    width, height = Image.open(io.BytesIO(preview.content)).size
    assert abs(width / height - 300 / 400) < 0.01


def _paths(env: Env, bill_id: int) -> tuple[str, str | None]:
    with env.factory() as session:
        bill = session.get(Bill, bill_id)
        return bill.file_path, bill.preview_path  # type: ignore[union-attr]


def test_a_bill_remembers_how_it_came_in(env: Env) -> None:
    default = env.upload_sample(MAIN)
    assert env.get(default)["source"] == "upload"

    camera = env.upload((f"{FAULTY}.png", png_bytes(FAULTY)), source="camera").json()["bills"][0]
    assert camera["source"] == "camera"
    assert env.get(camera["id"])["source"] == "camera"
    listed = {b["id"]: b["source"] for b in env.client.get(URL, headers=OWNER).json()}
    assert listed[default] == "upload" and listed[camera["id"]] == "camera"

    assert env.upload((f"{MAIN}.png", png_bytes(MAIN)), source="email").status_code == 422


def test_an_uploaded_pdf_is_saved_with_a_picture_of_its_first_page(env: Env) -> None:
    bill_id = env.upload(("bill.pdf", _pdf_bytes()), source="upload").json()["bills"][0]["id"]
    file_path, preview_path = _paths(env, bill_id)

    assert file_path.endswith(".pdf") and preview_path and preview_path.endswith(".png")
    assert env.storage.read(file_path).startswith(b"%PDF")
    assert env.storage.read(preview_path).startswith(b"\x89PNG")
    assert env.get(bill_id)["file_kind"] == "pdf"

    # The saved picture is what the screen gets, and the PDF itself can still be downloaded.
    preview = env.client.get(f"{URL}/{bill_id}/preview", headers=OWNER)
    assert preview.content == env.storage.read(preview_path)
    original = env.client.get(f"{URL}/{bill_id}/file", headers=OWNER)
    assert original.headers["content-type"] == "application/pdf" and original.content.startswith(b"%PDF")


def test_a_photo_has_no_separate_picture(env: Env) -> None:
    bill_id = env.upload_sample(MAIN)
    assert _paths(env, bill_id)[1] is None and env.get(bill_id)["file_kind"] == "image"


def test_a_rejected_bill_keeps_its_pdf_and_picture_so_it_can_still_be_seen(env: Env) -> None:
    bill_id = env.upload(("bill.pdf", _pdf_bytes())).json()["bills"][0]["id"]
    file_path, preview_path = _paths(env, bill_id)

    response = env.client.post(f"{URL}/{bill_id}/reject", headers=OWNER)
    assert response.status_code == 200 and response.json()["status"] == "rejected"

    assert _paths(env, bill_id) == (file_path, preview_path)
    assert env.storage.absolute_path(file_path).is_file() and env.storage.absolute_path(preview_path).is_file()
    preview = env.client.get(f"{URL}/{bill_id}/preview", headers=OWNER)
    assert preview.status_code == 200 and preview.content.startswith(b"\x89PNG")
    original = env.client.get(f"{URL}/{bill_id}/file", headers=OWNER)
    assert original.status_code == 200 and original.content.startswith(b"%PDF")


def test_discarding_a_bill_deletes_its_pdf_and_picture(env: Env) -> None:
    bill_id = env.upload(("bill.pdf", _pdf_bytes())).json()["bills"][0]["id"]
    file_path, preview_path = _paths(env, bill_id)

    assert env.client.delete(f"{URL}/{bill_id}", headers=OWNER).status_code == 204
    assert not env.storage.absolute_path(file_path).exists()
    assert not env.storage.absolute_path(preview_path).exists()


def test_missing_stored_file_is_404(env: Env) -> None:
    bill_id = env.upload_sample(MAIN)
    with env.factory() as session:
        path = session.get(Bill, bill_id).file_path
    env.storage.absolute_path(path).unlink()
    assert env.client.get(f"{URL}/{bill_id}/file", headers=OWNER).status_code == 404


# ---- other shops and accountants --------------------------------------------------------------


def test_other_shops_bill_looks_missing_everywhere(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    assert env.client.get(URL, headers=STRANGER).json() == []
    calls: list[Callable[[], Any]] = [
        lambda: env.client.get(f"{URL}/{bill_id}", headers=STRANGER),
        lambda: env.client.patch(f"{URL}/{bill_id}", json={"total": "1"}, headers=STRANGER),
        lambda: env.client.post(f"{URL}/{bill_id}/reread", headers=STRANGER),
        lambda: env.client.post(f"{URL}/{bill_id}/post", json={}, headers=STRANGER),
        lambda: env.client.post(f"{URL}/{bill_id}/reject", headers=STRANGER),
        lambda: env.client.get(f"{URL}/999999", headers=OWNER),
    ]
    for call in calls:
        response = call()
        assert (response.status_code, response.json()) == (404, {"detail": "Not found"})
    assert env.get(bill_id)["status"] == "needs_review"


def test_accountant_can_read_but_not_write(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    assert env.client.get(URL, headers=ACCOUNTANT).status_code == 200
    assert env.client.get(f"{URL}/{bill_id}", headers=ACCOUNTANT).status_code == 200
    writes = [
        env.client.post(URL, files=[("files", ("a.png", png_bytes(MAIN)))], headers=ACCOUNTANT),
        env.client.patch(f"{URL}/{bill_id}", json={"total": "14771.00"}, headers=ACCOUNTANT),
        env.client.post(f"{URL}/{bill_id}/reread", headers=ACCOUNTANT),
        env.client.post(f"{URL}/{bill_id}/post", json={}, headers=ACCOUNTANT),
        env.client.post(f"{URL}/{bill_id}/reject", headers=ACCOUNTANT),
    ]
    assert [r.status_code for r in writes] == [403] * 5
    assert env.get(bill_id)["status"] == "needs_review"


# ---- edit (10.9) -------------------------------------------------------------------------------


def test_patch_reruns_every_check_on_the_server(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    before = env.get(bill_id)
    assert before["failed_checks"] == ["total_math"] and before["total"] == "15271.00"

    fixed = env.client.patch(f"{URL}/{bill_id}", json={"total": "14771.00"}, headers=OWNER)
    assert fixed.status_code == 200
    body = fixed.json()
    assert body["total"] == "14771.00" and body["failed_checks"] == [] and body["can_post"] is True
    assert body["status"] == "needs_review"  # the user still presses Post
    assert body["bill_number"] == "TI/26-27/0556" and len(body["lines"]) == len(before["lines"])
    assert env.audit("bill.edit")[0].detail_json["fields"] == ["total"]

    broken = env.client.patch(f"{URL}/{bill_id}", json={"cgst": "1.00"}, headers=OWNER).json()
    assert broken["failed_checks"] != [] and broken["can_post"] is False


def test_patch_ignores_check_results_sent_by_the_client(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    forged = {
        "bill_number": "TI/26-27/0556",
        "status": "posted",
        "check_results": [{"check": "total_math", "passed": True, "skipped": False}],
        "failed_checks": [],
        "can_post": True,
    }
    body = env.client.patch(f"{URL}/{bill_id}", json=forged, headers=OWNER).json()
    assert body["status"] == "needs_review" and body["failed_checks"] == ["total_math"]
    assert body["can_post"] is False
    stored = {c["check"]: c["passed"] for c in body["check_results"]}
    assert stored["total_math"] is False


def test_patch_can_replace_lines_and_clear_a_field(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    body = env.client.patch(
        f"{URL}/{bill_id}",
        json={"lines": [{"name": "Moong dal", "quantity": "1", "rate": "10", "amount": "10"}], "round_off": None},
        headers=OWNER,
    ).json()
    assert [line["name"] for line in body["lines"]] == ["Moong dal"] and body["round_off"] is None
    assert "taxable_sum" in body["failed_checks"]


def test_patch_with_a_bad_value_is_422_and_changes_nothing(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    assert env.client.patch(f"{URL}/{bill_id}", json={"total": "abc"}, headers=OWNER).status_code == 422
    assert env.get(bill_id)["total"] == "15271.00"


def test_posted_bill_cannot_be_edited_reread_or_rejected(env: Env) -> None:
    bill_id = env.upload_sample(MAIN)
    assert env.get(bill_id)["status"] == "posted"
    for response in (
        env.client.patch(f"{URL}/{bill_id}", json={"total": "1"}, headers=OWNER),
        env.client.post(f"{URL}/{bill_id}/reread", headers=OWNER),
        env.client.post(f"{URL}/{bill_id}/post", json={}, headers=OWNER),
        env.client.post(f"{URL}/{bill_id}/reject", headers=OWNER),
    ):
        assert response.status_code == 409 and response.json()["detail"]["status"] == "posted"


# ---- reread (10.8) -----------------------------------------------------------------------------


def test_reread_keeps_a_better_reading_and_runs_all_checks_again(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    reader = FakeExtractor(reread=ExtractionResult(total=Decimal("14771.00")))
    env.state["reader"] = reader
    response = env.client.post(f"{URL}/{bill_id}/reread", headers=OWNER)

    assert response.status_code == 200
    body = response.json()
    assert (body["reread_attempted"], body["kept"]) == (True, "reread")
    assert body["total"] == "14771.00" and body["failed_checks"] == [] and body["can_post"] is True
    assert reader.reread_calls == [["taxable_value", "cgst", "sgst", "igst", "round_off", "total"]]
    assert (body["reader"], body["provider"]) == ("ai", "fake")
    assert env.audit("bill.reread")[-1].detail_json["kept"] == "reread"


def test_reread_that_is_not_better_keeps_the_original(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    env.state["reader"] = FakeExtractor(reread=ExtractionResult(total=Decimal("15271.00")))
    body = env.client.post(f"{URL}/{bill_id}/reread", headers=OWNER).json()
    assert (body["reread_attempted"], body["kept"]) == (True, "original")
    assert body["total"] == "15271.00" and body["failed_checks"] == ["total_math"] and body["reader"] == "replay"


def test_reader_error_on_reread_is_502_and_changes_nothing(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    env.state["reader"] = FakeExtractor(reread_error=RuntimeError("secret provider text"))
    response = env.client.post(f"{URL}/{bill_id}/reread", headers=OWNER)
    assert response.status_code == 502 and "secret" not in response.text
    assert env.get(bill_id)["status"] == "needs_review"


def test_retry_of_a_failed_bill_starts_the_pipeline_again(env: Env) -> None:
    env.state["reader"] = FakeExtractor(extract_error=RuntimeError("boom"))
    bill_id = env.upload_sample(MAIN)
    failed = env.get(bill_id)
    assert failed["status"] == "failed" and failed["failure_message"]

    env.state["reader"] = None  # the replay reader works
    env.state["run"] = False
    response = env.client.post(f"{URL}/{bill_id}/reread", headers=OWNER)
    assert response.status_code == 202
    assert response.json()["status"] == "processing" and response.json()["failure_message"] is None
    assert env.state["runner_calls"][-1][0] == bill_id

    env.state["run"] = True
    env.state["runner_calls"].clear()
    # Run the scheduled work once, the way the background task does.
    bp.run_bill_pipeline(
        bill_id, env.shop_id, None, f"{MAIN}.png",
        session_factory=env.factory,
        settings=Settings.model_construct(extractor="replay", demo_today=TODAY, upload_dir=env.storage.root),
        storage=env.storage,
    )
    assert env.get(bill_id)["status"] == "posted"


# ---- post (10.10, 10.11) ------------------------------------------------------------------------


def test_post_with_a_failing_check_is_422_and_lists_the_failed_checks(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    response = env.client.post(f"{URL}/{bill_id}/post", headers=OWNER)  # no body at all
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert ids(response) == ["total_math"]
    failed = detail["failed_checks"][0]
    assert failed["field"] == "total" and failed["reason_en"] and failed["reason_hi"]
    assert env.get(bill_id)["status"] == "needs_review"
    assert env.audit("bill.override") == []


def test_override_must_cover_every_failed_check(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    other = {"override": [{"check": "future_date", "reason": "not the failing check"}]}
    response = env.client.post(f"{URL}/{bill_id}/post", json=other, headers=OWNER)
    assert response.status_code == 422 and ids(response) == ["total_math"]
    assert env.get(bill_id)["status"] == "needs_review"


@pytest.mark.parametrize(
    "override",
    [[{"check": "total_math", "reason": ""}], [{"check": "total_math", "reason": "   "}], [{"check": "total_math"}]],
)
def test_override_needs_a_reason(env: Env, override: list[dict[str, str]]) -> None:
    bill_id = env.upload_sample(FAULTY)
    response = env.client.post(f"{URL}/{bill_id}/post", json={"override": override}, headers=OWNER)
    assert response.status_code == 422
    assert env.get(bill_id)["status"] == "needs_review"


def test_override_with_a_reason_posts_and_is_recorded(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    body = {"override": [{"check": "total_math", "reason": "Supplier printed the wrong total"}]}
    response = env.client.post(f"{URL}/{bill_id}/post", json=body, headers=OWNER)

    assert response.status_code == 200
    posted = response.json()
    assert posted["status"] == "posted" and posted["posted_at"] is not None
    assert posted["credit_eligible"] is True and posted["party_id"] is not None

    entries = env.audit("bill.override")
    assert len(entries) == 1
    entry = entries[0]
    assert entry.entity_id == bill_id and entry.user_id is not None
    assert entry.detail_json["check"] == "total_math"
    assert entry.detail_json["reason"] == "Supplier printed the wrong total"
    assert entry.detail_json["failed_checks"] == ["total_math"]
    post_entry = env.audit("bill.post")[-1].detail_json
    assert post_entry["via"] == "user" and post_entry["overridden_checks"] == ["total_math"]

    stored = {c["check"]: c for c in posted["check_results"]}["total_math"]
    assert stored["passed"] is False and stored["detail"]["override"]["reason"] == "Supplier printed the wrong total"


def test_post_after_an_edit_needs_no_override(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    env.client.patch(f"{URL}/{bill_id}", json={"total": "14771.00"}, headers=OWNER)
    response = env.client.post(f"{URL}/{bill_id}/post", json={}, headers=OWNER)
    assert response.status_code == 200 and response.json()["status"] == "posted"
    assert env.audit("bill.override") == []
    assert env.get(bill_id)["can_post"] is False  # posted bills are no longer open for posting


def test_post_runs_the_checks_again_on_the_server(env: Env) -> None:
    """A stored value that was changed outside the routes cannot slip past the checks."""
    bill_id = env.upload_sample(FAULTY)
    env.client.patch(f"{URL}/{bill_id}", json={"total": "14771.00"}, headers=OWNER)
    with env.factory() as session:
        bill = session.get(Bill, bill_id)
        bill.total = Decimal("1.00")
        session.commit()
    assert env.client.post(f"{URL}/{bill_id}/post", json={}, headers=OWNER).status_code == 422


def test_bill_with_the_same_supplier_number_and_year_is_409_and_never_posts(env: Env) -> None:
    first = env.upload_sample(MAIN)
    # The same bill from another photo (different bytes) is stopped by the duplicate check.
    again = env.upload((f"{MAIN}.png", png_bytes(MAIN) + b"\0")).json()["bills"][0]["id"]
    bill = env.get(again)
    assert bill["status"] == "needs_review" and "duplicate" in bill["failed_checks"]
    assert bill["duplicate_of"] == first

    override = {"override": [{"check": "duplicate", "reason": "I want it twice"}]}
    response = env.client.post(f"{URL}/{again}/post", json=override, headers=OWNER)
    assert response.status_code == 409
    assert response.json()["detail"]["existing_bill_id"] == first
    assert env.get(again)["status"] == "needs_review"


# ---- reject (12.6) -------------------------------------------------------------------------------


def test_reject_sets_the_status_and_audits_the_reason(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    response = env.client.post(f"{URL}/{bill_id}/reject", json={"reason": "Wrong bill"}, headers=OWNER)
    assert response.status_code == 200 and response.json()["status"] == "rejected"
    assert env.audit("bill.reject")[0].detail_json == {"from_status": "needs_review", "reason": "Wrong bill"}
    # A rejected bill no longer blocks the same file.
    assert env.upload((f"{FAULTY}.png", png_bytes(FAULTY))).status_code == 201


# ---- discard and title ----------------------------------------------------------------------------


def _row_counts(env: Env, bill_id: int) -> tuple[int, int, int]:
    with env.factory() as session:
        bills = session.scalar(select(func.count()).select_from(Bill).where(Bill.id == bill_id))
        lines = session.scalar(select(func.count()).select_from(BillLine).where(BillLine.bill_id == bill_id))
        checks = session.scalar(select(func.count()).select_from(CheckResult).where(CheckResult.bill_id == bill_id))
    return bills or 0, lines or 0, checks or 0


def test_discard_removes_the_bill_its_rows_and_its_file(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    with env.factory() as session:
        file_path = session.get(Bill, bill_id).file_path  # type: ignore[union-attr]
    bills, lines, checks = _row_counts(env, bill_id)
    assert (bills, lines > 0, checks > 0) == (1, True, True)
    assert env.storage.absolute_path(file_path).is_file()

    response = env.client.delete(f"{URL}/{bill_id}", headers=OWNER)

    assert response.status_code == 204
    assert _row_counts(env, bill_id) == (0, 0, 0)
    assert not env.storage.absolute_path(file_path).exists()
    assert env.client.get(f"{URL}/{bill_id}", headers=OWNER).status_code == 404
    assert env.audit("bill.discard")[0].detail_json == {"from_status": "needs_review"}
    # The same file can be uploaded again, because nothing of it was kept.
    assert env.upload((f"{FAULTY}.png", png_bytes(FAULTY))).status_code == 201


def test_discard_refuses_a_bill_still_being_read_and_a_rejected_one(env: Env) -> None:
    env.state["run"] = False
    reading = env.upload((f"{MAIN}.png", png_bytes(MAIN))).json()["bills"][0]["id"]
    assert env.client.delete(f"{URL}/{reading}", headers=OWNER).status_code == 409
    assert _row_counts(env, reading)[0] == 1

    env.state["run"] = True
    rejected = env.upload_sample(FAULTY)
    assert env.client.post(f"{URL}/{rejected}/reject", headers=OWNER).status_code == 200
    assert env.client.delete(f"{URL}/{rejected}", headers=OWNER).status_code == 409
    assert _row_counts(env, rejected)[0] == 1


def test_discard_is_for_the_owner_of_the_shop_only(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    assert env.client.delete(f"{URL}/{bill_id}", headers=ACCOUNTANT).status_code == 403
    assert env.client.delete(f"{URL}/{bill_id}", headers=STRANGER).status_code == 404
    assert _row_counts(env, bill_id)[0] == 1


def test_title_is_trimmed_audited_and_cleared_by_a_blank(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    assert env.get(bill_id)["title"] is None

    response = env.client.patch(f"{URL}/{bill_id}/title", json={"title": "  Sharma Traders  "}, headers=OWNER)
    assert response.status_code == 200 and response.json()["title"] == "Sharma Traders"
    assert env.get(bill_id)["title"] == "Sharma Traders"
    assert env.client.get(URL, headers=OWNER).json()[0]["title"] == "Sharma Traders"
    assert env.audit("bill.title")[0].detail_json == {"title": "Sharma Traders"}

    cleared = env.client.patch(f"{URL}/{bill_id}/title", json={"title": "   "}, headers=OWNER)
    assert cleared.status_code == 200 and cleared.json()["title"] is None


def test_title_rejects_a_long_name_and_other_users(env: Env) -> None:
    bill_id = env.upload_sample(FAULTY)
    assert env.client.patch(f"{URL}/{bill_id}/title", json={"title": "x" * 121}, headers=OWNER).status_code == 422
    assert env.client.patch(f"{URL}/{bill_id}/title", json={"title": "A"}, headers=ACCOUNTANT).status_code == 403
    assert env.client.patch(f"{URL}/{bill_id}/title", json={"title": "A"}, headers=STRANGER).status_code == 404
    assert env.get(bill_id)["title"] is None


def test_unknown_status_filter_and_bad_paging_are_422(env: Env) -> None:
    assert env.client.get(URL, params={"status": "nope"}, headers=OWNER).status_code == 422
    assert env.client.get(URL, params={"limit": 0}, headers=OWNER).status_code == 422
