"""Suppliers and customers of the signed-in shop.

Reads are open to every signed-in user. Writes need the owner role. Every query goes
through ``PartyRepository``, which filters on the user's ``shop_id``.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import current_user, require_owner
from app.models import User
from app.repositories.parties import PartyRepository
from app.schemas.party import PartyCreate, PartyOut, PartyUpdate
from app.services.audit import record_audit

router = APIRouter(prefix="/parties", tags=["parties"])


def party_repository(
    user: User = Depends(current_user), db: Session = Depends(get_db)
) -> PartyRepository:
    return PartyRepository(db, user.shop_id)


@router.get("", response_model=list[PartyOut])
def list_parties(
    kind: Literal["supplier", "customer"] | None = None,
    repo: PartyRepository = Depends(party_repository),
) -> list[PartyOut]:
    return [PartyOut.model_validate(p) for p in repo.list_parties(kind)]


@router.post("", response_model=PartyOut, status_code=status.HTTP_201_CREATED)
def create_party(
    body: PartyCreate,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> PartyOut:
    repo = PartyRepository(db, user.shop_id)
    party = repo.add(**body.model_dump())
    record_audit(
        db, user, "party.create", "party", party.id, {"kind": party.kind, "name": party.name}
    )
    db.commit()
    return PartyOut.model_validate(party)


@router.patch("/{party_id}", response_model=PartyOut)
def update_party(
    party_id: int,
    body: PartyUpdate,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> PartyOut:
    repo = PartyRepository(db, user.shop_id)
    changes = body.changes()
    party = repo.update(party_id, changes)  # RecordNotFound -> 404 for another shop's party
    record_audit(db, user, "party.update", "party", party.id, {"fields": sorted(changes)})
    db.commit()
    return PartyOut.model_validate(party)
