"""Monthly production plan fed by sales orders and forecast, linked to work orders.

Revision ID: a5c2e7f9b034
Revises: f4b1d6e8a923
"""
import sqlalchemy as sa
from alembic import op

revision = 'a5c2e7f9b034'
down_revision = 'f4b1d6e8a923'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'monthly_plan_items',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('bulan', sa.Date(), nullable=False),
        sa.Column('product_id', sa.Integer(), sa.ForeignKey('products.id'), nullable=False),
        sa.Column('uom', sa.String(20), nullable=False),
        sa.Column('mulai', sa.Date(), nullable=False),
        sa.Column('selesai', sa.Date(), nullable=False),
        sa.Column('catatan', sa.Text(), nullable=True),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.UniqueConstraint('bulan', 'product_id', name='uq_monthly_plan_bulan_product'),
    )
    op.create_index('ix_monthly_plan_items_bulan', 'monthly_plan_items', ['bulan'])
    op.create_table(
        'monthly_plan_sources',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('item_id', sa.Integer(), sa.ForeignKey('monthly_plan_items.id', ondelete='CASCADE'), nullable=False),
        sa.Column('sales_order_id', sa.Integer(), sa.ForeignKey('sales_orders.id'), nullable=True),
        sa.Column('quantity', sa.Numeric(15, 2), nullable=False),
        sa.UniqueConstraint('item_id', 'sales_order_id', name='uq_monthly_plan_source_so'),
    )
    op.create_index('ix_monthly_plan_sources_item_id', 'monthly_plan_sources', ['item_id'])
    op.create_index('ix_monthly_plan_sources_sales_order_id', 'monthly_plan_sources', ['sales_order_id'])
    with op.batch_alter_table('sales_orders') as t:
        t.add_column(sa.Column('untuk_produksi', sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table('work_orders') as t:
        t.add_column(sa.Column('monthly_plan_item_id', sa.Integer(), nullable=True))
        t.create_foreign_key('fk_work_orders_monthly_plan_item', 'monthly_plan_items', ['monthly_plan_item_id'], ['id'])
        t.create_index('ix_work_orders_monthly_plan_item_id', ['monthly_plan_item_id'])


def downgrade():
    with op.batch_alter_table('work_orders') as t:
        t.drop_index('ix_work_orders_monthly_plan_item_id')
        t.drop_constraint('fk_work_orders_monthly_plan_item', type_='foreignkey')
        t.drop_column('monthly_plan_item_id')
    with op.batch_alter_table('sales_orders') as t:
        t.drop_column('untuk_produksi')
    op.drop_table('monthly_plan_sources')
    op.drop_table('monthly_plan_items')
