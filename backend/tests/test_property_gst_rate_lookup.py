"""Property test for GST rate lookup by date (requirement 9.17)."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.rules.gst_rates import GstRateRow, rate_for

# Feature: munshi-app, Property 25: GST rate lookup by date
# **Validates: Requirements 9.17**

BASE = date(2020, 1, 1)
CATEGORIES = ["Sugar", "Tea", "Rice", "Textile Goods"]


def _day(offset: int) -> date:
    return BASE + timedelta(days=offset)


# ---- independent reference model ----------------------------------------------------------
# Written as a filter-then-sort over (specificity, effective_from) rather than the running
# maximum used by the code under test.


def _field(row, name):
    return row[name] if isinstance(row, dict) else getattr(row, name)


def _in_force(row, on_date: date) -> bool:
    start, end = _field(row, "effective_from"), _field(row, "effective_to")
    return start <= on_date and (end is None or end >= on_date)


def _specificity(row, key: str) -> int | None:
    """Prefix length when the HSN prefix matches, 0 on a category match, else None."""
    prefix = _field(row, "hsn_prefix")
    if prefix and key[: len(prefix)] == prefix and len(key) >= len(prefix):
        return len(prefix)
    category = _field(row, "category")
    if category and category.strip().lower() == key.lower():
        return 0
    return None


def reference_best(table, key: str, on_date: date):
    """Return (rank, set of ids of rows sharing the best rank), or (None, empty set)."""
    key = key.strip()
    scored = []
    for row in table:
        if not _in_force(row, on_date):
            continue
        spec = _specificity(row, key)
        if spec is None:
            continue
        scored.append(((spec, _field(row, "effective_from")), row))
    if not key or not scored:
        return None, set()
    scored.sort(key=lambda pair: pair[0], reverse=True)
    top = scored[0][0]
    return top, {id(row) for rank, row in scored if rank == top}


def _rank_of(row, key: str):
    return (_specificity(row, key.strip()), _field(row, "effective_from"))


# ---- strategies ---------------------------------------------------------------------------

_hsn_digits = st.text(alphabet="123", min_size=1, max_size=6)  # tiny alphabet forces overlaps
_prefix = _hsn_digits.filter(lambda s: len(s) <= 4)
_category = st.sampled_from(CATEGORIES)
_rate = st.sampled_from([Decimal(x) for x in ("0.00", "0.25", "3.00", "5.00", "12.00", "18.00", "28.00")])


@st.composite
def _rows(draw):
    kind = draw(st.sampled_from(["hsn", "category", "both"]))
    start = draw(st.integers(0, 60))
    open_ended = draw(st.booleans())
    end = None if open_ended else _day(start + draw(st.integers(0, 40)))
    prefix = draw(_prefix) if kind in ("hsn", "both") else None
    category = draw(_category) if kind in ("category", "both") else ""
    row = GstRateRow(
        category=category,
        rate=draw(_rate),
        effective_from=_day(start),
        hsn_prefix=prefix,
        effective_to=end,
    )
    if draw(st.booleans()):  # rows may also arrive as plain mappings
        return {
            "category": row.category,
            "rate": row.rate,
            "effective_from": row.effective_from,
            "hsn_prefix": row.hsn_prefix,
            "effective_to": row.effective_to,
        }
    return row


_tables = st.lists(_rows(), min_size=0, max_size=12)
_dates = st.integers(-5, 110).map(_day)


@st.composite
def _keys(draw):
    choice = draw(st.sampled_from(["hsn", "category", "category_cased", "padded", "junk"]))
    if choice == "hsn":
        return draw(_hsn_digits)
    if choice == "category":
        return draw(_category)
    if choice == "category_cased":
        return draw(_category).swapcase()
    if choice == "padded":
        return "  " + draw(st.one_of(_hsn_digits, _category)) + " "
    return draw(st.sampled_from(["", "   ", "9999", "Unknown"]))


# ---- properties ---------------------------------------------------------------------------


@settings(max_examples=300, deadline=None)
@given(table=_tables, key=_keys(), on_date=_dates)
@example(table=[], key="1001", on_date=BASE)
def test_rate_for_matches_reference_model(table, key, on_date):
    """The row returned is exactly one best-ranked in-force row, or None when none applies."""
    result = rate_for(table, key, on_date)
    best_rank, best_ids = reference_best(table, key, on_date)

    if best_rank is None:
        assert result is None
        return

    assert result is not None
    assert id(result) in best_ids  # same object from the table, among the best-ranked rows
    assert _in_force(result, on_date)
    assert _rank_of(result, key) == best_rank


@settings(max_examples=200, deadline=None)
@given(table=_tables, key=_keys(), on_date=_dates)
def test_rate_for_never_returns_row_outside_its_dates(table, key, on_date):
    """Whatever is returned was effective on the date: started on/before it and not ended before it."""
    result = rate_for(table, key, on_date)
    if result is not None:
        assert _field(result, "effective_from") <= on_date
        end = _field(result, "effective_to")
        assert end is None or end >= on_date


@settings(max_examples=150, deadline=None)
@given(
    prefix=_prefix,
    start=st.integers(0, 50),
    span=st.integers(0, 30),
    rate=_rate,
)
def test_date_window_boundaries_are_inclusive(prefix, start, span, rate):
    """A single row applies on its first and last day, and not the day before or after."""
    first, last = _day(start), _day(start + span)
    row = GstRateRow(category="", rate=rate, effective_from=first, hsn_prefix=prefix, effective_to=last)
    key = prefix + "1"
    assert rate_for([row], key, first) is row
    assert rate_for([row], key, last) is row
    assert rate_for([row], key, first - timedelta(days=1)) is None
    assert rate_for([row], key, last + timedelta(days=1)) is None


@settings(max_examples=150, deadline=None)
@given(
    suffix=st.text(alphabet="123", min_size=1, max_size=4),
    short=st.text(alphabet="123", min_size=1, max_size=3),
    offset=st.integers(0, 30),
)
def test_longest_prefix_beats_newer_shorter_prefix(suffix, short, offset):
    """A longer matching HSN prefix wins even when a shorter prefix started later."""
    long_prefix = short + suffix
    older_long = GstRateRow(
        category="", rate=Decimal("12.00"), effective_from=_day(0), hsn_prefix=long_prefix
    )
    newer_short = GstRateRow(
        category="", rate=Decimal("5.00"), effective_from=_day(1 + offset), hsn_prefix=short
    )
    on_date = _day(2 + offset)
    key = long_prefix + "9"
    assert rate_for([newer_short, older_long], key, on_date) is older_long
    assert rate_for([older_long, newer_short], key, on_date) is older_long


@settings(max_examples=100, deadline=None)
@given(prefix=_prefix, gap=st.integers(1, 30), switch=st.integers(1, 30))
def test_latest_effective_from_wins_among_equal_prefixes(prefix, gap, switch):
    """A rate change: old row ends, new row starts; each date sees the row in force."""
    old = GstRateRow(
        category="", rate=Decimal("12.00"), effective_from=_day(0), hsn_prefix=prefix,
        effective_to=_day(switch),
    )
    new = GstRateRow(
        category="", rate=Decimal("18.00"), effective_from=_day(switch + 1), hsn_prefix=prefix
    )
    key = prefix + "0"
    assert rate_for([new, old], key, _day(switch)) is old
    assert rate_for([old, new], key, _day(switch + 1)) is new
    assert rate_for([old, new], key, _day(switch + gap)) is new


# ---- worked examples ----------------------------------------------------------------------


def test_empty_or_blank_key_returns_none():
    row = GstRateRow(category="Sugar", rate=Decimal("5.00"), effective_from=BASE)
    assert rate_for([row], "", BASE) is None
    assert rate_for([row], "   ", BASE) is None


def test_category_match_ignores_case_and_whitespace():
    row = GstRateRow(category="Sugar", rate=Decimal("5.00"), effective_from=BASE)
    assert rate_for([row], "  sUGAR ", BASE) is row


def test_hsn_prefix_beats_category_row_regardless_of_date():
    by_category = GstRateRow(category="Sugar", rate=Decimal("5.00"), effective_from=_day(10))
    by_hsn = GstRateRow(category="", rate=Decimal("18.00"), effective_from=_day(0), hsn_prefix="1701")
    assert rate_for([by_category, by_hsn], "17011490", _day(20)) is by_hsn
