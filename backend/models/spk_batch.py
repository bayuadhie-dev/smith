"""Batch SPK: production settings, batch closing and finished goods transfer orders.

One SPK is one batch is one mixing (owner, 2026-12-22). The batch itself is
ProductionBatch with jenis_spk filled in; shift output is ProductionRecord.
"""
from datetime import datetime

from . import db


class MixingTank(db.Model):
    __tablename__ = 'mixing_tanks'

    id = db.Column(db.Integer, primary_key=True)
    nama = db.Column(db.String(100), nullable=False)
    volume = db.Column(db.Numeric(15, 2), nullable=True)  # working volume in litres; NULL = not measured yet
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ProductProductionSetting(db.Model):
    """What PPIC fills in once per product; machine capacity lives in ProductionRecipe."""
    __tablename__ = 'product_production_settings'

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id', ondelete='CASCADE'), unique=True, nullable=False)
    isi_karton = db.Column(db.Integer, nullable=True)
    larutan_per_karton = db.Column(db.Numeric(15, 6), nullable=True)  # litres
    tank_id = db.Column(db.Integer, db.ForeignKey('mixing_tanks.id'), nullable=True)
    umur_simpan_bulan = db.Column(db.Integer, nullable=True)
    updated_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    product = db.relationship('Product')
    tank = db.relationship('MixingTank')


class FGTransferOrder(db.Model):
    """Finished goods waiting in Staging FG for the warehouse to count and accept.

    menunggu -> dikonfirmasi; kurang = the warehouse counted less and asked
    production to bring the rest; dibatalkan = production has to correct the
    shift output, which issues a new TO.
    """
    __tablename__ = 'fg_transfer_orders'

    id = db.Column(db.Integer, primary_key=True)
    nomor = db.Column(db.String(50), unique=True, nullable=False, index=True)
    production_record_id = db.Column(db.Integer, db.ForeignKey('production_records.id', ondelete='CASCADE'),
                                     nullable=False, index=True)
    production_batch_id = db.Column(db.Integer, db.ForeignKey('production_batches.id'), nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=False)
    quantity = db.Column(db.Numeric(18, 4), nullable=False)
    karton = db.Column(db.Integer, nullable=False)
    fisik_karton = db.Column(db.Integer, nullable=True)
    status = db.Column(db.String(20), nullable=False, default='menunggu', index=True)
    from_location_id = db.Column(db.Integer, db.ForeignKey('warehouse_locations.id'), nullable=False)
    to_location_id = db.Column(db.Integer, db.ForeignKey('warehouse_locations.id'), nullable=False)
    catatan = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    confirmed_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    confirmed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    record = db.relationship('ProductionRecord')
    batch = db.relationship('ProductionBatch')
    product = db.relationship('Product')
    to_location = db.relationship('WarehouseLocation', foreign_keys=[to_location_id])
    confirmer = db.relationship('User', foreign_keys=[confirmed_by])


class BatchClosing(db.Model):
    """One consumption posting of a batch: closing it, or a month-end cut-off."""
    __tablename__ = 'batch_closings'

    id = db.Column(db.Integer, primary_key=True)
    production_batch_id = db.Column(db.Integer, db.ForeignKey('production_batches.id'), nullable=False, index=True)
    jenis = db.Column(db.String(20), nullable=False)  # tutup / akhir_bulan
    tanggal = db.Column(db.Date, nullable=False)
    total_fg = db.Column(db.Numeric(18, 4), nullable=False, default=0)
    material_usage_id = db.Column(db.Integer, db.ForeignKey('material_usages.id'), nullable=True)
    # Amounts posted by THIS document; month-end amounts are not repeated on closing.
    nilai_fg = db.Column(db.Numeric(18, 2), nullable=False, default=0)
    nilai_waste = db.Column(db.Numeric(18, 2), nullable=False, default=0)
    nilai_development = db.Column(db.Numeric(18, 2), nullable=False, default=0)
    nilai_satuan = db.Column(db.Numeric(18, 6), nullable=False, default=0)  # cost per pack after this posting
    status = db.Column(db.String(20), nullable=False, default='posted')
    alasan_batal = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    batch = db.relationship('ProductionBatch')
    material_usage = db.relationship('MaterialUsage')
    items = db.relationship('BatchClosingItem', cascade='all, delete-orphan', order_by='BatchClosingItem.id',
                            lazy='selectin')


class BatchClosingItem(db.Model):
    __tablename__ = 'batch_closing_items'

    id = db.Column(db.Integer, primary_key=True)
    closing_id = db.Column(db.Integer, db.ForeignKey('batch_closings.id', ondelete='CASCADE'), nullable=False, index=True)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    nama = db.Column(db.String(255), nullable=False)
    uom = db.Column(db.String(20), nullable=True)
    bom_key = db.Column(db.String(20), nullable=True)  # BOM line this row fulfils ('m12'/'p5'); NULL = extra material
    teoritis = db.Column(db.Numeric(18, 4), nullable=False, default=0)
    aktual = db.Column(db.Numeric(18, 4), nullable=False, default=0)  # taken by this document
    waste = db.Column(db.Numeric(18, 4), nullable=False, default=0)
    nilai = db.Column(db.Numeric(18, 2), nullable=False, default=0)
    nilai_waste = db.Column(db.Numeric(18, 2), nullable=False, default=0)
    lots = db.Column(db.JSON, nullable=True)  # [{location_id, lot, qty}]
