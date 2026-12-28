"""Phase 1 integration tests: migration and seed against a real MySQL 8 server.

Covers requirements 2.8, 3.1 to 3.13 and the schema part of 4.1 (users, audit log).

* The migration runs on an empty database and produces every table, the money and
  quantity types, ``shop_id`` on business tables, the duplicate-bill key and the bill
  indexes, with no rows (3.1 to 3.6).
* The seed runs twice. The schema and the row counts stay the same after the second run
  and the seeded data matches the requirements (3.7 to 3.13).
* Starting the application runs neither the migration nor the seed (2.8).

Each test class works in its own throwaway database. The tests skip when MySQL cannot be
reached (see ``mysql_support``).
"""

from __future__ import annotations

import ast
import importlib
import sys
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.dialects import mysql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import config, db
from app.models import Bill, BillLine, GstRate, Party, Payment, Shop, User
from app.security import verify_password
from mysql_support import (
    MysqlServer,
    TempDatabase,
    find_server,
    head_revision,
    row_counts,
    schema_signature,
    temp_database,
    upgrade_to_head,
    user_tables,
)
from seeds import seed as seed_module

DEMO_PASSWORD = "Demo-pass-for-tests-1"

EXPECTED_TABLES = {
    "shops", "users", "parties", "bills", "bill_lines", "check_results", "audit_log",
    "model_calls", "gst_rates", "items", "item_aliases", "stock_moves", "price_history",
    "deliveries", "disputes", "dispute_links", "gstr2b_uploads", "gstr2b_entries",
    "matches", "payments", "credit_sales", "actions",
}  # fmt: skip

# Tables that hold no shop's data: the shop itself and the shared GST rate table.
NOT_BUSINESS_TABLES = {"shops", "gst_rates"}

MONEY = (14, 2)
QUANTITY = (12, 3)
PERCENT = (5, 2)

EXPECTED_DECIMALS: dict[str, dict[str, tuple[int, int]]] = {
    "bills": {
        **{c: MONEY for c in (
            "taxable_value", "cgst", "sgst", "igst", "round_off", "total",
            "bill_discount", "other_charges",
        )},  # fmt: skip
    },
    "bill_lines": {
        "quantity": QUANTITY, "rate": MONEY, "discount": MONEY, "amount": MONEY,
        "mrp": MONEY, "gst_rate": PERCENT,
    },  # fmt: skip
    "payments": {"amount": MONEY},
    "credit_sales": {"amount": MONEY, "paid_amount": MONEY},
    "items": {"mrp": MONEY, "selling_price": MONEY, "reorder_level": QUANTITY},
    "stock_moves": {"qty": QUANTITY},
    "price_history": {"rate": MONEY},
    "deliveries": {"billed_qty": QUANTITY, "received_qty": QUANTITY, "damaged_qty": QUANTITY},
    "disputes": {"amount": MONEY, "settled_amount": MONEY},
    "actions": {"amount": MONEY},
    "gstr2b_entries": {c: MONEY for c in ("taxable_value", "igst", "cgst", "sgst", "total")},
    "gst_rates": {"rate": PERCENT},
}


@pytest.fixture(scope="module")
def empty_migrated(server: MysqlServer) -> Iterator[TempDatabase]:
    """A database that has had ``alembic upgrade head`` and nothing else."""
    with temp_database(server) as database:
        upgrade_to_head(database.engine)
        yield database


# --- Migration (3.1 to 3.6) --------------------------------------------------------------


