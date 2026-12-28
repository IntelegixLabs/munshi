"""The replay reader: returns saved results for the sample bills, with no network call.

``ReplayExtractor`` serves the demo and the tests (requirements 6.7, 6.11). The saved results
are ``seeds/sample_bills/replay/<image name>.json``, one per sample bill image, for example
``bill_TI-26-27-0555.png`` -> ``bill_TI-26-27-0555.json``.

A file is matched in this order:

1. By SHA-256 of its bytes, through ``replay/manifest.json``. The generator
   (``python -m seeds.make_sample_bills``) writes the manifest next to the images.
2. By file name. PNG bytes can differ between machines (fonts, library versions), so a
   regenerated image still matches by name even when its hash is not in the manifest.

The name is reduced to its last path part before the lookup, so an upload name such as
``../x.png`` can never point outside the replay folder.

When the input has several images (a PDF turned into pages, or several photos of one bill),
the first image that matches decides. A file that matches nothing raises
``ReplayNotFoundError``: the replay reader reads sample bills only and never guesses.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from app.extractors.base import ExtractionOutcome, ImageInput
from app.extractors.prompts import clean_field_names
from app.schemas.extraction import ExtractionResult, LineItem

REPLAY_DIR = Path(__file__).resolve().parents[2] / "seeds" / "sample_bills" / "replay"
MANIFEST_NAME = "manifest.json"
MANIFEST_VERSION = 1


class ReplayError(Exception):
    """A saved result cannot be used. The message is safe to show to the user."""


class ReplayNotFoundError(ReplayError, LookupError):
    """No saved result exists for the file."""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def replay_name_for(filename: str | None) -> str | None:
    """The saved-result file name for an image name, or ``None`` when the name has no stem.

    ``bill_TI-26-27-0555.png`` -> ``bill_TI-26-27-0555.json``. Only the last path part is used.
    """
    if not filename:
        return None
    last = PurePosixPath(filename.replace("\\", "/")).name
    stem = PurePosixPath(last).stem
    if not stem or stem in (".", ".."):
        return None
    return f"{stem}.json"


def build_manifest(image_paths: Iterable[Path]) -> dict:
    """Manifest content for images: ``{"version": 1, "files": {sha256: "<stem>.json"}}``."""
    files = {sha256_hex(path.read_bytes()): f"{path.stem}.json" for path in image_paths}
    return {"version": MANIFEST_VERSION, "files": dict(sorted(files.items()))}


def _load_manifest(replay_dir: Path) -> dict[str, str]:
    path = replay_dir / MANIFEST_NAME
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        files = data["files"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ReplayError("The replay manifest cannot be read.") from None
    if not isinstance(files, dict):
        raise ReplayError("The replay manifest cannot be read.")
    return {str(digest).lower(): str(name) for digest, name in files.items()}


def restrict_to_fields(result: ExtractionResult, fields: Iterable[str]) -> ExtractionResult:
    """Keep only the named fields, as a model asked to ``reread`` those fields would return.

    ``total`` keeps the total. ``lines[2].amount`` keeps every line (in order) with only the
    amount filled on line 2 and nothing else filled. ``lines`` keeps every line whole. Names
    that are not fields of the result are ignored.
    """
    names = clean_field_names(fields)
    top_fields = set(ExtractionResult.model_fields) - {"lines"}
    line_fields = set(LineItem.model_fields)

    data: dict = {name: getattr(result, name) for name in names if name in top_fields}

    whole_lines: set[int] = set()
    line_parts: dict[int, set[str]] = {}
    for name in names:
        head, _, tail = name.partition(".")
        if not head.startswith("lines["):
            continue
        index = int(head[len("lines[") : -1])
        if not tail:
            whole_lines.add(index)
        elif tail in line_fields:
            line_parts.setdefault(index, set()).add(tail)

    if "lines" in names:
        data["lines"] = result.lines
    elif whole_lines or line_parts:
        data["lines"] = [
            line
            if index in whole_lines
            else LineItem(**{field: getattr(line, field) for field in line_parts.get(index, ())})
            for index, line in enumerate(result.lines)
        ]
    return ExtractionResult(**data)


class ReplayExtractor:
    """Returns the saved ``ExtractionResult`` for a sample bill. Never touches the network."""

    name = "replay"

    def __init__(self, replay_dir: Path | str = REPLAY_DIR) -> None:
        self._dir = Path(replay_dir)
        self._manifest: dict[str, str] | None = None

    def extract(self, images: list[ImageInput]) -> ExtractionOutcome:
        """Return the saved result for the first image that has one."""
        started = time.perf_counter()
        result = self._saved_result(images)
        return self._outcome(result, started)

    def reread(self, images: list[ImageInput], fields: Iterable[str]) -> ExtractionOutcome:
        """Return the saved result limited to the named fields (others are ``None``)."""
        started = time.perf_counter()
        result = restrict_to_fields(self._saved_result(images), fields)
        return self._outcome(result, started)

    # ------------------------------------------------------------------ lookup

    def _outcome(self, result: ExtractionResult, started: float) -> ExtractionOutcome:
        # Replay is not an AI reader, so provider and model stay empty (requirement 6.14).
        return ExtractionOutcome(
            result=result,
            reader=self.name,
            provider=None,
            model=None,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    def _saved_result(self, images: list[ImageInput]) -> ExtractionResult:
        if self._manifest is None:
            self._manifest = _load_manifest(self._dir)
        for image in images:
            file_name = self._manifest.get(sha256_hex(image.data)) or replay_name_for(image.filename)
            if file_name is None:
                continue
            path = self._dir / PurePosixPath(file_name).name  # never leave the replay folder
            if path.is_file() and path.name != MANIFEST_NAME:
                return _read_saved_result(path)
        raise ReplayNotFoundError(
            "There is no saved result for this file. The replay reader only reads the sample bills."
        )


def _read_saved_result(path: Path) -> ExtractionResult:
    try:
        return ExtractionResult.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # pydantic's ValidationError is a ValueError
        raise ReplayError(f"The saved result {path.name} cannot be read.") from None
