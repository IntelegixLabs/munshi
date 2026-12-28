"""Monthly report (requirement 17.1, 17.2). Open to every signed-in user of the shop, accountants
included. Only the shop's posted bills count."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import current_user
from app.models import User
from app.schemas.reports import MonthlyReportOut
from app.services import books

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/month", response_model=MonthlyReportOut)
def month_report(
    period: str = Query(..., description="YYYY-MM"),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    period = period.strip()
    if not books.valid_period(period):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Period must look like 2026-10 (YYYY-MM).")
    return books.monthly_report(db, user.shop_id, period)
