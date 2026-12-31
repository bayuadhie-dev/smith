from datetime import datetime
from . import db

class Supplier(db.Model):
    __tablename__ = 'suppliers'
    
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(50), unique=True, nullable=False, index=True)
    company_name = db.Column(db.String(255), nullable=False, index=True)
    contact_person = db.Column(db.String(200), nullable=True)
    email = db.Column(db.String(120), nullable=True)
    phone = db.Column(db.String(50), nullable=True)
    mobile = db.Column(db.String(50), nullable=True)
    fax = db.Column(db.String(50), nullable=True)
    website = db.Column(db.String(200), nullable=True)
    tax_id = db.Column(db.String(100), nullable=True)
    address = db.Column(db.Text, nullable=True)  # alamat perusahaan
    tax_address = db.Column(db.Text, nullable=True)  # alamat pajak (sesuai NPWP/faktur pajak)
    city = db.Column(db.String(100), nullable=True)
    state = db.Column(db.String(100), nullable=True)
    country = db.Column(db.String(100), nullable=True)
    postal_code = db.Column(db.String(20), nullable=True)
    payment_terms_days = db.Column(db.Integer, default=30)
    ppn_code = db.Column(db.String(1), nullable=True)  # jenis PPN pemasok: Y/A/B/L (lihat utils/tax_helpers)
    credit_limit = db.Column(db.Numeric(15, 2), default=0.0)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    supplier_type = db.Column(db.String(50), nullable=True)  # manufacturer, distributor, trader
    currency = db.Column(db.String(10), nullable=False, default='IDR', server_default='IDR')  # mata uang utama pemasok; PO baru mengikuti
    supplier_subtype = db.Column(db.String(100), nullable=True)  # jenis rinci di dalam kategori (mis. STICKER, CARTON BOX, PHMB)
    rating = db.Column(db.String(20), nullable=True)  # A, B, C
    lead_time_days = db.Column(db.Integer, default=0)

    # Account Preferences: overrides GlobalAccountDefault('accounts_payable')
    # when set. Per Accurate's pattern, accounts payable is resolved per-
    # supplier, not per-module.
    akun_hutang_usaha_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)

    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    materials = db.relationship('Material', back_populates='supplier')
    purchase_orders = db.relationship('PurchaseOrder', back_populates='supplier', cascade='all, delete-orphan')
    
    def __repr__(self):
        return f'<Supplier {self.code} - {self.company_name}>'

