"""production roll carries its own unit cost

Revision ID: 21a4bd00210c
Revises: f2c11c660cf0
Create Date: 2026-12-07 16:08:07.824380

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '21a4bd00210c'
down_revision = 'f2c11c660cf0'
branch_labels = None
depends_on = None


def upgrade():
    # Roll trial tidak punya SPK dan produk kainnya belum punya harga pokok,
    # jadi kain hasil trial masuk stok bernilai NOL (Giwa, 2026-12-07).
    with op.batch_alter_table('production_rolls') as batch:
        batch.add_column(sa.Column('unit_cost', sa.Numeric(15, 2), nullable=True))


def downgrade():
    with op.batch_alter_table('production_rolls') as batch:
        batch.drop_column('unit_cost')
