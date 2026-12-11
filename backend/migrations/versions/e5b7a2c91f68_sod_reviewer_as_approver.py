"""Saklar SoD: reviewer boleh menyetujui, per jenis transaksi

Pemisahan tugas (pemilik 2026-12-11): yang me-review tahap pertama tidak boleh
menyetujui tahap kedua. Untuk jenis transaksi yang di pabrik ini memang hanya
ditangani satu orang, aturannya bisa dimatikan per jenis - defaultnya menyala
(kolomnya False = aturan berlaku).

Larangan pengaju menyetujui dokumennya sendiri TIDAK punya saklar: itu berlaku
di mana saja, admin sekalipun.

Revision ID: e5b7a2c91f68
Revises: d1a9c4e73b85
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op

revision = 'e5b7a2c91f68'
down_revision = 'd1a9c4e73b85'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('approval_configurations',
                  sa.Column('allow_reviewer_as_approver', sa.Boolean(),
                            nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column('approval_configurations', 'allow_reviewer_as_approver')
