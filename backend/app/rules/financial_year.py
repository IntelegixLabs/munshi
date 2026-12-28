"""Indian financial year helpers (requirement 9.16).

The financial year runs from 1 April to 31 March. It is stored in ``bills.financial_year``
as ``"2026-27"`` (seven characters, the same form the seed uses). Bill numbers usually print
the short form, as in ``TI/26-27/0555``, which ``short_label`` produces.
"""

from __future__ import annotations

import re
from datetime import date

_STORED = re.compile(r"^(\d{4})-(\d{2})$")
_SHORT = re.compile(r"^(\d{2})-(\d{2})$")


def start_year(on_date: date) -> int:
    """Calendar year in which the financial year containing ``on_date`` begins."""
    return on_date.year if on_date.month >= 4 else on_date.year - 1


def label_for_start_year(year: int) -> str:
    """``2026`` becomes ``"2026-27"``."""
    return f"{year:04d}-{(year + 1) % 100:02d}"


def financial_year(on_date: date) -> str:
    """Stored label of the financial year containing ``on_date``.

    1 April 2026 to 31 March 2027 is ``"2026-27"``.
    """
    return label_for_start_year(start_year(on_date))


def short_label(label: str) -> str:
    """``"2026-27"`` becomes ``"26-27"``, the form printed in bill numbers."""
    first, second = _parse(label)
    return f"{first % 100:02d}-{second:02d}"


def bounds(label: str) -> tuple[date, date]:
    """First and last day (both inclusive) of the financial year ``label``."""
    first, _ = _parse(label)
    return date(first, 4, 1), date(first + 1, 3, 31)


def is_valid_label(label: str) -> bool:
    """True for a stored label whose second part follows the first, such as ``"2026-27"``."""
    match = _STORED.match(label)
    return bool(match) and (int(match.group(1)) + 1) % 100 == int(match.group(2))


def _parse(label: str) -> tuple[int, int]:
    if not is_valid_label(label):
        raise ValueError(f"not a financial year label: {label!r}")
    match = _STORED.match(label)
    assert match is not None
    return int(match.group(1)), int(match.group(2))
