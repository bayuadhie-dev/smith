"""Permintaan Barang menyebut gudangnya sendiri

Di Accurate, Permintaan Barang bertipe "Kirim Barang" menyebut GUDANG yang
diminta mengirim - itu isian utama dokumennya, bukan keterangan tambahan.
Dokumen kita selama ini tidak punya tempat untuk itu sama sekali: gudang asal
baru muncul belakangan saat Pemindahan Barang dibuat, jadi permintaannya
sendiri tidak pernah bisa menjawab "minta dikirim dari gudang mana".

`to_zone_id` dipakai untuk tujuan yang diminta (mis. Area Produksi Spunlace) -
boleh kosong, dan kalau terisi dipakai mengisi awal layar Kirim Barang.

`material_issue_items.required_date` = kolom "Tgl Diminta" di tabel Accurate:
tanggal dibutuhkannya ada PER BARIS di sana, bukan satu untuk seluruh dokumen.

Revision ID: e3a7c5d91b28
Revises: d2f8a61c4b93
Create Date: 2026-12-10
"""
import sqlalchemy as sa
from alembic import op

revision = 'e3a7c5d91b28'
down_revision = 'd2f8a61c4b93'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('material_issues', sa.Column('from_zone_id', sa.Integer(), nullable=True))
    op.add_column('material_issues', sa.Column('to_zone_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_material_issues_from_zone', 'material_issues',
                          'warehouse_zones', ['from_zone_id'], ['id'])
    op.create_foreign_key('fk_material_issues_to_zone', 'material_issues',
                          'warehouse_zones', ['to_zone_id'], ['id'])
    op.add_column('material_issue_items', sa.Column('required_date', sa.Date(), nullable=True))


def downgrade():
    op.drop_column('material_issue_items', 'required_date')
    op.drop_constraint('fk_material_issues_to_zone', 'material_issues', type_='foreignkey')
    op.drop_constraint('fk_material_issues_from_zone', 'material_issues', type_='foreignkey')
    op.drop_column('material_issues', 'to_zone_id')
    op.drop_column('material_issues', 'from_zone_id')
