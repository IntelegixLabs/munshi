"""Due dates, overdue and the 180-day input tax credit date (requirements 19.1 to 19.6).

Pure functions. ``today`` is always passed in (from ``app.clock.today()``).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

ITC_REVERSAL_DAYS = 180
_ZERO = Decimal("0.00")


def due_date(bill_date: date, credit_days: int) -> date:
    """Bill date plus the supplier credit days."""
    return bill_date + timedelta(days=max(int(credit_days or 0), 0))


def itc_reversal_date(invoice_date: date) -> date:
    """The date 180 days after the invoice date."""
    return invoice_date + timedelta(days=ITC_REVERSAL_DAYS)


def open_amount(total: Decimal | None, paid: Decimal | None) -> Decimal:
    """Total minus payments, never below zero."""
    left = Decimal(total or 0) - Decimal(paid or 0)
    return left if left > _ZERO else _ZERO


def is_overdue(today: date, due: date, open_amt: Decimal) -> bool:
    return today > due and open_amt > _ZERO


def days_overdue(today: date, due: date, open_amt: Decimal) -> int:
    return (today - due).days if is_overdue(today, due, open_amt) else 0


def itc_alert_active(today: date, invoice_date: date, open_amt: Decimal) -> bool:
    """Reversal risk alert: unpaid and today is on or after the 180-day date."""
    return open_amt > _ZERO and today >= itc_reversal_date(invoice_date)
