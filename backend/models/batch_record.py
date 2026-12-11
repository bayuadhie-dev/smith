"""Batch Record - cetakan terkendali dan lembar terisinya.

Istilah pabriknya (pemilik 2026-12-11):

    MBR - Master Batch Record    cetakan mixing/produksi, punya Revision No.
    PBR - Packaging Batch Record cetakan pengemasan, punya Revision No.
    kopian batch record          satu lembar terisi untuk satu bets.

Kodenya berpola MBR-<produk>-<no urut> dan PBR-<produk>-<no urut>; segmen
tengahnya produk atau mereknya ("MBR-IDM = IDM itu indomaret", "MBF = Mahakam
Beta Farma", merek Octenic). Dua kertas MBR-IDM-01 dan PBR-MBF-01 itu karena itu dua
PRODUK yang berbeda - "yg kamu lihat bukan pasangannya".

IDENTITAS LEMBARNYA ADALAH NOMOR BATCH - "setiap kopian batch record identitas
nyambung ke nomor batch". Untuk satu produk, lembar MBR dan lembar PBR bets
yang sama memakai nomor batch yang sama; itulah yang menyandingkannya. Jadi
nomor batch wajib diisi sejak lembarnya diterbitkan, bukan menyusul saat
ditutup.

    MasterBatchRecord   cetakan: formula (% dan jumlah untuk ukuran bets baku),
                        line clearance, langkah prosedur, spesifikasi.
    BatchRecord         lembar terisi: penimbangan nyata, lot bahan, jam tiap
                        langkah, hasil pH/IR.

Lembar mixing memotong stok KIMIA sebanyak yang ditimbang (pemilik: "Pemakaian
Chemical di MBR tidak perlu rekonsiliasi, cukup diinput sesuai angka yang
ditimbang ke ERP"), lewat dokumen Pemakaian Barang. Kain dan bahan kemas tidak
disentuh di sini - keduanya direkonsiliasi di lembar kemasan.
"""
from datetime import datetime

from . import db

KIND = ('clearance', 'procedure')
STATUS = ('draft', 'selesai', 'dibatalkan')
# Cetakan untuk tahap yang mana - sekaligus menentukan awalan kodenya:
# 'mixing' diawali MBR-, 'kemasan' diawali PBR-.
TAHAP = ('mixing', 'kemasan')


