"""Satu Sales Order boleh melayani beberapa nomor PO pelanggan.

Pelanggan kadang memecah satu pesanan jadi beberapa PO sementara pengirimannya
tetap sekali, dan Penjualan perlu menggabungkannya jadi satu SO (permintaan
2026-12-01). Nomor PO-nya tidak boleh hilang: itu yang dipakai penjaga PO ganda
dan itu yang disebut pelanggan saat menagih.

`sales_orders.customer_po_number` dibiarkan apa adanya (diisi nomor pertama)
supaya layar dan cetakan lama tetap jalan; tabel ini menyimpan semuanya.
Baris untuk SO lama ikut dibuatkan dari kolom itu, jadi penjaga PO ganda yang
membaca tabel ini tidak buta terhadap data lama.

Revision ID: a7e52d10c4b9
Revises: f3a71c9d4e26
"""
from alembic import op
import sqlalchemy as sa

revision = 'a7e52d10c4b9'
down_revision = 'f3a71c9d4e26'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'sales_order_customer_pos',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('order_id', sa.Integer(), nullable=False),
        sa.Column('po_number', sa.String(length=100), nullable=False),
        sa.Column('po_date', sa.Date(), nullable=True),
        sa.Column('required_date', sa.Date(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(['order_id'], ['sales_orders.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('order_id', 'po_number', name='uq_so_customer_po'),
    )
    op.create_index('ix_sales_order_customer_pos_order_id', 'sales_order_customer_pos', ['order_id'])
    op.create_index('ix_sales_order_customer_pos_po_number', 'sales_order_customer_pos', ['po_number'])

    op.execute("""
        INSERT INTO sales_order_customer_pos (order_id, po_number, po_date, required_date, created_at)
        SELECT id, customer_po_number, order_date, required_date, now()
          FROM sales_orders
         WHERE customer_po_number IS NOT NULL AND btrim(customer_po_number) <> ''
    """)


def downgrade():
    op.drop_index('ix_sales_order_customer_pos_po_number', table_name='sales_order_customer_pos')
    op.drop_index('ix_sales_order_customer_pos_order_id', table_name='sales_order_customer_pos')
    op.drop_table('sales_order_customer_pos')
