"""Register CSV and Tally XML downloads (requirements 17.3 to 17.5). Open to every signed-in user
of the shop, accountants included. Only the shop's posted bills are exported."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import current_user
from app.models import User
from app.services import books, exports

router = APIRouter(prefix="/exports", tags=["exports"])


def _period(period: str) -> str:
    period = period.strip()
    if not books.valid_period(period):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Period must look like 2026-10 (YYYY-MM).")
    return period


@router.get("/register")
def register(
    period: str = Query(..., description="YYYY-MM"),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> Response:
    period = _period(period)
    body = exports.register_csv(db, user.shop_id, period)
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="purchase-register-{period}.csv"'},
    )


@router.get("/tally")
def tally(
    period: str = Query(..., description="YYYY-MM"),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> Response:
    period = _period(period)
    body = exports.tally_xml(db, user.shop_id, period)
    return Response(
        content=body,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="tally-purchase-vouchers-{period}.xml"'},
    )
