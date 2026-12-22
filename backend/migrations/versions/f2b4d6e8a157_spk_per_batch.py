"""batch SPK: settings, shift output, transfer orders, batch closing with lots

Replaces the consumption-on-shift-record design of e5c1a7b9d346 (its table never
held any rows in production). inventory quantities go from 2 to 4 decimals:
chemicals are stocked in KG but used in grams.

Revision ID: f2b4d6e8a157
Revises: e5c1a7b9d346
Create Date: 2026-12-22
"""
import sqlalchemy as sa
from alembic import op

revision = 'f2b4d6e8a157'
down_revision = 'e5c1a7b9d346'
branch_labels = None
depends_on = None

QTY = (('inventory', 'quantity_on_hand', (15, 2)), ('inventory', 'quantity_reserved', (15, 2)),
       ('inventory', 'quantity_available', (15, 2)), ('inventory_transactions', 'quantity', (15, 3)))


def _i(nama, tabel=None, ondelete=None, **k):
    fk = [sa.ForeignKey(f'{tabel}.id', ondelete=ondelete)] if tabel else []
    return sa.Column(nama, sa.Integer(), *fk, **k)


def _waktu():
    return [sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column('updated_at', sa.DateTime(), nullable=True)]


def upgrade():
    op.create_table('mixing_tanks', _i('id', primary_key=True), sa.Column('nama', sa.String(100), nullable=False),
                    sa.Column('volume', sa.Numeric(15, 2)),
                    sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()), *_waktu())
    op.create_table('product_production_settings', _i('id', primary_key=True),
                    _i('product_id', 'products', 'CASCADE', nullable=False, unique=True), _i('isi_karton'),
                    sa.Column('larutan_per_karton', sa.Numeric(15, 6)), _i('tank_id', 'mixing_tanks'),
                    _i('umur_simpan_bulan'), _i('updated_by', 'users'), *_waktu())

    with op.batch_alter_table('work_orders') as t:
        t.add_column(sa.Column('kode_bagian', sa.String(10)))
        t.add_column(sa.Column('jenis_spk', sa.String(20)))
    with op.batch_alter_table('production_batches') as t:
        t.add_column(sa.Column('nomor_spk', sa.String(120)))
        t.add_column(sa.Column('jenis_spk', sa.String(20)))
        t.add_column(sa.Column('sales_order_id', sa.Integer()))
        t.add_column(sa.Column('isi_karton', sa.Integer()))
        t.add_column(sa.Column('karton', sa.Integer()))
        t.add_column(sa.Column('larutan', sa.Numeric(15, 4)))
        t.add_column(sa.Column('larutan_per_karton', sa.Numeric(15, 6)))
        t.add_column(sa.Column('expiry_date', sa.Date()))
        t.add_column(sa.Column('draft_konsumsi', sa.JSON()))
        t.create_foreign_key('fk_prodbatch_so', 'sales_orders', ['sales_order_id'], ['id'])
        t.create_index('ix_production_batches_nomor_spk', ['nomor_spk'])
        t.create_index('ix_production_batches_jenis_spk', ['jenis_spk'])
    with op.batch_alter_table('material_usages') as t:
        t.add_column(sa.Column('tujuan', sa.String(20), nullable=False, server_default='produksi'))

    # The per-batch form of 21 Dec was never used in production; stop rather than lose data if it was.
    if op.get_bind().execute(sa.text('SELECT count(*) FROM production_record_materials')).scalar():
        raise RuntimeError('production_record_materials is not empty, move its rows before upgrading')
    op.drop_table('production_record_materials')
    with op.batch_alter_table('production_records') as t:
        t.drop_constraint('fk_prodrec_usage', type_='foreignkey')
        t.drop_column('nilai_barang_jadi')
        t.drop_column('material_usage_id')
        t.add_column(sa.Column('karton', sa.Integer()))
        t.add_column(sa.Column('output_mesin', sa.Numeric(15, 2)))
        t.add_column(sa.Column('speed', sa.Numeric(15, 2)))
        t.add_column(sa.Column('jam_shift', sa.Numeric(5, 2)))
        t.add_column(sa.Column('kapasitas_per_jam', sa.Numeric(15, 2)))
        t.add_column(sa.Column('efisiensi', sa.Numeric(7, 2)))
        t.add_column(sa.Column('shift_leader', sa.String(150)))
        t.add_column(sa.Column('operator_nama', sa.String(300)))
        t.add_column(sa.Column('jumlah_orang', sa.Integer()))
        t.add_column(sa.Column('downtime_rinci', sa.JSON()))
        t.add_column(sa.Column('created_by', sa.Integer()))
        t.create_foreign_key('fk_prodrec_user', 'users', ['created_by'], ['id'])

    op.create_table('fg_transfer_orders', _i('id', primary_key=True), sa.Column('nomor', sa.String(50), nullable=False),
                    _i('production_record_id', 'production_records', 'CASCADE', nullable=False),
                    _i('production_batch_id', 'production_batches', nullable=False),
                    _i('product_id', 'products', nullable=False),
                    sa.Column('quantity', sa.Numeric(18, 4), nullable=False), _i('karton', nullable=False),
                    _i('fisik_karton'), sa.Column('status', sa.String(20), nullable=False, server_default='menunggu'),
                    _i('from_location_id', 'warehouse_locations', nullable=False),
                    _i('to_location_id', 'warehouse_locations', nullable=False), sa.Column('catatan', sa.Text()),
                    _i('created_by', 'users'), _i('confirmed_by', 'users'), sa.Column('confirmed_at', sa.DateTime()),
                    *_waktu())
    op.create_index('ix_fg_transfer_orders_nomor', 'fg_transfer_orders', ['nomor'], unique=True)
    for k in ('production_record_id', 'production_batch_id', 'status'):
        op.create_index(f'ix_fg_transfer_orders_{k}', 'fg_transfer_orders', [k])

    uang = [sa.Column(k, sa.Numeric(18, 2), nullable=False, server_default='0')
            for k in ('nilai_fg', 'nilai_waste', 'nilai_development')]
    op.create_table('batch_closings', _i('id', primary_key=True),
                    _i('production_batch_id', 'production_batches', nullable=False),
                    sa.Column('jenis', sa.String(20), nullable=False), sa.Column('tanggal', sa.Date(), nullable=False),
                    sa.Column('total_fg', sa.Numeric(18, 4), nullable=False, server_default='0'),
                    _i('material_usage_id', 'material_usages'), *uang,
                    sa.Column('nilai_satuan', sa.Numeric(18, 6), nullable=False, server_default='0'),
                    sa.Column('status', sa.String(20), nullable=False, server_default='posted'),
                    sa.Column('alasan_batal', sa.Text()), _i('created_by', 'users'),
                    sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()))
    op.create_index('ix_batch_closings_production_batch_id', 'batch_closings', ['production_batch_id'])
    op.create_table('batch_closing_items', _i('id', primary_key=True),
                    _i('closing_id', 'batch_closings', 'CASCADE', nullable=False), _i('material_id', 'materials'),
                    _i('product_id', 'products'), sa.Column('nama', sa.String(255), nullable=False),
                    sa.Column('uom', sa.String(20)), sa.Column('bom_key', sa.String(20)),
                    *[sa.Column(k, sa.Numeric(18, 4), nullable=False, server_default='0')
                      for k in ('teoritis', 'aktual', 'waste')],
                    *[sa.Column(k, sa.Numeric(18, 2), nullable=False, server_default='0')
                      for k in ('nilai', 'nilai_waste')], sa.Column('lots', sa.JSON()))
    op.create_index('ix_batch_closing_items_closing_id', 'batch_closing_items', ['closing_id'])

    for tabel, kolom, (p, s) in QTY:
        with op.batch_alter_table(tabel) as t:
            t.alter_column(kolom, type_=sa.Numeric(18, 4), existing_type=sa.Numeric(p, s), existing_nullable=False)


