"""Check an uploaded file before it is stored (Requirements 7.2 to 7.5, 7.6).

``validate`` looks at the bytes, not only at the file name. A file is accepted if and only if

* its size is at most the limit (default 10 MB),
* its first bytes are a JPEG, PNG or PDF signature, and
* its extension is ``jpg``, ``jpeg``, ``png`` or ``pdf`` and agrees with that signature.

It returns a ``ValidatedFile`` with a safe display name and the SHA-256 of the bytes. Anything
else raises ``UploadRejected`` with a message that is safe to show to the user.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass

DEFAULT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024
_MB = 1024 * 1024

ALLOWED_TYPES_TEXT = "JPG, PNG and PDF"

# Signature -> (kind, media type, extension used when the file is stored).
_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_PDF_MAGIC = b"%PDF-"

_KINDS: dict[str, tuple[str, str]] = {
    "jpeg": ("image/jpeg", "jpg"),
    "png": ("image/png", "png"),
    "pdf": ("application/pdf", "pdf"),
}
# Extensions a user may legitimately give each kind of file.
_EXTENSIONS: dict[str, str] = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "pdf": "pdf"}

_MAX_STEM_LENGTH = 100
_FALLBACK_STEM = "upload"
_UNSAFE_CHARACTERS = re.compile(r"[^\w.\- ]", re.UNICODE)
_SEPARATORS = re.compile(r"[\\/]")


class UploadRejected(ValueError):
    """The file was refused. ``code`` is machine readable, the message is for the user."""

    UNSUPPORTED_TYPE = "unsupported_type"
    TOO_LARGE = "too_large"
    EXTENSION_MISMATCH = "extension_mismatch"

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ValidatedFile:
    """A file that passed validation.

    ``filename`` is the sanitised display name (its extension matches the content).
    ``extension`` is ``jpg``, ``png`` or ``pdf``, taken from the content.
    """

    filename: str
    content_type: str
    extension: str
    size: int
    sha256: str


def format_limit(max_bytes: int) -> str:
    """Write a byte limit the way the user reads it, such as ``10 MB``."""
    if max_bytes >= _MB:
        return f"{max_bytes / _MB:g} MB"
    return f"{max_bytes} bytes"


def sniff(data: bytes) -> str | None:
    """Return ``jpeg``, ``png`` or ``pdf`` from the leading bytes, or ``None``."""
    if data.startswith(_JPEG_MAGIC):
        return "jpeg"
    if data.startswith(_PNG_MAGIC):
        return "png"
    if data.startswith(_PDF_MAGIC):
        return "pdf"
    return None


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _split_name(filename: str) -> tuple[str, str]:
    """Return ``(stem, extension)`` of the last path component, extension in lower case."""
    base = _SEPARATORS.split(filename or "")[-1]
    stem, dot, extension = base.rpartition(".")
    if not dot:
        return base, ""
    return stem, extension.lower()


def sanitise_stem(stem: str) -> str:
    """Make the name part of an uploaded file safe to keep and to show.

    Directory parts are already gone. Control characters are removed, anything outside letters,
    digits, ``_``, ``-``, ``.`` and space becomes ``_``, leading dots and spaces are dropped, and
    the length is capped.
    """
    text = unicodedata.normalize("NFKC", stem)
    text = "".join(ch for ch in text if unicodedata.category(ch)[0] != "C")
    text = _UNSAFE_CHARACTERS.sub("_", text)
    text = re.sub(r"\.{2,}", ".", text).strip(". ")
    text = text[:_MAX_STEM_LENGTH].rstrip(". ")
    return text or _FALLBACK_STEM


def validate(filename: str, data: bytes, max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES) -> ValidatedFile:
    """Validate an upload and return its safe details, or raise ``UploadRejected``."""
    if len(data) > max_bytes:
        raise UploadRejected(
            UploadRejected.TOO_LARGE,
            f"The file is larger than the {format_limit(max_bytes)} limit.",
        )

    kind = sniff(data)
    if kind is None:
        raise UploadRejected(
            UploadRejected.UNSUPPORTED_TYPE,
            f"This file type is not allowed. Upload a {ALLOWED_TYPES_TEXT} file.",
        )

    stem, extension = _split_name(filename)
    if _EXTENSIONS.get(extension) != kind:
        raise UploadRejected(
            UploadRejected.EXTENSION_MISMATCH,
            f"The file name does not match its content. The content is "
            f"{_KINDS[kind][1].upper()}, so the name must end in .{_KINDS[kind][1]}"
            + (" or .jpeg." if kind == "jpeg" else "."),
        )

    content_type, stored_extension = _KINDS[kind]
    return ValidatedFile(
        filename=f"{sanitise_stem(stem)}.{stored_extension}",
        content_type=content_type,
        extension=stored_extension,
        size=len(data),
        sha256=sha256_hex(data),
    )
