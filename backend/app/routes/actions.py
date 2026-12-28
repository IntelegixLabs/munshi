"""Today screen actions (requirement 24).

* ``GET /actions/today`` is open to every signed-in user of the shop.
* ``POST /actions/{id}/complete`` and ``/dismiss`` need the owner role and write an audit entry.
* Another shop's action is a ``404``.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import clock
from app.db import get_db
from app.deps import current_user, require_owner
from app.models import User
from app.schemas.actions import ActionOut, TodayOut
from app.services import actions as svc
from app.services.audit import record_audit

router = APIRouter(prefix="/actions", tags=["actions"])


@router.get("/today", response_model=TodayOut)
def get_today(user: User = Depends(current_user), db: Session = Depends(get_db)) -> TodayOut:
    """Open actions ranked by amount then deadline, and the headline (Money needing your attention)."""
    try:
        total, actions = svc.today_view(db, user.shop_id, clock.today())
        db.commit()
    except IntegrityError:  # two requests built the same card at once; read what is stored
        db.rollback()
        actions = svc.open_actions(db, user.shop_id)
        total = svc.headline(actions)
    return TodayOut(headline=total, count=len(actions), actions=[svc.to_out(a) for a in actions])


def _finish(action_id: int, new_status: str, verb: str, user: User, db: Session) -> ActionOut:
    action = svc.set_status(db, user.shop_id, action_id, new_status)
    if action is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found")
    if action.status != new_status:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail=f"This action is already {action.status}.")
    record_audit(db, user, f"action.{verb}", "action", action.id,
                 {"type": action.type, "source_key": action.source_key,
                  "amount": str(action.amount) if action.amount is not None else None})
    db.commit()
    return svc.to_out(action)


@router.post("/{action_id}/complete", response_model=ActionOut)
def complete_action(action_id: int, user: User = Depends(require_owner), db: Session = Depends(get_db)) -> ActionOut:
    return _finish(action_id, "done", "complete", user, db)


@router.post("/{action_id}/dismiss", response_model=ActionOut)
def dismiss_action(action_id: int, user: User = Depends(require_owner), db: Session = Depends(get_db)) -> ActionOut:
    return _finish(action_id, "dismissed", "dismiss", user, db)
