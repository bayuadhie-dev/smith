"""pengingat repeat order per pelanggan

Revision ID: f3b8d5a1c724
Revises: e2a7c4f9b613
Create Date: 2026-12-17
"""
from alembic import op
import sqlalchemy as sa

revision = 'f3b8d5a1c724'
down_revision = 'e2a7c4f9b613'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('customers', sa.Column('repeat_every_days', sa.Integer(), nullable=True))
    op.add_column('customers', sa.Column('repeat_last_order_date', sa.Date(), nullable=True))


def downgrade():
    op.drop_column('customers', 'repeat_last_order_date')
    op.drop_column('customers', 'repeat_every_days')
