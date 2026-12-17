"""nomor dan tanggal faktur pajak di faktur penjualan dan pembelian

Revision ID: a1c6e9f2d835
Revises: f3b8d5a1c724
Create Date: 2026-12-17
"""
from alembic import op
import sqlalchemy as sa

revision = 'a1c6e9f2d835'
down_revision = 'f3b8d5a1c724'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('invoices', sa.Column('tax_invoice_number', sa.String(100), nullable=True))
    op.add_column('invoices', sa.Column('tax_invoice_date', sa.Date(), nullable=True))
    op.create_index('ix_invoices_tax_invoice_number', 'invoices', ['tax_invoice_number'])


def downgrade():
    op.drop_index('ix_invoices_tax_invoice_number', table_name='invoices')
    op.drop_column('invoices', 'tax_invoice_date')
    op.drop_column('invoices', 'tax_invoice_number')