class PurchaseOrder(db.Model):
    __tablename__ = 'purchase_orders'
    
    id = db.Column(db.Integer, primary_key=True)
    po_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id', ondelete='CASCADE'), nullable=False)
    order_date = db.Column(db.Date, nullable=False, index=True)
    required_date = db.Column(db.Date, nullable=True)
    expected_date = db.Column(db.Date, nullable=True)
    delivery_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(50), nullable=False, default='draft')  # draft, sent, confirmed, partial, received, closed, cancelled
    closed_at = db.Column(db.DateTime, nullable=True)        # PO ditutup: sisa barang tidak akan datang lagi
    closed_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    close_reason = db.Column(db.String(500), nullable=True)
    priority = db.Column(db.String(20), nullable=False, default='normal')  # low, normal, high, urgent
    supplier_quote_number = db.Column(db.String(100), nullable=True)
    payment_terms = db.Column(db.String(100), nullable=True)
    payment_method = db.Column(db.String(50), nullable=True)
    delivery_address = db.Column(db.Text, nullable=True)
    shipping_method = db.Column(db.String(100), nullable=True)
    shipping_cost = db.Column(db.Numeric(15, 2), default=0)
    subtotal = db.Column(db.Numeric(15, 2), default=0)
    tax_amount = db.Column(db.Numeric(15, 2), default=0)
    discount_amount = db.Column(db.Numeric(15, 2), default=0)
    total_amount = db.Column(db.Numeric(15, 2), default=0)
    is_taxable = db.Column(db.Boolean, nullable=False, default=False, server_default='false')      # Kena Pajak
    tax_inclusive = db.Column(db.Boolean, nullable=False, default=False, server_default='false')   # Total termasuk pajak
    ppn_code = db.Column(db.String(1), nullable=True)                                             # Y/A/B/L
    # Multi-currency (2026-10-19, po_multicurrency_plan.md): amounts above
    # are in `currency`. exchange_rate (<currency> -> IDR) is locked once at
    # PO approval from utils/exchange_rates.get_current_rate and is the single
    # rate used by GRN costing and invoices from this PO. IDR => 1.
    currency = db.Column(db.String(10), nullable=False, default='IDR', server_default='IDR')
    exchange_rate = db.Column(db.Numeric(15, 6), nullable=False, default=1, server_default='1')
    # 'auto' (exchange_rates feed) or 'manual' (user-entered when the feed had
    # no rate, after confirming the real rate). NULL = not locked yet / legacy.
    exchange_rate_source = db.Column(db.String(10), nullable=True)
    # Kurs manual yang diisi user di form PO (draft); dikunci menggantikan kurs otomatis saat submit approval.
    manual_exchange_rate = db.Column(db.Numeric(15, 6), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    internal_notes = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    approved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    supplier = db.relationship('Supplier', back_populates='purchase_orders')
    items = db.relationship('PurchaseOrderItem', back_populates='purchase_order', cascade='all, delete-orphan')
    grn_records = db.relationship('GoodsReceivedNote', back_populates='purchase_order')
    created_by_user = db.relationship('User', foreign_keys=[created_by])
    approved_by_user = db.relationship('User', foreign_keys=[approved_by])
    
    def __repr__(self):
        return f'<PurchaseOrder {self.po_number}>'

class PurchaseOrderItem(db.Model):
    __tablename__ = 'purchase_order_items'
    
    id = db.Column(db.Integer, primary_key=True)
    po_id = db.Column(db.Integer, db.ForeignKey('purchase_orders.id', ondelete='CASCADE'), nullable=False)
    line_number = db.Column(db.Integer, nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    description = db.Column(db.Text, nullable=True)
    quantity = db.Column(db.Numeric(15, 2), nullable=False)
    uom = db.Column(db.String(20), nullable=False)
    unit_price = db.Column(db.Numeric(15, 2), nullable=False)
    discount_percent = db.Column(db.Numeric(5, 2), default=0)
    discount_amount = db.Column(db.Numeric(15, 2), default=0)
    tax_percent = db.Column(db.Numeric(5, 2), default=0)
    tax_amount = db.Column(db.Numeric(15, 2), default=0)
    ppn_code = db.Column(db.String(1), nullable=True)  # kosong = ikut PO; Y/A/B/L = jenis PPN baris; N = tanpa PPN
    total_price = db.Column(db.Numeric(15, 2), nullable=False)
    quantity_received = db.Column(db.Numeric(15, 2), default=0)
    quantity_invoiced = db.Column(db.Numeric(15, 2), default=0)
    required_date = db.Column(db.Date, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    purchase_order = db.relationship('PurchaseOrder', back_populates='items')
    product = db.relationship('Product', back_populates='purchase_order_items')
    material = db.relationship('Material', back_populates='purchase_order_items')
    schedules = db.relationship('PurchaseOrderItemSchedule', backref='po_item',
                                order_by='PurchaseOrderItemSchedule.expected_date',
                                cascade='all, delete-orphan', passive_deletes=True)
    
    __table_args__ = (
        db.UniqueConstraint('po_id', 'line_number', name='unique_po_line'),
    )


class PurchaseOrderItemSchedule(db.Model):
    """Planned delivery (date + qty) for a PO line; actual receipts stay in GRN."""
    __tablename__ = 'purchase_order_item_schedules'

    id = db.Column(db.Integer, primary_key=True)
    po_item_id = db.Column(db.Integer, db.ForeignKey('purchase_order_items.id', ondelete='CASCADE'), nullable=False, index=True)
    expected_date = db.Column(db.Date, nullable=False)
    quantity = db.Column(db.Numeric(15, 2), nullable=False)
    notes = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    def to_dict(self):
        return {'id': self.id, 'expected_date': self.expected_date.isoformat(),
                'quantity': float(self.quantity), 'notes': self.notes}

class GoodsReceivedNote(db.Model):
    __tablename__ = 'goods_received_notes'
    
    id = db.Column(db.Integer, primary_key=True)
    grn_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    po_id = db.Column(db.Integer, db.ForeignKey('purchase_orders.id'), nullable=True)  # penerimaan boleh tanpa PO
    supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id'), nullable=False)
    receipt_date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    delivery_note_number = db.Column(db.String(100), nullable=True)
    supplier_invoice_number = db.Column(db.String(100), nullable=True)  # no. faktur/seri dari pemasok, diteruskan ke faktur pembelian
    vehicle_number = db.Column(db.String(50), nullable=True)
    driver_name = db.Column(db.String(200), nullable=True)
    status = db.Column(db.String(50), nullable=False, default='pending')  # pending, inspected, approved, rejected
    quality_status = db.Column(db.String(50), nullable=True)  # passed, failed, partial
    notes = db.Column(db.Text, nullable=True)
    received_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    inspected_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    approved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    purchase_order = db.relationship('PurchaseOrder', back_populates='grn_records')
    supplier = db.relationship('Supplier')
    items = db.relationship('GRNItem', back_populates='grn', cascade='all, delete-orphan', order_by='GRNItem.id')
    received_by_user = db.relationship('User', foreign_keys=[received_by])
    inspected_by_user = db.relationship('User', foreign_keys=[inspected_by])
    approved_by_user = db.relationship('User', foreign_keys=[approved_by])

class GRNItem(db.Model):
    __tablename__ = 'grn_items'
    
    id = db.Column(db.Integer, primary_key=True)
    grn_id = db.Column(db.Integer, db.ForeignKey('goods_received_notes.id', ondelete='CASCADE'), nullable=False)
    po_item_id = db.Column(db.Integer, db.ForeignKey('purchase_order_items.id'), nullable=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    quantity_ordered = db.Column(db.Numeric(15, 2), nullable=False)
    quantity_received = db.Column(db.Numeric(15, 2), nullable=False)
    quantity_accepted = db.Column(db.Numeric(15, 2), default=0)
    quantity_rejected = db.Column(db.Numeric(15, 2), default=0)
    uom = db.Column(db.String(20), nullable=False)
    entered_qty = db.Column(db.Numeric(15, 3), nullable=True)   # jumlah sebagaimana diketik (mis. 1 ROL); stok memakai satuan dasar
    entered_uom = db.Column(db.String(20), nullable=True)
    item_name = db.Column(db.String(255), nullable=True)  # nama barang yang diedit saat penerimaan (bawaan dari PO)
    # The batch the stock carries: a placeholder until QC gives the internal number (utils/batch_internal.py).
    batch_number = db.Column(db.String(100), nullable=True)
    batch_pemasok = db.Column(db.String(100), nullable=True)
    status_batch = db.Column(db.String(10), nullable=True, index=True)   # menunggu, terisi; NULL = before the rule
    batch_oleh = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    batch_pada = db.Column(db.DateTime, nullable=True)
    lot_number = db.Column(db.String(100), nullable=True)
    production_date = db.Column(db.Date, nullable=True)
    expiry_date = db.Column(db.Date, nullable=True)
    location_id = db.Column(db.Integer, db.ForeignKey('warehouse_locations.id'), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    # Status cukai melekat pada BATCH, bukan pada barangnya: satu batch ethanol
    # bisa masuk dengan cukai dibayar sementara batch berikutnya memakai
    # fasilitas pembebasan. Karena satu baris GRN = satu batch, tempatnya di
    # sini. Kosong berarti ikut bawaan di setelan pengawasan.
    cukai_status = db.Column(db.String(80), nullable=True)
    cukai_dokumen = db.Column(db.String(100), nullable=True)
    cukai_tarif = db.Column(db.Numeric(15, 2), nullable=True)   # rupiah per satuan dasar, mis. 20.000/LTR
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    grn = db.relationship('GoodsReceivedNote', back_populates='items')
    po_item = db.relationship('PurchaseOrderItem')
    product = db.relationship('Product')
    material = db.relationship('Material')
    location = db.relationship('WarehouseLocation')

class PurchaseApproval(db.Model):
    __tablename__ = 'purchase_approvals'
    
    id = db.Column(db.Integer, primary_key=True)
    po_id = db.Column(db.Integer, db.ForeignKey('purchase_orders.id', ondelete='CASCADE'), nullable=False)
    approval_level = db.Column(db.Integer, nullable=False)  # 1, 2, 3, etc.
    approver_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    status = db.Column(db.String(20), nullable=False, default='pending')  # pending, approved, rejected
    comments = db.Column(db.Text, nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    purchase_order = db.relationship('PurchaseOrder')
    approver = db.relationship('User')

class PRApproval(db.Model):
    """Tiered approval for Purchase Requisition, by estimated amount (2026-10-16).

    Mirrors PurchaseApproval's level pattern (multiple rows per PR, one per
    required level) but gates by ROLE rather than a pre-assigned approver_id
    - any user holding `required_role` can act on that level, matching the
    `approver_roles` pattern used by the generic ApprovalWorkflow system
    elsewhere. Levels are sequential: level N can't be acted on until level
    N-1 is approved (enforced in routes/purchase_requisition.py, not here).
    See routes/purchase_requisition.py::_create_pr_approval_levels for the
    actual amount->levels mapping.
    """
    __tablename__ = 'pr_approvals'

    id = db.Column(db.Integer, primary_key=True)
    pr_id = db.Column(db.Integer, db.ForeignKey('purchase_requisitions.id', ondelete='CASCADE'), nullable=False)
    approval_level = db.Column(db.Integer, nullable=False)  # 1, 2, ...
    required_role_id = db.Column(db.Integer, db.ForeignKey('roles.id'), nullable=True)   # kosong kalau penyetuju ditetapkan per orang
    assigned_user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)   # penyetuju yang ditetapkan (mis. Finance, Hizkia)
    kind = db.Column(db.String(20), nullable=True)   # mengetahui / menyetujui
    approver_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)  # filled in once acted on
    status = db.Column(db.String(20), nullable=False, default='pending')  # pending, approved, rejected
    comments = db.Column(db.Text, nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    # Escalation (2026-10-17): set once a reminder notification has already
    # been sent for this pending step - see utils/scheduled_jobs.py
    # check_approval_escalations(). NULL = not yet escalated.
    escalated_at = db.Column(db.DateTime, nullable=True)

    purchase_requisition = db.relationship('PurchaseRequisition', backref='approval_steps')
    required_role = db.relationship('Role')
    approver = db.relationship('User', foreign_keys=[approver_id])
    assigned_user = db.relationship('User', foreign_keys=[assigned_user_id])


class SupplierQuote(db.Model):
    __tablename__ = 'supplier_quotes'
    
    id = db.Column(db.Integer, primary_key=True)
    quote_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id'), nullable=False)
    rfq_id = db.Column(db.Integer, db.ForeignKey('purchase_rfqs.id'), nullable=True)
    quote_date = db.Column(db.Date, nullable=False)
    valid_until = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(20), nullable=False, default='draft')  # draft, submitted, accepted, rejected, expired
    currency = db.Column(db.String(10), nullable=False, default='USD')
    exchange_rate = db.Column(db.Numeric(10, 4), default=1.0)
    payment_terms = db.Column(db.String(100), nullable=True)
    delivery_terms = db.Column(db.String(100), nullable=True)
    lead_time_days = db.Column(db.Integer, nullable=True)
    subtotal = db.Column(db.Numeric(15, 2), default=0)
    tax_amount = db.Column(db.Numeric(15, 2), default=0)
    total_amount = db.Column(db.Numeric(15, 2), default=0)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    supplier = db.relationship('Supplier')
    rfq = db.relationship('PurchaseRFQ', back_populates='quotes')
    items = db.relationship('SupplierQuoteItem', back_populates='quote', cascade='all, delete-orphan')

class PurchaseRFQ(db.Model):
    __tablename__ = 'purchase_rfqs'
    
    id = db.Column(db.Integer, primary_key=True)
    rfq_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=True)
    issue_date = db.Column(db.Date, nullable=False)
    closing_date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(20), nullable=False, default='draft')  # draft, issued, closed, cancelled
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    created_by_user = db.relationship('User')
    items = db.relationship('RFQItem', back_populates='rfq', cascade='all, delete-orphan')
    quotes = db.relationship('SupplierQuote', back_populates='rfq')

class RFQItem(db.Model):
    __tablename__ = 'rfq_items'
    
    id = db.Column(db.Integer, primary_key=True)
    rfq_id = db.Column(db.Integer, db.ForeignKey('purchase_rfqs.id', ondelete='CASCADE'), nullable=False)
    line_number = db.Column(db.Integer, nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    description = db.Column(db.Text, nullable=False)
    quantity = db.Column(db.Numeric(15, 2), nullable=False)
    uom = db.Column(db.String(20), nullable=False)
    required_date = db.Column(db.Date, nullable=True)
    specifications = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationships
    rfq = db.relationship('PurchaseRFQ', back_populates='items')
    product = db.relationship('Product')

class SupplierQuoteItem(db.Model):
    __tablename__ = 'supplier_quote_items'
    
    id = db.Column(db.Integer, primary_key=True)
    quote_id = db.Column(db.Integer, db.ForeignKey('supplier_quotes.id', ondelete='CASCADE'), nullable=False)
    rfq_item_id = db.Column(db.Integer, db.ForeignKey('rfq_items.id'), nullable=True)
    line_number = db.Column(db.Integer, nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    description = db.Column(db.Text, nullable=False)
    quantity = db.Column(db.Numeric(15, 2), nullable=False)
    uom = db.Column(db.String(20), nullable=False)
    unit_price = db.Column(db.Numeric(15, 2), nullable=False)
    discount_percent = db.Column(db.Numeric(5, 2), default=0)
    discount_amount = db.Column(db.Numeric(15, 2), default=0)
    tax_percent = db.Column(db.Numeric(5, 2), default=0)
    tax_amount = db.Column(db.Numeric(15, 2), default=0)
    total_price = db.Column(db.Numeric(15, 2), nullable=False)
    lead_time_days = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationships
    quote = db.relationship('SupplierQuote', back_populates='items')
    rfq_item = db.relationship('RFQItem')
    product = db.relationship('Product')

class SupplierContract(db.Model):
    __tablename__ = 'supplier_contracts'
    
    id = db.Column(db.Integer, primary_key=True)
    contract_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id'), nullable=False)
    title = db.Column(db.String(255), nullable=False)
    contract_type = db.Column(db.String(50), nullable=False)  # framework, blanket, spot, service
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(20), nullable=False, default='draft')  # draft, active, expired, terminated, cancelled
    currency = db.Column(db.String(10), nullable=False, default='USD')
    total_value = db.Column(db.Numeric(15, 2), nullable=True)
    payment_terms = db.Column(db.String(100), nullable=True)
    delivery_terms = db.Column(db.String(100), nullable=True)
    penalty_clause = db.Column(db.Text, nullable=True)
    terms_conditions = db.Column(db.Text, nullable=True)
    auto_renewal = db.Column(db.Boolean, default=False)
    renewal_period_months = db.Column(db.Integer, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    approved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    supplier = db.relationship('Supplier')
    created_by_user = db.relationship('User', foreign_keys=[created_by])
    approved_by_user = db.relationship('User', foreign_keys=[approved_by])
    items = db.relationship('ContractItem', back_populates='contract', cascade='all, delete-orphan')

class ContractItem(db.Model):
    __tablename__ = 'contract_items'
    
    id = db.Column(db.Integer, primary_key=True)
    contract_id = db.Column(db.Integer, db.ForeignKey('supplier_contracts.id', ondelete='CASCADE'), nullable=False)
    line_number = db.Column(db.Integer, nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    description = db.Column(db.Text, nullable=False)
    quantity = db.Column(db.Numeric(15, 2), nullable=True)  # Can be null for framework contracts
    uom = db.Column(db.String(20), nullable=False)
    unit_price = db.Column(db.Numeric(15, 2), nullable=False)
    min_order_qty = db.Column(db.Numeric(15, 2), nullable=True)
    max_order_qty = db.Column(db.Numeric(15, 2), nullable=True)
    lead_time_days = db.Column(db.Integer, nullable=True)
    price_valid_from = db.Column(db.Date, nullable=True)
    price_valid_to = db.Column(db.Date, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationships
    contract = db.relationship('SupplierContract', back_populates='items')
    product = db.relationship('Product')

class PriceHistory(db.Model):
    __tablename__ = 'price_history'
    
    id = db.Column(db.Integer, primary_key=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id'), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    po_id = db.Column(db.Integer, db.ForeignKey('purchase_orders.id'), nullable=True)
    quote_id = db.Column(db.Integer, db.ForeignKey('supplier_quotes.id'), nullable=True)
    contract_id = db.Column(db.Integer, db.ForeignKey('supplier_contracts.id'), nullable=True)
    price_date = db.Column(db.Date, nullable=False)
    unit_price = db.Column(db.Numeric(15, 2), nullable=False)
    currency = db.Column(db.String(10), nullable=False, default='USD')
    uom = db.Column(db.String(20), nullable=False)
    quantity = db.Column(db.Numeric(15, 2), nullable=True)
    source_type = db.Column(db.String(20), nullable=False)  # po, quote, contract
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationships
    supplier = db.relationship('Supplier')
    product = db.relationship('Product')
    purchase_order = db.relationship('PurchaseOrder')
    quote = db.relationship('SupplierQuote')
    contract = db.relationship('SupplierContract')

class PurchaseReturn(db.Model):
    __tablename__ = 'purchase_returns'

    id = db.Column(db.Integer, primary_key=True)
    return_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    # Points at the unified Invoice table (invoice_type='purchase') since the
    # 2026-08-18 migration folded PurchaseInvoice into Invoice - see
    # SALES_PURCHASING_AUDIT_REPORT.md / PURCHASE_INVOICE_MIGRATION_REPORT.md.
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=False)
    supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id'), nullable=False)
    return_date = db.Column(db.Date, nullable=False, index=True)
    reason = db.Column(db.String(255), nullable=False)
    return_type = db.Column(db.String(50), nullable=False)  # defective, wrong_item, damaged, other
    status = db.Column(db.String(50), nullable=False, default='draft')  # draft, submitted, approved, rejected, completed
    approval_status = db.Column(db.String(50), nullable=False, default='pending')  # pending, approved, rejected
    currency = db.Column(db.String(10), nullable=False, default='USD')
    exchange_rate = db.Column(db.Numeric(10, 4), default=1.0)
    subtotal = db.Column(db.Numeric(15, 2), default=0)
    tax_amount = db.Column(db.Numeric(15, 2), default=0)
    discount_amount = db.Column(db.Numeric(15, 2), default=0)
    total_amount = db.Column(db.Numeric(15, 2), default=0)
    credit_note_number = db.Column(db.String(100), nullable=True)
    credit_note_date = db.Column(db.Date, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    internal_notes = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    approved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    invoice = db.relationship('Invoice')
    supplier = db.relationship('Supplier')
    items = db.relationship('PurchaseReturnItem', back_populates='purchase_return', cascade='all, delete-orphan')
    created_by_user = db.relationship('User', foreign_keys=[created_by])
    approved_by_user = db.relationship('User', foreign_keys=[approved_by])
    
    def __repr__(self):
        return f'<PurchaseReturn {self.return_number}>'

class PurchaseReturnItem(db.Model):
    __tablename__ = 'purchase_return_items'
    
    id = db.Column(db.Integer, primary_key=True)
    return_id = db.Column(db.Integer, db.ForeignKey('purchase_returns.id', ondelete='CASCADE'), nullable=False)
    invoice_item_id = db.Column(db.Integer, db.ForeignKey('invoice_items.id'), nullable=False)
    line_number = db.Column(db.Integer, nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    description = db.Column(db.Text, nullable=True)
    quantity = db.Column(db.Numeric(15, 2), nullable=False)
    uom = db.Column(db.String(20), nullable=False)
    unit_price = db.Column(db.Numeric(15, 2), nullable=False)
    discount_percent = db.Column(db.Numeric(5, 2), default=0)
    discount_amount = db.Column(db.Numeric(15, 2), default=0)
    tax_percent = db.Column(db.Numeric(5, 2), default=0)
    tax_amount = db.Column(db.Numeric(15, 2), default=0)
    total_price = db.Column(db.Numeric(15, 2), nullable=False)
    reason = db.Column(db.Text, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    purchase_return = db.relationship('PurchaseReturn', back_populates='items')
    invoice_item = db.relationship('InvoiceItem')
    product = db.relationship('Product')
    material = db.relationship('Material')
    
    __table_args__ = (
        db.UniqueConstraint('return_id', 'line_number', name='unique_return_line'),
    )


class PurchaseRequisition(db.Model):
    """Purchase Requisition - permintaan pembelian dari departemen sebelum PO dibuat"""
    __tablename__ = 'purchase_requisitions'

    id = db.Column(db.Integer, primary_key=True)
    pr_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    requested_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    department = db.Column(db.String(100), nullable=True)
    request_date = db.Column(db.Date, nullable=False)
    required_date = db.Column(db.Date, nullable=True)
    purpose = db.Column(db.Text, nullable=True)
    # draft → submitted → approved/rejected → converted (to PO)
    status = db.Column(db.String(50), nullable=False, default='draft')
    currency = db.Column(db.String(10), nullable=False, default='IDR', server_default='IDR')   # mata uang harga estimasi (mis. USD untuk langganan)
    exchange_rate = db.Column(db.Numeric(15, 6), nullable=True)   # kurs ke IDR saat PR dibuat (estimasi; kurs PO dikunci saat PO disubmit)
    priority = db.Column(db.String(20), nullable=False, default='normal')  # low, normal, high, urgent
    approved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    rejection_reason = db.Column(db.Text, nullable=True)
    converted_to_po_id = db.Column(db.Integer, db.ForeignKey('purchase_orders.id'), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    # fix_report_3.md Fase 15 (2026-10-02): traceability back to the
    # SalesOrder this PR was auto-created for, when it exists specifically
    # because that SO's confirm detected a raw-material shortfall (see
    # utils.sales_order_workflow._check_and_create_shortage_pr). NULL for
    # every other PR (manual requisitions, etc) - this is not a required
    # field for PRs in general.
    sales_order_id = db.Column(db.Integer, db.ForeignKey('sales_orders.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    sales_order = db.relationship('SalesOrder', foreign_keys=[sales_order_id])
    requester = db.relationship('User', foreign_keys=[requested_by])
    approver = db.relationship('User', foreign_keys=[approved_by])
    converted_po = db.relationship('PurchaseOrder', foreign_keys=[converted_to_po_id])
    items = db.relationship('PRItem', back_populates='requisition', cascade='all, delete-orphan', order_by='PRItem.line_number')

    def __repr__(self):
        return f'<PurchaseRequisition {self.pr_number}>'


class PRItem(db.Model):
    """Item dalam Purchase Requisition"""
    __tablename__ = 'pr_items'

    id = db.Column(db.Integer, primary_key=True)
    pr_id = db.Column(db.Integer, db.ForeignKey('purchase_requisitions.id', ondelete='CASCADE'), nullable=False)
    line_number = db.Column(db.Integer, nullable=False)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    item_name = db.Column(db.String(200), nullable=False)
    item_code = db.Column(db.String(100), nullable=True)
    quantity = db.Column(db.Numeric(15, 2), nullable=False)
    uom = db.Column(db.String(20), nullable=False)
    estimated_unit_price = db.Column(db.Numeric(15, 2), nullable=True)
    estimated_total = db.Column(db.Numeric(15, 2), nullable=True)
    preferred_supplier_name = db.Column(db.String(200), nullable=True)   # saran pemasok teks bebas (opsional); pemasok sungguhan dipilih saat jadi PO
    preferred_supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id'), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    # 2026-09-21: per-line record of which PO this item actually ended up
    # on - PR-level converted_to_po_id is a single FK and can't represent a
    # PR that split into several POs when items had different suppliers
    # (see routes/purchase_requisition.py:convert_pr_to_po). Nullable until
    # conversion happens.
    converted_to_po_id = db.Column(db.Integer, db.ForeignKey('purchase_orders.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    requisition = db.relationship('PurchaseRequisition', back_populates='items')
    material = db.relationship('Material')
    product = db.relationship('Product')
    preferred_supplier = db.relationship('Supplier')
    converted_po = db.relationship('PurchaseOrder', foreign_keys=[converted_to_po_id])

    __table_args__ = (
        db.UniqueConstraint('pr_id', 'line_number', name='unique_pr_line'),
    )

    def __repr__(self):
        return f'<PRItem {self.pr_id} Line:{self.line_number} - {self.item_name}>'


class ApprovedVendor(db.Model):
    """Source List (SAP MM concept) - which suppliers are allowed to supply
    a given material, added 2026-09-14 while preparing Purchasing for
    eventual migration off Accurate (see project_accurate_vs_custom_erp_scope
    memory - Purchasing has zero real transactions in this ERP yet, this is
    a readiness build, not a live-bug fix).

    Enforcement rule (routes/purchasing.py::create_purchase_order): if a
    material has ANY active row here, a PO for that material may ONLY use
    one of the listed suppliers - hard block, not a warning, matching SAP's
    real source-list behavior. A material with NO rows here at all is
    unrestricted (opt-in per material, so existing/未-configured materials
    are never retroactively blocked)."""
    __tablename__ = 'approved_vendors'

    id = db.Column(db.Integer, primary_key=True)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=False)
    supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id'), nullable=False)
    is_preferred = db.Column(db.Boolean, default=False, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    notes = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    material = db.relationship('Material')
    supplier = db.relationship('Supplier')
    creator = db.relationship('User')

    __table_args__ = (
        db.UniqueConstraint('material_id', 'supplier_id', name='unique_approved_vendor'),
    )

    def __repr__(self):
        return f'<ApprovedVendor material={self.material_id} supplier={self.supplier_id}>'
