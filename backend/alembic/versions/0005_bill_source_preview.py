"""Add bills.source and bills.preview_path.

``source`` says how the bill came in: a photo from the camera, or a file uploaded from the
device. ``preview_path`` is the saved picture of page 1 of an uploaded PDF.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0005'
down_revision: Union[str, None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'bills',
        sa.Column('source', sa.String(length=8), nullable=False, server_default='upload'),
    )
    op.add_column('bills', sa.Column('preview_path', sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column('bills', 'preview_path')
    op.drop_column('bills', 'source')
