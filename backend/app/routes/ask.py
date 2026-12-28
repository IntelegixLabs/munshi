"""Voice assistant (requirement 23).

``POST /ask`` is open to every signed-in user. The question is matched to an intent by keywords
and answered from database queries of the user's own shop through the existing services. No
model is called, so no number is generated.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import clock
from app.db import get_db
from app.deps import current_user
from app.models import CreditSale, Gstr2bUpload, Party, User
from app.schemas.ask import AskIn, AskOut
from app.services import actions as actions_svc
from app.services import gstr2b as gstr2b_svc
from app.services import stock as stock_svc
from app.services import voice
from app.services.pay_calendar import pay_calendar

router = APIRouter(tags=["voice"])

_ZERO = Decimal("0.00")


def _suppliers(db: Session, shop_id: int):
    items, total_open, _, _ = pay_calendar(db, shop_id, clock.today())
    grouped: dict[object, dict] = {}
    for i in items:
        key = i.party_id if i.party_id is not None else f"bill:{i.bill_id}"
        row = grouped.setdefault(key, {"name": i.supplier_name or "Supplier", "open_amount": _ZERO, "due_date": i.due_date})
        row["open_amount"] += i.open_amount
        row["due_date"] = min(row["due_date"], i.due_date)
    rows = sorted(grouped.values(), key=lambda r: (r["due_date"], r["name"]))
    return rows, total_open


def _credit_at_risk(db: Session, shop_id: int) -> tuple[Decimal, str | None]:
    period = db.scalar(
        select(Gstr2bUpload.period).where(Gstr2bUpload.shop_id == shop_id).order_by(Gstr2bUpload.period.desc()).limit(1)
    )
    if period is None:
        return _ZERO, None
    upload = gstr2b_svc.latest_upload(db, shop_id, period)
    result, items = gstr2b_svc.run_match(db, shop_id, period, upload)
    return Decimal(gstr2b_svc.build_response(period, upload, result, items, 0).credit_at_risk), period


def _customers(db: Session, shop_id: int):
    rows = db.execute(
        select(CreditSale, Party)
        .join(Party, Party.id == CreditSale.party_id)
        .where(CreditSale.shop_id == shop_id, CreditSale.amount > CreditSale.paid_amount)
    ).all()
    grouped: dict[int, dict] = {}
    for sale, party in rows:
        open_amount = Decimal(sale.amount) - Decimal(sale.paid_amount or 0)
        row = grouped.setdefault(party.id, {"name": party.name, "open_total": _ZERO})
        row["open_total"] += open_amount
    customers = sorted(grouped.values(), key=lambda c: (-c["open_total"], c["name"]))
    return customers, sum((c["open_total"] for c in customers), _ZERO)


def _money(value) -> str:
    return str(Decimal(value).quantize(Decimal("0.01")))


def _answer(intent: str, db: Session, shop_id: int) -> tuple[tuple[str, str], dict]:
    """The (english, hindi) answer and the numbers it used for one intent."""
    if intent == "owe_suppliers":
        rows, total = _suppliers(db, shop_id)
        return voice.owe_suppliers_answer(rows, total), {
            "total_open": _money(total),
            "suppliers": [{"name": r["name"], "open_amount": _money(r["open_amount"]), "due_date": r["due_date"].isoformat()}
                          for r in rows],
        }
    if intent == "overdue_bills":
        items, _, total, _ = pay_calendar(db, shop_id, clock.today())
        bills = [{"name": i.supplier_name, "bill_number": i.bill_number, "open_amount": i.open_amount,
                  "days_overdue": i.days_overdue} for i in items if i.overdue]
        return voice.overdue_answer(bills, total), {
            "total_overdue": _money(total), "count": len(bills),
            "bills": [{**b, "open_amount": _money(b["open_amount"])} for b in bills],
        }
    if intent == "credit_at_risk":
        amount, period = _credit_at_risk(db, shop_id)
        return voice.credit_at_risk_answer(amount, period), {"credit_at_risk": _money(amount), "period": period}
    if intent == "stock":
        items = stock_svc.stock_list(db, shop_id, clock.today())
        rows = [{"name": i["name"], "quantity": str(i["quantity"]), "unit": i.get("unit")} for i in items]
        low = [r for r, i in zip(rows, items) if i.get("low_stock")]
        return voice.stock_answer(rows, low), {"item_count": len(rows), "low_stock": low}
    if intent == "owed_to_me":
        customers, total = _customers(db, shop_id)
        return voice.owed_to_me_answer(customers, total), {
            "total_open": _money(total),
            "customers": [{"name": c["name"], "open_total": _money(c["open_total"])} for c in customers],
        }
    # headline
    try:
        total, acts = actions_svc.today_view(db, shop_id, clock.today())
        db.commit()
    except IntegrityError:
        db.rollback()
        acts = actions_svc.open_actions(db, shop_id)
        total = actions_svc.headline(acts)
    return voice.headline_answer(total, len(acts)), {"headline": _money(total), "count": len(acts)}


@router.post("/ask", response_model=AskOut)
def ask(body: AskIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> AskOut:
    """Answer a spoken or typed question about the shop. ``lang`` (en or hi) picks ``answer``; both
    texts are always returned. An unsupported question gets the list of supported ones and ``intent: null``."""
    lang = voice.pick_language(body.question, body.lang)
    intent = voice.match_intent(body.question)
    if intent is None:
        (en, hi), data = voice.fallback_answer(), {"supported": voice.SUPPORTED_QUESTIONS_EN}
    else:
        (en, hi), data = _answer(intent, db, user.shop_id)
    return AskOut(intent=intent, answer_en=en, answer_hi=hi, answer=hi if lang == "hi" else en, lang=lang, data=data)