class TestMigration:
    def test_creates_every_table_and_records_the_head_revision(
        self, empty_migrated: TempDatabase
    ) -> None:
        assert set(user_tables(empty_migrated.engine)) == EXPECTED_TABLES  # 3.2
        with empty_migrated.engine.connect() as connection:
            version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == head_revision()

    def test_migration_inserts_no_rows_at_all(self, empty_migrated: TempDatabase) -> None:
        counts = row_counts(empty_migrated.engine)  # 3.6, and gst_rates is defined but empty
        assert set(counts) == EXPECTED_TABLES
        assert {table: n for table, n in counts.items() if n} == {}

    def test_money_and_quantity_columns_have_the_required_decimal_types(
        self, empty_migrated: TempDatabase
    ) -> None:
        inspector = inspect(empty_migrated.engine)
        for table, expected in EXPECTED_DECIMALS.items():  # 3.1
            columns = {c["name"]: c["type"] for c in inspector.get_columns(table)}
            for name, (precision, scale) in expected.items():
                column_type = columns[name]
                assert isinstance(column_type, mysql.DECIMAL), f"{table}.{name} is {column_type!r}"
                assert (column_type.precision, column_type.scale) == (precision, scale), (
                    f"{table}.{name}"
                )

    def test_no_table_stores_numbers_as_floating_point_or_with_other_precisions(
        self, empty_migrated: TempDatabase
    ) -> None:
        inspector = inspect(empty_migrated.engine)
        allowed = {MONEY, QUANTITY, PERCENT}
        for table in EXPECTED_TABLES:
            for column in inspector.get_columns(table):
                column_type = column["type"]
                assert not isinstance(column_type, (mysql.FLOAT, mysql.DOUBLE, mysql.REAL)), (
                    f"{table}.{column['name']} is floating point"
                )
                if isinstance(column_type, mysql.DECIMAL):
                    assert (column_type.precision, column_type.scale) in allowed, (
                        f"{table}.{column['name']}"
                    )

    def test_every_business_table_has_an_indexed_shop_id(
        self, empty_migrated: TempDatabase
    ) -> None:
        inspector = inspect(empty_migrated.engine)
        for table in sorted(EXPECTED_TABLES - NOT_BUSINESS_TABLES):  # 3.3
            columns = {c["name"]: c for c in inspector.get_columns(table)}
            assert "shop_id" in columns, table
            assert columns["shop_id"]["nullable"] is False, table
            foreign_keys = [
                fk
                for fk in inspector.get_foreign_keys(table)
                if fk["constrained_columns"] == ["shop_id"]
            ]
            assert [fk["referred_table"] for fk in foreign_keys] == ["shops"], table
            assert any(
                index["column_names"][:1] == ["shop_id"] for index in inspector.get_indexes(table)
            ), f"{table} has no index that starts with shop_id"

    def test_bills_have_a_unique_duplicate_bill_key(self, empty_migrated: TempDatabase) -> None:
        inspector = inspect(empty_migrated.engine)
        unique_column_sets = [set(u["column_names"]) for u in inspector.get_unique_constraints("bills")]
        unique_column_sets += [
            set(i["column_names"]) for i in inspector.get_indexes("bills") if i.get("unique")
        ]
        wanted = {"shop_id", "party_id", "bill_number_norm", "financial_year", "dup_key"}  # 3.4
        assert wanted in unique_column_sets
        with empty_migrated.engine.connect() as connection:
            extra = connection.execute(
                text(
                    "SELECT EXTRA FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() "
                    "AND TABLE_NAME = 'bills' AND COLUMN_NAME = 'dup_key'"
                )
            ).scalar_one()
        assert "GENERATED" in str(extra).upper()

    def test_bills_are_indexed_by_shop_date_and_status(self, empty_migrated: TempDatabase) -> None:
        indexes = [i["column_names"] for i in inspect(empty_migrated.engine).get_indexes("bills")]
        assert ["shop_id"] in indexes  # 3.5
        assert ["shop_id", "bill_date"] in indexes
        assert ["shop_id", "status"] in indexes

    def test_the_duplicate_bill_key_rejects_a_second_live_bill_but_not_a_rejected_one(
        self, empty_migrated: TempDatabase
    ) -> None:
        """The key is enforced by MySQL, not only declared (requirement 3.4)."""
        with empty_migrated.engine.connect() as connection:
            outer = connection.begin()  # rolled back at the end, so the database stays empty
            try:
                session = Session(bind=connection, join_transaction_mode="create_savepoint")
                shop = Shop(name="Test shop")
                session.add(shop)
                session.flush()
                supplier = Party(shop_id=shop.id, kind="supplier", name="Supplier A")
                other_supplier = Party(shop_id=shop.id, kind="supplier", name="Supplier B")
                session.add_all([supplier, other_supplier])
                session.flush()

                def bill(party: Party, number: str, year: str, status: str) -> Bill:
                    return Bill(
                        shop_id=shop.id,
                        party_id=party.id,
                        status=status,
                        file_path=f"x/{number}/{year}/{status}",
                        file_hash="0" * 64,
                        bill_number_norm=number,
                        financial_year=year,
                    )

                session.add(bill(supplier, "AB1", "2026-27", "posted"))
                session.flush()

                with pytest.raises(IntegrityError), session.begin_nested():
                    session.add(bill(supplier, "AB1", "2026-27", "needs_review"))
                    session.flush()

                # A different number, year or supplier is a different bill.
                session.add_all(
                    [
                        bill(supplier, "AB2", "2026-27", "posted"),
                        bill(supplier, "AB1", "2027-28", "posted"),
                        bill(other_supplier, "AB1", "2026-27", "posted"),
                    ]
                )
                session.flush()

                # A rejected bill does not block a new upload of the same bill, and
                # several rejected copies can exist.
                session.add_all(
                    [
                        bill(supplier, "AB1", "2026-27", "rejected"),
                        bill(supplier, "AB1", "2026-27", "rejected"),
                    ]
                )
                session.flush()
                total = session.scalar(select(func.count()).select_from(Bill))
                assert total == 6
            finally:
                outer.rollback()
        assert row_counts(empty_migrated.engine)["bills"] == 0


