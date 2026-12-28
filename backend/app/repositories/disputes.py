"""Disputes and deliveries of one shop."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select

from app.models import Delivery, Dispute, Party
from app.repositories.base import ShopRepository


class DisputeRepository(ShopRepository[Dispute]):
    model = Dispute

    def list_disputes(
        self, status: str | None = None, bill_id: int | None = None
    ) -> Sequence[Dispute]:
        """Newest first."""
        query = self.select()
        if status is not None:
            query = query.where(Dispute.status == status)
        if bill_id is not None:
            query = query.where(Dispute.bill_id == bill_id)
        return self.session.scalars(query.order_by(Dispute.id.desc())).all()

    def for_bill(self, bill_id: int) -> Sequence[Dispute]:
        return self.session.scalars(
            self.select().where(Dispute.bill_id == bill_id).order_by(Dispute.id)
        ).all()

    def party(self, party_id: int | None) -> Party | None:
        if party_id is None:
            return None
        return self.session.scalars(
            select(Party).where(Party.id == party_id, Party.shop_id == self.shop_id)
        ).first()

    def deliveries(self, bill_id: int) -> Sequence[Delivery]:
        return self.session.scalars(
            select(Delivery)
            .where(Delivery.bill_id == bill_id, Delivery.shop_id == self.shop_id)
            .order_by(Delivery.id)
        ).all()
