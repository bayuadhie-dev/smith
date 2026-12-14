"""satuan yang dipilih saat mengisi Permintaan & Pemindahan Barang

Revision ID: a4d8e2f61c37
Revises: f7a3c2e9b154
Create Date: 2026-12-14
"""
from alembic import op
import sqlalchemy as sa

revision = 'a4d8e2f61c37'
down_revision = 'f7a3c2e9b154'
branch_labels = None
depends_on = None

TABEL = ('material_issue_items', 'stock_transfer_lines')


def upgrade():
    for t in TABEL:
        op.add_column(t, sa.Column('entered_qty', sa.Numeric(15, 4), nullable=True))
        op.add_column(t, sa.Column('entered_uom', sa.String(20), nullable=True))


def downgrade():
    for t in TABEL:
        op.drop_column(t, 'entered_uom')
        op.drop_column(t, 'entered_qty')
