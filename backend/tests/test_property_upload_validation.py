"""Property test for upload validation (requirements 7.2, 7.4, 7.5)."""
from __future__ import annotations

import hashlib

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.storage.upload_validator import UploadRejected, validate

# Feature: munshi-app, Property 11: Upload validation follows content and size
# **Validates: Requirements 7.2, 7.4, 7.5**

_MAGIC = {
    "jpeg": b"\xff\xd8\xff",
    "png": b"\x89PNG\r\n\x1a\n",
    "pdf": b"%PDF-",
}
# Extensions that agree with each kind of content.
_AGREEING = {"jpeg": {"jpg", "jpeg"}, "png": {"png"}, "pdf": {"pdf"}}
_STORED = {
    "jpeg": ("image/jpeg", "jpg"),
    "png": ("image/png", "png"),
    "pdf": ("application/pdf", "pdf"),
}

_extension = st.sampled_from(
    ["jpg", "jpeg", "png", "pdf", "JPG", "Jpeg", "PNG", "PdF", "gif", "exe", "txt", "html", "webp", "jpg ", ""]
)
_stem = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"),
    min_size=0,
    max_size=30,
)
_body = st.binary(max_size=200)


def _filename(stem: str, extension: str) -> str:
    return f"{stem}.{extension}" if extension else stem


def _unrecognised(data: bytes) -> bool:
    return not any(data.startswith(magic) for magic in _MAGIC.values())


# Bytes that start with no JPEG, PNG or PDF signature, including cut-short signatures.
_no_signature = st.one_of(
    _body,
    st.sampled_from([m[:-1] for m in _MAGIC.values()]).flatmap(lambda cut: _body.map(lambda b: cut + b"\x00" + b)),
).filter(_unrecognised)

_content = st.one_of(
    st.tuples(st.sampled_from(sorted(_MAGIC)), _body).map(lambda t: (t[0], _MAGIC[t[0]] + t[1])),
    _no_signature.map(lambda d: (None, d)),
)


def _expected(kind, extension: str, size: int, max_bytes: int) -> str:
    """Independent oracle: accepted, or the reason for rejection."""
    if size > max_bytes:
        return UploadRejected.TOO_LARGE
    if kind is None:
        return UploadRejected.UNSUPPORTED_TYPE
    if extension.lower() not in _AGREEING[kind]:
        return UploadRejected.EXTENSION_MISMATCH
    return "accepted"


@settings(max_examples=300, deadline=None)
@given(content=_content, stem=_stem, extension=_extension, max_bytes=st.integers(min_value=1, max_value=260))
def test_accepted_if_and_only_if_content_extension_and_size_agree(content, stem, extension, max_bytes):
    kind, data = content
    filename = _filename(stem, extension)
    outcome = _expected(kind, extension, len(data), max_bytes)

    if outcome == "accepted":
        result = validate(filename, data, max_bytes)
        content_type, stored_extension = _STORED[kind]
        assert result.content_type == content_type
        assert result.extension == stored_extension
        assert result.filename.endswith("." + stored_extension)
        assert result.size == len(data)
        assert result.sha256 == hashlib.sha256(data).hexdigest()
    else:
        with pytest.raises(UploadRejected) as raised:
            validate(filename, data, max_bytes)
        assert raised.value.code == outcome


@settings(max_examples=150, deadline=None)
@given(kind=st.sampled_from(sorted(_MAGIC)), body=_body, stem=_stem)
def test_content_decides_the_type_whatever_the_extension_claims(kind, body, stem):
    data = _MAGIC[kind] + body
    wrong = sorted({"jpg", "png", "pdf"} - _AGREEING[kind])
    for extension in wrong:
        with pytest.raises(UploadRejected) as raised:
            validate(f"{stem}.{extension}", data, 10_000)
        assert raised.value.code == UploadRejected.EXTENSION_MISMATCH


@settings(max_examples=150, deadline=None)
@given(data=_no_signature, stem=_stem, extension=st.sampled_from(["jpg", "jpeg", "png", "pdf"]))
def test_allowed_extension_without_matching_content_is_rejected_and_names_allowed_types(data, stem, extension):
    with pytest.raises(UploadRejected) as raised:
        validate(f"{stem}.{extension}", data, 10_000)
    assert raised.value.code == UploadRejected.UNSUPPORTED_TYPE
    for name in ("JPG", "PNG", "PDF"):
        assert name in raised.value.message


@settings(max_examples=100, deadline=None)
@given(
    kind=st.sampled_from(sorted(_MAGIC)),
    max_bytes=st.integers(min_value=1, max_value=500),
    extra=st.integers(min_value=1, max_value=50),
)
def test_size_limit_is_inclusive_and_the_error_states_the_limit(kind, max_bytes, extra):
    magic = _MAGIC[kind]
    max_bytes = max(max_bytes, len(magic))
    extension = "jpg" if kind == "jpeg" else kind

    at_limit = magic + b"\x00" * (max_bytes - len(magic))
    assert validate(f"bill.{extension}", at_limit, max_bytes).size == max_bytes

    over = at_limit + b"\x00" * extra
    with pytest.raises(UploadRejected) as raised:
        validate(f"bill.{extension}", over, max_bytes)
    assert raised.value.code == UploadRejected.TOO_LARGE
    assert f"{max_bytes} bytes" in raised.value.message


def test_size_error_states_the_limit_in_megabytes():
    data = b"%PDF-" + b"\x00" * (1024 * 1024)
    with pytest.raises(UploadRejected) as raised:
        validate("bill.pdf", data, 1024 * 1024)
    assert raised.value.code == UploadRejected.TOO_LARGE
    assert "1 MB" in raised.value.message
