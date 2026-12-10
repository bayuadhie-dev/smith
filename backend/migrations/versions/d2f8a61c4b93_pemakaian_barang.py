"""Pemakaian Barang - produksi mencatat bahan yang benar-benar dipakai

Sampai sekarang rantai bahan diringkas jadi satu tombol "Keluarkan" pada
Permintaan Barang: stok dipotong FIFO langsung dari gudang penyimpanan dan
langsung dijurnal sebagai pemakaian. Bahan yang baru diantar sudah terhitung
terpakai, Area Produksi tidak pernah berisi apa pun, dan selisih antara yang
diambil dan yang benar-benar dipakai tidak pernah kelihatan.

Rantainya sekarang (mengikuti Accurate): Permintaan Barang -> Kirim Barang ->
Terima Barang -> Pemakaian Barang. Jurnal Dr BDP / Cr Persediaan pindah ke
dokumen ini.

Revision ID: d2f8a61c4b93
Revises: c91f4a2e77d0
Create Date: 2026-12-10
"""
import sqlalchemy as sa
from alembic import op

revision = 'd2f8a61c4b93'
down_revision = 'c91f4a2e77d0'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'material_usages',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('usage_number', sa.String(length=50), nullable=False, unique=True),
        sa.Column('usage_date', sa.Date(), nullable=False),
        sa.Column('work_order_id', sa.Integer(), sa.ForeignKey('work_orders.id'), nullable=True),
        sa.Column('production_batch_id', sa.Integer(), sa.ForeignKey('production_batches.id'),
                  nullable=True),
        sa.Column('from_location_id', sa.Integer(), sa.ForeignKey('warehouse_locations.id'),
                  nullable=False),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('total_cost', sa.Numeric(18, 2), nullable=False, server_default='0'),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='posted'),
        sa.Column('journal_number', sa.String(length=50), nullable=True),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('cancelled_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(), nullable=True),
        sa.Column('cancel_reason', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False,
                  server_default=sa.text('CURRENT_TIMESTAMP')),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
    )
    op.create_index('ix_material_usages_usage_number', 'material_usages', ['usage_number'])
    op.create_index('ix_material_usages_usage_date', 'material_usages', ['usage_date'])
    op.create_index('ix_material_usages_work_order_id', 'material_usages', ['work_order_id'])
    op.create_index('ix_material_usages_production_batch_id', 'material_usages',
                    ['production_batch_id'])
    op.create_index('ix_material_usages_status', 'material_usages', ['status'])

    op.create_table(
        'material_usage_items',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('usage_id', sa.Integer(),
                  sa.ForeignKey('material_usages.id', ondelete='CASCADE'), nullable=False),
        sa.Column('line_number', sa.Integer(), nullable=False),
        sa.Column('material_id', sa.Integer(), sa.ForeignKey('materials.id'), nullable=True),
        sa.Column('product_id', sa.Integer(), sa.ForeignKey('products.id'), nullable=True),
        sa.Column('material_issue_item_id', sa.Integer(),
                  sa.ForeignKey('material_issue_items.id'), nullable=True),
        sa.Column('item_name', sa.String(length=255), nullable=False),
        sa.Column('batch_number', sa.String(length=100), nullable=True),
        sa.Column('uom', sa.String(length=20), nullable=True),
        sa.Column('quantity', sa.Numeric(18, 4), nullable=False),
        sa.Column('unit_cost', sa.Numeric(18, 4), nullable=False, server_default='0'),
        sa.Column('total_cost', sa.Numeric(18, 2), nullable=False, server_default='0'),
        sa.Column('notes', sa.String(length=255), nullable=True),
    )
    op.create_index('ix_material_usage_items_usage_id', 'material_usage_items', ['usage_id'])


def downgrade():
    op.drop_index('ix_material_usage_items_usage_id', table_name='material_usage_items')
    op.drop_table('material_usage_items')
    for idx in ('ix_material_usages_status', 'ix_material_usages_production_batch_id',
                'ix_material_usages_work_order_id', 'ix_material_usages_usage_date',
                'ix_material_usages_usage_number'):
        op.drop_index(idx, table_name='material_usages')
    op.drop_table('material_usages')
