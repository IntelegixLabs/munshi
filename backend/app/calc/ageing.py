"""Udhaar ageing bands and the reminder text (Requirement 20).

Money is Decimal. Nothing is sent from here: the reminder link is opened and sent by the user.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

BANDS = ("0-30", "31-60", "61-90", "90+")


def age_days(sold_on: date, today: date) -> int:
    """Days since the sale. A sale dated in the future counts as 0."""
    return max((today - sold_on).days, 0)


def band_for(days: int) -> str:
    """The one band of an age in days: 0-30, 31-60, 61-90 or 90+."""
    if days <= 30:
        return "0-30"
    if days <= 60:
        return "31-60"
    if days <= 90:
        return "61-90"
    return "90+"


def bands(open_items: Iterable[tuple[Decimal, date]], today: date) -> dict[str, Decimal]:
    """Sum open amounts by age band. ``open_items`` are ``(open_amount, sold_on)`` pairs.
    Every item lands in exactly one band, so the bands add up to the total."""
    totals = {band: Decimal("0.00") for band in BANDS}
    for amount, sold_on in open_items:
        totals[band_for(age_days(sold_on, today))] += Decimal(amount)
    return totals


def _fmt(amount: Decimal) -> str:
    return f"₹{Decimal(amount).quantize(Decimal('0.01'), ROUND_HALF_UP):,.2f}"


def reminder_text(customer_name: str, shop_name: str, open_total: Decimal, lang: str = "en") -> str:
    """A polite payment reminder in ``en`` or ``hi`` (unknown languages use English)."""
    amount = _fmt(open_total)
    if lang == "hi":
        return (
            f"नमस्ते {customer_name},\n"
            f"आपके खाते में {amount} बाकी है। जब सुविधा हो, कृपया भुगतान कर दें।\n"
            f"धन्यवाद। - {shop_name}"
        )
    return (
        f"Hello {customer_name},\n"
        f"A gentle reminder: {amount} is pending on your account. "
        "Please pay when convenient.\n"
        f"Thank you. - {shop_name}"
    )
