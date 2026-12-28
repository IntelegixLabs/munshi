"""Base class for repositories that only see one shop's rows (requirements 4.6, 4.7).

A repository is built with the ``shop_id`` of the authenticated user. Every read adds
``shop_id = :shop_id`` and every new row gets that ``shop_id``. A caller cannot pass a
different shop, and a record from another shop looks the same as a missing one.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar, Generic, TypeVar

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.errors import RecordNotFound

T = TypeVar("T")


class ShopRepository(Generic[T]):
    """Queries and writes for one model, restricted to one shop.

    Subclasses set ``model`` to a mapped class that has a ``shop_id`` column.
    """

    model: ClassVar[type[Any]]

    def __init__(self, session: Session, shop_id: int) -> None:
        self.session = session
        self.shop_id = shop_id

    def select(self) -> Select[Any]:
        """A SELECT of the model that is already limited to this shop."""
        return select(self.model).where(self.model.shop_id == self.shop_id)

    def get(self, record_id: int) -> T | None:
        return self.session.scalars(
            self.select().where(self.model.id == record_id)
        ).one_or_none()

    def get_required(self, record_id: int) -> T:
        """Return the record or raise ``RecordNotFound`` (also for another shop's row)."""
        record = self.get(record_id)
        if record is None:
            raise RecordNotFound(f"{self.model.__name__} {record_id}")
        return record

    def list_all(self) -> Sequence[T]:
        return self.session.scalars(self.select().order_by(self.model.id)).all()

    def add(self, **values: Any) -> T:
        """Create a row in this shop. A ``shop_id`` in ``values`` is not accepted."""
        if "shop_id" in values:
            raise ValueError("shop_id is set by the repository")
        record = self.model(shop_id=self.shop_id, **values)
        self.session.add(record)
        self.session.flush()
        return record
