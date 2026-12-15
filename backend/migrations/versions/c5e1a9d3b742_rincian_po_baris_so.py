"""rincian qty per PO pelanggan di baris Sales Order

Revision ID: c5e1a9d3b742
Revises: a4d8e2f61c37
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = 'c5e1a9d3b742'
down_revision = 'a4d8e2f61c37'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('sales_order_items', sa.Column('po_rincian', sa.JSON(), nullable=True))


def downgrade():
    op.drop_column('sales_order_items', 'po_rincian')
