"""surat jalan uji coba (tanpa potong stok)

Revision ID: b4d7f1a2e936
Revises: a1c6e9f2d835
Create Date: 2026-12-17
"""
from alembic import op
import sqlalchemy as sa

revision = 'b4d7f1a2e936'
down_revision = 'a1c6e9f2d835'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'surat_jalan_uji',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('nomor', sa.String(40), nullable=False),
        sa.Column('customer_id', sa.Integer(), sa.ForeignKey('customers.id'), nullable=False),
        sa.Column('tanggal_kirim', sa.Date(), nullable=False),
        sa.Column('bentuk', sa.String(10), nullable=False, server_default='ringkas'),
        sa.Column('ekspedisi', sa.String(200)),
        sa.Column('alamat_tujuan', sa.Text()),
        sa.Column('lampiran', sa.JSON()),
        sa.Column('catatan', sa.Text()),
        sa.Column('status', sa.String(20), nullable=False, server_default='draft'),
        sa.Column('alasan_kembali', sa.Text()),
        sa.Column('sopir', sa.String(150)),
        sa.Column('no_polisi', sa.String(30)),
        sa.Column('amplop_cek', sa.JSON()),
        sa.Column('dibuat_oleh', sa.Integer(), sa.ForeignKey('users.id')),
        sa.Column('dikeluarkan_oleh', sa.Integer(), sa.ForeignKey('users.id')),
        sa.Column('dikeluarkan_pada', sa.DateTime()),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime()),
    )
    op.create_index('ix_surat_jalan_uji_nomor', 'surat_jalan_uji', ['nomor'], unique=True)
    op.create_table(
        'surat_jalan_uji_baris',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('surat_jalan_id', sa.Integer(), sa.ForeignKey('surat_jalan_uji.id', ondelete='CASCADE'), nullable=False),
        sa.Column('urutan', sa.Integer(), nullable=False),
        sa.Column('sales_order_item_id', sa.Integer(), sa.ForeignKey('sales_order_items.id'), nullable=False),
        sa.Column('po_number', sa.String(100)),
        sa.Column('qty', sa.Numeric(15, 2), nullable=False),
        sa.Column('uom', sa.String(20)),
        sa.Column('karton', sa.Numeric(12, 2)),
        sa.Column('berat_kg', sa.Numeric(12, 3)),
        sa.Column('kubikasi_m3', sa.Numeric(12, 4)),
        sa.Column('batch', sa.String(100)),
        sa.Column('karton_dari', sa.Integer()),
        sa.Column('karton_sampai', sa.Integer()),
        sa.Column('exp', sa.String(40)),
        sa.Column('dicek', sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index('ix_surat_jalan_uji_baris_surat_jalan_id', 'surat_jalan_uji_baris', ['surat_jalan_id'])
    op.add_column('customers', sa.Column('sj_bawaan', sa.JSON(), nullable=True))


def downgrade():
    op.drop_column('customers', 'sj_bawaan')
    op.drop_index('ix_surat_jalan_uji_baris_surat_jalan_id', table_name='surat_jalan_uji_baris')
    op.drop_table('surat_jalan_uji_baris')
    op.drop_index('ix_surat_jalan_uji_nomor', table_name='surat_jalan_uji')
    op.drop_table('surat_jalan_uji')
