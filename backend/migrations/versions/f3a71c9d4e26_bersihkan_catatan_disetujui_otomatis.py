"""Buang kalimat 'Disetujui otomatis' dari catatan penerimaan barang.

Selama gerbang QC penerimaan dimatikan, tiap penerimaan lahir dengan kalimat
'Disetujui otomatis - persetujuan QC penerimaan sedang dinonaktifkan.'
dititipkan ke kolom Catatan. Kalimat yang sama terulang di setiap dokumen dan
memenuhi kolom catatan di layar maupun di berkas ekspor (diminta dibuang
2026-12-01).

Catatan asli dari gudang tetap disimpan: yang dibuang hanya kalimat itu, dan
dokumen yang catatannya tinggal kosong dikembalikan menjadi NULL.

Revision ID: f3a71c9d4e26
Revises: e7c45b1a08d3
"""
from alembic import op
import sqlalchemy as sa

from utils.catatan_grn import KALIMAT_OTOMATIS, tanpa_kalimat_otomatis

revision = 'f3a71c9d4e26'
down_revision = 'e7c45b1a08d3'
branch_labels = None
depends_on = None


def upgrade():
    """Dibersihkan di Python, bukan satu UPDATE SQL: memangkas baris kosong yang
    ditinggalkan kalimat itu berbeda aturannya antar database."""
    conn = op.get_bind()
    baris = conn.execute(sa.text(
        'SELECT id, notes FROM goods_received_notes WHERE notes LIKE :pola'
    ), {'pola': f'%{KALIMAT_OTOMATIS}%'}).fetchall()
    for id_, catatan in baris:
        conn.execute(sa.text('UPDATE goods_received_notes SET notes = :catatan WHERE id = :id'),
                     {'catatan': tanpa_kalimat_otomatis(catatan), 'id': id_})


def downgrade():
    # Kalimatnya tidak dikembalikan: tidak ada cara membedakan penerimaan yang
    # dulu memilikinya dari yang catatannya memang kosong.
    pass
