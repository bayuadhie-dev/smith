"""penawaran harga satuan (tanpa qty, komposisi, penanda tangan) dan rekening di kwitansi

Revision ID: e2a7c4f9b613
Revises: d7b3f0c8e521
Create Date: 2026-12-16
"""
from alembic import op
import sqlalchemy as sa

revision = 'e2a7c4f9b613'
down_revision = 'd7b3f0c8e521'
branch_labels = None
depends_on = None

KEPALA = (('attention', 200), ('signer_name', 150), ('signer_title', 150), ('approver_name', 150), ('approver_title', 150))


def upgrade():
    for nama, panjang in KEPALA:
        op.add_column('quotations', sa.Column(nama, sa.String(panjang), nullable=True))
    op.alter_column('quotations', 'valid_until', existing_type=sa.Date(), nullable=True)
    op.add_column('quotation_items', sa.Column('composition', sa.Text(), nullable=True))
    op.alter_column('quotation_items', 'quantity', existing_type=sa.Numeric(15, 2), nullable=True)
    op.alter_column('quotation_items', 'product_id', existing_type=sa.Integer(), nullable=True)
    op.add_column('sales_account_settings', sa.Column('rekening_kwitansi', sa.Text(), nullable=True))


def downgrade():
    op.drop_column('sales_account_settings', 'rekening_kwitansi')
    # Baris harga satuan tidak punya tempat di bentuk lama.
    op.execute('delete from quotation_items where product_id is null')
    op.execute('update quotation_items set quantity = 0 where quantity is null')
    op.execute('update quotations set valid_until = quote_date where valid_until is null')
    op.alter_column('quotation_items', 'product_id', existing_type=sa.Integer(), nullable=False)
    op.alter_column('quotation_items', 'quantity', existing_type=sa.Numeric(15, 2), nullable=False)
    op.drop_column('quotation_items', 'composition')
    op.alter_column('quotations', 'valid_until', existing_type=sa.Date(), nullable=False)
    for nama, _ in reversed(KEPALA):
        op.drop_column('quotations', nama)
