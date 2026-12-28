"""Property test for the stored hash (requirement 7.6)."""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from app.storage.files import FileStorage
from app.storage.upload_validator import validate

# Feature: munshi-app, Property 12: Stored hash is SHA-256 of the bytes
# **Validates: Requirements 7.6**

_SIGNATURES = {
    "jpg": b"\xff\xd8\xff",
    "png": b"\x89PNG\r\n\x1a\n",
    "pdf": b"%PDF-",
}
_NAME_EXTENSIONS = {"jpg": ["jpg", "jpeg", "JPG"], "png": ["png", "PNG"], "pdf": ["pdf", "PDF"]}


@st.composite
def _uploads(draw: st.DrawFn) -> tuple[str, bytes, str]:
    """A valid upload: (file name, bytes, stored extension)."""
    kind = draw(st.sampled_from(sorted(_SIGNATURES)))
    body = draw(st.binary(max_size=2048))
    stem = draw(st.text(alphabet="abcXYZ019_- ", min_size=1, max_size=20))
    extension = draw(st.sampled_from(_NAME_EXTENSIONS[kind]))
    return f"{stem}.{extension}", _SIGNATURES[kind] + body, kind


@settings(max_examples=100, deadline=None)
@given(upload=_uploads(), shop_id=st.integers(min_value=1, max_value=10**9))
def test_stored_hash_is_sha256_of_the_bytes(upload: tuple[str, bytes, str], shop_id: int) -> None:
    filename, data, kind = upload
    expected = hashlib.sha256(data).hexdigest()

    validated = validate(filename, data)
    assert validated.sha256 == expected

    with tempfile.TemporaryDirectory() as directory:
        storage = FileStorage(directory)
        stored = storage.save(shop_id, validated, data)

        # The returned hash and size follow from the bytes. The file name is a new random one.
        assert stored.sha256 == expected
        assert stored.size == len(data)
        folder, name = stored.path.split("/")
        assert folder == str(shop_id) and name.endswith(f".{kind}")
        assert expected not in name

        # The file on disk holds exactly the bytes, and the hash of those bytes is the one returned.
        on_disk = Path(directory) / stored.path
        content = on_disk.read_bytes()
        assert content == data
        assert hashlib.sha256(content).hexdigest() == stored.sha256
        assert storage.read(stored.path) == data

        # Saving the same bytes again gives the same hash and a second, separate file.
        again = storage.save(shop_id, validated, data)
        assert again.sha256 == stored.sha256 and again.path != stored.path
        assert sorted(p.name for p in on_disk.parent.iterdir()) == sorted(
            [Path(stored.path).name, Path(again.path).name]
        )
