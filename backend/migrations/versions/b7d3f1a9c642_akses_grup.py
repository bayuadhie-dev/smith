"""Akses Grup: rights per submenu for each role, and a trial log.

Revision ID: b7d3f1a9c642
Revises: d4f7b2c9e186
"""
import sqlalchemy as sa
from alembic import op

revision = 'b7d3f1a9c642'
down_revision = 'd4f7b2c9e186'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('roles', sa.Column('akses_mode', sa.String(10), nullable=False, server_default='lama'))
    op.add_column('roles', sa.Column('izin_lama', sa.JSON(), nullable=True))
    op.add_column('roles', sa.Column('jam_mulai', sa.String(5), nullable=True))
    op.add_column('roles', sa.Column('jam_selesai', sa.String(5), nullable=True))
    op.create_table(
        'role_access',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('role_id', sa.Integer(), sa.ForeignKey('roles.id', ondelete='CASCADE'), nullable=False),
        sa.Column('kunci', sa.String(120), nullable=False),
        sa.Column('hak', sa.String(40), nullable=False),
        sa.UniqueConstraint('role_id', 'kunci', 'hak', name='unique_role_access'),
    )
    op.create_index('ix_role_access_role_id', 'role_access', ['role_id'])
    op.create_table(
        'access_trials',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('metode', sa.String(10), nullable=False),
        sa.Column('rute', sa.String(255), nullable=False),
        sa.Column('hari', sa.Integer(), nullable=False),
        sa.Column('pertama', sa.DateTime(), nullable=False),
        sa.Column('terakhir', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('user_id', 'metode', 'rute', name='unique_access_trial'),
    )
    op.create_index('ix_access_trials_user_id', 'access_trials', ['user_id'])


def downgrade():
    # Give back the permissions of groups that were in force before the columns go.
    c = op.get_bind()
    roles = sa.table('roles', sa.column('id'), sa.column('akses_mode'), sa.column('izin_lama', sa.JSON))
    for r in c.execute(sa.select(roles.c.id, roles.c.izin_lama).where(roles.c.akses_mode == 'berlaku')).fetchall():
        c.execute(sa.text('DELETE FROM role_permissions WHERE role_id = :r'), {'r': r.id})
        for nama in r.izin_lama or []:
            c.execute(sa.text('INSERT INTO role_permissions (role_id, permission_id, created_at) '
                              'SELECT :r, id, CURRENT_TIMESTAMP FROM permissions WHERE name = :n'), {'r': r.id, 'n': nama})
    op.drop_table('access_trials')
    op.drop_table('role_access')
    op.drop_column('roles', 'jam_selesai')
    op.drop_column('roles', 'jam_mulai')
    op.drop_column('roles', 'izin_lama')
    op.drop_column('roles', 'akses_mode')
