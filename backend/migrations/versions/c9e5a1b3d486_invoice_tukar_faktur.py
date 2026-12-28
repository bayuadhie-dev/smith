"""Sales invoices keep the date the customer received the documents and the customer's goods receipt (BPB)

Revision ID: c9e5a1b3d486
Revises: b8d4f0a2c375
Create Date: 2026-12-28
"""
import sqlalchemy as sa
from alembic import op

revision = 'c9e5a1b3d486'
down_revision = 'b8d4f0a2c375'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('invoices') as t:
        t.add_column(sa.Column('customer_received_date', sa.Date(), nullable=True))
        t.add_column(sa.Column('bpb_number', sa.String(100), nullable=True))
        t.add_column(sa.Column('bpb_date', sa.Date(), nullable=True))


def downgrade():
    with op.batch_alter_table('invoices') as t:
        t.drop_column('bpb_date')
        t.drop_column('bpb_number')
        t.drop_column('customer_received_date')
