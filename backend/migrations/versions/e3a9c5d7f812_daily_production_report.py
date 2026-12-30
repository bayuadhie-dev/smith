"""Daily production report for the president director

Revision ID: e3a9c5d7f812
Revises: d1f7b3c5e698
Create Date: 2026-12-30
"""
import sqlalchemy as sa
from alembic import op

revision = 'e3a9c5d7f812'
down_revision = 'd1f7b3c5e698'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'daily_production_reports',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('tanggal', sa.Date(), nullable=False),
        sa.Column('shift', sa.Integer(), nullable=False),
        sa.Column('machine_id', sa.Integer(), sa.ForeignKey('machines.id'), nullable=False),
        sa.Column('product_id', sa.Integer(), sa.ForeignKey('products.id'), nullable=False),
        sa.Column('production_batch_id', sa.Integer(), sa.ForeignKey('production_batches.id', ondelete='SET NULL')),
        sa.Column('operator', sa.String(300)),
        sa.Column('mtc', sa.String(300)),
        sa.Column('uom', sa.String(20)),
        sa.Column('grade_a', sa.Numeric(15, 2), nullable=False),
        sa.Column('grade_b', sa.Numeric(15, 2), nullable=False),
        sa.Column('grade_c', sa.Numeric(15, 2), nullable=False),
        sa.Column('setting_pack', sa.Numeric(15, 2), nullable=False),
        sa.Column('bahan', sa.JSON(), nullable=False),
        sa.Column('trouble', sa.JSON(), nullable=False),
        sa.Column('trouble_menit', sa.Integer(), nullable=False),
        sa.Column('catatan', sa.Text()),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id')),
        sa.Column('updated_by', sa.Integer(), sa.ForeignKey('users.id')),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime()),
        sa.UniqueConstraint('tanggal', 'shift', 'machine_id', 'product_id', name='uq_daily_production_report'),
    )
    op.create_index('ix_daily_production_reports_tanggal', 'daily_production_reports', ['tanggal'])


def downgrade():
    op.drop_index('ix_daily_production_reports_tanggal', table_name='daily_production_reports')
    op.drop_table('daily_production_reports')
