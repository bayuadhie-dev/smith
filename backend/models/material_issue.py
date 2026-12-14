from datetime import datetime
from . import db

class MaterialIssue(db.Model):
    """Material issue for production work orders"""
    __tablename__ = 'material_issues'
    
    id = db.Column(db.Integer, primary_key=True)
    issue_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    work_order_id = db.Column(db.Integer, db.ForeignKey('work_orders.id'), nullable=True)
    sales_order_id = db.Column(db.Integer, db.ForeignKey('sales_orders.id'), nullable=True)
    production_plan_id = db.Column(db.Integer, db.ForeignKey('production_plans.id'), nullable=True)
    # SPK-triggered staging (2026-08-24) - precise link to the batch whose SPK issuance
    # created this. A WorkOrder can have several ProductionBatch/SPK, so work_order_id
    # alone can't disambiguate which SPK a staging request came from.
    production_batch_id = db.Column(db.Integer, db.ForeignKey('production_batches.id'), nullable=True)
    # Trial R&D: bahannya keluar lewat dokumen yang sama dengan produksi supaya
    # gudang tahu barang diambil dan stoknya berkurang pada saat diserahkan.
    rnd_formula_id = db.Column(db.Integer, db.ForeignKey('rnd_formulas.id'), nullable=True)
    rnd_experiment_id = db.Column(db.Integer, db.ForeignKey('rnd_experiments.id'), nullable=True)
    # Where this MaterialIssue came from: 'manual' (staf minta manual), 'auto_reserve'
    # (dibuat otomatis saat SO confirmed / Plan approved / WO released), or 'spk' (dibuat
    # otomatis saat SPK batch terbit - SPK_STAGING_BAHAN_BAKU_RENCANA_TEKNIS.md)
    trigger_source = db.Column(db.String(20), nullable=False, default='manual')
    issue_date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    requested_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    approved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    issued_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    
    # Status and workflow
    status = db.Column(db.String(50), nullable=False, default='pending')  # pending, approved, issued, cancelled
    priority = db.Column(db.String(20), nullable=False, default='normal')  # low, normal, high, urgent
    
    # Gudang yang diminta MENGIRIM, dan gudang tujuannya. Di Accurate inilah
    # isian utama Permintaan Barang bertipe "Kirim Barang"; dokumen kita dulu
    # tidak punya tempatnya sama sekali, jadi "minta dikirim dari gudang mana"
    # baru terjawab belakangan saat Pemindahan Barang dibuat.
    from_zone_id = db.Column(db.Integer, db.ForeignKey('warehouse_zones.id'), nullable=True)
    to_zone_id = db.Column(db.Integer, db.ForeignKey('warehouse_zones.id'), nullable=True)

    # Issue details
    issue_type = db.Column(db.String(50), nullable=False, default='production')  # production, maintenance, rework
    department = db.Column(db.String(100), nullable=True)
    cost_center = db.Column(db.String(100), nullable=True)
    
    # Dates
    required_date = db.Column(db.DateTime, nullable=True)
    approved_date = db.Column(db.DateTime, nullable=True)
    issued_date = db.Column(db.DateTime, nullable=True)
    
    # Additional information
    notes = db.Column(db.Text, nullable=True)
    special_instructions = db.Column(db.Text, nullable=True)

    # Receipt confirmation by Production (checklist terima — kebutuhan A)
    # Set only once ALL items on this document have received_quantity filled.
    received_confirmed_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    received_confirmed_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    from_zone = db.relationship('WarehouseZone', foreign_keys=[from_zone_id])
    to_zone = db.relationship('WarehouseZone', foreign_keys=[to_zone_id])
    work_order = db.relationship('WorkOrder')
    sales_order = db.relationship('SalesOrder')
    production_plan = db.relationship('ProductionPlan')
    production_batch = db.relationship('ProductionBatch')
    rnd_formula = db.relationship('RNDFormula')
    rnd_experiment = db.relationship('RNDExperiment')
    requested_by_user = db.relationship('User', foreign_keys=[requested_by])
    approved_by_user = db.relationship('User', foreign_keys=[approved_by])
    issued_by_user = db.relationship('User', foreign_keys=[issued_by])
    received_confirmed_by_user = db.relationship('User', foreign_keys=[received_confirmed_by])
    items = db.relationship('MaterialIssueItem', back_populates='material_issue', cascade='all, delete-orphan')
    
    def __repr__(self):
        return f'<MaterialIssue {self.issue_number} - {self.status}>'
    
    @property
    def total_items(self):
        return len(self.items)
    
    @property
    def total_cost(self):
        return sum(item.total_cost for item in self.items if item.total_cost)

