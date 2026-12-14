"""Izin harga.lihat - harga & nilai barang hanya untuk peran yang diberi

Presiden Direktur 2026-12-14: gudang tidak boleh melihat nilai harga. Pemilik
memutuskan TERTUTUP untuk semua akun kecuali yang diberi izin ini; penyaringnya
ada di utils/sembunyi_harga.py.

Izin awalnya diberikan PER NAMA PERAN, bukan lewat aturan "siapa pun yang boleh
membuat PO/SO" - aturan itu ikut membuka harga untuk Staff/Supervisor PPIC dan
Manager Produksi, yang justru termasuk yang harus tertutup. Peran yang dapat:
keuangan/akuntansi, pembelian, penjualan, direksi (kecuali HRD), auditor, admin
puncak. Sisanya diatur dari Pengaturan > Pengguna & Peran.

Revision ID: f7a3c2e9b154
Revises: e5b7a2c91f68
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op

revision = 'f7a3c2e9b154'
down_revision = 'e5b7a2c91f68'
branch_labels = None
depends_on = None

PERAN = (
    'Super Admin', 'Admin', 'Auditor', 'General Manager', 'Manager',
    'Direktur', 'Direktur Utama', 'Direktur Keuangan', 'Direktur Operasional',
    'Finance Staff', 'Finance Manager', 'Manager Finance', 'Manager Accounting', 'Accountant',
    'Purchasing Staff', 'Manager Purchasing',
    'Sales Staff', 'Manager Sales', 'Team Lead Sales',
)


def upgrade():
    sambung = op.get_bind()
    ada = sambung.execute(sa.text("select id from permissions where name = 'harga.lihat'")).scalar()
    if not ada:
        sambung.execute(sa.text("""
            insert into permissions (name, resource, module, action, description, is_active, created_at)
            values ('harga.lihat', 'harga', 'Harga', 'lihat',
                    'Melihat harga beli, harga pokok, nilai persediaan, HPP, harga jual. Tanpa izin ini kolom harga disembunyikan di seluruh aplikasi.',
                    true, now())"""))
        ada = sambung.execute(sa.text("select id from permissions where name = 'harga.lihat'")).scalar()
    for nama in PERAN:
        rid = sambung.execute(sa.text('select id from roles where name = :n'), {'n': nama}).scalar()
        if not rid:
            continue
        sudah = sambung.execute(sa.text(
            'select 1 from role_permissions where role_id = :r and permission_id = :p'),
            {'r': rid, 'p': ada}).scalar()
        if not sudah:
            sambung.execute(sa.text(
                'insert into role_permissions (role_id, permission_id, created_at) values (:r, :p, now())'),
                {'r': rid, 'p': ada})


def downgrade():
    sambung = op.get_bind()
    pid = sambung.execute(sa.text("select id from permissions where name = 'harga.lihat'")).scalar()
    if pid:
        sambung.execute(sa.text('delete from role_permissions where permission_id = :p'), {'p': pid})
        sambung.execute(sa.text('delete from permissions where id = :p'), {'p': pid})
