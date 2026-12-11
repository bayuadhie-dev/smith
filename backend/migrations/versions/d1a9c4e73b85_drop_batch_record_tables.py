"""Buang tabel MBR/PBR - batch record tetap di kertas

Pemilik 2026-12-11: "ini MBR dan PBR itu ga perlu ada di ERP, ketika MBR dan
PBR selesai di record manual baru rekonsiliasi terhadap Tutup SPK."

Jadi lembar batch record tidak diketik ulang ke sistem. Kertasnya diisi di
lini, dan yang masuk ERP hanya angka pemakaiannya - lewat Tutup Batch dan
Tutup SPK yang sudah ada. Enam tabel yang dibuat c8f3b6d02e71 beberapa jam
sebelumnya dibuang di sini, bukan dibiarkan menganggur: sistem ini sudah punya
cukup banyak tabel yang tidak ada yang memanggil, dan yang menganggur selalu
terlihat seperti fitur yang ada sampai seseorang mencoba memakainya.

Kosong waktu dibuang - layarnya hidup kurang dari sehari dan belum ada yang
mengisi. Periksa ulang sebelum menjalankan ini kalau ternyata ada yang sempat
memakainya.

Revision ID: d1a9c4e73b85
Revises: c8f3b6d02e71
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op

revision = 'd1a9c4e73b85'
down_revision = 'c8f3b6d02e71'
branch_labels = None
depends_on = None

# Anak dulu, induk belakangan - FK-nya berantai.
TABEL = (
    'batch_record_items',
    'batch_record_steps',
    'batch_records',
    'master_batch_record_items',
    'master_batch_record_steps',
    'master_batch_records',
)


def upgrade():
    ada = set(sa.inspect(op.get_bind()).get_table_names())
    for t in TABEL:
        if t in ada:
            op.drop_table(t)


def downgrade():
    """Tidak membuat ulang tabelnya - modelnya sudah tidak ada di kode.

    Membuat ulang tabel yang tidak dipetakan model apa pun cuma memulihkan
    bentuknya, bukan fiturnya; yang perlu dibalik adalah commit-nya, bukan
    skemanya. `upgrade()` memeriksa keberadaan tabel lebih dulu supaya tetap
    aman dijalankan ulang setelah downgrade.
    """