class MaterialIssueItem(db.Model):
    """Individual items in a material issue"""
    __tablename__ = 'material_issue_items'
    
    id = db.Column(db.Integer, primary_key=True)
    material_issue_id = db.Column(db.Integer, db.ForeignKey('material_issues.id', ondelete='CASCADE'), nullable=False)
    line_number = db.Column(db.Integer, nullable=False)
    
    # Material details
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    description = db.Column(db.Text, nullable=False)
    
    # Quantities
    required_quantity = db.Column(db.Numeric(15, 2), nullable=False)
    issued_quantity = db.Column(db.Numeric(15, 2), default=0)
    returned_quantity = db.Column(db.Numeric(15, 2), default=0)
    # Qty confirmed by Production at receipt checklist (kebutuhan A) — may differ
    # from issued_quantity (system-sent) if there's a physical discrepancy.
    received_quantity = db.Column(db.Numeric(15, 2), nullable=True, default=None)
    receive_note = db.Column(db.Text, nullable=True)
    # Snapshot of FIFO reservation outcome for this item: none/full/partial/insufficient
    reservation_status = db.Column(db.String(20), nullable=False, default='none')
    # Actual qty reserved via fifo_reserve_stock (<= required_quantity; equals
    # required_quantity when reservation_status='full', 0 when 'insufficient').
    # Needed so fifo_release_reservation() releases the exact reserved amount,
    # not just a guess from required_quantity - matters most for 'partial'.
    reserved_quantity = db.Column(db.Numeric(15, 2), nullable=True, default=0)
    uom = db.Column(db.String(20), nullable=False)
    # Satuan yang DIPILIH orang saat mengisi (mis. 2 ROL). Jumlah di kolom
    # utama tetap dalam satuan dasar barang (16.000 PCS) - stok bergerak dari
    # sana; ini hanya supaya dokumen terbaca seperti yang diminta.
    entered_qty = db.Column(db.Numeric(15, 4), nullable=True)
    entered_uom = db.Column(db.String(20), nullable=True)
    # Kolom "Spesifikasi" pada bon kertas FRM-PIC-06 - ukuran, warna, atau
    # keterangan teknis yang membedakan barang bernama sama.
    specification = db.Column(db.String(255), nullable=True)
    # "Opening Balance" pada blok INVENTORY STOCK DATA: stok barang ini di
    # GUDANG PENGIRIM pada saat permintaannya dibuat. Dicatat sekali, tidak
    # dihitung ulang - supaya pembelian atau permintaan lain yang terjadi
    # belakangan tidak mengubah angka yang sudah ditandatangani di kertas.
    opening_balance = db.Column(db.Numeric(15, 2), nullable=True)
    # "Tgl Diminta" - kapan barang baris INI dibutuhkan. Di Accurate tanggalnya
    # per baris, bukan satu untuk seluruh dokumen: satu permintaan bisa memuat
    # bahan yang dipakai hari ini dan kemasan yang baru dipakai minggu depan.
    required_date = db.Column(db.Date, nullable=True)

    # Inventory details
    warehouse_location_id = db.Column(db.Integer, db.ForeignKey('warehouse_locations.id'), nullable=True)
    batch_number = db.Column(db.String(100), nullable=True)
    lot_number = db.Column(db.String(100), nullable=True)
    serial_number = db.Column(db.String(100), nullable=True)
    
    # Cost information
    unit_cost = db.Column(db.Numeric(15, 4), nullable=True)
    total_cost = db.Column(db.Numeric(15, 2), nullable=True)
    
    # Status
    status = db.Column(db.String(50), nullable=False, default='pending')  # pending, issued, partial, returned
    
    # Additional information
    notes = db.Column(db.Text, nullable=True)
    substitute_material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    material_issue = db.relationship('MaterialIssue', back_populates='items')
    material = db.relationship('Material', foreign_keys=[material_id])
    product = db.relationship('Product')
    warehouse_location = db.relationship('WarehouseLocation')
    substitute_material = db.relationship('Material', foreign_keys=[substitute_material_id])
    
    def __repr__(self):
        return f'<MaterialIssueItem {self.line_number} - {self.required_quantity} {self.uom}>'
    
    @property
    def pending_quantity(self):
        return self.required_quantity - self.issued_quantity

    @property
    def is_fully_issued(self):
        # fix_report_3.md (2026-10-02): issue_materials() accumulates
        # issued_quantity via Python float arithmetic across possibly
        # several FIFO batches, which can land a hair below the exact
        # Decimal required_quantity from pure floating-point rounding even
        # when the full amount was issued in substance - found via a real
        # production run where every item's issued_quantity matched
        # required_quantity exactly in the API response, yet this property
        # (strict >=) still said 'not fully issued', leaving the item/
        # MaterialIssue status stuck at 'partial' forever. Small tolerance
        # matches the 2-decimal-place precision these columns are stored at.
        return float(self.issued_quantity or 0) >= float(self.required_quantity or 0) - 0.01

    @property
    def is_partially_issued(self):
        return self.issued_quantity > 0 and not self.is_fully_issued

