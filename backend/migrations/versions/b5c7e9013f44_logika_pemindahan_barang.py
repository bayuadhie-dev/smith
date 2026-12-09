"""Pemindahan Barang: tanggal dokumen, status stok ikut berjalan, pengembalian

Lima lubang yang ditutup di tingkat basis data:
- `transfer_date` / `receipt_date`: pemindahan yang terjadi kemarin tidak bisa
  dicatat dengan tanggal kemarin, karena dokumennya tidak punya tanggal sama
  sekali - mutasinya selalu bertanggal hari pencatatan.
- `stock_transfer_lines.stock_status`: status stok (karantina / tersedia) tidak
  ikut berjalan bersama barangnya, jadi barang karantina lebur jadi stok
  tersedia begitu diterima di gudang tujuan.
- `returned_by/at` + `return_reason`: pengiriman yang tidak sampai tidak bisa
  ditutup, dokumennya menggantung dan barangnya tidak ada di gudang mana pun.

Revision ID: b5c7e9013f44
Revises: 8f4a2d7e1c60
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = 'b5c7e9013f44'
down_revision = '8f4a2d7e1c60'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('stock_transfers', sa.Column('transfer_date', sa.Date(), nullable=True))
    op.create_index('ix_stock_transfers_transfer_date', 'stock_transfers', ['transfer_date'])
    op.add_column('stock_transfers', sa.Column('returned_by', sa.Integer(), nullable=True))
    op.add_column('stock_transfers', sa.Column('returned_at', sa.DateTime(), nullable=True))
    op.add_column('stock_transfers', sa.Column('return_reason', sa.Text(), nullable=True))
    op.create_foreign_key('fk_stock_transfers_returned_by', 'stock_transfers', 'users',
                          ['returned_by'], ['id'])
    op.add_column('stock_transfer_lines', sa.Column('stock_status', sa.String(length=20), nullable=True))
    op.add_column('stock_transfer_receipts', sa.Column('receipt_date', sa.Date(), nullable=True))
    op.create_index('ix_stock_transfer_receipts_receipt_date', 'stock_transfer_receipts', ['receipt_date'])
    # Dokumen lama: tanggalnya diambil dari jejak yang sudah ada, jangan dibiarkan
    # kosong supaya laporan per periode tidak kehilangan baris.
    op.execute("UPDATE stock_transfers SET transfer_date = DATE(COALESCE(shipped_at, created_at)) "
               "WHERE transfer_date IS NULL")
    op.execute("UPDATE stock_transfer_receipts SET receipt_date = DATE(received_at) "
               "WHERE receipt_date IS NULL")


def downgrade():
    op.drop_index('ix_stock_transfer_receipts_receipt_date', table_name='stock_transfer_receipts')
    op.drop_column('stock_transfer_receipts', 'receipt_date')
    op.drop_column('stock_transfer_lines', 'stock_status')
    op.drop_constraint('fk_stock_transfers_returned_by', 'stock_transfers', type_='foreignkey')
    op.drop_column('stock_transfers', 'return_reason')
    op.drop_column('stock_transfers', 'returned_at')
    op.drop_column('stock_transfers', 'returned_by')
    op.drop_index('ix_stock_transfers_transfer_date', table_name='stock_transfers')
    op.drop_column('stock_transfers', 'transfer_date')
