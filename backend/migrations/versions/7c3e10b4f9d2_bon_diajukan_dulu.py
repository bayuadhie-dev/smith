"""Bon pembelian diajukan dulu, Finance yang menjurnal

Semula bon langsung terjurnal saat disimpan, jadi yang mengisi harus memilih
akun beban dan cara bayar - padahal yang belanja obeng set itu staff admin,
bukan orang akuntansi. Sekarang bon masuk sebagai 'diajukan' tanpa menyentuh
buku besar; Finance yang menentukan akun, gudang, dan penyelesaian uangnya.

Revision ID: 7c3e10b4f9d2
Revises: 49922f9b8a08
Create Date: 2026-12-08
"""
import sqlalchemy as sa
from alembic import op

revision = '7c3e10b4f9d2'
down_revision = '49922f9b8a08'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('purchase_vouchers', sa.Column('expense_kind', sa.String(length=50), nullable=True))
    op.add_column('purchase_vouchers', sa.Column('settlement_request', sa.String(length=30), nullable=True))
    op.add_column('purchase_vouchers', sa.Column('posted_by', sa.Integer(), nullable=True))
    op.add_column('purchase_vouchers', sa.Column('posted_at', sa.DateTime(), nullable=True))
    op.add_column('purchase_vouchers', sa.Column('rejected_by', sa.Integer(), nullable=True))
    op.add_column('purchase_vouchers', sa.Column('rejected_at', sa.DateTime(), nullable=True))
    op.add_column('purchase_vouchers', sa.Column('reject_reason', sa.Text(), nullable=True))
    op.create_foreign_key('fk_purchase_vouchers_posted_by', 'purchase_vouchers', 'users',
                          ['posted_by'], ['id'])
    op.create_foreign_key('fk_purchase_vouchers_rejected_by', 'purchase_vouchers', 'users',
                          ['rejected_by'], ['id'])
    # Cara bayar sekarang ditentukan Finance, jadi kosong sampai bonnya diproses.
    # Defaultnya ikut dicabut: 'kas_bank' yang menempel sendiri membuat bon yang
    # baru diajukan tampak sudah dibayar dari kas, padahal belum ada yang
    # memutuskan apa pun.
    op.alter_column('purchase_vouchers', 'payment_method',
                    existing_type=sa.String(length=30), nullable=True,
                    server_default=None)
    op.alter_column('purchase_vouchers', 'status',
                    existing_type=sa.String(length=20), nullable=False,
                    server_default='diajukan')


def downgrade():
    op.alter_column('purchase_vouchers', 'status',
                    existing_type=sa.String(length=20), nullable=False,
                    server_default='posted')
    op.alter_column('purchase_vouchers', 'payment_method',
                    existing_type=sa.String(length=30), nullable=False,
                    server_default='kas_bank')
    op.drop_constraint('fk_purchase_vouchers_rejected_by', 'purchase_vouchers', type_='foreignkey')
    op.drop_constraint('fk_purchase_vouchers_posted_by', 'purchase_vouchers', type_='foreignkey')
    for kolom in ('reject_reason', 'rejected_at', 'rejected_by', 'posted_at', 'posted_by',
                  'settlement_request', 'expense_kind'):
        op.drop_column('purchase_vouchers', kolom)
