"""bon pembelian barang

Revision ID: 49922f9b8a08
Revises: 21a4bd00210c
Create Date: 2026-12-08 15:05:51.233598

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '49922f9b8a08'
down_revision = '21a4bd00210c'
branch_labels = None
depends_on = None


def upgrade():
    # Bon Pembelian Barang: belanja di luar jalur PO -> Penerimaan -> Faktur
    # (toko, pasar, e-commerce, ambil langsung ke pemasok), dirinci per barang.
    op.create_table(
        'purchase_vouchers',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('number', sa.String(50), nullable=False),
        sa.Column('voucher_date', sa.Date(), nullable=False),
        sa.Column('source_type', sa.String(20), nullable=False, server_default='toko'),
        sa.Column('supplier_id', sa.Integer(), sa.ForeignKey('suppliers.id'), nullable=True),
        sa.Column('source_name', sa.String(200), nullable=False),
        sa.Column('payment_method', sa.String(30), nullable=False, server_default='kas_bank'),
        sa.Column('bank_account_id', sa.Integer(), sa.ForeignKey('accounts.id'), nullable=True),
        sa.Column('credit_account_id', sa.Integer(), sa.ForeignKey('accounts.id'), nullable=True),
        sa.Column('petty_cash_fund_id', sa.Integer(), sa.ForeignKey('petty_cash_funds.id'), nullable=True),
        sa.Column('reference_number', sa.String(100), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('total_amount', sa.Numeric(18, 2), nullable=False, server_default='0'),
        sa.Column('status', sa.String(20), nullable=False, server_default='posted'),
        sa.Column('journal_number', sa.String(50), nullable=True),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('cancelled_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(), nullable=True),
        sa.Column('cancel_reason', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_purchase_vouchers_number', 'purchase_vouchers', ['number'], unique=True)
    op.create_index('ix_purchase_vouchers_voucher_date', 'purchase_vouchers', ['voucher_date'])
    op.create_index('ix_purchase_vouchers_status', 'purchase_vouchers', ['status'])

    op.create_table(
        'purchase_voucher_items',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('voucher_id', sa.Integer(),
                  sa.ForeignKey('purchase_vouchers.id', ondelete='CASCADE'), nullable=False),
        sa.Column('line_number', sa.Integer(), nullable=False),
        sa.Column('product_id', sa.Integer(), sa.ForeignKey('products.id'), nullable=True),
        sa.Column('material_id', sa.Integer(), sa.ForeignKey('materials.id'), nullable=True),
        sa.Column('item_name', sa.String(255), nullable=False),
        sa.Column('quantity', sa.Numeric(15, 3), nullable=False, server_default='1'),
        sa.Column('uom', sa.String(20), nullable=True),
        sa.Column('unit_price', sa.Numeric(18, 2), nullable=False, server_default='0'),
        sa.Column('total_price', sa.Numeric(18, 2), nullable=False, server_default='0'),
        sa.Column('location_id', sa.Integer(), sa.ForeignKey('warehouse_locations.id'), nullable=True),
        sa.Column('account_id', sa.Integer(), sa.ForeignKey('accounts.id'), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
    )
    op.create_index('ix_purchase_voucher_items_voucher_id', 'purchase_voucher_items', ['voucher_id'])


def downgrade():
    op.drop_table('purchase_voucher_items')
    op.drop_table('purchase_vouchers')
