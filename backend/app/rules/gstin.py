"""GSTIN validation and safe repair (requirement 8).

Pure functions only: no I/O, no model call, no network.

Position map (zero-based) taken from the GSTIN pattern:

* digit only: 0, 1 (state code) and 7, 8, 9, 10 (PAN digits)
* letter only: 2-6 (PAN letters), 11 (PAN check letter) and 13 (always ``Z``)
* digit or letter: 12 (entity number) and 14 (check character)

``propose_fix`` swaps ``O``/``I`` for ``0``/``1`` only at digit-only positions and
``0``/``1`` for ``O``/``I`` only at letter-only positions. A change that passes
the checksum without that position rule is never trusted on its own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import product
from typing import Literal

CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
PATTERN = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", re.ASCII)

GSTIN_LENGTH = 15

DIGIT_ONLY_POSITIONS = frozenset({0, 1, 7, 8, 9, 10})
LETTER_ONLY_POSITIONS = frozenset({2, 3, 4, 5, 6, 11, 13})

_LETTER_TO_DIGIT = {"O": "0", "I": "1"}
_DIGIT_TO_LETTER = {"0": "O", "1": "I"}
_CONFUSABLE = {"O": "0", "0": "O", "I": "1", "1": "I"}

FixStatus = Literal["type_fixed", "checksum_only", "none"]


@dataclass(frozen=True)
class FixResult:
    """Outcome of ``propose_fix``.

    ``fixed`` is the text to use. It differs from ``original`` only when
    ``status`` is ``type_fixed``. For ``checksum_only``, ``candidate`` holds the
    untrusted suggestion that passed the checksum, for display or a Reread.
    """

    status: FixStatus
    original: str
    fixed: str
    reason: str
    candidate: str | None = None


def check_char(first14: str) -> str:
    """Return the check character for the first 14 characters of a GSTIN."""
    total = 0
    for i, ch in enumerate(first14):
        p = CHARSET.index(ch) * (1 if i % 2 == 0 else 2)
        total += p // 36 + p % 36
    return CHARSET[(36 - total % 36) % 36]


def is_valid(g: str) -> bool:
    """True when ``g`` matches the GSTIN pattern and its check character."""
    if not isinstance(g, str) or PATTERN.fullmatch(g) is None:
        return False
    return check_char(g[:14]) == g[14]


def _typed_candidate(g: str) -> str:
    """Apply the position-typed O/0 and I/1 substitutions to every position."""
    out: list[str] = []
    for i, ch in enumerate(g):
        if i in DIGIT_ONLY_POSITIONS:
            ch = _LETTER_TO_DIGIT.get(ch, ch)
        elif i in LETTER_ONLY_POSITIONS:
            ch = _DIGIT_TO_LETTER.get(ch, ch)
        out.append(ch)
    return "".join(out)


def _passes_checksum(s: str) -> bool:
    return check_char(s[:14]) == s[14]


def _checksum_candidate(g: str) -> str | None:
    """Find the closest O/0, I/1 variant of ``g`` that passes the checksum.

    Every subset of confusable positions is tried (at most 2**14 variants).
    The variant with the fewest changes wins, ties broken alphabetically.
    """
    positions = [i for i, ch in enumerate(g) if ch in _CONFUSABLE]
    best: tuple[int, str] | None = None
    for flips in product((False, True), repeat=len(positions)):
        if not any(flips):
            continue
        chars = list(g)
        for pos, flip in zip(positions, flips):
            if flip:
                chars[pos] = _CONFUSABLE[chars[pos]]
        cand = "".join(chars)
        if not _passes_checksum(cand):
            continue
        key = (sum(flips), cand)
        if best is None or key < best:
            best = key
    return best[1] if best else None


def _describe_changes(original: str, fixed: str) -> str:
    parts = [
        f"position {i + 1}: '{a}' read as '{b}'"
        for i, (a, b) in enumerate(zip(original, fixed))
        if a != b
    ]
    return "; ".join(parts)


def propose_fix(g: str) -> FixResult:
    """Propose a safe repair for a GSTIN that may have O/0 or I/1 mix-ups.

    * ``type_fixed``: the position rule changed characters and the result is a
      valid GSTIN. Safe to apply and record.
    * ``checksum_only``: some O/0 or I/1 variant passes the checksum, but the
      position rule does not justify it. Never applied; ``fixed`` equals
      ``original``.
    * ``none``: nothing to fix (already valid) or no safe fix.
    """
    if (
        not isinstance(g, str)
        or len(g) != GSTIN_LENGTH
        or any(ch not in CHARSET for ch in g)
    ):
        text = g if isinstance(g, str) else ""
        return FixResult("none", text, text, "Not a 15-character GSTIN, no safe fix.")

    if is_valid(g):
        return FixResult("none", g, g, "GSTIN is already valid.")

    typed = _typed_candidate(g)
    if typed != g and is_valid(typed):
        reason = "Character type fixed by position: " + _describe_changes(g, typed)
        return FixResult("type_fixed", g, typed, reason)

    candidate = _checksum_candidate(g)
    if candidate is not None:
        reason = (
            "A change passes the checksum but the position rule does not support it: "
            + _describe_changes(g, candidate)
        )
        return FixResult("checksum_only", g, g, reason, candidate)

    return FixResult("none", g, g, "No safe fix found.")
