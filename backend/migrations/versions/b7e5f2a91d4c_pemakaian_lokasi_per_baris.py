"""Pemakaian Barang: lokasi per baris, chemical boleh dari gudangnya sendiri

Satu dokumen pemakaian dikunci pada SATU area produksi. Itu tidak cocok dengan
cara Fengsheng bekerja: keputusan pemilik 2026-12-11 -

    "Chemical dari gudang chemical. Kain dan bahan kemas dari area produksi
     (krn harusnya ada staging di awal dari area WH ke Prod)"

Jadi satu dokumen perlu mengambil dari DUA tempat sekaligus. Kolom baru ini
menyimpan asal tiap baris; `material_usages.from_location_id` tetap ada sebagai
asal bawaan dokumennya (yang dipakai baris yang tidak menyebut lokasi sendiri),
dan baris lama tetap terbaca karena kosong berarti "ikut dokumennya".

Revision ID: b7e5f2a91d4c
Revises: a4d2e1c7f903
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op

revision = 'b7e5f2a91d4c'
down_revision = 'a4d2e1c7f903'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('material_usage_items',
                  sa.Column('from_location_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_usage_items_location', 'material_usage_items',
                          'warehouse_locations', ['from_location_id'], ['id'])


def downgrade():
    op.drop_constraint('fk_usage_items_location', 'material_usage_items', type_='foreignkey')
    op.drop_column('material_usage_items', 'from_location_id')
