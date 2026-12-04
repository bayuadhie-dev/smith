"""sales order item carries its customer PO number

Revision ID: f2c11c660cf0
Revises: c9d41e8b25a7
Create Date: 2026-12-04 07:48:42.707496

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f2c11c660cf0'
down_revision = 'c9d41e8b25a7'
branch_labels = None
depends_on = None


def upgrade():
    # Satu SO boleh melayani beberapa PO pelanggan; barisnya sekarang menyimpan
    # PO asalnya supaya qty bisa dirinci per PO (Pak Hizkia / MBF, 2026-12-02).
    with op.batch_alter_table('sales_order_items') as batch:
        batch.add_column(sa.Column('customer_po_number', sa.String(100), nullable=True))
        batch.create_index('ix_sales_order_items_customer_po_number', ['customer_po_number'])

    # Isi baris lama: SO yang hanya punya SATU PO pelanggan tidak ambigu, jadi
    # semua barisnya memang berasal dari PO itu. SO dengan beberapa PO ditinggal
    # kosong - menebak baris mana milik PO mana justru menciptakan data palsu.
    op.execute("""
        UPDATE sales_order_items i
        SET customer_po_number = sub.po_number
        FROM (
            SELECT order_id, MIN(po_number) AS po_number
            FROM sales_order_customer_pos
            GROUP BY order_id
            HAVING COUNT(*) = 1
        ) sub
        WHERE i.order_id = sub.order_id AND i.customer_po_number IS NULL
    """)
    op.execute("""
        UPDATE sales_order_items i
        SET customer_po_number = o.customer_po_number
        FROM sales_orders o
        WHERE i.order_id = o.id
          AND i.customer_po_number IS NULL
          AND o.customer_po_number IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM sales_order_customer_pos c WHERE c.order_id = o.id)
    """)


def downgrade():
    with op.batch_alter_table('sales_order_items') as batch:
        batch.drop_index('ix_sales_order_items_customer_po_number')
        batch.drop_column('customer_po_number')
