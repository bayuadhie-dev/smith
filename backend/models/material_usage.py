"""Pemakaian Barang - produksi mencatat bahan yang benar-benar dipakai.

Dokumen ketiga pada rantai bahan, mengikuti bentuk Accurate (Pengambilan Bahan
Baku):

    Permintaan Barang   produksi minta ke gudang
    Kirim Barang        gudang mengeluarkan dari gudang penyimpanan
    Terima Barang       Area Produksi menerimanya - stok pindah lokasi, TANPA jurnal
    Pemakaian Barang    yang benar-benar dipakai - DI SINI jurnalnya
                        (Dr Persediaan Barang Dalam Proses / Cr Persediaan)

Sampai 2026-12-10 ketiga tahap pertama diringkas jadi satu tombol "Keluarkan"
pada Permintaan Barang: stok dipotong FIFO langsung dari gudang penyimpanan dan
langsung dijurnal sebagai pemakaian. Akibatnya bahan yang baru diantar sudah
terhitung terpakai, Area Produksi tidak pernah berisi apa pun, dan selisih
antara yang diambil dan yang benar-benar dipakai tidak pernah kelihatan.

Dibuat 2026-12-10 atas permintaan pemilik (Lisa minta mirip Accurate).
"""
from datetime import datetime

from . import db

STATUS = ('posted', 'cancelled')


class MaterialUsage(db.Model):
    __tablename__ = 'material_usages'

    id = db.Column(db.Integer, primary_key=True)
    usage_number = db.Column(db.String(50), unique=True, nullable=False, index=True)
    # Tanggal kejadiannya, bukan tanggal pencatatannya - mutasinya dan jurnalnya
    # ikut tanggal ini.
    usage_date = db.Column(db.Date, nullable=False, index=True)

    work_order_id = db.Column(db.Integer, db.ForeignKey('work_orders.id'), nullable=True, index=True)
    production_batch_id = db.Column(db.Integer, db.ForeignKey('production_batches.id'),
                                    nullable=True, index=True)
    # Dipakai dari lokasi mana - harus lokasi di zona produksi, karena bahan
    # yang belum diserahkan ke produksi belum boleh dipakai.
    from_location_id = db.Column(db.Integer, db.ForeignKey('warehouse_locations.id'), nullable=False)

    notes = db.Column(db.Text, nullable=True)
    # produksi: Dr BDP. development: Dr beban R&D (sampel stabilitas, trial) - biaya
    # development terpisah dari HPP, boleh mengambil barang jadi (pemilik 2026-12-21).
    tujuan = db.Column(db.String(20), nullable=False, default='produksi', server_default='produksi')
    total_cost = db.Column(db.Numeric(18, 2), nullable=False, default=0)
    status = db.Column(db.String(20), nullable=False, default='posted', index=True)
    journal_number = db.Column(db.String(50), nullable=True)

    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    cancelled_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    cancelled_at = db.Column(db.DateTime, nullable=True)
    cancel_reason = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    from_location = db.relationship('WarehouseLocation')
    work_order = db.relationship('WorkOrder')
    creator = db.relationship('User', foreign_keys=[created_by])
    items = db.relationship('MaterialUsageItem', back_populates='usage',
                            cascade='all, delete-orphan', order_by='MaterialUsageItem.line_number')

    def to_dict(self, with_items=True):
        d = {
            'id': self.id, 'usage_number': self.usage_number,
            'usage_date': self.usage_date.isoformat() if self.usage_date else None,
            'work_order_id': self.work_order_id,
            'wo_number': getattr(self.work_order, 'wo_number', None) if self.work_order else None,
            'production_batch_id': self.production_batch_id,
            'from_location_id': self.from_location_id,
            'from_label': (f'{self.from_location.zone.name} / {self.from_location.location_code}'
                           if self.from_location and getattr(self.from_location, 'zone', None)
                           else getattr(self.from_location, 'location_code', None)),
            'notes': self.notes, 'total_cost': float(self.total_cost or 0),
            'tujuan': self.tujuan or 'produksi',
            'status': self.status, 'journal_number': self.journal_number,
            'created_by_name': getattr(self.creator, 'full_name', None) if self.creator else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'cancel_reason': self.cancel_reason,
        }
        if with_items:
            d['items'] = [i.to_dict() for i in self.items]
        return d

    def __repr__(self):
        return f'<MaterialUsage {self.usage_number}>'


class MaterialUsageItem(db.Model):
    __tablename__ = 'material_usage_items'

    id = db.Column(db.Integer, primary_key=True)
    usage_id = db.Column(db.Integer, db.ForeignKey('material_usages.id', ondelete='CASCADE'),
                         nullable=False, index=True)
    line_number = db.Column(db.Integer, nullable=False)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    # Permintaan yang jadi dasar bahan ini ada di produksi - boleh kosong untuk
    # pemakaian yang tidak berangkat dari permintaan mana pun.
    material_issue_item_id = db.Column(db.Integer, db.ForeignKey('material_issue_items.id'),
                                       nullable=True)
    # Asal baris ini. Kosong = ikut `MaterialUsage.from_location_id`. Ada karena
    # satu dokumen pemakaian mengambil dari dua tempat sekaligus: chemical dari
    # Gudang Chemical, kain dan kemasan dari Area Produksi (pemilik 2026-12-11).
    from_location_id = db.Column(db.Integer, db.ForeignKey('warehouse_locations.id'),
                                 nullable=True)
    item_name = db.Column(db.String(255), nullable=False)
    batch_number = db.Column(db.String(100), nullable=True)
    uom = db.Column(db.String(20), nullable=True)
    quantity = db.Column(db.Numeric(18, 4), nullable=False)
    unit_cost = db.Column(db.Numeric(18, 4), nullable=False, default=0)
    total_cost = db.Column(db.Numeric(18, 2), nullable=False, default=0)
    notes = db.Column(db.String(255), nullable=True)

    usage = db.relationship('MaterialUsage', back_populates='items')
    from_location = db.relationship('WarehouseLocation')
    material = db.relationship('Material')
    product = db.relationship('Product')

    def to_dict(self):
        barang = self.material or self.product
        return {
            'id': self.id, 'line_number': self.line_number,
            'material_id': self.material_id, 'product_id': self.product_id,
            'item_code': getattr(barang, 'code', None),
            'item_name': self.item_name, 'batch_number': self.batch_number,
            'uom': self.uom, 'quantity': float(self.quantity or 0),
            'from_location_id': self.from_location_id,
            'from_label': (f'{self.from_location.zone.name} / {self.from_location.location_code}'
                           if self.from_location and getattr(self.from_location, 'zone', None)
                           else None),
            'unit_cost': float(self.unit_cost or 0), 'total_cost': float(self.total_cost or 0),
            'notes': self.notes,
        }

    def __repr__(self):
        return f'<MaterialUsageItem {self.item_name}>'
