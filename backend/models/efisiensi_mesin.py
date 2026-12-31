"""Machine efficiency report, one row per WO per shift, entered apart from the output (owner, 2026-12-30)."""
from datetime import datetime

from . import db


class MachineEfficiency(db.Model):
    """Never moves stock or money, so it may be filled in before the output or after the batch is closed."""
    __tablename__ = 'machine_efficiencies'
    __table_args__ = (db.UniqueConstraint('production_batch_id', 'tanggal', 'shift', name='uq_machine_efficiency'),)

    id = db.Column(db.Integer, primary_key=True)
    tanggal = db.Column(db.Date, nullable=False, index=True)
    shift = db.Column(db.Integer, nullable=False)
    production_batch_id = db.Column(db.Integer, db.ForeignKey('production_batches.id', ondelete='CASCADE'), nullable=False)
    machine_id = db.Column(db.Integer, db.ForeignKey('machines.id'), nullable=True, index=True)
    jam_shift = db.Column(db.Numeric(5, 2), nullable=False)
    output_mesin = db.Column(db.Numeric(15, 2), nullable=False)
    speed = db.Column(db.Numeric(15, 2), nullable=True)
    kapasitas_per_jam = db.Column(db.Numeric(15, 2), nullable=True)   # as it was when the row was saved
    efisiensi = db.Column(db.Numeric(7, 2), nullable=True)
    jumlah_orang = db.Column(db.Integer, nullable=True)
    downtime_rinci = db.Column(db.JSON, nullable=False, default=list)  # [{kategori, keterangan, frekuensi, menit, no_wo}]
    downtime_menit = db.Column(db.Integer, nullable=False, default=0)
    catatan = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    updated_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    batch = db.relationship('ProductionBatch')
    machine = db.relationship('Machine')
