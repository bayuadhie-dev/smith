"""BOM: premix batch size next to the carton batch size

Revision ID: a7c3e9f1b264
Revises: f2b4d6e8a157
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op

revision = 'a7c3e9f1b264'
down_revision = 'f2b4d6e8a157'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('bill_of_materials') as t:
        t.add_column(sa.Column('premix_batch_size', sa.Numeric(15, 4), nullable=True))
        t.add_column(sa.Column('premix_batch_uom', sa.String(20), nullable=True))


def downgrade():
    with op.batch_alter_table('bill_of_materials') as t:
        t.drop_column('premix_batch_uom')
        t.drop_column('premix_batch_size')
