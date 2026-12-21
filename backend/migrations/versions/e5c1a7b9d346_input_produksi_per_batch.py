"""input produksi per batch: pemakaian bahan aktual dan barang jadi karantina

Catatan produksi (production_records) mengikat ke batch produksi, ke dokumen
Pemakaian Barang yang memotong stok Area Produksi, dan ke nilai barang jadi
yang masuk karantina. Rincian teoritis/aktual/waste per bahan BOM disimpan di
production_record_materials.

Revision ID: e5c1a7b9d346
Revises: d9f3b5e7a204
Create Date: 2026-12-21
"""
import sqlalchemy as sa
from alembic import op

revision = 'e5c1a7b9d346'
down_revision = 'd9f3b5e7a204'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('production_records') as t:
        t.add_column(sa.Column('production_batch_id', sa.Integer(), nullable=True))
        t.add_column(sa.Column('shift_production_id', sa.Integer(), nullable=True))
        t.add_column(sa.Column('material_usage_id', sa.Integer(), nullable=True))
        t.add_column(sa.Column('nilai_barang_jadi', sa.Numeric(18, 2), nullable=True))
        t.add_column(sa.Column('status', sa.String(20), nullable=False, server_default='posted'))
        t.create_foreign_key('fk_prodrec_batch', 'production_batches', ['production_batch_id'], ['id'])
        t.create_foreign_key('fk_prodrec_usage', 'material_usages', ['material_usage_id'], ['id'])
        t.create_index('ix_production_records_production_batch_id', ['production_batch_id'])
    op.create_table(
        'production_record_materials',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('production_record_id', sa.Integer(), sa.ForeignKey('production_records.id', ondelete='CASCADE'),
                  nullable=False, index=True),
        sa.Column('material_id', sa.Integer(), sa.ForeignKey('materials.id'), nullable=True),
        sa.Column('product_id', sa.Integer(), sa.ForeignKey('products.id'), nullable=True),
        sa.Column('nama', sa.String(255), nullable=False),
        sa.Column('uom', sa.String(20), nullable=True),
        sa.Column('per_pack', sa.Numeric(20, 10), nullable=False, server_default='0'),
        sa.Column('teoritis', sa.Numeric(18, 4), nullable=False, server_default='0'),
        sa.Column('aktual', sa.Numeric(18, 4), nullable=False, server_default='0'),
        sa.Column('waste', sa.Numeric(18, 4), nullable=False, server_default='0'),
        sa.Column('biaya', sa.Numeric(18, 2), nullable=False, server_default='0'),
    )


def downgrade():
    op.drop_table('production_record_materials')
    with op.batch_alter_table('production_records') as t:
        t.drop_index('ix_production_records_production_batch_id')
        t.drop_constraint('fk_prodrec_usage', type_='foreignkey')
        t.drop_constraint('fk_prodrec_batch', type_='foreignkey')
        for c in ('status', 'nilai_barang_jadi', 'material_usage_id', 'shift_production_id', 'production_batch_id'):
            t.drop_column(c)