class MasterBatchRecord(db.Model):
    """Formula baku satu produk. Satu baris per dokumen terkendali."""
    __tablename__ = 'master_batch_records'

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(50), unique=True, nullable=False, index=True)   # MBR-<produk>-<no urut>
    title = db.Column(db.String(255), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    base_code = db.Column(db.String(100), nullable=True)                       # FSI/IDM-001-01/26
    revision_no = db.Column(db.String(20), nullable=False, default='0')
    # Cetakan ini untuk tahap mana. Menentukan awalan `code`: MBR- untuk
    # mixing, PBR- untuk kemasan. Keduanya terkendali, isinya yang berbeda.
    stage = db.Column(db.String(20), nullable=False, default='mixing')
    # Ukuran bets baku: jumlah tiap bahan di `items` berlaku untuk ukuran INI.
    batch_size = db.Column(db.Numeric(15, 3), nullable=False)
    batch_uom = db.Column(db.String(20), nullable=False)
    spec_text = db.Column(db.Text, nullable=True)            # "pH 5,0-6,0 · IR 1,0-1,4"
    adjustment_note = db.Column(db.Text, nullable=True)      # langkah kalau di luar spesifikasi
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    approved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    product = db.relationship('Product')
    items = db.relationship('MasterBatchRecordItem', cascade='all, delete-orphan',
                            order_by='MasterBatchRecordItem.line_number', back_populates='formula')
    steps = db.relationship('MasterBatchRecordStep', cascade='all, delete-orphan',
                            order_by='MasterBatchRecordStep.line_number', back_populates='formula')

    def langkah(self, kind):
        return [s for s in self.steps if s.kind == kind]

    def to_dict(self, full=True):
        d = {
            'id': self.id, 'code': self.code, 'title': self.title,
            'product_id': self.product_id,
            'product_name': getattr(self.product, 'name', None) if self.product else None,
            'base_code': self.base_code, 'revision_no': self.revision_no,
            'stage': self.stage,
            'batch_size': float(self.batch_size or 0), 'batch_uom': self.batch_uom,
            'spec_text': self.spec_text, 'adjustment_note': self.adjustment_note,
            'is_active': self.is_active,
            'approved_at': self.approved_at.isoformat() if self.approved_at else None,
            'item_count': len(self.items),
        }
        if full:
            d['items'] = [i.to_dict() for i in self.items]
            d['clearance'] = [s.to_dict() for s in self.langkah('clearance')]
            d['procedure'] = [s.to_dict() for s in self.langkah('procedure')]
        return d


class MasterBatchRecordItem(db.Model):
    """Satu baris formula: bahan, %, dan jumlahnya untuk ukuran bets baku."""
    __tablename__ = 'master_batch_record_items'

    id = db.Column(db.Integer, primary_key=True)
    mbr_id = db.Column(db.Integer, db.ForeignKey('master_batch_records.id', ondelete='CASCADE'),
                       nullable=False, index=True)
    line_number = db.Column(db.Integer, nullable=False)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    item_name = db.Column(db.String(255), nullable=False)
    percentage = db.Column(db.Numeric(10, 4), nullable=True)
    quantity_std = db.Column(db.Numeric(15, 4), nullable=False)
    uom = db.Column(db.String(20), nullable=True)

    formula = db.relationship('MasterBatchRecord', back_populates='items')
    material = db.relationship('Material')

    def to_dict(self):
        return {'id': self.id, 'line_number': self.line_number, 'material_id': self.material_id,
                'item_code': getattr(self.material, 'code', None) if self.material else None,
                'item_name': self.item_name,
                'percentage': float(self.percentage) if self.percentage is not None else None,
                'quantity_std': float(self.quantity_std or 0), 'uom': self.uom}


class MasterBatchRecordStep(db.Model):
    """Line clearance (`clearance`) atau langkah prosedur (`procedure`)."""
    __tablename__ = 'master_batch_record_steps'

    id = db.Column(db.Integer, primary_key=True)
    mbr_id = db.Column(db.Integer, db.ForeignKey('master_batch_records.id', ondelete='CASCADE'),
                       nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False)
    line_number = db.Column(db.Integer, nullable=False)
    text = db.Column(db.Text, nullable=False)
    parameter = db.Column(db.String(100), nullable=True)      # "5 Menit", "15 minutes"

    formula = db.relationship('MasterBatchRecord', back_populates='steps')

    def to_dict(self):
        return {'id': self.id, 'kind': self.kind, 'line_number': self.line_number,
                'text': self.text, 'parameter': self.parameter}


class BatchRecord(db.Model):
    """Satu lembar pembuatan premix yang benar-benar dikerjakan."""
    __tablename__ = 'batch_records'

    id = db.Column(db.Integer, primary_key=True)
    record_number = db.Column(db.String(50), unique=True, nullable=False, index=True)
    mbr_id = db.Column(db.Integer, db.ForeignKey('master_batch_records.id'), nullable=False)
    made_on = db.Column(db.Date, nullable=False, index=True)
    # IDENTITAS lembar ini. Wajib sejak diterbitkan - nomor batch inilah yang
    # menyambungkan lembar mixing dengan lembar kemasan untuk bets yang sama.
    batch_number = db.Column(db.String(100), nullable=False, index=True)
    mixer_number = db.Column(db.String(50), nullable=True)
    batch_size = db.Column(db.Numeric(15, 3), nullable=False)
    batch_uom = db.Column(db.String(20), nullable=False)
    work_order_id = db.Column(db.Integer, db.ForeignKey('work_orders.id'), nullable=True)

    result_ph = db.Column(db.String(50), nullable=True)
    result_ir = db.Column(db.String(50), nullable=True)
    adjustment = db.Column(db.Text, nullable=True)
    aroma_check = db.Column(db.Text, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default='draft')

    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    closed_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    closed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    mbr = db.relationship('MasterBatchRecord')
    work_order = db.relationship('WorkOrder')
    creator = db.relationship('User', foreign_keys=[created_by])
    items = db.relationship('BatchRecordItem', cascade='all, delete-orphan',
                            order_by='BatchRecordItem.line_number',
                            back_populates='record')
    steps = db.relationship('BatchRecordStep', cascade='all, delete-orphan',
                            order_by='BatchRecordStep.line_number',
                            back_populates='record')

    def to_dict(self, full=True):
        d = {
            'id': self.id, 'record_number': self.record_number,
            'mbr_id': self.mbr_id, 'mbr_code': getattr(self.mbr, 'code', None),
            'title': getattr(self.mbr, 'title', None),
            'base_code': getattr(self.mbr, 'base_code', None),
            'spec_text': getattr(self.mbr, 'spec_text', None),
            'adjustment_note': getattr(self.mbr, 'adjustment_note', None),
            'stage': getattr(self.mbr, 'stage', None),
            'made_on': self.made_on.isoformat() if self.made_on else None,
            'batch_number': self.batch_number, 'mixer_number': self.mixer_number,
            'batch_size': float(self.batch_size or 0), 'batch_uom': self.batch_uom,
            'work_order_id': self.work_order_id,
            'wo_number': getattr(self.work_order, 'wo_number', None) if self.work_order else None,
            'result_ph': self.result_ph, 'result_ir': self.result_ir,
            'adjustment': self.adjustment, 'aroma_check': self.aroma_check,
            'notes': self.notes, 'status': self.status,
            'created_by_name': getattr(self.creator, 'full_name', None) if self.creator else None,
            'closed_at': self.closed_at.isoformat() if self.closed_at else None,
        }
        if full:
            d['items'] = [i.to_dict() for i in self.items]
            d['clearance'] = [s.to_dict() for s in self.steps if s.kind == 'clearance']
            d['procedure'] = [s.to_dict() for s in self.steps if s.kind == 'procedure']
        return d


class BatchRecordItem(db.Model):
    """Penimbangan nyata satu bahan, beserta nomor batch bahan yang dipakai."""
    __tablename__ = 'batch_record_items'

    id = db.Column(db.Integer, primary_key=True)
    record_id = db.Column(db.Integer, db.ForeignKey('batch_records.id',
                                                    ondelete='CASCADE'), nullable=False,
                          index=True)
    line_number = db.Column(db.Integer, nullable=False)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    item_name = db.Column(db.String(255), nullable=False)
    percentage = db.Column(db.Numeric(10, 4), nullable=True)
    # Jumlah menurut formula untuk ukuran bets lembar INI (bukan ukuran baku).
    quantity_std = db.Column(db.Numeric(15, 4), nullable=True)
    quantity_weighed = db.Column(db.Numeric(15, 4), nullable=True)
    uom = db.Column(db.String(20), nullable=True)
    material_batch_number = db.Column(db.String(100), nullable=True)
    weighed_by = db.Column(db.String(100), nullable=True)
    checked_by = db.Column(db.String(100), nullable=True)

    record = db.relationship('BatchRecord', back_populates='items')
    material = db.relationship('Material')

    def to_dict(self):
        std = float(self.quantity_std) if self.quantity_std is not None else None
        nyata = float(self.quantity_weighed) if self.quantity_weighed is not None else None
        return {
            'id': self.id, 'line_number': self.line_number, 'material_id': self.material_id,
            'item_code': getattr(self.material, 'code', None) if self.material else None,
            'item_name': self.item_name,
            'percentage': float(self.percentage) if self.percentage is not None else None,
            'quantity_std': std, 'quantity_weighed': nyata, 'uom': self.uom,
            'selisih': None if (std is None or nyata is None) else round(nyata - std, 4),
            'material_batch_number': self.material_batch_number,
            'weighed_by': self.weighed_by, 'checked_by': self.checked_by,
        }


class BatchRecordStep(db.Model):
    """Line clearance yang dicentang, atau langkah prosedur beserta jamnya."""
    __tablename__ = 'batch_record_steps'

    id = db.Column(db.Integer, primary_key=True)
    record_id = db.Column(db.Integer, db.ForeignKey('batch_records.id',
                                                    ondelete='CASCADE'), nullable=False,
                          index=True)
    kind = db.Column(db.String(20), nullable=False)
    line_number = db.Column(db.Integer, nullable=False)
    text = db.Column(db.Text, nullable=False)
    parameter = db.Column(db.String(100), nullable=True)
    done = db.Column(db.Boolean, nullable=False, default=False)
    done_by = db.Column(db.String(100), nullable=True)
    verified_by = db.Column(db.String(100), nullable=True)
    # Jam, bukan waktu lengkap: yang ditulis operator di kertas memang "08:15".
    started_at = db.Column(db.String(20), nullable=True)
    finished_at = db.Column(db.String(20), nullable=True)

    record = db.relationship('BatchRecord', back_populates='steps')

    def to_dict(self):
        return {'id': self.id, 'kind': self.kind, 'line_number': self.line_number,
                'text': self.text, 'parameter': self.parameter, 'done': bool(self.done),
                'done_by': self.done_by, 'verified_by': self.verified_by,
                'started_at': self.started_at, 'finished_at': self.finished_at}