def downgrade():
    for tabel, kolom, (p, s) in QTY:
        with op.batch_alter_table(tabel) as t:
            t.alter_column(kolom, type_=sa.Numeric(p, s), existing_type=sa.Numeric(18, 4), existing_nullable=False)
    for tabel in ('batch_closing_items', 'batch_closings', 'fg_transfer_orders'):
        op.drop_table(tabel)
    with op.batch_alter_table('production_records') as t:
        t.drop_constraint('fk_prodrec_user', type_='foreignkey')
        for c in ('created_by', 'downtime_rinci', 'jumlah_orang', 'operator_nama', 'shift_leader', 'efisiensi',
                  'kapasitas_per_jam', 'jam_shift', 'speed', 'output_mesin', 'karton'):
            t.drop_column(c)
        t.add_column(sa.Column('material_usage_id', sa.Integer()))
        t.add_column(sa.Column('nilai_barang_jadi', sa.Numeric(18, 2)))
        t.create_foreign_key('fk_prodrec_usage', 'material_usages', ['material_usage_id'], ['id'])
    op.create_table('production_record_materials', _i('id', primary_key=True),
                    _i('production_record_id', 'production_records', 'CASCADE', nullable=False, index=True),
                    _i('material_id', 'materials'), _i('product_id', 'products'),
                    sa.Column('nama', sa.String(255), nullable=False), sa.Column('uom', sa.String(20)),
                    sa.Column('per_pack', sa.Numeric(20, 10), nullable=False, server_default='0'),
                    *[sa.Column(k, sa.Numeric(18, 4), nullable=False, server_default='0')
                      for k in ('teoritis', 'aktual', 'waste')],
                    sa.Column('biaya', sa.Numeric(18, 2), nullable=False, server_default='0'))
    with op.batch_alter_table('material_usages') as t:
        t.drop_column('tujuan')
    with op.batch_alter_table('production_batches') as t:
        t.drop_index('ix_production_batches_jenis_spk')
        t.drop_index('ix_production_batches_nomor_spk')
        t.drop_constraint('fk_prodbatch_so', type_='foreignkey')
        for c in ('draft_konsumsi', 'expiry_date', 'larutan_per_karton', 'larutan', 'karton', 'isi_karton',
                  'sales_order_id', 'jenis_spk', 'nomor_spk'):
            t.drop_column(c)
    with op.batch_alter_table('work_orders') as t:
        t.drop_column('jenis_spk')
        t.drop_column('kode_bagian')
    op.drop_table('product_production_settings')
    op.drop_table('mixing_tanks')
