"""Add bills.supplier_name: the shop or supplier name the reader found on the bill.

A bill gets its supplier record only when it posts, so until then the name read from the bill
had nowhere to live. It is also the default title of a bill.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0004'
down_revision: Union[str, None] = '0003'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('bills', sa.Column('supplier_name', sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column('bills', 'supplier_name')
