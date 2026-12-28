"""Stock, reorder list and item aliases (requirement 21).

* ``GET /stock``, ``GET /reorder`` and ``GET /items/aliases/proposals`` are open to every
  signed-in user of the shop.
* ``POST /stock/sales`` and ``POST /items/aliases/confirm`` need the owner role and write an
  audit entry. Another shop's item is a ``404``.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app import clock
from app.db import get_db
from app.deps import current_user, require_owner
from app.models import User
from app.schemas.stock import (
    AliasConfirmIn,
    AliasConfirmOut,
    AliasProposalsOut,
    ReorderOut,
    SaleIn,
    SaleOut,
    StockOut,
)
from app.services import stock as svc
from app.services.audit import record_audit

router = APIRouter(prefix="/stock", tags=["stock"])
reorder_router = APIRouter(prefix="/reorder", tags=["stock"])
alias_router = APIRouter(prefix="/items/aliases", tags=["stock"])


def _fail(db: Session, error: svc.StockError) -> HTTPException:
    db.rollback()
    return HTTPException(error.status_code, detail=error.detail)


@router.get("", response_model=StockOut)
def get_stock(user: User = Depends(current_user), db: Session = Depends(get_db)) -> StockOut:
    """Stock on hand per item with low-stock and expiry flags."""
    today = clock.today()
    return StockOut(today=today, items=svc.stock_list(db, user.shop_id, today))


@router.post("/sales", response_model=SaleOut, status_code=status.HTTP_201_CREATED)
def post_sales(body: SaleIn, user: User = Depends(require_owner), db: Session = Depends(get_db)) -> SaleOut:
    """Reduce stock by quick taps (``lines``) and/or a ``csv`` text with ``item,qty`` rows. If any item
    would go below zero the answer is ``422`` with ``detail.shortages`` (``available`` per item) and
    nothing is saved."""
    try:
        wanted: dict[int, Decimal] = {}
        for line in body.lines:
            wanted[line.item_id] = wanted.get(line.item_id, Decimal("0")) + line.qty
        if body.csv and body.csv.strip():
            for item_id, qty in svc.parse_sales_csv(db, user.shop_id, body.csv).items():
                wanted[item_id] = wanted.get(item_id, Decimal("0")) + qty
        moves = svc.record_sales(db, user.shop_id, wanted)
    except svc.StockError as error:
        raise _fail(db, error) from error
    record_audit(
        db,
        user,
        "stock.sale",
        "stock_move",
        None,
        {"items": [{"item_id": m["item_id"], "qty": str(m["sold"])} for m in moves]},
    )
    out = SaleOut(moves=moves)
    db.commit()
    return out


@reorder_router.get("", response_model=ReorderOut)
def get_reorder(user: User = Depends(current_user), db: Session = Depends(get_db)) -> ReorderOut:
    """Low-stock items grouped by supplier, each group with a ready message and ``wa.me`` link."""
    return ReorderOut(groups=svc.reorder_groups(db, user.shop_id))


@alias_router.get("/proposals", response_model=AliasProposalsOut)
def get_alias_proposals(user: User = Depends(current_user), db: Session = Depends(get_db)) -> AliasProposalsOut:
    """Bill line names that look like an existing item, to confirm once."""
    return AliasProposalsOut(proposals=svc.alias_proposals(db, user.shop_id))


@alias_router.post("/confirm", response_model=AliasConfirmOut)
def confirm_alias(
    body: AliasConfirmIn, user: User = Depends(require_owner), db: Session = Depends(get_db)
) -> AliasConfirmOut:
    """Remember ``name`` as another spelling of ``item_id``. Later bills with that spelling use the item."""
    try:
        key, linked = svc.confirm_alias(db, user.shop_id, body.name, body.item_id)
    except svc.StockError as error:
        raise _fail(db, error) from error
    record_audit(
        db, user, "item.alias_confirm", "item", body.item_id, {"name": body.name, "alias_norm": key, "lines_linked": linked}
    )
    out = AliasConfirmOut(item_id=body.item_id, alias_norm=key, lines_linked=linked)
    db.commit()
    return out
