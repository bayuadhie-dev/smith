"""Bon Pembelian Barang jadi dua tahap: diminta lalu dibelikan

Mewajibkan nota di setiap bon membuat "tolong belikan ini" mustahil diisi -
barangnya belum dibeli, notanya memang belum ada, jadi yang tersisa cuma jalur
penggantian uang (reimbursement). Koreksi pemilik 2026-12-09:
"kalo pembelian barang terus harus menyertakan setiap nota, bukankah itu malah
masuknya reimburse bukan kita minta ke perusahaan buat beliin?"

Tahapnya sekarang: diminta -> disetujui -> dibelikan -> posted.
Bon yang barangnya sudah terlanjur dibeli sendiri lahir langsung di 'dibelikan'.

Revision ID: c91f4a2e77d0
Revises: b5c7e9013f44
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = 'c91f4a2e77d0'
down_revision = 'b5c7e9013f44'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('purchase_vouchers', sa.Column('approved_by', sa.Integer(), nullable=True))
    op.add_column('purchase_vouchers', sa.Column('approved_at', sa.DateTime(), nullable=True))
    op.add_column('purchase_vouchers', sa.Column('bought_by', sa.Integer(), nullable=True))
    op.add_column('purchase_vouchers', sa.Column('bought_at', sa.DateTime(), nullable=True))
    op.create_foreign_key('fk_purchase_vouchers_approved_by', 'purchase_vouchers', 'users',
                          ['approved_by'], ['id'])
    op.create_foreign_key('fk_purchase_vouchers_bought_by', 'purchase_vouchers', 'users',
                          ['bought_by'], ['id'])
    op.add_column('purchase_voucher_items',
                  sa.Column('estimated_unit_price', sa.Numeric(18, 2), nullable=True))
    # Bon lama berstatus 'diajukan' semuanya sudah membawa harga dan nota -
    # itu setara tahap 'dibelikan' pada alur yang baru.
    op.execute("UPDATE purchase_vouchers SET status = 'dibelikan' WHERE status = 'diajukan'")
    op.alter_column('purchase_vouchers', 'status',
                    existing_type=sa.String(length=20), nullable=False,
                    server_default='diminta')


def downgrade():
    op.alter_column('purchase_vouchers', 'status',
                    existing_type=sa.String(length=20), nullable=False,
                    server_default='diajukan')
    op.execute("UPDATE purchase_vouchers SET status = 'diajukan' "
               "WHERE status IN ('diminta', 'disetujui', 'dibelikan')")
    op.drop_column('purchase_voucher_items', 'estimated_unit_price')
    op.drop_constraint('fk_purchase_vouchers_bought_by', 'purchase_vouchers', type_='foreignkey')
    op.drop_constraint('fk_purchase_vouchers_approved_by', 'purchase_vouchers', type_='foreignkey')
    for kolom in ('bought_at', 'bought_by', 'approved_at', 'approved_by'):
        op.drop_column('purchase_vouchers', kolom)
