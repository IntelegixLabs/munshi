"""Parties (suppliers and customers) of one shop."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.models import Party
from app.repositories.base import ShopRepository


class PartyRepository(ShopRepository[Party]):
    model = Party

    def list_parties(self, kind: str | None = None) -> Sequence[Party]:
        query = self.select()
        if kind is not None:
            query = query.where(Party.kind == kind)
        return self.session.scalars(query.order_by(Party.name, Party.id)).all()

    def update(self, party_id: int, changes: dict[str, Any]) -> Party:
        """Apply ``changes`` to a party of this shop. Raises ``RecordNotFound`` otherwise."""
        party = self.get_required(party_id)
        for field, value in changes.items():
            setattr(party, field, value)
        self.session.flush()
        return party
