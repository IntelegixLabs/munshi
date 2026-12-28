"""``GET /health``: is the API up, and can it reach the database (requirement 2.10)."""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    database: bool


@router.get("/health", response_model=HealthOut)
def health(db: Session = Depends(get_db)) -> HealthOut:
    """Always answers ``200``. ``database`` says whether a query worked."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        # The error text can hold the host and user name, so it is not returned.
        logger.warning("Health check could not reach the database", exc_info=False)
        return HealthOut(status="degraded", database=False)
    return HealthOut(status="ok", database=True)
