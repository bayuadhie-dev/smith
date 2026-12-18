"""peran Pajak boleh mencetak dokumen (kwitansi, invoice)

Akun pajak ditolak saat Cetak Kwitansi (documents.create, Pak Giwa 2026-12-18).

Revision ID: d9f3b5e7a204
Revises: c8e2a4d6f193
Create Date: 2026-12-18
"""
import sqlalchemy as sa
from alembic import op

revision = 'd9f3b5e7a204'
down_revision = 'c8e2a4d6f193'
branch_labels = None
depends_on = None

IZIN = ('documents.view', 'documents.create', 'documents.print')


def upgrade():
    s = op.get_bind()
    rid = s.execute(sa.text("select id from roles where name = 'Pajak'")).scalar()
    if not rid:
        return
    for nama in IZIN:
        pid = s.execute(sa.text('select id from permissions where name = :n'), {'n': nama}).scalar()
        if pid and not s.execute(sa.text('select 1 from role_permissions where role_id = :r and permission_id = :p'), {'r': rid, 'p': pid}).scalar():
            s.execute(sa.text('insert into role_permissions (role_id, permission_id, created_at) values (:r, :p, now())'), {'r': rid, 'p': pid})


def downgrade():
    s = op.get_bind()
    rid = s.execute(sa.text("select id from roles where name = 'Pajak'")).scalar()
    if rid:
        s.execute(sa.text('delete from role_permissions where role_id = :r and permission_id in '
                          '(select id from permissions where name in :n)').bindparams(sa.bindparam('n', expanding=True)),
                  {'r': rid, 'n': list(IZIN)})
