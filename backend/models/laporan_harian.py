"""Daily production report for the president director: output, consumption, trouble.

A report only (owner, 2026-12-30). It never moves stock and never posts a
journal; the SPK per batch screens stay the official record.
"""
from datetime import datetime

from . import db


class DailyProductionReport(db.Model):
    """One machine, one product, one shift."""
    __tablename__ = 'daily_production_reports'
    __table_args__ = (db.UniqueConstraint('tanggal', 'shift', 'machine_id', 'product_id', name='uq_daily_production_report'),)

    id = db.Column(db.Integer, primary_key=True)
    tanggal = db.Column(db.Date, nullable=False, index=True)
    shift = db.Column(db.Integer, nullable=False)
    machine_id = db.Column(db.Integer, db.ForeignKey('machines.id'), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=False)
    production_batch_id = db.Column(db.Integer, db.ForeignKey('production_batches.id', ondelete='SET NULL'), nullable=True)
    operator = db.Column(db.String(300), nullable=True)
    mtc = db.Column(db.String(300), nullable=True)
    uom = db.Column(db.String(20), nullable=True)
    grade_a = db.Column(db.Numeric(15, 2), nullable=False, default=0)
    grade_b = db.Column(db.Numeric(15, 2), nullable=False, default=0)
    grade_c = db.Column(db.Numeric(15, 2), nullable=False, default=0)
    setting_pack = db.Column(db.Numeric(15, 2), nullable=False, default=0)
    # {kain|ingredient|packaging: {konsumsi, satuan, kebutuhan}}; kebutuhan is the BOM need when it was saved
    bahan = db.Column(db.JSON, nullable=False, default=dict)
    trouble = db.Column(db.JSON, nullable=False, default=list)  # [{awal, akhir, menit, issue, bagian}]
    trouble_menit = db.Column(db.Integer, nullable=False, default=0)
    catatan = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    updated_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    machine = db.relationship('Machine')
    product = db.relationship('Product')
    batch = db.relationship('ProductionBatch')
