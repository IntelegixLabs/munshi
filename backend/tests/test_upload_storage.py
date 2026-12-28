"""Unit tests for upload validation and private storage (task 7.1; Requirements 7.2 to 7.6, 26.1)."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from app.storage.files import FileStorage
from app.storage.upload_validator import (
    DEFAULT_MAX_UPLOAD_BYTES,
    UploadRejected,
    sanitise_stem,
    validate,
)

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 20
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20
PDF = b"%PDF-1.7\n" + b"\x00" * 20


@pytest.mark.parametrize(
    ("name", "data", "extension", "content_type"),
    [
        ("bill.jpg", JPEG, "jpg", "image/jpeg"),
        ("BILL.JPEG", JPEG, "jpg", "image/jpeg"),
        ("bill.png", PNG, "png", "image/png"),
        ("bill.pdf", PDF, "pdf", "application/pdf"),
    ],
)
def test_accepts_supported_content_with_matching_extension(name, data, extension, content_type) -> None:
    result = validate(name, data)
    assert (result.extension, result.content_type, result.size) == (extension, content_type, len(data))
    assert result.sha256 == hashlib.sha256(data).hexdigest()
    assert result.filename.endswith("." + extension)


def test_rejects_unsupported_content_and_names_allowed_types() -> None:
    with pytest.raises(UploadRejected) as error:
        validate("bill.jpg", b"GIF89a" + b"\x00" * 20)
    assert error.value.code == UploadRejected.UNSUPPORTED_TYPE
    assert "JPG, PNG and PDF" in error.value.message


def test_rejects_empty_file() -> None:
    with pytest.raises(UploadRejected) as error:
        validate("bill.pdf", b"")
    assert error.value.code == UploadRejected.UNSUPPORTED_TYPE


@pytest.mark.parametrize(
    ("name", "data"),
    [("bill.png", JPEG), ("bill.jpg", PDF), ("bill.pdf", PNG), ("bill.exe", PNG), ("bill", PNG)],
)
def test_rejects_extension_that_disagrees_with_content(name, data) -> None:
    with pytest.raises(UploadRejected) as error:
        validate(name, data)
    assert error.value.code == UploadRejected.EXTENSION_MISMATCH


def test_size_limit_is_inclusive_and_the_message_states_it() -> None:
    limit = 1024
    assert validate("a.png", PNG + b"\x00" * (limit - len(PNG)), limit).size == limit
    with pytest.raises(UploadRejected) as error:
        validate("a.png", PNG + b"\x00" * (limit - len(PNG) + 1), limit)
    assert error.value.code == UploadRejected.TOO_LARGE
    assert "1024 bytes" in error.value.message
    with pytest.raises(UploadRejected) as error:
        validate("a.png", PNG + b"\x00" * DEFAULT_MAX_UPLOAD_BYTES)
    assert "10 MB" in error.value.message


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd.png", "passwd.png"),
        ("C:\\Users\\x\\bill one.png", "bill one.png"),
        ("..bill..png", "bill.png"),
        ("bi\x00ll\n.png", "bill.png"),
        ("<script>.png", "_script_.png"),
        (".png", "upload.png"),
    ],
)
def test_file_names_are_sanitised(raw: str, expected: str) -> None:
    assert validate(raw, PNG).filename == expected


def test_sanitised_stem_is_length_capped() -> None:
    assert len(sanitise_stem("a" * 500)) == 100


def test_storage_renames_every_upload_and_reads_it_back(tmp_path: Path) -> None:
    storage = FileStorage(tmp_path)
    validated = validate("my private bill.pdf", PDF)
    stored = storage.save(7, validated, PDF)
    digest = hashlib.sha256(PDF).hexdigest()
    shop_folder, name = stored.path.split("/")
    assert shop_folder == "7" and name.endswith(".pdf")
    # The new name is random: neither the user's file name nor the content hash is in it.
    assert "bill" not in name and digest not in name
    assert stored.sha256 == digest == validated.sha256
    assert (tmp_path / stored.path).read_bytes() == PDF
    assert storage.read(stored.path) == PDF


def test_same_bytes_saved_twice_make_two_separate_files(tmp_path: Path) -> None:
    storage = FileStorage(tmp_path)
    validated = validate("bill.pdf", PDF)
    one = storage.save(7, validated, PDF)
    two = storage.save(7, validated, PDF)
    assert one.path != two.path and one.sha256 == two.sha256
    assert storage.save(8, validated, PDF).path.startswith("8/")
    assert len(list((tmp_path / "7").iterdir())) == 2
    # Removing one file leaves the other.
    storage.delete(one.path)
    assert not (tmp_path / one.path).exists()
    assert storage.read(two.path) == PDF
    assert [p.name for p in (tmp_path / "7").iterdir() if p.name.startswith(".part-")] == []


def test_a_file_stored_under_an_old_hash_name_still_reads(tmp_path: Path) -> None:
    old = tmp_path / "7" / f"{hashlib.sha256(PDF).hexdigest()}.pdf"
    old.parent.mkdir(parents=True)
    old.write_bytes(PDF)
    assert FileStorage(tmp_path).read(f"7/{old.name}") == PDF


def test_storage_refuses_bytes_that_were_not_validated(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        FileStorage(tmp_path).save(1, validate("a.png", PNG), PNG + b"x")
    assert list(tmp_path.iterdir()) == []


def test_storage_does_not_read_outside_its_root(tmp_path: Path) -> None:
    (tmp_path / "root").mkdir()
    (tmp_path / "secret.txt").write_text("x")
    with pytest.raises(FileNotFoundError):
        FileStorage(tmp_path / "root").read("../secret.txt")
