"""Surat jalan versi uji coba (2026-12-17), untuk dibahas dengan Pak Hizkia.

Terpisah dari ShippingOrder dengan sengaja: ShippingOrder memotong stok saat
dibuat, sedangkan alur yang diusulkan memotong stok saat gudang menandai barang
keluar, dan itu belum disetujui. Di versi ini STOK TIDAK PERNAH DIPOTONG.

Alur: Sales menyusun (draft) -> dikirim ke gudang (di_gudang) -> gudang
mencentang tiap baris lalu menandai keluar (keluar). Gudang bisa
mengembalikan ke Sales. Tidak ada harga di tabel ini.
"""
from datetime import datetime

from . import db


class SuratJalanUji(db.Model):
    __tablename__ = 'surat_jalan_uji'

    id = db.Column(db.Integer, primary_key=True)
    nomor = db.Column(db.String(40), unique=True, nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'), nullable=False)
    tanggal_kirim = db.Column(db.Date, nullable=False)
    bentuk = db.Column(db.String(10), nullable=False, default='ringkas')     # ringkas | rinci
    ekspedisi = db.Column(db.String(200), nullable=True)                     # penerima di surat jalan kalau lewat ekspedisi
    alamat_tujuan = db.Column(db.Text, nullable=True)
    lampiran = db.Column(db.JSON, nullable=True)                             # {"po": true, "invoice": true, "packing_list": false}
    catatan = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default='draft')      # draft | di_gudang | keluar | batal
    alasan_kembali = db.Column(db.Text, nullable=True)
    sopir = db.Column(db.String(150), nullable=True)
    no_polisi = db.Column(db.String(30), nullable=True)
    amplop_cek = db.Column(db.JSON, nullable=True)                           # {"<po>": true}
    dibuat_oleh = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    dikeluarkan_oleh = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    dikeluarkan_pada = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    customer = db.relationship('Customer')
    baris = db.relationship('SuratJalanUjiBaris', back_populates='surat_jalan', cascade='all, delete-orphan',
                            order_by='SuratJalanUjiBaris.urutan')


class SuratJalanUjiBaris(db.Model):
    """Satu baris = satu PO x satu barang x satu batch (rentang karton)."""
    __tablename__ = 'surat_jalan_uji_baris'

    id = db.Column(db.Integer, primary_key=True)
    surat_jalan_id = db.Column(db.Integer, db.ForeignKey('surat_jalan_uji.id', ondelete='CASCADE'), nullable=False, index=True)
    urutan = db.Column(db.Integer, nullable=False)
    sales_order_item_id = db.Column(db.Integer, db.ForeignKey('sales_order_items.id'), nullable=False)
    po_number = db.Column(db.String(100), nullable=True)
    qty = db.Column(db.Numeric(15, 2), nullable=False)
    uom = db.Column(db.String(20), nullable=True)
    karton = db.Column(db.Numeric(12, 2), nullable=True)
    berat_kg = db.Column(db.Numeric(12, 3), nullable=True)
    kubikasi_m3 = db.Column(db.Numeric(12, 4), nullable=True)
    batch = db.Column(db.String(100), nullable=True)
    karton_dari = db.Column(db.Integer, nullable=True)
    karton_sampai = db.Column(db.Integer, nullable=True)
    exp = db.Column(db.String(40), nullable=True)
    dicek = db.Column(db.Boolean, nullable=False, default=False)

    surat_jalan = db.relationship('SuratJalanUji', back_populates='baris')
    sales_order_item = db.relationship('SalesOrderItem')
