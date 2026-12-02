"""Nomor mesin boleh berupa teks pendek, bukan hanya angka.

Penanda ini dipakai menyusun nomor batch. Mesin wet wipes memang bernomor 1-12,
tapi 13 mesin lain tidak punya angka tunggal: "Folding 200 (1)" itu jenis 200
unit ke-1, "Laminasi Kain" dan "Mesin Spunlace" tidak berangka sama sekali.
Akibatnya penandanya dibiarkan kosong, dan batch untuk mesin itu tidak pernah
bisa ditempatkan - termasuk mesin spunlace yang justru sedang dipakai
(2026-12-02).

Angka yang sudah terisi tetap terbaca apa adanya ('7' tetap '7'), jadi nomor
batch yang sudah tercetak tidak berubah.

Revision ID: b8c3f07a1d64
Revises: a7e52d10c4b9
"""
from alembic import op
import sqlalchemy as sa

revision = 'b8c3f07a1d64'
down_revision = 'a7e52d10c4b9'
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column('machines', 'machine_number',
                    existing_type=sa.Integer(),
                    type_=sa.String(length=10),
                    existing_nullable=True,
                    postgresql_using='machine_number::text')


def downgrade():
    # Hanya bisa kembali kalau semua isinya angka; yang bukan angka dikosongkan
    # daripada menggagalkan seluruh downgrade.
    op.execute("UPDATE machines SET machine_number = NULL WHERE machine_number !~ '^[0-9]+$'")
    op.alter_column('machines', 'machine_number',
                    existing_type=sa.String(length=10),
                    type_=sa.Integer(),
                    existing_nullable=True,
                    postgresql_using='machine_number::integer')
