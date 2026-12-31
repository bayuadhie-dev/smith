"""Record every print of a delivery note, with approval for reprints and changes.

Revision ID: f4b1d6e8a923
Revises: e3a9c5d7f812
"""
import sqlalchemy as sa
from alembic import op

revision = 'f4b1d6e8a923'
down_revision = 'e3a9c5d7f812'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'delivery_note_prints',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('shipping_id', sa.Integer(), sa.ForeignKey('shipping_orders.id', ondelete='CASCADE'), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('perubahan', sa.JSON(), nullable=True),
        sa.Column('cetakan_ke', sa.Integer(), nullable=True),
        sa.Column('kertas', sa.String(20), nullable=True),
        sa.Column('alasan', sa.Text(), nullable=True),
        sa.Column('diminta_oleh', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('diminta_pada', sa.DateTime(), nullable=True),
        sa.Column('diputus_oleh', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('diputus_pada', sa.DateTime(), nullable=True),
        sa.Column('catatan', sa.Text(), nullable=True),
        sa.Column('dicetak_oleh', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('dicetak_pada', sa.DateTime(), nullable=True),
    )
    op.create_index('ix_delivery_note_prints_shipping_id', 'delivery_note_prints', ['shipping_id'])


def downgrade():
    op.drop_index('ix_delivery_note_prints_shipping_id', table_name='delivery_note_prints')
    op.drop_table('delivery_note_prints')
