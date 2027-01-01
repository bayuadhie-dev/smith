"""History of group rights, and accounts whose activity is not recorded.

Revision ID: c4e9a7b1d350
Revises: e5a8c3d1f927
"""
import sqlalchemy as sa
from alembic import op

revision = 'c4e9a7b1d350'
down_revision = 'e5a8c3d1f927'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'role_access_history',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('role_id', sa.Integer(), sa.ForeignKey('roles.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('waktu', sa.DateTime(), nullable=False),
        sa.Column('isi', sa.JSON(), nullable=False),
    )
    op.create_index('ix_role_access_history_role_id', 'role_access_history', ['role_id'])
    op.add_column('users', sa.Column('catat_aktivitas', sa.Boolean(), nullable=False, server_default=sa.true()))
    # The owner's own account stays unrecorded, as it was; other administrators are recorded from now on.
    u = sa.table('users', sa.column('username', sa.String), sa.column('is_super_admin', sa.Boolean), sa.column('catat_aktivitas', sa.Boolean))
    op.execute(u.update().where(u.c.username == 'admin', u.c.is_super_admin.is_(True)).values(catat_aktivitas=False))


def downgrade():
    op.drop_column('users', 'catat_aktivitas')
    op.drop_table('role_access_history')
