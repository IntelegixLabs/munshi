"""Measure each configured reader on the sample bills (requirement 28).

Run it with::

    docker compose exec backend python -m scripts.evaluate

Readers it runs:

* ``replay`` always.
* ``ai`` only when ``AI_API_KEY`` is set.
* ``ocr`` only when ``app/extractors/ocr_extractor.py`` imports. Otherwise it is skipped with a
  message.

Ground truth is ``seeds/sample_bills/replay/<image name>.json``. The replay reader returns those
same files, so its accuracy is 100% by construction and says nothing about reading quality. The
report says so.

The report names the reader, provider and model, and gives:

* per-field accuracy (money compared as ``Decimal``, text compared after trimming),
* silent errors: bills with a wrong value where every rules check still passed (the checks run
  with the seeded shop GSTIN, no existing bills, and no GST rate table), and
* latency per bill, measured around the ``extract`` call.

A bill that a reader could not read counts as wrong in every field. Only measured values are
printed. The exit code is non-zero only when the script itself crashes.

The metric calculations (``field_accuracy``, ``silent_errors``, ``summarise``) are pure
functions in this module.
"""

from __future__ import annotations

import importlib
import sys
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, TextIO

from app.config import ConfigurationError, Settings, get_settings
from app.extractors.base import ImageInput
from app.extractors.selection import create_extractor
from app.log_redaction import REDACTED
from app.rules.checks import ShopContext
from app.rules.engine import failing_checks, run_checks
from app.schemas.extraction import ExtractionResult, LineItem

BACKEND_DIR = Path(__file__).resolve().parents[1]
SAMPLE_DIR = BACKEND_DIR / "seeds" / "sample_bills"
REPLAY_DIR = SAMPLE_DIR / "replay"
SHOP_GSTIN = "36RUCPK1142D2ZQ"

_MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
_TOP_FIELDS = [name for name in ExtractionResult.model_fields if name != "lines"]
_LINE_FIELDS = list(LineItem.model_fields)
LINE_COUNT = "lines (count)"


# ---------------------------------------------------------------------------------------------
# Pure metric functions
# ---------------------------------------------------------------------------------------------


def values_match(truth: Any, read: Any) -> bool:
    """True when a read value equals the true value. Money by ``Decimal`` value, text trimmed."""
    if isinstance(truth, str):
        return isinstance(read, str) and truth.strip() == read.strip()
    if isinstance(truth, Decimal):
        return isinstance(read, Decimal) and truth == read
    return truth == read


def field_results(truth: ExtractionResult, read: ExtractionResult | None) -> dict[str, bool]:
    """Right or wrong for every field. ``read=None`` (a bill that failed) makes all of them wrong.

    Line fields are named ``lines.<field>`` and compared line by line against the true lines. A
    line the reader did not produce is wrong. The number of lines is its own field.
    """
    results: dict[str, bool] = {}
    for name in _TOP_FIELDS:
        results[name] = read is not None and values_match(getattr(truth, name), getattr(read, name))
    results[LINE_COUNT] = read is not None and len(truth.lines) == len(read.lines)
    for name in _LINE_FIELDS:
        key = f"lines.{name}"
        if not truth.lines:
            continue
        right = 0
        for index, true_line in enumerate(truth.lines):
            read_line = read.lines[index] if read is not None and index < len(read.lines) else None
            if read_line is not None and values_match(
                getattr(true_line, name), getattr(read_line, name)
            ):
                right += 1
        results[key] = right == len(truth.lines)
    return results


@dataclass(frozen=True)
class FieldScore:
    correct: int
    total: int

    @property
    def accuracy(self) -> float | None:
        return self.correct / self.total if self.total else None


def field_accuracy(
    pairs: Iterable[tuple[ExtractionResult, ExtractionResult | None]],
) -> dict[str, FieldScore]:
    """Per-field score over (truth, read) pairs. A field's total counts the bills that have it."""
    correct: dict[str, int] = {}
    total: dict[str, int] = {}
    for truth, read in pairs:
        for name, ok in field_results(truth, read).items():
            total[name] = total.get(name, 0) + 1
            correct[name] = correct.get(name, 0) + int(ok)
    return {name: FieldScore(correct.get(name, 0), total[name]) for name in total}


