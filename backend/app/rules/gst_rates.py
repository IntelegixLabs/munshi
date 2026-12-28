"""GST rate lookup by effective date (requirement 9.17).

The rate table is the dated ``gst_rates`` table, passed in as a plain list. Rows may be ORM
``GstRate`` objects, ``GstRateRow`` values, or mappings with the same keys. Nothing here reads
the database.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class GstRateRow:
    """One dated rate. ``rate`` is a percent such as ``Decimal("5.00")``."""

    category: str
    rate: Decimal
    effective_from: date
    hsn_prefix: str | None = None
    effective_to: date | None = None


def _get(row: Any, name: str) -> Any:
    if isinstance(row, Mapping):
        return row.get(name)
    return getattr(row, name, None)


def _matches_key(row: Any, key: str) -> int | None:
    """Specificity of the match (longer HSN prefix is higher), or None when no match."""
    prefix = _get(row, "hsn_prefix")
    if prefix and key.startswith(prefix):
        return len(prefix)
    category = _get(row, "category")
    if category and category.strip().casefold() == key.casefold():
        return 0
    return None


def rate_for(table: Iterable[Any], hsn_or_category: str, on_date: date) -> Any | None:
    """Row in force on ``on_date`` for an HSN code or a category name, or None.

    A row applies when ``effective_from <= on_date`` and ``effective_to`` is empty or not
    before ``on_date``. Among rows that apply, the longest matching HSN prefix wins, then the
    latest ``effective_from``. The returned row is the table's own object, so read the percent
    from its ``rate`` field.
    """
    key = (hsn_or_category or "").strip()
    if not key:
        return None
    best: Any | None = None
    best_rank: tuple[int, date] | None = None
    for row in table:
        effective_from = _get(row, "effective_from")
        effective_to = _get(row, "effective_to")
        if effective_from is None or effective_from > on_date:
            continue
        if effective_to is not None and effective_to < on_date:
            continue
        specificity = _matches_key(row, key)
        if specificity is None:
            continue
        rank = (specificity, effective_from)
        if best_rank is None or rank > best_rank:
            best, best_rank = row, rank
    return best
