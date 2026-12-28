"""Add the extra demo data used by assets/WALKTHROUGH_SCRIPT.md.

Run after ``python -m seeds.seed``::

    docker compose exec backend python -m seeds.prepare_walkthrough --phone 98XXXXXXXX

It gives Om Sai Provisions a phone number (so the WhatsApp buttons appear), adds one
customer with an old udhaar sale, and sets a reorder level for Moong Dal.
Safe to run more than once.
"""

from __future__ import annotations

import argparse
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import clock
from app.db import get_sessionmaker
from app.models import CreditSale, Item, Party, Shop
from seeds.seed import SHOP_GSTIN, SUPPLIER_GSTIN

CUSTOMER_NAME = "Ramesh Yadav"


def prepare(session: Session, phone: str) -> None:
    shop = session.scalars(select(Shop).where(Shop.gstin == SHOP_GSTIN)).first()
    if shop is None:
        raise SystemExit("Demo shop not found. Run python -m seeds.seed first.")

    supplier = session.scalars(
        select(Party).where(
            Party.shop_id == shop.id, Party.kind == "supplier", Party.gstin == SUPPLIER_GSTIN
        )
    ).first()
    if supplier is None:
        raise SystemExit("Demo supplier not found. Run python -m seeds.seed first.")
    supplier.phone = phone

    customer = session.scalars(
        select(Party).where(
            Party.shop_id == shop.id, Party.kind == "customer", Party.name == CUSTOMER_NAME
        )
    ).first()
    if customer is None:
        customer = Party(
            shop_id=shop.id, kind="customer", name=CUSTOMER_NAME, phone=phone, language="hi"
        )
        session.add(customer)
        session.flush()
        session.add(
            CreditSale(
                shop_id=shop.id,
                party_id=customer.id,
                amount=Decimal("1200.00"),
                paid_amount=Decimal("0.00"),
                sold_on=clock.today() - timedelta(days=40),
            )
        )
    customer.phone = phone

    item = session.scalars(
        select(Item).where(Item.shop_id == shop.id, func.lower(Item.name) == "moong dal")
    ).first()
    if item is None:
        item = Item(shop_id=shop.id, name="Moong Dal", unit="kg")
        session.add(item)
    item.reorder_level = Decimal("8")
    item.preferred_party_id = supplier.id
    session.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phone", required=True, help="Your own WhatsApp number for the demo")
    args = parser.parse_args()
    with get_sessionmaker()() as session:
        prepare(session, args.phone)
        session.commit()
    print("Walkthrough data is ready.")


if __name__ == "__main__":
    main()
