"""izin pajak.faktur dan peran Pajak

Pak Giwa (2026-12-17): satu akun pajak, penuh untuk urusan pajak - isi nomor
faktur pajak, input JV untuk lapor SPT (jurnal manual langsung terposting),
lihat laporan PPN, laporan penjualan dan pembelian. Tidak bisa mengubah
pengguna, peran, atau pengaturan.

pajak.faktur: izin sendiri untuk mengisi nomor faktur pajak, supaya tidak
perlu finance.edit yang juga membuka hal lain.

Revision ID: c8e2a4d6f193
Revises: b4d7f1a2e936
Create Date: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = 'c8e2a4d6f193'
down_revision = 'b4d7f1a2e936'
branch_labels = None
depends_on = None

IZIN_PERAN = ('pajak.faktur', 'harga.lihat', 'dashboard.view', 'finance.view', 'invoices.view', 'purchasing.view',
              'ar.view', 'ap.view', 'journal.view', 'journal.create', 'journal.edit', 'reports.view', 'reports.export')
PENYUNTING = ('Finance Staff', 'Manager Finance', 'Manager Accounting', 'Direktur Keuangan', 'Finance Manager', 'Accountant')


def _izin(s, nama):
    return s.execute(sa.text('select id from permissions where name = :n'), {'n': nama}).scalar()


def _beri(s, role_id, pid):
    if not s.execute(sa.text('select 1 from role_permissions where role_id = :r and permission_id = :p'), {'r': role_id, 'p': pid}).scalar():
        s.execute(sa.text('insert into role_permissions (role_id, permission_id, created_at) values (:r, :p, now())'), {'r': role_id, 'p': pid})


def upgrade():
    s = op.get_bind()
    if not _izin(s, 'pajak.faktur'):
        s.execute(sa.text("""insert into permissions (name, resource, module, action, description, is_active, created_at)
            values ('pajak.faktur', 'pajak', 'Pajak', 'faktur',
                    'Mengisi nomor dan tanggal faktur pajak di faktur penjualan dan pembelian.', true, now())"""))
    rid = s.execute(sa.text("select id from roles where name = 'Pajak'")).scalar()
    if not rid:
        s.execute(sa.text("""insert into roles (name, description, is_active, created_at)
            values ('Pajak', 'Urusan pajak: nomor faktur pajak, JV untuk lapor SPT, laporan PPN, penjualan dan pembelian.', true, now())"""))
        rid = s.execute(sa.text("select id from roles where name = 'Pajak'")).scalar()
    for nama in IZIN_PERAN:
        pid = _izin(s, nama)
        if pid:
            _beri(s, rid, pid)
    # Peran keuangan yang sudah bisa mengisi nomor faktur pajak lewat finance.edit tetap bisa.
    pid = _izin(s, 'pajak.faktur')
    for nama in PENYUNTING:
        r = s.execute(sa.text('select id from roles where name = :n'), {'n': nama}).scalar()
        if r:
            _beri(s, r, pid)


def downgrade():
    s = op.get_bind()
    rid = s.execute(sa.text("select id from roles where name = 'Pajak'")).scalar()
    if rid and not s.execute(sa.text('select 1 from user_roles where role_id = :r'), {'r': rid}).scalar():
        s.execute(sa.text('delete from role_permissions where role_id = :r'), {'r': rid})
        s.execute(sa.text('delete from roles where id = :r'), {'r': rid})
    pid = _izin(s, 'pajak.faktur')
    if pid:
        s.execute(sa.text('delete from role_permissions where permission_id = :p'), {'p': pid})
        s.execute(sa.text('delete from permissions where id = :p'), {'p': pid})
