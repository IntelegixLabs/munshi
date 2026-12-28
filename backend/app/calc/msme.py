"""MSME payment limit (requirements 19.7 to 19.11). Pure functions."""

from __future__ import annotations

from datetime import date, timedelta

MSME_NO_AGREEMENT_DAYS = 15
MSME_MAX_DAYS = 45
# The Income-tax Act, 2025 replaces the 1961 Act from 1 April 2026.
NEW_ACT_FROM = date(2026, 4, 1)
CITATION_NEW = "section 37(2)(g) of the Income-tax Act, 2025"
CITATION_OLD = "section 43B(h) of the Income-tax Act, 1961"


def msme_applies(msme_class: str | None, activity: str | None) -> bool:
    """Only micro or small manufacturers and service providers. Traders and medium are excluded."""
    return msme_class in {"micro", "small"} and activity in {"manufacturer", "service"}


def msme_deadline(acceptance_date: date, written_agreement: bool, agreed_days: int | None) -> date:
    """Acceptance plus 15 days, or plus the agreed days capped at 45 when there is a written agreement."""
    if written_agreement and agreed_days is not None:
        days = max(min(int(agreed_days), MSME_MAX_DAYS), 0)
    else:
        days = MSME_NO_AGREEMENT_DAYS
    return acceptance_date + timedelta(days=days)


def msme_citation(today: date) -> str:
    """The section to cite in the MSME alert: section 37(2)(g) from April 2026."""
    return CITATION_NEW if today >= NEW_ACT_FROM else CITATION_OLD
