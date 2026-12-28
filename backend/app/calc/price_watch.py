"""Price watch maths (Requirement 18): the change between two purchase rates, the margin effect
and the suggested selling price. Pure functions, no database."""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

ZERO = Decimal("0")
_PAISA = Decimal("0.01")
_HALF_RUPEE = Decimal("0.5")


def change(old: Decimal, new: Decimal) -> tuple[Decimal, Decimal | None]:
    """The difference ``new - old`` and the percent of ``old`` (``None`` when ``old`` is zero)."""
    diff = (new - old).quantize(_PAISA, ROUND_HALF_UP)
    if old == 0:
        return diff, None
    return diff, ((new - old) * 100 / old).quantize(_PAISA, ROUND_HALF_UP)


def suggest(
    old_cost: Decimal, new_cost: Decimal, old_sell: Decimal, mrp: Decimal | None
) -> Decimal | None:
    """New selling price that keeps the old margin percent: ``new_cost * old_sell / old_cost``,
    rounded up to ₹0.50 and never above ``mrp`` when an MRP exists (Property 47)."""
    if old_cost <= 0 or new_cost <= 0 or old_sell <= 0:
        return None
    raw = new_cost * old_sell / old_cost
    price = (raw / _HALF_RUPEE).to_integral_value(ROUND_CEILING) * _HALF_RUPEE
    if mrp is not None and mrp > 0 and price > mrp:
        price = mrp
    return price.quantize(_PAISA, ROUND_HALF_UP)


def margin_percent(cost: Decimal, sell: Decimal) -> Decimal | None:
    """Margin as a percent of the selling price, or ``None`` when there is no selling price."""
    if sell <= 0:
        return None
    return ((sell - cost) * 100 / sell).quantize(_PAISA, ROUND_HALF_UP)
