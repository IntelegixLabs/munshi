"""Seed the demo data: Lakshmi Kirana, her owner login, one supplier, GST rates and one paid bill.

Run from the backend container (or ``backend/`` locally) after ``alembic upgrade head``::

    docker compose exec backend python -m seeds.seed

This script inserts data only and never changes the schema (requirement 3.7). Every
row is looked up by a natural key before it is inserted, so a second run finds
everything in place and changes nothing (requirement 3.8):

=================  ==========================================================
Table              Natural key
=================  ==========================================================
``shops``          ``gstin``
``users``          ``username``
``parties``        ``shop_id``, ``kind``, ``gstin``
``gst_rates``      ``category``, ``hsn_prefix``, ``effective_from``
``bills``          ``shop_id``, ``party_id``, ``bill_number_norm``, ``financial_year``
``bill_lines``     ``bill_id``, ``name``
``payments``       ``bill_id``, ``paid_on``
=================  ==========================================================

The main sample bill ``TI/26-27/0555`` is deliberately not seeded, so it can be scanned
(requirement 3.13).

The GST rate rows are demo reference data for the sample bills (all five items on the
main bill are charged 5%). Have an accountant confirm rates before any real use.
"""

from __future__ import annotations

import hashlib
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import ConfigurationError, get_settings
from app.db import get_sessionmaker
from app.models import Bill, BillLine, GstRate, Party, Payment, Shop, User
from app.security import hash_password, verify_password

SHOP_NAME = "Lakshmi Kirana"
SHOP_GSTIN = "36RUCPK1142D2ZQ"

OWNER_USERNAME = "lakshmi"

SUPPLIER_NAME = "Om Sai Provisions"
SUPPLIER_GSTIN = "10QLHFO3278C3ZJ"
SUPPLIER_CREDIT_DAYS = 15

BILL_NUMBER = "TI/26-27/0498"
BILL_FINANCIAL_YEAR = "2026-27"
BILL_DATE = date(2026, 9, 2)
# Paid in full inside the 15-day credit period (due 2026-09-17).
PAYMENT_DATE = date(2026, 9, 15)
PAYMENT_MODE = "upi"

D = Decimal

# (category, HSN prefix, rate in percent, effective from). Pre-packed pulses and flour
# became 5% on 2022-07-18. Sugar and mustard oil have been 5% since GST began.
GST_RATE_ROWS: tuple[tuple[str, str, Decimal, date], ...] = (
    ("Pulses (pre-packed)", "0713", D("5.00"), date(2022, 7, 18)),
    ("Wheat flour (pre-packed)", "1101", D("5.00"), date(2022, 7, 18)),
    ("Mustard oil", "1514", D("5.00"), date(2017, 7, 1)),
    ("Sugar", "1701", D("5.00"), date(2017, 7, 1)),
)


def normalise_bill_number(bill_number: str) -> str:
    """Uppercase, drop spaces, ``-`` and ``/``, and drop leading zeros (requirement 15.7).

    ``TI/26-27/0498`` becomes ``TI26270498``.
    """
    squeezed = "".join(ch for ch in bill_number.upper() if ch not in " -/")
    return squeezed.lstrip("0")


@dataclass
class SeedReport:
    """What one run did: rows created, by table. All zeros on a second run."""

    created: dict[str, int] = field(default_factory=dict)

    def add(self, table: str) -> None:
        self.created[table] = self.created.get(table, 0) + 1

    @property
    def total(self) -> int:
        return sum(self.created.values())


def _seed_shop(session: Session, report: SeedReport) -> Shop:
    shop = session.scalars(select(Shop).where(Shop.gstin == SHOP_GSTIN)).first()
    if shop is None:
        shop = Shop(name=SHOP_NAME, gstin=SHOP_GSTIN, state_code=SHOP_GSTIN[:2])
        session.add(shop)
        session.flush()
        report.add("shops")
    return shop


def _seed_owner(session: Session, shop: Shop, password: str, report: SeedReport) -> User:
    user = session.scalars(select(User).where(User.username == OWNER_USERNAME)).first()
    if user is None:
        user = User(
            shop_id=shop.id,
            username=OWNER_USERNAME,
            password_hash=hash_password(password),
            role="owner",
            language="en",
        )
        session.add(user)
        session.flush()
        report.add("users")
    elif not verify_password(user.password_hash, password):
        # SEED_DEMO_PASSWORD changed since the last run. Hashes are salted, so the
        # stored hash is replaced only when the password really differs.
        user.password_hash = hash_password(password)
        session.flush()
    return user


