"""Initial schema: every table, index and constraint, and no rows.

Migrations change the schema only (requirement 3.6). Demo data is inserted by
seeds/seed.py, including the GST rate rows for the empty gst_rates table.

Money is DECIMAL(14,2) and quantity is DECIMAL(12,3). Every business table has an
indexed shop_id. bills.dup_key is a generated column that is NULL for rejected bills,
so the unique key uq_bills_duplicate_bill only applies to bills that are not rejected.

Revision ID: 0001
Revises:
Create Date: 2026-12-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision: str = '0001'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('gst_rates',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('category', sa.String(length=100), nullable=False),
    sa.Column('hsn_prefix', sa.String(length=16), nullable=True),
    sa.Column('rate', sa.Numeric(precision=5, scale=2), nullable=False),
    sa.Column('effective_from', sa.Date(), nullable=False),
    sa.Column('effective_to', sa.Date(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_gst_rates'))
    )
    op.create_index('ix_gst_rates_hsn_prefix_effective_from', 'gst_rates', ['hsn_prefix', 'effective_from'], unique=False)
    op.create_table('shops',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('gstin', sa.String(length=15), nullable=True),
    sa.Column('state_code', sa.String(length=2), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_shops'))
    )
    op.create_table('actions',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('type', sa.String(length=24), nullable=False),
    sa.Column('source_key', sa.String(length=128), nullable=False),
    sa.Column('money_key', sa.String(length=128), nullable=True),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('due_date', sa.Date(), nullable=True),
    sa.Column('status', sa.String(length=10), server_default='open', nullable=False),
    sa.Column('reason_key', sa.String(length=64), nullable=False),
    sa.Column('params_json', sa.JSON(), nullable=True),
    sa.CheckConstraint("status IN ('open', 'done', 'dismissed')", name='ck_actions_status'),
    sa.CheckConstraint("type IN ('pay_overdue', 'credit_at_risk', 'open_dispute', 'price_rise', 'collect_udhaar', 'low_stock', 'review_bill')", name='ck_actions_type'),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_actions_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_actions')),
    sa.UniqueConstraint('shop_id', 'source_key', name='uq_actions_shop_id_source_key')
    )
    op.create_index(op.f('ix_actions_shop_id'), 'actions', ['shop_id'], unique=False)
    op.create_table('gstr2b_uploads',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('period', sa.String(length=7), nullable=False),
    sa.Column('source', sa.String(length=4), nullable=False),
    sa.Column('file_hash', sa.String(length=64), nullable=False),
    sa.Column('uploaded_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.CheckConstraint("source IN ('json', 'csv')", name='ck_gstr2b_uploads_source'),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_gstr2b_uploads_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_gstr2b_uploads'))
    )
    op.create_index(op.f('ix_gstr2b_uploads_shop_id'), 'gstr2b_uploads', ['shop_id'], unique=False)
    op.create_table('parties',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('gstin', sa.String(length=15), nullable=True),
    sa.Column('phone', sa.String(length=20), nullable=True),
    sa.Column('registration', sa.String(length=16), server_default='regular', nullable=False),
    sa.Column('msme_class', sa.String(length=8), server_default='none', nullable=False),
    sa.Column('activity', sa.String(length=16), server_default='trader', nullable=False),
    sa.Column('credit_days', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('written_agreement', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('agreed_days', sa.Integer(), nullable=True),
    sa.Column('language', sa.String(length=2), server_default='en', nullable=False),
    sa.CheckConstraint("activity IN ('trader', 'manufacturer', 'service')", name='ck_parties_activity'),
    sa.CheckConstraint("kind IN ('supplier', 'customer')", name='ck_parties_kind'),
    sa.CheckConstraint("language IN ('en', 'hi')", name='ck_parties_language'),
    sa.CheckConstraint("msme_class IN ('none', 'micro', 'small', 'medium')", name='ck_parties_msme_class'),
    sa.CheckConstraint("registration IN ('regular', 'composition', 'unregistered')", name='ck_parties_registration'),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_parties_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_parties'))
    )
    op.create_index(op.f('ix_parties_shop_id'), 'parties', ['shop_id'], unique=False)
    op.create_index('ix_parties_shop_id_gstin', 'parties', ['shop_id', 'gstin'], unique=False)
    op.create_table('users',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('username', sa.String(length=64), nullable=False),
    sa.Column('password_hash', sa.String(length=255), nullable=False),
    sa.Column('role', sa.String(length=16), nullable=False),
    sa.Column('language', sa.String(length=2), server_default='en', nullable=False),
    sa.CheckConstraint("language IN ('en', 'hi')", name='ck_users_language'),
    sa.CheckConstraint("role IN ('owner', 'accountant')", name='ck_users_role'),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_users_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('username', name=op.f('uq_users_username'))
    )
    op.create_index(op.f('ix_users_shop_id'), 'users', ['shop_id'], unique=False)
    op.create_table('audit_log',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=True),
    sa.Column('action', sa.String(length=64), nullable=False),
    sa.Column('entity', sa.String(length=64), nullable=False),
    sa.Column('entity_id', sa.BigInteger(), nullable=True),
    sa.Column('detail_json', sa.JSON(), nullable=True),
    sa.Column('at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_audit_log_shop_id_shops')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_audit_log_user_id_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_log'))
    )
    op.create_index(op.f('ix_audit_log_shop_id'), 'audit_log', ['shop_id'], unique=False)
    op.create_table('bills',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('party_id', sa.BigInteger(), nullable=True),
    sa.Column('bill_type', sa.String(length=16), nullable=True),
    sa.Column('status', sa.String(length=16), server_default='processing', nullable=False),
    sa.Column('file_path', sa.String(length=500), nullable=False),
    sa.Column('file_hash', sa.String(length=64), nullable=False),
    sa.Column('reader', sa.String(length=8), nullable=True),
    sa.Column('provider', sa.String(length=32), nullable=True),
    sa.Column('model', sa.String(length=100), nullable=True),
    sa.Column('bill_number', sa.String(length=64), nullable=True),
    sa.Column('bill_number_norm', sa.String(length=64), nullable=True),
    sa.Column('bill_date', sa.Date(), nullable=True),
    sa.Column('financial_year', sa.String(length=7), nullable=True),
    sa.Column('supplier_gstin', sa.String(length=15), nullable=True),
    sa.Column('buyer_gstin', sa.String(length=15), nullable=True),
    sa.Column('taxable_value', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('cgst', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('sgst', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('igst', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('round_off', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('total', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('bill_discount', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('other_charges', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('credit_eligible', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('failure_message', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.Column('posted_at', sa.DateTime(), nullable=True),
    sa.Column('dup_key', sa.SmallInteger(), sa.Computed("IF(status = 'rejected', NULL, 1)", persisted=True), nullable=True),
    sa.CheckConstraint("bill_type IN ('tax_invoice', 'bill_of_supply', 'kacha')", name='ck_bills_bill_type'),
    sa.CheckConstraint("reader IN ('ai', 'ocr', 'replay')", name='ck_bills_reader'),
    sa.CheckConstraint("status IN ('processing', 'needs_review', 'posted', 'rejected', 'failed')", name='ck_bills_status'),
    sa.ForeignKeyConstraint(['party_id'], ['parties.id'], name=op.f('fk_bills_party_id_parties')),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_bills_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_bills')),
    sa.UniqueConstraint('shop_id', 'party_id', 'bill_number_norm', 'financial_year', 'dup_key', name='uq_bills_duplicate_bill')
    )
    op.create_index(op.f('ix_bills_shop_id'), 'bills', ['shop_id'], unique=False)
    op.create_index('ix_bills_shop_id_bill_date', 'bills', ['shop_id', 'bill_date'], unique=False)
    op.create_index('ix_bills_shop_id_file_hash', 'bills', ['shop_id', 'file_hash'], unique=False)
    op.create_index('ix_bills_shop_id_status', 'bills', ['shop_id', 'status'], unique=False)
    op.create_table('credit_sales',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('party_id', sa.BigInteger(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('paid_amount', sa.Numeric(precision=14, scale=2), server_default='0.00', nullable=False),
    sa.Column('sold_on', sa.Date(), nullable=False),
    sa.ForeignKeyConstraint(['party_id'], ['parties.id'], name=op.f('fk_credit_sales_party_id_parties')),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_credit_sales_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_credit_sales'))
    )
    op.create_index(op.f('ix_credit_sales_shop_id'), 'credit_sales', ['shop_id'], unique=False)
    op.create_table('gstr2b_entries',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('upload_id', sa.BigInteger(), nullable=False),
    sa.Column('supplier_gstin', sa.String(length=15), nullable=False),
    sa.Column('bill_number', sa.String(length=64), nullable=False),
    sa.Column('bill_number_norm', sa.String(length=64), nullable=False),
    sa.Column('bill_date', sa.Date(), nullable=False),
    sa.Column('taxable_value', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('igst', sa.Numeric(precision=14, scale=2), server_default='0.00', nullable=False),
    sa.Column('cgst', sa.Numeric(precision=14, scale=2), server_default='0.00', nullable=False),
    sa.Column('sgst', sa.Numeric(precision=14, scale=2), server_default='0.00', nullable=False),
    sa.Column('total', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_gstr2b_entries_shop_id_shops')),
    sa.ForeignKeyConstraint(['upload_id'], ['gstr2b_uploads.id'], name=op.f('fk_gstr2b_entries_upload_id_gstr2b_uploads'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_gstr2b_entries'))
    )
    op.create_index(op.f('ix_gstr2b_entries_shop_id'), 'gstr2b_entries', ['shop_id'], unique=False)
    op.create_index('ix_gstr2b_entries_shop_id_supplier_gstin_bill_number_norm', 'gstr2b_entries', ['shop_id', 'supplier_gstin', 'bill_number_norm'], unique=False)
    op.create_table('items',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('unit', sa.String(length=16), nullable=True),
    sa.Column('mrp', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('selling_price', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('reorder_level', sa.Numeric(precision=12, scale=3), nullable=True),
    sa.Column('preferred_party_id', sa.BigInteger(), nullable=True),
    sa.ForeignKeyConstraint(['preferred_party_id'], ['parties.id'], name=op.f('fk_items_preferred_party_id_parties')),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_items_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_items'))
    )
    op.create_index(op.f('ix_items_shop_id'), 'items', ['shop_id'], unique=False)
    op.create_index('ix_items_shop_id_name', 'items', ['shop_id', 'name'], unique=False)
    op.create_table('bill_lines',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('bill_id', sa.BigInteger(), nullable=False),
    sa.Column('item_id', sa.BigInteger(), nullable=True),
    sa.Column('name', sa.String(length=255), nullable=True),
    sa.Column('hsn', sa.String(length=16), nullable=True),
    sa.Column('quantity', sa.Numeric(precision=12, scale=3), nullable=True),
    sa.Column('unit', sa.String(length=16), nullable=True),
    sa.Column('rate', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('discount', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('gst_rate', sa.Numeric(precision=5, scale=2), nullable=True),
    sa.Column('mrp', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('expiry', sa.Date(), nullable=True),
    sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], name=op.f('fk_bill_lines_bill_id_bills'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['item_id'], ['items.id'], name=op.f('fk_bill_lines_item_id_items')),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_bill_lines_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_bill_lines'))
    )
    op.create_index(op.f('ix_bill_lines_shop_id'), 'bill_lines', ['shop_id'], unique=False)
    op.create_table('check_results',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('bill_id', sa.BigInteger(), nullable=False),
    sa.Column('check', sa.String(length=64), nullable=False),
    sa.Column('passed', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('skipped', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('field', sa.String(length=64), nullable=True),
    sa.Column('reason_en', sa.Text(), nullable=True),
    sa.Column('reason_hi', sa.Text(), nullable=True),
    sa.Column('detail_json', sa.JSON(), nullable=True),
    sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], name=op.f('fk_check_results_bill_id_bills'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_check_results_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_check_results'))
    )
    op.create_index(op.f('ix_check_results_shop_id'), 'check_results', ['shop_id'], unique=False)
    op.create_table('disputes',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('bill_id', sa.BigInteger(), nullable=False),
    sa.Column('party_id', sa.BigInteger(), nullable=True),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('status', sa.String(length=16), server_default='open', nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), server_default='0.00', nullable=False),
    sa.Column('settled_amount', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('debit_note_text', sa.Text(), nullable=True),
    sa.Column('photo_paths', sa.JSON(), nullable=True),
    sa.CheckConstraint("kind IN ('short', 'damage', 'extra', 'missing_invoice')", name='ck_disputes_kind'),
    sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], name=op.f('fk_disputes_bill_id_bills')),
    sa.ForeignKeyConstraint(['party_id'], ['parties.id'], name=op.f('fk_disputes_party_id_parties')),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_disputes_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_disputes'))
    )
    op.create_index(op.f('ix_disputes_shop_id'), 'disputes', ['shop_id'], unique=False)
    op.create_table('item_aliases',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('item_id', sa.BigInteger(), nullable=False),
    sa.Column('alias_norm', sa.String(length=255), nullable=False),
    sa.ForeignKeyConstraint(['item_id'], ['items.id'], name=op.f('fk_item_aliases_item_id_items')),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_item_aliases_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_item_aliases')),
    sa.UniqueConstraint('shop_id', 'item_id', 'alias_norm', name='uq_item_aliases_shop_item_alias')
    )
    op.create_index(op.f('ix_item_aliases_shop_id'), 'item_aliases', ['shop_id'], unique=False)
    op.create_table('matches',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('period', sa.String(length=7), nullable=False),
    sa.Column('bill_id', sa.BigInteger(), nullable=True),
    sa.Column('entry_id', sa.BigInteger(), nullable=True),
    sa.Column('bucket', sa.String(length=16), nullable=False),
    sa.Column('diff_json', sa.JSON(), nullable=True),
    sa.Column('ims_suggestion', sa.String(length=8), nullable=True),
    sa.Column('ims_reason', sa.Text(), nullable=True),
    sa.CheckConstraint("bucket IN ('matched', 'mismatch', 'in_books_only', 'in_2b_only')", name='ck_matches_bucket'),
    sa.CheckConstraint("ims_suggestion IN ('accept', 'pending', 'reject')", name='ck_matches_ims_suggestion'),
    sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], name=op.f('fk_matches_bill_id_bills')),
    sa.ForeignKeyConstraint(['entry_id'], ['gstr2b_entries.id'], name=op.f('fk_matches_entry_id_gstr2b_entries'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_matches_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_matches'))
    )
    op.create_index(op.f('ix_matches_shop_id'), 'matches', ['shop_id'], unique=False)
    op.create_index('ix_matches_shop_id_period', 'matches', ['shop_id', 'period'], unique=False)
    op.create_table('model_calls',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('bill_id', sa.BigInteger(), nullable=True),
    sa.Column('provider', sa.String(length=32), nullable=False),
    sa.Column('model', sa.String(length=100), nullable=False),
    sa.Column('input_hash', sa.String(length=64), nullable=False),
    sa.Column('raw_output', sa.Text().with_variant(mysql.LONGTEXT(), 'mysql'), nullable=True),
    sa.Column('latency_ms', sa.Integer(), nullable=True),
    sa.Column('ok', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], name=op.f('fk_model_calls_bill_id_bills')),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_model_calls_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_model_calls'))
    )
    op.create_index(op.f('ix_model_calls_shop_id'), 'model_calls', ['shop_id'], unique=False)
    op.create_table('payments',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('bill_id', sa.BigInteger(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('paid_on', sa.Date(), nullable=False),
    sa.Column('mode', sa.String(length=32), nullable=True),
    sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], name=op.f('fk_payments_bill_id_bills')),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_payments_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_payments'))
    )
    op.create_index(op.f('ix_payments_shop_id'), 'payments', ['shop_id'], unique=False)
    op.create_table('price_history',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('item_id', sa.BigInteger(), nullable=False),
    sa.Column('party_id', sa.BigInteger(), nullable=True),
    sa.Column('bill_id', sa.BigInteger(), nullable=True),
    sa.Column('rate', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('on_date', sa.Date(), nullable=False),
    sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], name=op.f('fk_price_history_bill_id_bills')),
    sa.ForeignKeyConstraint(['item_id'], ['items.id'], name=op.f('fk_price_history_item_id_items')),
    sa.ForeignKeyConstraint(['party_id'], ['parties.id'], name=op.f('fk_price_history_party_id_parties')),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_price_history_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_price_history'))
    )
    op.create_index(op.f('ix_price_history_shop_id'), 'price_history', ['shop_id'], unique=False)
    op.create_index('ix_price_history_shop_id_item_id_on_date', 'price_history', ['shop_id', 'item_id', 'on_date'], unique=False)
    op.create_table('stock_moves',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('item_id', sa.BigInteger(), nullable=False),
    sa.Column('qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('bill_id', sa.BigInteger(), nullable=True),
    sa.Column('expiry', sa.Date(), nullable=True),
    sa.Column('at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.CheckConstraint("kind IN ('receipt', 'sale', 'adjust')", name='ck_stock_moves_kind'),
    sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], name=op.f('fk_stock_moves_bill_id_bills')),
    sa.ForeignKeyConstraint(['item_id'], ['items.id'], name=op.f('fk_stock_moves_item_id_items')),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_stock_moves_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_stock_moves'))
    )
    op.create_index(op.f('ix_stock_moves_shop_id'), 'stock_moves', ['shop_id'], unique=False)
    op.create_index('ix_stock_moves_shop_id_item_id', 'stock_moves', ['shop_id', 'item_id'], unique=False)
    op.create_table('deliveries',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('bill_id', sa.BigInteger(), nullable=False),
    sa.Column('bill_line_id', sa.BigInteger(), nullable=False),
    sa.Column('billed_qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('received_qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('damaged_qty', sa.Numeric(precision=12, scale=3), server_default='0.000', nullable=False),
    sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], name=op.f('fk_deliveries_bill_id_bills')),
    sa.ForeignKeyConstraint(['bill_line_id'], ['bill_lines.id'], name=op.f('fk_deliveries_bill_line_id_bill_lines')),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_deliveries_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_deliveries'))
    )
    op.create_index(op.f('ix_deliveries_shop_id'), 'deliveries', ['shop_id'], unique=False)
    op.create_table('dispute_links',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('shop_id', sa.BigInteger(), nullable=False),
    sa.Column('dispute_id', sa.BigInteger(), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('expires_at', sa.DateTime(), nullable=False),
    sa.Column('revoked_at', sa.DateTime(), nullable=True),
    sa.Column('response_json', sa.JSON(), nullable=True),
    sa.ForeignKeyConstraint(['dispute_id'], ['disputes.id'], name=op.f('fk_dispute_links_dispute_id_disputes')),
    sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('fk_dispute_links_shop_id_shops')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_dispute_links')),
    sa.UniqueConstraint('token_hash', name=op.f('uq_dispute_links_token_hash'))
    )
    op.create_index(op.f('ix_dispute_links_shop_id'), 'dispute_links', ['shop_id'], unique=False)


def downgrade() -> None:
    # Dropping a table drops its indexes. Children are dropped before their parents.
    op.drop_table('dispute_links')
    op.drop_table('deliveries')
    op.drop_table('stock_moves')
    op.drop_table('price_history')
    op.drop_table('payments')
    op.drop_table('model_calls')
    op.drop_table('matches')
    op.drop_table('item_aliases')
    op.drop_table('disputes')
    op.drop_table('check_results')
    op.drop_table('bill_lines')
    op.drop_table('items')
    op.drop_table('gstr2b_entries')
    op.drop_table('credit_sales')
    op.drop_table('bills')
    op.drop_table('audit_log')
    op.drop_table('users')
    op.drop_table('parties')
    op.drop_table('gstr2b_uploads')
    op.drop_table('actions')
    op.drop_table('shops')
    op.drop_table('gst_rates')