# --- Seed (3.7 to 3.13) ------------------------------------------------------------------


class SeedRuns:
    """What the module fixture recorded: the database after migration and each seed run."""

    def __init__(self, database: TempDatabase) -> None:
        self.database = database
        self.schema_before = schema_signature(database.engine)
        self.counts_before = row_counts(database.engine)

        self.first_report = self._run_seed()
        self.schema_after_first = schema_signature(database.engine)
        self.counts_after_first = row_counts(database.engine)
        self.state_after_first = self._demo_rows()

        self.second_report = self._run_seed()
        self.schema_after_second = schema_signature(database.engine)
        self.counts_after_second = row_counts(database.engine)
        self.state_after_second = self._demo_rows()

    def _run_seed(self) -> seed_module.SeedReport:
        with Session(self.database.engine, expire_on_commit=False) as session:
            report = seed_module.seed(session, DEMO_PASSWORD)
            session.commit()
        return report

    def _demo_rows(self) -> dict[str, list[tuple]]:
        """Every column of every demo row, except the salted password hash."""
        rows: dict[str, list[tuple]] = {}
        with self.database.engine.connect() as connection:
            for table in user_tables(self.database.engine):
                columns = [
                    c["name"]
                    for c in inspect(self.database.engine).get_columns(table)
                    if c["name"] != "password_hash"
                ]
                query = text(f"SELECT {', '.join(f'`{c}`' for c in columns)} FROM `{table}` ORDER BY 1")
                rows[table] = [tuple(row) for row in connection.execute(query)]
        return rows


@pytest.fixture(scope="module")
def seed_runs(server: MysqlServer) -> Iterator[SeedRuns]:
    with temp_database(server) as database:
        upgrade_to_head(database.engine)
        yield SeedRuns(database)


class TestSeed:
    def test_the_seed_changes_data_only_and_never_the_schema(self, seed_runs: SeedRuns) -> None:
        assert seed_runs.schema_after_first == seed_runs.schema_before  # 3.7
        assert set(seed_runs.schema_before) == EXPECTED_TABLES | {"alembic_version"}

    def test_the_database_is_empty_before_the_seed_and_filled_after_it(
        self, seed_runs: SeedRuns
    ) -> None:
        assert sum(seed_runs.counts_before.values()) == 0
        expected = {
            "shops": 1, "users": 1, "parties": 1, "bills": 1, "bill_lines": 1, "payments": 1,
            "gst_rates": len(seed_module.GST_RATE_ROWS),
        }  # fmt: skip
        assert {t: n for t, n in seed_runs.counts_after_first.items() if n} == expected
        assert seed_runs.first_report.total == sum(expected.values())

    def test_a_second_run_keeps_the_schema_the_row_counts_and_every_row(
        self, seed_runs: SeedRuns
    ) -> None:
        assert seed_runs.second_report.total == 0  # 3.8
        assert seed_runs.counts_after_second == seed_runs.counts_after_first
        assert seed_runs.schema_after_second == seed_runs.schema_after_first
        assert seed_runs.state_after_second == seed_runs.state_after_first

    def test_creates_the_shop_and_the_owner_login(self, seed_runs: SeedRuns) -> None:
        with Session(seed_runs.database.engine) as session:
            shop = session.scalars(select(Shop)).one()
            assert (shop.name, shop.gstin, shop.state_code) == (
                "Lakshmi Kirana", "36RUCPK1142D2ZQ", "36",
            )  # 3.9
            owner = session.scalars(select(User)).one()
            assert (owner.username, owner.role, owner.shop_id) == ("lakshmi", "owner", shop.id)
            assert owner.password_hash != DEMO_PASSWORD  # 3.10
            assert verify_password(owner.password_hash, DEMO_PASSWORD)
            assert not verify_password(owner.password_hash, DEMO_PASSWORD + "x")

    def test_creates_the_supplier(self, seed_runs: SeedRuns) -> None:
        with Session(seed_runs.database.engine) as session:
            supplier = session.scalars(select(Party)).one()
            assert supplier.kind == "supplier"  # 3.11
            assert supplier.name == "Om Sai Provisions"
            assert supplier.gstin == "10QLHFO3278C3ZJ"
            assert supplier.activity == "trader"
            assert supplier.credit_days == 15

    def test_creates_the_paid_bill_0498_with_its_line_and_payment(self, seed_runs: SeedRuns) -> None:
        with Session(seed_runs.database.engine) as session:  # 3.12
            bill = session.scalars(select(Bill)).one()
            assert bill.bill_number == "TI/26-27/0498"
            assert bill.bill_number_norm == "TI26270498"
            assert bill.bill_date == date(2026, 9, 2)
            assert bill.financial_year == "2026-27"
            assert bill.status == "posted"
            assert bill.taxable_value == Decimal("1344.00")
            assert bill.igst == Decimal("67.20")
            assert (bill.cgst, bill.sgst) == (Decimal("0.00"), Decimal("0.00"))
            assert bill.round_off == Decimal("-0.20")
            assert bill.total == Decimal("1411.00")
            assert bill.taxable_value + bill.igst + bill.round_off == bill.total

            supplier = session.scalars(select(Party)).one()
            assert bill.party_id == supplier.id

            line = session.scalars(select(BillLine)).one()
            assert line.bill_id == bill.id
            assert line.name == "Moong Dal"
            assert line.quantity == Decimal("12.000")
            assert line.unit == "kg"
            assert line.rate == Decimal("112.00")
            assert line.quantity * line.rate == bill.taxable_value

            payment = session.scalars(select(Payment)).one()
            assert payment.bill_id == bill.id
            assert payment.amount == bill.total  # the bill is paid in full

    def test_does_not_seed_bill_0555(self, seed_runs: SeedRuns) -> None:
        with Session(seed_runs.database.engine) as session:  # 3.13
            numbers = session.scalars(select(Bill.bill_number_norm)).all()
            assert "TI26270555" not in numbers
            assert numbers == ["TI26270498"]
            assert session.scalar(
                select(func.count()).select_from(Bill).where(Bill.bill_number.like("%0555%"))
            ) == 0

    def test_seeds_the_gst_rate_rows_once_each(self, seed_runs: SeedRuns) -> None:
        with Session(seed_runs.database.engine) as session:
            rows = session.scalars(select(GstRate)).all()
            assert len(rows) == len(seed_module.GST_RATE_ROWS)
            keys = {(r.category, r.hsn_prefix, r.effective_from) for r in rows}
            assert len(keys) == len(rows)
            assert all(r.rate == Decimal("5.00") for r in rows)

    def test_a_changed_demo_password_updates_the_login_without_adding_rows(
        self, seed_runs: SeedRuns
    ) -> None:
        new_password = DEMO_PASSWORD + "-changed"
        with Session(seed_runs.database.engine, expire_on_commit=False) as session:
            report = seed_module.seed(session, new_password)
            session.commit()
        try:
            assert report.total == 0
            with Session(seed_runs.database.engine) as session:
                owner = session.scalars(select(User)).one()
                assert verify_password(owner.password_hash, new_password)
        finally:
            with Session(seed_runs.database.engine) as session:
                seed_module.seed(session, DEMO_PASSWORD)
                session.commit()


