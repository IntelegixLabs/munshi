"""Bills of one shop, with their lines and check results."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, select

from app.errors import RecordNotFound
from app.models import Bill, BillLine, CheckResult, Party
from app.repositories.base import ShopRepository


class BillRepository(ShopRepository[Bill]):
    model = Bill

    def list_bills(
        self, status: str | None = None, *, limit: int = 50, offset: int = 0
    ) -> Sequence[tuple[Bill, str | None]]:
        """Newest first. Each row is the bill and the name of its supplier (``None`` if unknown)."""
        query = (
            select(Bill, func.coalesce(Party.name, Bill.supplier_name))
            .outerjoin(Party, Party.id == Bill.party_id)
            .where(Bill.shop_id == self.shop_id)
        )
        if status is not None:
            query = query.where(Bill.status == status)
        rows = self.session.execute(query.order_by(Bill.id.desc()).limit(limit).offset(offset))
        return [(bill, name) for bill, name in rows]

    def get_required_for_update(self, bill_id: int) -> Bill:
        """Like ``get_required`` and locks the row, so two requests cannot change one bill at once."""
        bill = self.session.scalars(
            self.select().where(Bill.id == bill_id).with_for_update()
        ).one_or_none()
        if bill is None:
            raise RecordNotFound(f"Bill {bill_id}")
        return bill

    def supplier_name(self, bill: Bill) -> str | None:
        """The linked supplier's name, else the name the reader found on the bill."""
        if bill.party_id is None:
            return bill.supplier_name
        return (
            self.session.scalars(
                select(Party.name).where(Party.id == bill.party_id, Party.shop_id == self.shop_id)
            ).first()
            or bill.supplier_name
        )

    def lines(self, bill_id: int) -> Sequence[BillLine]:
        return self.session.scalars(
            select(BillLine)
            .where(BillLine.bill_id == bill_id, BillLine.shop_id == self.shop_id)
            .order_by(BillLine.id)
        ).all()

    def check_results(self, bill_id: int) -> Sequence[CheckResult]:
        return self.session.scalars(
            select(CheckResult)
            .where(CheckResult.bill_id == bill_id, CheckResult.shop_id == self.shop_id)
            .order_by(CheckResult.id)
        ).all()

    def failed_check_counts(self, bill_ids: Sequence[int]) -> dict[int, int]:
        """Number of failed (not skipped) checks per bill id."""
        if not bill_ids:
            return {}
        rows = self.session.execute(
            select(CheckResult.bill_id, func.count())
            .where(
                CheckResult.shop_id == self.shop_id,
                CheckResult.bill_id.in_(list(bill_ids)),
                CheckResult.passed.is_(False),
                CheckResult.skipped.is_(False),
            )
            .group_by(CheckResult.bill_id)
        )
        return {bill_id: count for bill_id, count in rows}
