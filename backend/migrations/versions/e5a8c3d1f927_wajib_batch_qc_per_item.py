"""Each item says whether its receipts wait for an internal batch number from QC.

Revision ID: e5a8c3d1f927
Revises: b7d3f1a9c642
"""
import sqlalchemy as sa
from alembic import op

revision = 'e5a8c3d1f927'
down_revision = 'b7d3f1a9c642'
branch_labels = None
depends_on = None


def upgrade():
    # Every item keeps waiting, as today; QC or the owner turns it off item by item.
    for t in ('materials', 'products'):
        with op.batch_alter_table(t) as b:
            b.add_column(sa.Column('wajib_batch_qc', sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade():
    for t in ('materials', 'products'):
        with op.batch_alter_table(t) as b:
            b.drop_column('wajib_batch_qc')
