"""Dispute amount and suggested payment (Requirements 13.8 to 13.11). Decimal only."""

from decimal import ROUND_HALF_UP, Decimal

_PAISA = Decimal("0.01")
_ZERO = Decimal("0.00")


def _to_decimal(value: object) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def dispute_amount(short_qty, rate, gst_rate) -> Decimal:
    """Quantity x rate plus GST on that value, each step rounded to the paisa.

    `gst_rate` is a percentage, e.g. 5 for 5%.
    """
    qty, rate_d, gst = _to_decimal(short_qty), _to_decimal(rate), _to_decimal(gst_rate)
    base = (qty * rate_d).quantize(_PAISA, ROUND_HALF_UP)
    tax = (base * gst / 100).quantize(_PAISA, ROUND_HALF_UP)
    return base + tax


def pay_after_dispute(total, dispute_total) -> Decimal:
    """Suggested payment: bill total minus the dispute total, never negative."""
    result = (_to_decimal(total) - _to_decimal(dispute_total)).quantize(_PAISA, ROUND_HALF_UP)
    return max(_ZERO, result)
