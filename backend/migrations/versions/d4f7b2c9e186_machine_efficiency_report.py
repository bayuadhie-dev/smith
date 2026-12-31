"""Machine efficiency gets its own report; what was typed with the output is copied into it.

Revision ID: d4f7b2c9e186
Revises: c8e1a4d7b256
"""
import sqlalchemy as sa
from alembic import op

revision = 'd4f7b2c9e186'
down_revision = 'c8e1a4d7b256'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'machine_efficiencies',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('tanggal', sa.Date(), nullable=False),
        sa.Column('shift', sa.Integer(), nullable=False),
        sa.Column('production_batch_id', sa.Integer(), sa.ForeignKey('production_batches.id', ondelete='CASCADE'), nullable=False),
        sa.Column('machine_id', sa.Integer(), sa.ForeignKey('machines.id'), nullable=True),
        sa.Column('jam_shift', sa.Numeric(5, 2), nullable=False),
        sa.Column('output_mesin', sa.Numeric(15, 2), nullable=False),
        sa.Column('speed', sa.Numeric(15, 2), nullable=True),
        sa.Column('kapasitas_per_jam', sa.Numeric(15, 2), nullable=True),
        sa.Column('efisiensi', sa.Numeric(7, 2), nullable=True),
        sa.Column('jumlah_orang', sa.Integer(), nullable=True),
        sa.Column('downtime_rinci', sa.JSON(), nullable=False),
        sa.Column('downtime_menit', sa.Integer(), nullable=False),
        sa.Column('catatan', sa.Text(), nullable=True),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('updated_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.UniqueConstraint('production_batch_id', 'tanggal', 'shift', name='uq_machine_efficiency'))
    op.create_index('ix_machine_efficiencies_tanggal', 'machine_efficiencies', ['tanggal'])
    op.create_index('ix_machine_efficiencies_machine_id', 'machine_efficiencies', ['machine_id'])
    # The old columns stay on production_records, unread, so a rollback loses nothing.
    op.execute("""
        INSERT INTO machine_efficiencies (tanggal, shift, production_batch_id, machine_id, jam_shift, output_mesin, speed,
            kapasitas_per_jam, efisiensi, jumlah_orang, downtime_rinci, downtime_menit, created_by, created_at, updated_at)
        SELECT CAST(r.production_date AS DATE), CAST(r.shift AS INTEGER), r.production_batch_id, r.machine_id, r.jam_shift,
            r.output_mesin, r.speed, r.kapasitas_per_jam, r.efisiensi, r.jumlah_orang, COALESCE(r.downtime_rinci, '[]'),
            COALESCE(r.downtime_minutes, 0), r.created_by, r.created_at, r.updated_at
        FROM production_records r
        WHERE r.id IN (SELECT MIN(x.id) FROM production_records x
                       WHERE x.production_batch_id IS NOT NULL AND x.status = 'posted' AND x.output_mesin IS NOT NULL
                         AND x.jam_shift IS NOT NULL AND x.shift IN ('1', '2', '3')
                       GROUP BY x.production_batch_id, CAST(x.production_date AS DATE), x.shift)""")


def downgrade():
    op.drop_table('machine_efficiencies')