# --- Startup runs no migration or seed (2.8) ---------------------------------------------


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def test_application_code_never_imports_the_migration_or_seed_tools() -> None:
    app_dir = Path(__file__).resolve().parents[1] / "app"
    offenders = {
        str(path.relative_to(app_dir)): sorted(
            name for name in _imports(path) if name.split(".")[0] in {"alembic", "seeds"}
        )
        for path in app_dir.rglob("*.py")
    }
    assert {file: names for file, names in offenders.items() if names} == {}


def test_starting_the_app_on_an_empty_database_creates_no_tables_and_no_rows(
    server: MysqlServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no tables at all, the app starts, reports the database as reachable and adds nothing."""
    with temp_database(server) as database:
        settings = database.settings
        for name, value in {
            "MYSQL_HOST": settings.mysql_host,
            "MYSQL_PORT": str(settings.mysql_port),
            "MYSQL_DATABASE": settings.mysql_database,
            "MYSQL_USER": settings.mysql_user,
            "MYSQL_PASSWORD": settings.mysql_password,
        }.items():
            monkeypatch.setenv(name, value)
        config.get_settings.cache_clear()
        db.get_engine.cache_clear()
        db.get_sessionmaker.cache_clear()
        sys.modules.pop("app.main", None)
        try:
            main = importlib.import_module("app.main")
            with TestClient(main.app, raise_server_exceptions=False) as client:
                health = client.get("/api/v1/health")
                assert health.status_code == 200
                assert health.json() == {"status": "ok", "database": True}
                # A request that needs a table fails, because nothing created it.
                login = client.post(
                    "/api/v1/auth/login", json={"username": "lakshmi", "password": "x"}
                )
                assert login.status_code == 500
        finally:
            db.get_engine().dispose()
            config.get_settings.cache_clear()
            db.get_engine.cache_clear()
            db.get_sessionmaker.cache_clear()
            sys.modules.pop("app.main", None)

        check = create_engine(db.database_url(settings))
        try:
            assert inspect(check).get_table_names() == []
        finally:
            check.dispose()