@dataclass(frozen=True)
class BillRun:
    """What one reader did on one bill."""

    bill: str
    truth: ExtractionResult
    read: ExtractionResult | None  # None when the reader failed
    latency_ms: float
    checks_passed: bool | None  # None when there was no result to check
    error: str | None = None


def silent_errors(runs: Iterable[BillRun]) -> list[tuple[str, list[str]]]:
    """Bills with at least one wrong field where every rules check passed.

    Returns ``(bill, wrong field names)``. A bill the reader failed on is not a silent error.
    """
    found: list[tuple[str, list[str]]] = []
    for run in runs:
        if run.read is None or not run.checks_passed:
            continue
        wrong = [name for name, ok in field_results(run.truth, run.read).items() if not ok]
        if wrong:
            found.append((run.bill, wrong))
    return found


@dataclass
class Summary:
    reader: str
    provider: str | None
    model: str | None
    bills: int
    failed: int
    overall_accuracy: float | None
    fields: dict[str, FieldScore]
    silent: list[tuple[str, list[str]]]
    latencies_ms: list[tuple[str, float]] = field(default_factory=list)

    @property
    def mean_latency_ms(self) -> float | None:
        if not self.latencies_ms:
            return None
        return sum(ms for _, ms in self.latencies_ms) / len(self.latencies_ms)

    @property
    def max_latency_ms(self) -> float | None:
        return max((ms for _, ms in self.latencies_ms), default=None)


def summarise(
    reader: str, provider: str | None, model: str | None, runs: Sequence[BillRun]
) -> Summary:
    """Collect accuracy, silent errors and latency for one reader."""
    fields = field_accuracy((run.truth, run.read) for run in runs)
    right = sum(score.correct for score in fields.values())
    count = sum(score.total for score in fields.values())
    return Summary(
        reader=reader,
        provider=provider,
        model=model,
        bills=len(runs),
        failed=sum(1 for run in runs if run.read is None),
        overall_accuracy=right / count if count else None,
        fields=fields,
        silent=silent_errors(runs),
        latencies_ms=[(run.bill, run.latency_ms) for run in runs],
    )


# ---------------------------------------------------------------------------------------------
# Running readers
# ---------------------------------------------------------------------------------------------


def load_samples(sample_dir: Path = SAMPLE_DIR) -> list[tuple[str, ImageInput, ExtractionResult]]:
    """Sample bill images that have a saved truth file, as (name, image, truth)."""
    samples = []
    for image_path in sorted(p for p in sample_dir.iterdir() if p.suffix.lower() in _MEDIA_TYPES):
        truth_path = sample_dir / "replay" / f"{image_path.stem}.json"
        if not truth_path.is_file():
            continue
        truth = ExtractionResult.model_validate_json(truth_path.read_text(encoding="utf-8"))
        image = ImageInput(
            image_path.read_bytes(), _MEDIA_TYPES[image_path.suffix.lower()], image_path.name
        )
        samples.append((image_path.name, image, truth))
    return samples


def _scrub(text: str, settings: Settings) -> str:
    key = settings.ai_api_key
    return text.replace(key, REDACTED) if key else text


def _checks_pass(read: ExtractionResult, today: date) -> bool:
    outcomes = run_checks(read, ShopContext(gstin=SHOP_GSTIN), [], [], today)
    return not failing_checks(outcomes)


