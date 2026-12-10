"""Blok INVENTORY STOCK DATA pada Bon Permintaan Barang

Formulir kertas Falmaco FRM-PIC-06 "BON PERMINTAAN DAN PENERIMAAN BARANG"
punya DUA blok berdampingan:

    PERMINTAAN BARANG          | INVENTORY STOCK DATA
    No | Nama Barang |         | Opening | Jumlah Yang | Closing | Jumlah Yang
       | Spesifikasi | Jumlah  | Balance | Dikeluarkan | Balance | Belum Diberikan

Blok kanan itu yang dipakai gudang: berapa stoknya waktu permintaan datang,
berapa yang jadi diberikan, berapa sisanya. Layar kita tidak punya satu pun
kolom itu, jadi yang di kertas terbaca lengkap justru hilang begitu dipindah ke
sistem.

`opening_balance` dicatat SEKALI saat permintaannya dibuat (stok barang itu di
gudang pengirim pada saat itu) - bukan dihitung ulang tiap dibuka, supaya
pembelian atau permintaan lain yang terjadi belakangan tidak mengubah angka
yang sudah ditandatangani. Yang dikeluarkan dan sisanya dihitung dari
`issued_quantity`, yang terisi dari Kirim/Terima Barang.

Revision ID: f1c4b8e26a37
Revises: e3a7c5d91b28
Create Date: 2026-12-10
"""
import sqlalchemy as sa
from alembic import op

revision = 'f1c4b8e26a37'
down_revision = 'e3a7c5d91b28'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('material_issue_items',
                  sa.Column('specification', sa.String(length=255), nullable=True))
    op.add_column('material_issue_items',
                  sa.Column('opening_balance', sa.Numeric(15, 2), nullable=True))


def downgrade():
    op.drop_column('material_issue_items', 'opening_balance')
    op.drop_column('material_issue_items', 'specification')
