"""Alternate BOMs: a product keeps one main BOM and may have several named alternates

Revision ID: b8d4f0a2c375
Revises: a7c3e9f1b264
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op

revision = 'b8d4f0a2c375'
down_revision = 'a7c3e9f1b264'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('bill_of_materials') as t:
        t.add_column(sa.Column('is_alternate', sa.Boolean(), nullable=False, server_default=sa.false()))
        t.add_column(sa.Column('alternate_name', sa.String(100), nullable=True))


def downgrade():
    with op.batch_alter_table('bill_of_materials') as t:
        t.drop_column('alternate_name')
        t.drop_column('is_alternate')