class MaterialReturn(db.Model):
    """Material return from production"""
    __tablename__ = 'material_returns'
    
    id = db.Column(db.Integer, primary_key=True)
    return_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    material_issue_id = db.Column(db.Integer, db.ForeignKey('material_issues.id'), nullable=False)
    return_date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    returned_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    received_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    
    # Return details
    return_type = db.Column(db.String(50), nullable=False)  # unused, defective, excess
    reason = db.Column(db.String(200), nullable=True)
    condition = db.Column(db.String(50), nullable=False)  # good, damaged, expired
    
    # Status
    status = db.Column(db.String(50), nullable=False, default='pending')  # pending, received, processed
    
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    material_issue = db.relationship('MaterialIssue')
    returned_by_user = db.relationship('User', foreign_keys=[returned_by])
    received_by_user = db.relationship('User', foreign_keys=[received_by])
    items = db.relationship('MaterialReturnItem', back_populates='material_return', cascade='all, delete-orphan')
    
    def __repr__(self):
        return f'<MaterialReturn {self.return_number} - {self.return_type}>'

class MaterialReturnItem(db.Model):
    """Individual items in a material return"""
    __tablename__ = 'material_return_items'
    
    id = db.Column(db.Integer, primary_key=True)
    material_return_id = db.Column(db.Integer, db.ForeignKey('material_returns.id', ondelete='CASCADE'), nullable=False)
    material_issue_item_id = db.Column(db.Integer, db.ForeignKey('material_issue_items.id'), nullable=False)
    
    # Return quantities
    returned_quantity = db.Column(db.Numeric(15, 2), nullable=False)
    accepted_quantity = db.Column(db.Numeric(15, 2), default=0)
    rejected_quantity = db.Column(db.Numeric(15, 2), default=0)
    uom = db.Column(db.String(20), nullable=False)
    
    # Condition details
    condition = db.Column(db.String(50), nullable=False)  # good, damaged, expired
    disposition = db.Column(db.String(50), nullable=True)  # restock, scrap, rework, quarantine
    
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationships
    material_return = db.relationship('MaterialReturn', back_populates='items')
    material_issue_item = db.relationship('MaterialIssueItem')
    
    def __repr__(self):
        return f'<MaterialReturnItem {self.returned_quantity} {self.uom} - {self.condition}>'
