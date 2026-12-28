"""The single source of today's date.

No other module may call ``date.today()``, ``datetime.now()`` or ``datetime.today()``.
Every date rule asks ``today()`` instead, so ``DEMO_TODAY`` applies everywhere.
"""

from __future__ import annotations

from datetime import date

from app.config import Settings, get_settings


def today(settings: Settings | None = None) -> date:
    """Return ``DEMO_TODAY`` when it is set, otherwise the current system date.

    ``settings`` defaults to the process-wide settings. Pass it explicitly in tests.
    """
    active = settings if settings is not None else get_settings()
    if active.demo_today is not None:
        return active.demo_today
    return date.today()
