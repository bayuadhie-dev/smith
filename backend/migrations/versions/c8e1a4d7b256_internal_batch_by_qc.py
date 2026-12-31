"""Received lines keep the supplier batch apart from the internal batch given by QC.

Revision ID: c8e1a4d7b256
Revises: a5c2e7f9b034
"""
import sqlalchemy as sa
from alembic import op

revision = 'c8e1a4d7b256'
down_revision = 'a5c2e7f9b034'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('grn_items') as t:
        t.add_column(sa.Column('batch_pemasok', sa.String(100), nullable=True))
        t.add_column(sa.Column('status_batch', sa.String(10), nullable=True))
        t.add_column(sa.Column('batch_oleh', sa.Integer(), nullable=True))
        t.add_column(sa.Column('batch_pada', sa.DateTime(), nullable=True))
        t.create_foreign_key('fk_grn_items_batch_oleh', 'users', ['batch_oleh'], ['id'])
        t.create_index('ix_grn_items_status_batch', ['status_batch'])


def downgrade():
    with op.batch_alter_table('grn_items') as t:
        t.drop_index('ix_grn_items_status_batch')
        t.drop_constraint('fk_grn_items_batch_oleh', type_='foreignkey')
        t.drop_column('batch_pada')
        t.drop_column('batch_oleh')
        t.drop_column('status_batch')
        t.drop_column('batch_pemasok')
