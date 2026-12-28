"""Private storage for uploaded files (Requirements 7.6, 26.1).

Files live at ``{root}/{shop_id}/{random name}.{ext}``. Every upload is renamed: the name is a new
random identifier, so the user's file name never reaches the disk and two uploads of the same
bytes, even by one shop, get two separate files. Deleting one bill's file cannot affect another
bill. The content hash is not part of the name. It is kept on the Bill (``file_hash``). The path
saved on a Bill is relative to ``root`` (``{shop_id}/{random name}.{ext}``), so the root can move
between environments. Files saved by older versions are named by their hash and still read fine.

Nothing here serves files. The route that does must check the shop first.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.storage.upload_validator import ValidatedFile, sha256_hex


@dataclass(frozen=True)
class StoredFile:
    """Where a file was stored. ``path`` is relative to the storage root."""

    path: str
    sha256: str
    size: int


class FileStorage:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    @staticmethod
    def relative_path(shop_id: int, name: str, extension: str) -> str:
        return f"{int(shop_id)}/{name}.{extension}"

    def save(self, shop_id: int, validated: ValidatedFile, data: bytes) -> StoredFile:
        """Write ``data`` for ``shop_id`` and return its path, hash and size.

        ``validated`` must come from ``validate`` on these same bytes. The hash is checked again
        here. The file gets a new random name on every call, so saving the same bytes twice makes
        two files and never overwrites or shares one.
        """
        digest = sha256_hex(data)
        if digest != validated.sha256 or len(data) != validated.size:
            raise ValueError("The bytes to store are not the bytes that were validated.")

        relative = self._write(shop_id, validated.extension, data)
        return StoredFile(relative, digest, len(data))

    def save_derived(self, shop_id: int, extension: str, data: bytes) -> str:
        """Store a file the server made itself (the picture of a PDF's first page).

        Same private, random-name storage as ``save``. Returns the relative path.
        """
        return self._write(shop_id, extension, data)

    def _write(self, shop_id: int, extension: str, data: bytes) -> str:
        (self.root / str(int(shop_id))).mkdir(parents=True, exist_ok=True)
        # A new name each time. A clash is practically impossible, but never reuse a name.
        while True:
            relative = self.relative_path(shop_id, uuid.uuid4().hex, extension)
            target = self.root / relative
            if not target.exists():
                break
        # Write to a temporary file in the same folder, then rename, so a reader never sees a
        # half-written file.
        descriptor, temp_name = tempfile.mkstemp(dir=target.parent, prefix=".part-")
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
            os.chmod(temp_name, 0o600)
            os.replace(temp_name, target)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise
        return relative

    def absolute_path(self, relative_path: str) -> Path:
        """Return the full path for a stored relative path.

        Raises ``FileNotFoundError`` for a path that points outside the root.
        """
        root = self.root.resolve()
        full = (root / relative_path).resolve()
        if root != full and root not in full.parents:
            raise FileNotFoundError(relative_path)
        return full

    def read(self, relative_path: str) -> bytes:
        return self.absolute_path(relative_path).read_bytes()

    def delete(self, relative_path: str) -> None:
        """Remove a stored file. A file that is already gone is not an error."""
        try:
            self.absolute_path(relative_path).unlink(missing_ok=True)
        except FileNotFoundError:  # a path outside the root: nothing of ours to remove
            return


def get_file_storage() -> FileStorage:
    """Storage rooted at ``UPLOAD_DIR`` from the settings."""
    from app.config import get_settings

    return FileStorage(get_settings().upload_dir)
