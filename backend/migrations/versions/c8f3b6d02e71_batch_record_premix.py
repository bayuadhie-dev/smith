"""Batch Record: formula baku dan catatan pembuatan premix

Formulir kertas MBR-IDM-01 (Indomaret Alcohol Wipes) tidak punya tempat sama
sekali di sistem. Isinya: line clearance, formula
dalam % beserta jumlahnya untuk ukuran bets baku, penimbangan nyata per bahan
beserta nomor batch bahannya, enam langkah prosedur dengan jam mulai/selesai,
spesifikasi pH dan IR, dan penyesuaian Trietanolamin kalau di luar spesifikasi.

Dua tingkat, seperti kertasnya. Istilahnya dari pemilik 2026-12-11: "MBR itu
master batch record". Kodenya berpola MBR-<produk>-<no urut> untuk mixing dan
PBR-<produk>-<no urut> untuk kemasan, dibedakan oleh kolom `stage`. Segmen
tengahnya produk atau mereknya ("IDM itu indomaret", "MBF = Mahakam Beta
Farma" (Octenic)), jadi MBR-IDM-01 dan PBR-MBF-01 itu dua produk berbeda,
bukan pasangan mixing-kemasan satu bets.
- `master_batch_records` : cetakan terkendali per produk, punya Revision No.
  Formulanya diketik sekali lengkap dengan jumlah kiloan untuk ukuran bets baku
  (pemilik: "sudah diketik juga jumlah kiloan dalam ukuran batch yang baku").
- `batch_records` : satu kopian per bets yang benar-benar dibuat. IDENTITASNYA
  nomor batch - "setiap kopian batch record identitas nyambung ke nomor batch" -
  jadi `batch_number` NOT NULL dan ber-index, bukan kolom yang boleh menyusul.

Tidak ada stok bulk di sistem: BOM digabung sampai barang jadi, jadi kain dan
bahan kemas dicatat sekali lewat Pemakaian Barang setelah pengemasan sekunder.
Yang dipotong saat lembar mixing ditutup hanya KIMIA, sebanyak yang ditimbang
(pemilik: "Pemakaian Chemical di MBR tidak perlu rekonsiliasi, cukup diinput
sesuai angka yang ditimbang ke ERP").

Revision ID: c8f3b6d02e71
Revises: b7e5f2a91d4c
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op

revision = 'c8f3b6d02e71'
down_revision = 'b7e5f2a91d4c'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'master_batch_records',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('code', sa.String(length=50), nullable=False, unique=True),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('product_id', sa.Integer(), sa.ForeignKey('products.id'), nullable=True),
        sa.Column('base_code', sa.String(length=100), nullable=True),
        sa.Column('revision_no', sa.String(length=20), nullable=False, server_default='0'),
        sa.Column('stage', sa.String(length=20), nullable=False, server_default='mixing'),
        sa.Column('batch_size', sa.Numeric(15, 3), nullable=False),
        sa.Column('batch_uom', sa.String(length=20), nullable=False),
        sa.Column('spec_text', sa.Text(), nullable=True),
        sa.Column('adjustment_note', sa.Text(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('approved_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('approved_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
    )
    op.create_table(
        'master_batch_record_items',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('mbr_id', sa.Integer(), sa.ForeignKey('master_batch_records.id',
                                                        ondelete='CASCADE'), nullable=False),
        sa.Column('line_number', sa.Integer(), nullable=False),
        sa.Column('material_id', sa.Integer(), sa.ForeignKey('materials.id'), nullable=True),
        sa.Column('item_name', sa.String(length=255), nullable=False),
        sa.Column('percentage', sa.Numeric(10, 4), nullable=True),
        sa.Column('quantity_std', sa.Numeric(15, 4), nullable=False),
        sa.Column('uom', sa.String(length=20), nullable=True),
    )
    op.create_table(
        'master_batch_record_steps',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('mbr_id', sa.Integer(), sa.ForeignKey('master_batch_records.id',
                                                        ondelete='CASCADE'), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),   # clearance | procedure
        sa.Column('line_number', sa.Integer(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('parameter', sa.String(length=100), nullable=True),
    )

    op.create_table(
        'batch_records',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('record_number', sa.String(length=50), nullable=False, unique=True),
        sa.Column('mbr_id', sa.Integer(), sa.ForeignKey('master_batch_records.id'),
                  nullable=False),
        sa.Column('made_on', sa.Date(), nullable=False),
        sa.Column('batch_number', sa.String(length=100), nullable=False, index=True),
        sa.Column('mixer_number', sa.String(length=50), nullable=True),
        sa.Column('batch_size', sa.Numeric(15, 3), nullable=False),
        sa.Column('batch_uom', sa.String(length=20), nullable=False),
        sa.Column('work_order_id', sa.Integer(), sa.ForeignKey('work_orders.id'), nullable=True),
        sa.Column('result_ph', sa.String(length=50), nullable=True),
        sa.Column('result_ir', sa.String(length=50), nullable=True),
        sa.Column('adjustment', sa.Text(), nullable=True),
        sa.Column('aroma_check', sa.Text(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='draft'),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('closed_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('closed_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
    )
    op.create_table(
        'batch_record_items',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('record_id', sa.Integer(), sa.ForeignKey('batch_records.id',
                                                           ondelete='CASCADE'), nullable=False),
        sa.Column('line_number', sa.Integer(), nullable=False),
        sa.Column('material_id', sa.Integer(), sa.ForeignKey('materials.id'), nullable=True),
        sa.Column('item_name', sa.String(length=255), nullable=False),
        sa.Column('percentage', sa.Numeric(10, 4), nullable=True),
        sa.Column('quantity_std', sa.Numeric(15, 4), nullable=True),
        sa.Column('quantity_weighed', sa.Numeric(15, 4), nullable=True),
        sa.Column('uom', sa.String(length=20), nullable=True),
        sa.Column('material_batch_number', sa.String(length=100), nullable=True),
        sa.Column('weighed_by', sa.String(length=100), nullable=True),
        sa.Column('checked_by', sa.String(length=100), nullable=True),
    )
    op.create_table(
        'batch_record_steps',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('record_id', sa.Integer(), sa.ForeignKey('batch_records.id',
                                                           ondelete='CASCADE'), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('line_number', sa.Integer(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('parameter', sa.String(length=100), nullable=True),
        sa.Column('done', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('done_by', sa.String(length=100), nullable=True),
        sa.Column('verified_by', sa.String(length=100), nullable=True),
        sa.Column('started_at', sa.String(length=20), nullable=True),
        sa.Column('finished_at', sa.String(length=20), nullable=True),
    )


def downgrade():
    op.drop_table('batch_record_steps')
    op.drop_table('batch_record_items')
    op.drop_table('batch_records')
    op.drop_table('master_batch_record_steps')
    op.drop_table('master_batch_record_items')
    op.drop_table('master_batch_records')