def run_reader(
    settings: Settings,
    name: str,
    samples: Sequence[tuple[str, ImageInput, ExtractionResult]],
    today: date,
) -> tuple[Summary, list[BillRun]]:
    """Run one reader over the samples and summarise it."""
    reader_settings = settings.model_copy(update={"extractor": name})
    extractor = create_extractor(reader_settings)
    provider: str | None = None
    model: str | None = None
    runs: list[BillRun] = []
    for bill, image, truth in samples:
        started = time.perf_counter()
        try:
            outcome = extractor.extract([image])
        except Exception as exc:  # a failed bill counts against the reader, it does not stop the run
            elapsed = (time.perf_counter() - started) * 1000
            text = _scrub(f"{type(exc).__name__}: {exc}", settings)
            runs.append(BillRun(bill, truth, None, elapsed, None, error=text))
            continue
        elapsed = (time.perf_counter() - started) * 1000
        provider, model = outcome.provider or provider, outcome.model or model
        runs.append(BillRun(bill, truth, outcome.result, elapsed, _checks_pass(outcome.result, today)))
    if name == "ai":
        provider, model = provider or settings.ai_provider, model or settings.ai_model
    return summarise(name, provider, model, runs), runs


def _ocr_available() -> tuple[bool, str]:
    try:
        importlib.import_module("app.extractors.ocr_extractor")
    except Exception as exc:  # missing file or missing dependency
        return False, f"{type(exc).__name__}: {exc}"
    return True, ""


# ---------------------------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------------------------


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def format_summary(summary: Summary, runs: Sequence[BillRun]) -> str:
    lines = [
        f"=== Reader: {summary.reader} | provider: {summary.provider or 'none'} "
        f"| model: {summary.model or 'none'} ===",
    ]
    if summary.reader == "replay":
        lines.append(
            "Note: replay returns the ground-truth files themselves, so 100% here is by "
            "construction and does not measure reading quality."
        )
    if summary.failed:
        lines.append(f"Bills the reader failed on: {summary.failed} of {summary.bills}")
        for run in runs:
            if run.error:
                lines.append(f"  {run.bill}: {run.error}")
    if summary.failed == summary.bills:
        lines.append("No bill was read, so no accuracy was measured.")
        return "\n".join(lines)
    lines.append(f"Overall field accuracy: {_pct(summary.overall_accuracy)} over {summary.bills} bills")
    lines.append("Per-field accuracy (correct/bills):")
    for name, score in summary.fields.items():
        lines.append(f"  {name:<22} {score.correct}/{score.total}  {_pct(score.accuracy)}")
    lines.append(f"Silent errors (wrong value, every check passed): {len(summary.silent)}")
    for bill, wrong in summary.silent:
        lines.append(f"  {bill}: {', '.join(wrong)}")
    lines.append("Latency per bill:")
    for bill, ms in summary.latencies_ms:
        lines.append(f"  {bill:<40} {ms:.1f} ms")
    lines.append(f"  mean {summary.mean_latency_ms:.1f} ms, max {summary.max_latency_ms:.1f} ms")
    return "\n".join(lines)


def main(out: TextIO | None = None) -> int:
    out = out or sys.stdout

    def say(text: str = "") -> None:
        print(text, file=out)

    try:
        settings = get_settings()
    except ConfigurationError as exc:
        print(f"Evaluation FAILED. {exc}", file=sys.stderr)
        return 1

    samples = load_samples()
    today = getattr(settings, "demo_today", None) or date.today()
    say(f"Sample bills: {len(samples)} (ground truth: seeds/sample_bills/replay/*.json)")
    say(f"Shop GSTIN for checks: {SHOP_GSTIN}, no existing bills, no GST rate table")
    say()

    readers = ["replay"]
    if settings.ai_api_key:
        readers.append("ai")
    else:
        say("Skipping reader ai: AI_API_KEY is not set.")
    ok, why = _ocr_available()
    if ok:
        readers.append("ocr")
    else:
        say(f"Skipping reader ocr: app/extractors/ocr_extractor.py is not usable ({why}).")
    say()

    for name in readers:
        try:
            summary, runs = run_reader(settings, name, samples, today)
        except Exception as exc:  # e.g. the reader could not be built
            say(f"=== Reader: {name} ===")
            say(f"Skipped: {_scrub(f'{type(exc).__name__}: {exc}', settings)}")
            say()
            continue
        say(format_summary(summary, runs))
        say()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