def _seed_supplier(session: Session, shop: Shop, report: SeedReport) -> Party:
    party = session.scalars(
        select(Party).where(
            Party.shop_id == shop.id,
            Party.kind == "supplier",
            Party.gstin == SUPPLIER_GSTIN,
        )
    ).first()
    if party is None:
        party = Party(
            shop_id=shop.id,
            kind="supplier",
            name=SUPPLIER_NAME,
            gstin=SUPPLIER_GSTIN,
            registration="regular",
            msme_class="none",
            activity="trader",
            credit_days=SUPPLIER_CREDIT_DAYS,
            written_agreement=False,
            language="en",
        )
        session.add(party)
        session.flush()
        report.add("parties")
    return party


def _seed_gst_rates(session: Session, report: SeedReport) -> None:
    for category, hsn_prefix, rate, effective_from in GST_RATE_ROWS:
        existing = session.scalars(
            select(GstRate).where(
                GstRate.category == category,
                GstRate.hsn_prefix == hsn_prefix,
                GstRate.effective_from == effective_from,
            )
        ).first()
        if existing is None:
            session.add(
                GstRate(
                    category=category,
                    hsn_prefix=hsn_prefix,
                    rate=rate,
                    effective_from=effective_from,
                )
            )
            report.add("gst_rates")
    session.flush()


def _seed_paid_bill(session: Session, shop: Shop, supplier: Party, report: SeedReport) -> Bill:
    bill_number_norm = normalise_bill_number(BILL_NUMBER)
    bill = session.scalars(
        select(Bill).where(
            Bill.shop_id == shop.id,
            Bill.party_id == supplier.id,
            Bill.bill_number_norm == bill_number_norm,
            Bill.financial_year == BILL_FINANCIAL_YEAR,
        )
    ).first()
    if bill is None:
        bill = Bill(
            shop_id=shop.id,
            party_id=supplier.id,
            bill_type="tax_invoice",
            status="posted",
            # There is no scanned file for the seeded bill. The path is a label, not a
            # location, and the hash is the SHA-256 of that label.
            file_path=f"seed/{BILL_NUMBER.replace('/', '-')}",
            file_hash=hashlib.sha256(f"seed:{BILL_NUMBER}".encode()).hexdigest(),
            bill_number=BILL_NUMBER,
            bill_number_norm=bill_number_norm,
            bill_date=BILL_DATE,
            financial_year=BILL_FINANCIAL_YEAR,
            supplier_gstin=SUPPLIER_GSTIN,
            buyer_gstin=SHOP_GSTIN,
            taxable_value=D("1344.00"),
            cgst=D("0.00"),
            sgst=D("0.00"),
            igst=D("67.20"),
            round_off=D("-0.20"),
            total=D("1411.00"),
            credit_eligible=True,
            # A fixed time, so the row does not depend on when the seed ran.
            posted_at=datetime(2026, 9, 2, 10, 0, 0),
        )
        session.add(bill)
        session.flush()
        report.add("bills")

    line = session.scalars(
        select(BillLine).where(BillLine.bill_id == bill.id, BillLine.name == "Moong Dal")
    ).first()
    if line is None:
        session.add(
            BillLine(
                shop_id=shop.id,
                bill_id=bill.id,
                name="Moong Dal",
                hsn="0713",
                quantity=D("12.000"),
                unit="kg",
                rate=D("112.00"),
                discount=D("0.00"),
                amount=D("1344.00"),
                gst_rate=D("5.00"),
            )
        )
        report.add("bill_lines")

    payment = session.scalars(
        select(Payment).where(Payment.bill_id == bill.id, Payment.paid_on == PAYMENT_DATE)
    ).first()
    if payment is None:
        session.add(
            Payment(
                shop_id=shop.id,
                bill_id=bill.id,
                amount=D("1411.00"),
                paid_on=PAYMENT_DATE,
                mode=PAYMENT_MODE,
            )
        )
        report.add("payments")
    session.flush()
    return bill


def seed(session: Session, demo_password: str) -> SeedReport:
    """Insert whatever demo rows are missing. The caller commits."""
    report = SeedReport()
    shop = _seed_shop(session, report)
    _seed_owner(session, shop, demo_password, report)
    supplier = _seed_supplier(session, shop, report)
    _seed_gst_rates(session, report)
    _seed_paid_bill(session, shop, supplier, report)
    return report


def main() -> int:
    try:
        settings = get_settings()
    except ConfigurationError as exc:
        print(f"Seed failed: {exc}", file=sys.stderr)
        return 1
    if not settings.seed_demo_password:
        print(
            "Seed failed: SEED_DEMO_PASSWORD is not set. Set it in backend/.env.",
            file=sys.stderr,
        )
        return 1

    with get_sessionmaker()() as session:
        try:
            report = seed(session, settings.seed_demo_password)
            session.commit()
        except Exception:
            session.rollback()
            raise

    if report.total == 0:
        print("Demo data is already in place. Nothing changed.")
    else:
        created = ", ".join(f"{table}: {count}" for table, count in report.created.items())
        print(f"Demo data seeded. Rows created: {created}.")
    print(f"Demo login: {OWNER_USERNAME} (password from SEED_DEMO_PASSWORD).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
