"""Request and response shapes for the Today screen actions (requirement 24)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

ActionType = Literal[
    "pay_overdue",
    "credit_at_risk",
    "open_dispute",
    "price_rise",
    "collect_udhaar",
    "low_stock",
    "review_bill",
]
ActionStatus = Literal["open", "done", "dismissed"]


class Text2(BaseModel):
    en: str
    hi: str


class ActionLink(BaseModel):
    """Where the card's one button goes. ``route`` is an app path, ``target``/``id`` name the record."""

    target: Literal["bill", "dispute", "route"]
    id: int | None = None
    route: str


class ActionOut(BaseModel):
    id: int
    type: ActionType
    status: ActionStatus
    title: Text2
    message: Text2
    amount: Decimal | None
    due_date: date | None
    money_key: str | None
    bill_number: str | None = None
    link: ActionLink
    whatsapp_url: str | None = None


class TodayOut(BaseModel):
    # Money_Needing_Attention: one amount per money_key among the open actions.
    headline: Decimal
    count: int
    actions: list[ActionOut]
