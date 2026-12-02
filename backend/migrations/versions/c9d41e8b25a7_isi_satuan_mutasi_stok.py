"""Isi satuan pada baris mutasi stok yang sudah ada.

`inventory_transactions.uom` ada sejak awal tapi tidak satu pun dari pemanggil
`record_inventory_transaction()` mengisinya, jadi SELURUH baris tersimpan tanpa
satuan - di layar kolom Qty cuma angka telanjang, dan subtotal per satuan tidak
bisa memisahkan kilogram dari pcs (ditemukan 2026-12-02).

Mulai sekarang satuan diisi otomatis dari master barangnya di
utils/inventory_helpers.py. Migrasi ini mengisikan yang sudah terlanjur kosong
dari sumber yang sama.

Revision ID: c9d41e8b25a7
Revises: b8c3f07a1d64
"""
from alembic import op

revision = 'c9d41e8b25a7'
down_revision = 'b8c3f07a1d64'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        UPDATE inventory_transactions t
           SET uom = m.primary_uom
          FROM materials m
         WHERE t.material_id = m.id AND (t.uom IS NULL OR btrim(t.uom) = '')
               AND m.primary_uom IS NOT NULL
    """)
    op.execute("""
        UPDATE inventory_transactions t
           SET uom = p.primary_uom
          FROM products p
         WHERE t.product_id = p.id AND (t.uom IS NULL OR btrim(t.uom) = '')
               AND p.primary_uom IS NOT NULL
    """)


def downgrade():
    # Tidak dikosongkan lagi: tidak ada cara membedakan yang diisi migrasi ini
    # dari yang diisi pemanggil sesudahnya.
    pass
