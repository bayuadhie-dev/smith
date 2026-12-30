"""Sales orders and sales invoices choose how PPN applies: added, included in the price, or none

Revision ID: d1f7b3c5e698
Revises: c9e5a1b3d486
Create Date: 2026-12-30
"""
import sqlalchemy as sa
from alembic import op

revision = 'd1f7b3c5e698'
down_revision = 'c9e5a1b3d486'
branch_labels = None
depends_on = None


def upgrade():
    for tabel in ('sales_orders', 'invoices'):
        with op.batch_alter_table(tabel) as t:
            t.add_column(sa.Column('tax_mode', sa.String(10), nullable=True))


def downgrade():
    for tabel in ('invoices', 'sales_orders'):
        with op.batch_alter_table(tabel) as t:
            t.drop_column('tax_mode')
