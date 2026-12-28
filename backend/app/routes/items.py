"""Items and price watch (Requirement 18).

* ``GET /items``, ``GET /items/{id}/prices`` and ``GET /price-watch`` are open to every signed-in
  user of the shop. ``PATCH /items/{id}`` needs the owner role.
* Another shop's item is a ``404``.
* Listing prices first adds the ``price_history`` rows that older posted bills lack
  (``backfill_prices``, idempotent), so the seeded bill counts as a previous rate.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import current_user, require_owner
from app.errors import RecordNotFound
from app.models import Item, User
from app.repositories.parties import PartyRepository
from app.schemas.items import ItemOut, ItemUpdate, PriceChangeOut, PricePointOut
from app.services import price_watch as svc
from app.services.audit import record_audit

router = APIRouter(prefix="/items", tags=["items"])
price_watch_router = APIRouter(prefix="/price-watch", tags=["price-watch"])


def _item(db: Session, shop_id: int, item_id: int) -> Item:
    item = db.scalars(select(Item).where(Item.shop_id == shop_id, Item.id == item_id)).first()
    if item is None:
        raise RecordNotFound(f"Item {item_id}")
    return item


@router.get("", response_model=list[ItemOut])
def list_items(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[ItemOut]:
    rows = db.scalars(select(Item).where(Item.shop_id == user.shop_id).order_by(Item.name, Item.id))
    return [ItemOut.model_validate(i) for i in rows]


@router.patch("/{item_id}", response_model=ItemOut)
def update_item(
    item_id: int,
    body: ItemUpdate,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> ItemOut:
    item = _item(db, user.shop_id, item_id)
    changes = body.changes()
    party_id = changes.get("preferred_party_id")
    if party_id is not None and PartyRepository(db, user.shop_id).get(party_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Unknown supplier.")
    for field, value in changes.items():
        setattr(item, field, value)
    record_audit(db, user, "item.update", "item", item.id, {"fields": sorted(changes)})
    db.commit()
    return ItemOut.model_validate(item)


@router.get("/{item_id}/prices", response_model=list[PricePointOut])
def item_prices(
    item_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> list[PricePointOut]:
    """Price history of the item by date (newest first), with the supplier and the bill."""
    _item(db, user.shop_id, item_id)
    if svc.backfill_prices(db, user.shop_id):
        db.commit()
    return svc.item_prices(db, user.shop_id, item_id)


@price_watch_router.get("", response_model=list[PriceChangeOut])
def price_watch(
    user: User = Depends(current_user), db: Session = Depends(get_db)
) -> list[PriceChangeOut]:
    """Items whose latest purchase rate differs from the one before it, newest change first."""
    if svc.backfill_prices(db, user.shop_id):
        db.commit()
    return svc.price_changes(db, user.shop_id)
