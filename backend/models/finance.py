from datetime import datetime
from . import db

class CostCenter(db.Model):
    __tablename__ = 'cost_centers'
    
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(50), unique=True, nullable=False, index=True)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class Invoice(db.Model):
    __tablename__ = 'invoices'
    
    id = db.Column(db.Integer, primary_key=True)
    invoice_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    invoice_type = db.Column(db.String(50), nullable=False)  # sales, purchase, production_cost
    invoice_date = db.Column(db.Date, nullable=False, index=True)
    due_date = db.Column(db.Date, nullable=True)
    sales_order_id = db.Column(db.Integer, db.ForeignKey('sales_orders.id'), nullable=True)
    purchase_order_id = db.Column(db.Integer, db.ForeignKey('purchase_orders.id'), nullable=True)
    grn_id = db.Column(db.Integer, db.ForeignKey('goods_received_notes.id'), nullable=True)  # faktur pembelian dari GRN tanpa PO
    work_order_id = db.Column(db.Integer, db.ForeignKey('work_orders.id'), nullable=True)
    production_approval_id = db.Column(db.Integer, db.ForeignKey('production_approvals.id'), nullable=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'), nullable=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id'), nullable=True)
    status = db.Column(db.String(50), nullable=False, default='draft')  # draft, sent, partial, paid, overdue, cancelled
    currency = db.Column(db.String(10), nullable=False, default='IDR')
    exchange_rate = db.Column(db.Numeric(15, 6), default=1)
    subtotal = db.Column(db.Numeric(15, 2), default=0)
    pph_type = db.Column(db.String(30), nullable=True)   # PPh yang dipotong saat membayar pemasok (mis. 'PPh 22')
    pph_rate = db.Column(db.Numeric(6, 3), nullable=True)
    pph_amount = db.Column(db.Numeric(15, 2), default=0)
    tax_amount = db.Column(db.Numeric(15, 2), default=0)
    discount_amount = db.Column(db.Numeric(15, 2), default=0)
    shipping_amount = db.Column(db.Numeric(15, 2), default=0)  # purchase: freight-in, posted to a separate payables account per Accurate's pattern - not merged into item cost
    other_charges = db.Column(db.Numeric(15, 2), default=0)
    total_amount = db.Column(db.Numeric(15, 2), default=0)
    paid_amount = db.Column(db.Numeric(15, 2), default=0)
    balance_due = db.Column(db.Numeric(15, 2), default=0)
    # Kredit yang sudah diterapkan ke faktur tanpa pembayaran kas (retur penjualan,
    # pemakaian deposit pelanggan): balance_due = total - paid_amount - credit_applied.
    credit_applied = db.Column(db.Numeric(15, 2), default=0, nullable=False, server_default='0')
    # Invoice uang muka (DP) pelanggan: tetap invoice_type 'sales' supaya
    # pembayaran, piutang, PPN, dan pembatalannya lewat jalur yang sama, tapi
    # jurnalnya ke akun Uang Muka Penjualan, bukan Pendapatan.
    is_down_payment = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    # Sales: exclude (NULL), include or none. See utils/ppn_penjualan.py.
    tax_mode = db.Column(db.String(10), nullable=True)
    # Di faktur pelunasan: DPP uang muka yang dipotongkan. tax_amount dan
    # total_amount faktur sudah bersih dari uang muka; subtotal tetap penuh.
    down_payment_amount = db.Column(db.Numeric(15, 2), nullable=False, default=0, server_default='0')
    payment_terms = db.Column(db.String(100), nullable=True)
    payment_method = db.Column(db.String(50), nullable=True)
    supplier_invoice_number = db.Column(db.String(100), nullable=True)  # vendor's own faktur number, distinct from our invoice_number
    supplier_invoice_date = db.Column(db.Date, nullable=True)
    # Faktur pajak (Coretax). Boleh diisi belakangan: nomor faktur penjualan baru
    # terbit setelah fakturnya jadi. Lihat utils/faktur_pajak.py.
    tax_invoice_number = db.Column(db.String(100), nullable=True, index=True)
    tax_invoice_date = db.Column(db.Date, nullable=True)
    # Sales: when the customer received the documents ("tukar faktur") and the
    # customer's own goods receipt (BPB). See utils/tukar_faktur.py.
    customer_received_date = db.Column(db.Date, nullable=True)
    bpb_number = db.Column(db.String(100), nullable=True)
    bpb_date = db.Column(db.Date, nullable=True)
    received_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    posted_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    posted_at = db.Column(db.DateTime, nullable=True)
    # Invoice blocking (SAP MM concept, 2026-09-14) - set when a purchase invoice's
    # 3-way-match price variance exceeds PurchaseAccountSettings.invoice_variance_tolerance_percent.
    # While True, the invoice's journal entry (pending_journal_entry_id) is deliberately left
    # UNPOSTED (see routes/purchase_invoice.py::create_purchase_invoice) until a human reviews
    # and calls POST /purchase-invoices/<id>/release-hold. Not used for sales invoices.
    on_hold = db.Column(db.Boolean, nullable=False, default=False)
    hold_reason = db.Column(db.Text, nullable=True)
    # Void audit trail (Fase 3 audit fix, 2026-09-30) - who/when voided this
    # invoice. status is set to 'cancelled' on void; these columns exist
    # purely so the actor/reason isn't lost the way status alone would lose it.
    voided_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    voided_at = db.Column(db.DateTime, nullable=True)
    void_reason = db.Column(db.Text, nullable=True)
    pending_journal_entry_id = db.Column(db.Integer, db.ForeignKey('pending_journal_entries.id'), nullable=True)
    internal_notes = db.Column(db.Text, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    @property
    def dpp(self):
        """Dasar pengenaan PPN: sesudah diskon dan sesudah dipotong uang muka."""
        return float(self.subtotal or 0) - float(self.discount_amount or 0) - float(self.down_payment_amount or 0)

    # Relationships
    sales_order = db.relationship('SalesOrder', back_populates='invoices')
    purchase_order = db.relationship('PurchaseOrder')
    customer = db.relationship('Customer')
    supplier = db.relationship('Supplier')
    items = db.relationship('InvoiceItem', back_populates='invoice', cascade='all, delete-orphan')
    payments = db.relationship('Payment', back_populates='invoice')
    created_by_user = db.relationship('User', foreign_keys=[created_by])
    received_by_user = db.relationship('User', foreign_keys=[received_by])
    posted_by_user = db.relationship('User', foreign_keys=[posted_by])

class InvoiceItem(db.Model):
    __tablename__ = 'invoice_items'
    
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id', ondelete='CASCADE'), nullable=False)
    line_number = db.Column(db.Integer, nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    po_item_id = db.Column(db.Integer, db.ForeignKey('purchase_order_items.id'), nullable=True)  # purchase: links back to the PO line for 3-way match / quantity_invoiced tracking
    description = db.Column(db.Text, nullable=False)
    quantity = db.Column(db.Numeric(15, 4), nullable=False)
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)  # baris tambahan di luar PO: akun beban pilihan
    uom = db.Column(db.String(20), nullable=True)
    batch_number = db.Column(db.String(100), nullable=True)   # wajib di faktur penjualan tanpa SO/Surat Jalan
    unit_price = db.Column(db.Numeric(15, 2), nullable=False)
    discount_percent = db.Column(db.Numeric(5, 2), default=0)
    discount_amount = db.Column(db.Numeric(15, 2), default=0)
    tax_percent = db.Column(db.Numeric(5, 2), default=0)
    tax_amount = db.Column(db.Numeric(15, 2), default=0)
    total_amount = db.Column(db.Numeric(15, 2), nullable=False)
    quantity_returned = db.Column(db.Numeric(15, 2), default=0)  # purchase: tracked by PurchaseReturn
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    invoice = db.relationship('Invoice', back_populates='items')
    product = db.relationship('Product')
    material = db.relationship('Material')
    po_item = db.relationship('PurchaseOrderItem')
    
    __table_args__ = (
        db.UniqueConstraint('invoice_id', 'line_number', name='unique_fin_invoice_line'),
    )

class Payment(db.Model):
    __tablename__ = 'payments'
    
    id = db.Column(db.Integer, primary_key=True)
    payment_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    payment_date = db.Column(db.Date, nullable=False, index=True)
    payment_type = db.Column(db.String(50), nullable=False)  # receipt, payment
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'), nullable=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id'), nullable=True)
    payment_method = db.Column(db.String(50), nullable=False)  # cash, bank_transfer, check, credit_card
    amount = db.Column(db.Numeric(15, 2), nullable=False)
    currency = db.Column(db.String(10), nullable=False, default='IDR')
    exchange_rate = db.Column(db.Numeric(15, 6), default=1)
    reference_number = db.Column(db.String(100), nullable=True)
    bank_account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)  # Kas/Bank account (Account.is_cash_bank=True)
    # Counterpart account for a standalone Kas/Bank transaction with NO
    # invoice behind it (2026-10-22, e.g. bank admin fee, interest income,
    # owner capital injection) - invoice_id-based payments resolve their
    # own counterpart (Piutang/Hutang Usaha) automatically and leave this
    # null; this is only used/required when invoice_id is absent.
    contra_account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    paid_to = db.Column(db.String(200), nullable=True)  # free-text payee / payer for standalone Kas/Bank transactions
    status = db.Column(db.String(50), nullable=False, default='pending')  # pending, cleared, bounced, cancelled
    notes = db.Column(db.Text, nullable=True)
    received_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    # Void audit trail (Fase 3 audit fix, 2026-09-30)
    voided_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    voided_at = db.Column(db.DateTime, nullable=True)
    void_reason = db.Column(db.Text, nullable=True)

    # Relationships
    invoice = db.relationship('Invoice', back_populates='payments')
    customer = db.relationship('Customer')
    supplier = db.relationship('Supplier')
    received_by_user = db.relationship('User', foreign_keys=[received_by])
    allocations = db.relationship('PaymentAllocation', back_populates='payment', cascade='all, delete-orphan')
    lines = db.relationship('PaymentLine', back_populates='payment', cascade='all, delete-orphan')

class PaymentAllocation(db.Model):
    """One Payment settling several invoices (Penerimaan Piutang / Pembayaran
    Hutang with multiple faktur). Payment.invoice_id stays set only when a
    payment has exactly one allocation (legacy rows have none)."""
    __tablename__ = 'payment_allocations'

    id = db.Column(db.Integer, primary_key=True)
    payment_id = db.Column(db.Integer, db.ForeignKey('payments.id'), nullable=False, index=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=False, index=True)
    amount = db.Column(db.Numeric(15, 2), nullable=False)

    payment = db.relationship('Payment', back_populates='allocations')
    invoice = db.relationship('Invoice')


class CreditMemo(db.Model):
    """Nota Kredit Customer: customer credit that already sits in the AR control account (credited
    by a sales return) but could not be applied to an invoice. It can later be applied to an open
    invoice (no new journal - AR was already credited) or refunded in cash (Dr AR / Cr Kas)."""
    __tablename__ = 'credit_memos'

    id = db.Column(db.Integer, primary_key=True)
    memo_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'), nullable=False, index=True)
    memo_date = db.Column(db.Date, nullable=False)
    amount = db.Column(db.Numeric(15, 2), nullable=False)
    amount_applied = db.Column(db.Numeric(15, 2), nullable=False, default=0)
    amount_refunded = db.Column(db.Numeric(15, 2), nullable=False, default=0)
    source_type = db.Column(db.String(50), nullable=True)   # sales_return
    source_id = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    customer = db.relationship('Customer')
    applications = db.relationship('CreditMemoApplication', back_populates='memo', order_by='CreditMemoApplication.id')

    @property
    def balance(self):
        return float(self.amount or 0) - float(self.amount_applied or 0) - float(self.amount_refunded or 0)

    @property
    def status(self):
        return 'open' if self.balance > 0.005 else 'closed'


class CreditMemoApplication(db.Model):
    """One use of a credit memo: applied to an invoice, or refunded in cash."""
    __tablename__ = 'credit_memo_applications'

    id = db.Column(db.Integer, primary_key=True)
    memo_id = db.Column(db.Integer, db.ForeignKey('credit_memos.id'), nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False)  # invoice | refund
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=True)
    bank_account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    amount = db.Column(db.Numeric(15, 2), nullable=False)
    applied_date = db.Column(db.Date, nullable=False)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    reversed_at = db.Column(db.DateTime, nullable=True)
    reversed_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    memo = db.relationship('CreditMemo', back_populates='applications')
    invoice = db.relationship('Invoice')


class PaymentLine(db.Model):
    """One value of a standalone Kas/Bank transaction split over several
    expense/revenue accounts (Penerimaan/Pembayaran Kas/Bank)."""
    __tablename__ = 'payment_lines'

    id = db.Column(db.Integer, primary_key=True)
    payment_id = db.Column(db.Integer, db.ForeignKey('payments.id'), nullable=False, index=True)
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False)
    amount = db.Column(db.Numeric(15, 2), nullable=False)
    description = db.Column(db.String(255), nullable=True)
    party_type = db.Column(db.String(20), nullable=True)  # supplier / customer (mis. uang muka)
    party_id = db.Column(db.Integer, nullable=True)

    payment = db.relationship('Payment', back_populates='lines')


class Account(db.Model):
    __tablename__ = 'accounts'

    id = db.Column(db.Integer, primary_key=True)
    account_code = db.Column(db.String(50), unique=True, nullable=False, index=True)
    account_name = db.Column(db.String(200), nullable=False)
    account_type = db.Column(db.String(50), nullable=False)  # asset, liability, equity, revenue, expense
    parent_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    level = db.Column(db.Integer, default=1)
    is_active = db.Column(db.Boolean, default=True)
    is_header = db.Column(db.Boolean, default=False)
    is_cash_bank = db.Column(db.Boolean, default=False)  # marks accounts selectable as payment source (Accurate-style Kas/Bank type)
    normal_balance = db.Column(db.String(10), nullable=False)  # debit, credit
    description = db.Column(db.Text, nullable=True)
    currency = db.Column(db.String(10), nullable=False, default='IDR', server_default='IDR')
    bank_name = db.Column(db.String(100), nullable=True)
    account_number = db.Column(db.String(60), nullable=True)
    account_holder = db.Column(db.String(150), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Self-referential relationship
    children = db.relationship('Account', backref=db.backref('parent', remote_side=[id]))
    
    @property
    def balance(self):
        """Calculate account balance from accounting entries"""
        entries = AccountingEntry.query.filter_by(account_code=self.account_code, status='posted').all()
        debit_total = sum(float(entry.debit_amount or 0) for entry in entries)
        credit_total = sum(float(entry.credit_amount or 0) for entry in entries)
        
        if self.normal_balance == 'debit':
            return debit_total - credit_total
        else:
            return credit_total - debit_total

class Budget(db.Model):
    __tablename__ = 'budgets'
    
    id = db.Column(db.Integer, primary_key=True)
    budget_name = db.Column(db.String(200), nullable=False)
    budget_year = db.Column(db.Integer, nullable=False)
    budget_period = db.Column(db.String(50), nullable=False)  # annual, quarterly, monthly
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(50), default='draft')  # draft, approved, active, closed
    total_budget = db.Column(db.Numeric(15, 2), default=0)
    department = db.Column(db.String(50), nullable=True)
    category = db.Column(db.String(50), nullable=True)
    description = db.Column(db.Text, nullable=True)
    is_active = db.Column(db.Boolean, default=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    approved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    lines = db.relationship('BudgetLine', back_populates='budget', cascade='all, delete-orphan')
    created_by_user = db.relationship('User', foreign_keys=[created_by])
    approved_by_user = db.relationship('User', foreign_keys=[approved_by])

class BudgetLine(db.Model):
    __tablename__ = 'budget_lines'
    
    id = db.Column(db.Integer, primary_key=True)
    budget_id = db.Column(db.Integer, db.ForeignKey('budgets.id', ondelete='CASCADE'), nullable=False)
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False)
    category = db.Column(db.String(100), nullable=False)
    budget_amount = db.Column(db.Numeric(15, 2), nullable=False)
    actual_amount = db.Column(db.Numeric(15, 2), default=0)
    # Commitment/encumbrance (SAP FI-CO concept, 2026-09-17): reserved but not
    # yet actual - incremented when a PurchaseOrder against this account is
    # approved, decremented as it's invoiced (converted to actual_amount) or
    # released on PO cancellation. See utils/finance_helpers.py's
    # reserve_po_budget_commitment()/release_po_budget_commitment().
    committed_amount = db.Column(db.Numeric(15, 2), default=0)
    variance_amount = db.Column(db.Numeric(15, 2), default=0)
    variance_percent = db.Column(db.Numeric(5, 2), default=0)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    @property
    def available_amount(self):
        """Budget remaining after both committed (reserved) and actual spend -
        the real 'can I still spend this' number, not just budget-actual."""
        return float(self.budget_amount or 0) - float(self.committed_amount or 0) - float(self.actual_amount or 0)

    # Relationships
    budget = db.relationship('Budget', back_populates='lines')
    account = db.relationship('Account')

class AccountingEntry(db.Model):
    __tablename__ = 'accounting_entries'
    
    id = db.Column(db.Integer, primary_key=True)
    entry_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    entry_date = db.Column(db.Date, nullable=False, index=True)
    entry_type = db.Column(db.String(50), nullable=False)  # general, sales, purchase, payment
    reference_type = db.Column(db.String(50), nullable=True)
    reference_id = db.Column(db.Integer, nullable=True)
    reference_number = db.Column(db.String(100), nullable=True)
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    account_code = db.Column(db.String(50), nullable=False)
    account_name = db.Column(db.String(200), nullable=False)
    debit_amount = db.Column(db.Numeric(15, 2), default=0)
    credit_amount = db.Column(db.Numeric(15, 2), default=0)
    cost_center_id = db.Column(db.Integer, db.ForeignKey('cost_centers.id'), nullable=True)
    description = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(50), nullable=False, default='draft')  # draft, posted, reversed
    posted_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    posted_at = db.Column(db.DateTime, nullable=True)

    # Rekonsiliasi bank (2026-12-11). Tandanya menempel di MUTASI BUKU, bukan
    # di baris rekening koran - supaya membuka Buku Besar satu rekening bisa
    # langsung menjawab "baris mana yang sudah dicocokkan". Dicentang dari layar
    # Rekonsiliasi Bank, atau terisi sendiri saat satu baris rekening koran
    # dicocokkan ke jurnal ini.
    reconciled = db.Column(db.Boolean, nullable=False, default=False, index=True)
    reconciled_at = db.Column(db.DateTime, nullable=True)
    reconciled_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    bank_statement_id = db.Column(db.Integer, db.ForeignKey('bank_statements.id'), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    account = db.relationship('Account')
    cost_center = db.relationship('CostCenter')
    posted_by_user = db.relationship('User', foreign_keys=[posted_by])
    reconciled_by_user = db.relationship('User', foreign_keys=[reconciled_by])


# FixedAsset retired 2026-09-17 - consolidated into models.asset_management.Asset
# (richer superset schema: functional locations, spare parts, transfers, parallel
# book/tax depreciation). See routes/asset_management.py for the equivalent
# create/dispose GL-posting logic that used to live here.


class TaxTransaction(db.Model):
    __tablename__ = 'tax_transactions'
    
    id = db.Column(db.Integer, primary_key=True)
    transaction_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    transaction_date = db.Column(db.Date, nullable=False, index=True)
    transaction_type = db.Column(db.String(50), nullable=False)  # vat_in, vat_out, income_tax, other
    
    # Tax Details
    tax_type = db.Column(db.String(50), nullable=False)  # VAT, PPh21, PPh23, PPh4(2), etc.
    tax_rate = db.Column(db.Numeric(5, 2), nullable=False)  # percentage
    base_amount = db.Column(db.Numeric(15, 2), nullable=False)  # amount before tax
    tax_amount = db.Column(db.Numeric(15, 2), nullable=False)  # calculated tax
    
    # Reference
    reference_type = db.Column(db.String(50), nullable=True)  # invoice, payment, sales_order
    reference_id = db.Column(db.Integer, nullable=True)
    reference_number = db.Column(db.String(100), nullable=True)
    
    # Tax Document
    tax_invoice_number = db.Column(db.String(100), nullable=True)  # Faktur Pajak number
    tax_invoice_date = db.Column(db.Date, nullable=True)
    
    # Party Information
    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'), nullable=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id'), nullable=True)
    party_name = db.Column(db.String(200), nullable=True)
    party_npwp = db.Column(db.String(50), nullable=True)  # Tax ID number
    
    # Status
    status = db.Column(db.String(50), nullable=False, default='draft')  # draft, reported, paid
    reporting_period = db.Column(db.String(20), nullable=True)  # YYYY-MM format
    payment_date = db.Column(db.Date, nullable=True)
    
    description = db.Column(db.Text, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    
    # Audit
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    customer = db.relationship('Customer')
    supplier = db.relationship('Supplier')
    created_by_user = db.relationship('User')




class ConsolidationEntity(db.Model):
    __tablename__ = 'consolidation_entities'
    
    id = db.Column(db.Integer, primary_key=True)
    entity_code = db.Column(db.String(50), unique=True, nullable=False, index=True)
    entity_name = db.Column(db.String(200), nullable=False)
    entity_type = db.Column(db.String(50), nullable=False)  # parent, subsidiary, branch, division
    
    # Hierarchy
    parent_entity_id = db.Column(db.Integer, db.ForeignKey('consolidation_entities.id'), nullable=True)
    ownership_percentage = db.Column(db.Numeric(5, 2), nullable=True)  # for subsidiaries
    
    # Financial Details
    currency = db.Column(db.String(10), nullable=False, default='IDR')
    fiscal_year_end = db.Column(db.String(10), nullable=True)  # MM-DD format
    
    # Contact
    address = db.Column(db.Text, nullable=True)
    contact_person = db.Column(db.String(200), nullable=True)
    phone = db.Column(db.String(50), nullable=True)
    email = db.Column(db.String(100), nullable=True)
    
    # Tax
    tax_id = db.Column(db.String(50), nullable=True)  # NPWP
    
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    notes = db.Column(db.Text, nullable=True)
    
    # Audit
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    parent_entity = db.relationship('ConsolidationEntity', remote_side=[id], backref='subsidiaries')
    created_by_user = db.relationship('User')


# ===== Account Preferences system (Accurate-style Preferensi Akun) =====
# 3-level fallback for account resolution: item override (Product) ->
# category default (CategoryAccountDefault) -> global default (GlobalAccountDefault).

class CategoryAccountDefault(db.Model):
    __tablename__ = 'category_account_defaults'

    id = db.Column(db.Integer, primary_key=True)
    category_id = db.Column(db.Integer, db.ForeignKey('product_categories.id'), nullable=False, unique=True, index=True)

    akun_persediaan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_penjualan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_retur_penjualan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_diskon_penjualan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_barang_terkirim_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_hpp_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_retur_pembelian_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_beban_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_pembelian_belum_tertagih_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class GlobalAccountDefault(db.Model):
    """Migrates the hardcoded TRANSACTION_ACCOUNTS dict (utils/account_config.py)
    into the database - final fallback level under category/item overrides,
    editable from Settings UI without redeploy."""
    __tablename__ = 'global_account_defaults'

    id = db.Column(db.Integer, primary_key=True)
    transaction_key = db.Column(db.String(100), unique=True, nullable=False, index=True)
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False)
    description = db.Column(db.Text, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class InvoiceDownPaymentUsage(db.Model):
    """Uang muka (invoice DP) yang dipotongkan ke satu faktur penjualan.

    Barisnya dihapus saat fakturnya dibatalkan, jadi sisa uang muka selalu
    nilai invoice DP dikurangi jumlah baris di sini.
    """
    __tablename__ = 'invoice_down_payment_usages'

    id = db.Column(db.Integer, primary_key=True)
    dp_invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=False, index=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=False, index=True)
    amount = db.Column(db.Numeric(15, 2), nullable=False)      # DPP, dalam mata uang invoice DP
    tax_amount = db.Column(db.Numeric(15, 2), nullable=False, default=0)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    dp_invoice = db.relationship('Invoice', foreign_keys=[dp_invoice_id])
    invoice = db.relationship('Invoice', foreign_keys=[invoice_id])


class SalesAccountSettings(db.Model):
    """Module-level sales settings beyond the 9 item slots. Single-row config table."""
    __tablename__ = 'sales_account_settings'

    id = db.Column(db.Integer, primary_key=True)
    akun_uang_muka_pelanggan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)  # IDR
    akun_uang_muka_pelanggan_usd_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_uang_muka_pelanggan_cny_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    # Tujuan transfer yang tercetak di kwitansi Rupiah, apa adanya per baris.
    rekening_kwitansi = db.Column(db.Text, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PurchaseAccountSettings(db.Model):
    """Module-level purchasing settings. Single-row config table."""
    __tablename__ = 'purchase_account_settings'

    id = db.Column(db.Integer, primary_key=True)
    akun_selisih_pembelian_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_perintah_pembayaran_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    # Invoice blocking (SAP MM concept, 2026-09-14) - a 3-way-match price
    # discrepancy bigger than this % of the invoice's total debit amount now
    # holds the invoice's GL posting for manual review instead of always
    # auto-posting the variance (routes/purchase_invoice.py::create_purchase_invoice).
    invoice_variance_tolerance_percent = db.Column(db.Numeric(5, 2), nullable=False, default=5.0)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class TaxAccountSettings(db.Model):
    """PPN/PPh default accounts. Single-row config table."""
    __tablename__ = 'tax_account_settings'

    id = db.Column(db.Integer, primary_key=True)
    akun_ppn_keluaran_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_ppn_masukan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_pph22_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_pph23_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CompanyAccountSettings(db.Model):
    """Equity/laba ditahan accounts, plus currency/exchange-rate settings
    (folded in here rather than a separate tab, per 2026-08-14 decision).
    Single-row config table."""
    __tablename__ = 'company_account_settings'

    id = db.Column(db.Integer, primary_key=True)
    akun_ekuitas_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_laba_ditahan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    exchange_rate_refresh_enabled = db.Column(db.Boolean, default=True, nullable=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class InventoryAccountSettings(db.Model):
    """Akun selisih stok - mandatory before posting stok opname results,
    per Accurate's pattern. Single-row config table."""
    __tablename__ = 'inventory_account_settings'

    id = db.Column(db.Integer, primary_key=True)
    akun_penyesuaian_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ExchangeRate(db.Model):
    """Cache for daily-refreshed exchange rate feed (ExchangeRate-API open-access,
    open.er-api.com/v6/latest/USD, no key needed). Falls back to last known rate
    if the API is unreachable."""
    __tablename__ = 'exchange_rates'

    id = db.Column(db.Integer, primary_key=True)
    currency_pair = db.Column(db.String(10), nullable=False, index=True)  # e.g. 'USD_IDR'
    rate = db.Column(db.Numeric(20, 6), nullable=False)
    fetched_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class RecurringPayment(db.Model):
    """
    Master record for a recurring monthly bill (WiFi, listrik, air, etc).
    Per Bayu's 2026-08-16 decision: amount varies month to month (not a
    fixed subscription fee), so this only holds the "what/who" - the
    actual amount is entered each month via RecurringPaymentTransaction.
    No automatic scheduling/reminders - purely a named template so users
    don't have to re-type "PLN - Listrik Pabrik" every single month.
    """
    __tablename__ = 'recurring_payments'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)  # e.g. "Listrik Pabrik", "WiFi Kantor"
    category = db.Column(db.String(50), nullable=False)  # electricity, water, internet, other
    vendor_name = db.Column(db.String(200), nullable=True)  # e.g. "PLN", "Indihome"
    # 2026-10-22: "Listrik Pabrik" and "WiFi Kantor" are both category
    # 'electricity'/'internet' with no structured way to tell factory from
    # office spend apart - category alone can't drive GL routing (the same
    # category covers both). This per-template flag lets the user mark
    # which specific bills are factory/manufacturing overhead (-> posts to
    # 5-1300 HPP - Overhead, Cost of Sales) vs everything else (stays on
    # the shared Beban Operasional account, per the 2026-08-16 decision).
    is_factory_cost = db.Column(db.Boolean, default=False, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class RecurringPaymentTransaction(db.Model):
    """
    Actual monthly payment record against a RecurringPayment template.
    Posts a GL journal (Debit Beban Operasional / Credit Kas) when created,
    reusing the same global 'beban_operasional' account as regular expense
    claims (per Bayu's 2026-08-16 decision - one shared expense account
    rather than per-category accounts for now).
    """
    __tablename__ = 'recurring_payment_transactions'

    id = db.Column(db.Integer, primary_key=True)
    transaction_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    recurring_payment_id = db.Column(db.Integer, db.ForeignKey('recurring_payments.id'), nullable=False, index=True)
    payment_date = db.Column(db.Date, nullable=False, index=True)
    period_label = db.Column(db.String(20), nullable=True)  # e.g. "2026-08" for reporting/dedup checks
    amount = db.Column(db.Numeric(15, 2), nullable=False)
    notes = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    recurring_payment = db.relationship('RecurringPayment')


class NumberSequenceCounter(db.Model):
    """Row-locked counter backing utils.helpers.generate_number() (2026-10-16).

    generate_number() previously found "the last used number" via a plain
    SELECT (max over existing rows matching prefix+year+month), then the
    caller INSERTed a new row using next_seq - a classic TOCTOU race: two
    concurrent requests creating e.g. 2 shipping orders in the same second
    could both read the same "last" number and both try to insert the same
    new number. Every numbered column has a DB unique constraint, so this
    never silently duplicated data - the second insert just failed with an
    IntegrityError, surfacing as a confusing 500 to whichever staff member
    lost the race. This table fixes it at the source: one row per
    (prefix, period), locked with SELECT ... FOR UPDATE so concurrent
    callers serialize on the counter instead of racing on a derived SELECT.
    """
    __tablename__ = 'number_sequence_counters'

    id = db.Column(db.Integer, primary_key=True)
    prefix = db.Column(db.String(50), nullable=False)
    period = db.Column(db.String(10), nullable=False)  # 'YYYYMM'
    last_seq = db.Column(db.Integer, nullable=False, default=0)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('prefix', 'period', name='uq_number_sequence_counter_prefix_period'),
    )


class NumberSequence(db.Model):
    """
    Optional override for document number prefixes (INV, PO, JE, etc),
    configurable from Settings rather than hardcoded at each call site.
    Per Bayu's 2026-08-16 decision to keep this additive rather than
    retrofitting the many existing generate_number() call sites: this only
    powers NEW call sites written going forward (via generate_number_v2()
    in utils/helpers.py) - it does not change behavior for any of the
    dozens of existing generate_number(prefix, ...) calls already in the
    codebase, which keep their hardcoded prefixes untouched.
    """
    __tablename__ = 'number_sequences'

    id = db.Column(db.Integer, primary_key=True)
    sequence_key = db.Column(db.String(50), unique=True, nullable=False, index=True)  # e.g. 'invoice', 'purchase_order'
    prefix = db.Column(db.String(20), nullable=False)  # e.g. 'INV', 'PO'
    description = db.Column(db.String(200), nullable=True)
    # Full number template, e.g. 'YY-MM-OLC-###' -> 26-11-OLC-011 (Finance's
    # requested purchase order format, 2026-11-19). Tokens: YYYY, YY, MM, DD
    # and a run of '#' for the sequence (its length is the minimum padding).
    # Empty = keep the old prefix-only behaviour.
    number_format = db.Column(db.String(100), nullable=True)
    # When the sequence restarts: 'year', 'month' (old behaviour) or 'never'.
    reset_period = db.Column(db.String(10), nullable=False, default='month')
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PeriodClose(db.Model):
    """
    Records that a given accounting period (year+month) has been closed via
    the "Proses Akhir Bulan" flow - mirrors Accurate's Period End feature.
    Existence of a row for (period_year, period_month) means that period is
    locked: new/edited transactions dated within it should be rejected by
    the transaction-creating routes (not yet enforced everywhere - see
    finance_helpers.py's is_period_locked() for the check routes should
    call before allowing a backdated transaction).
    """
    __tablename__ = 'period_closes'

    id = db.Column(db.Integer, primary_key=True)
    period_year = db.Column(db.Integer, nullable=False)
    period_month = db.Column(db.Integer, nullable=False)
    closed_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    closed_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    depreciation_summary = db.Column(db.JSON, nullable=True)  # output of run_monthly_depreciation()
    notes = db.Column(db.Text, nullable=True)

    __table_args__ = (
        db.UniqueConstraint('period_year', 'period_month', name='uq_period_close_year_month'),
    )


class PeriodTransactionTypeLock(db.Model):
    """Kunci PARSIAL per jenis transaksi (2026-09-28, mendekati konsep "posting
    period variant" SAP - di SAP dikunci per Account Type D/K/A/M/S; di sini
    dikunci per transaction_type karena is_period_locked() dipanggil per RUTE
    sumber transaksi, bukan per akun GL).

    Beda dengan PeriodClose (kunci PENUH, semua jenis transaksi + depresiasi
    otomatis + validasi berurutan): ini untuk kasus "AP sudah final duluan,
    tapi jurnal manual/GL masih boleh untuk adjustment" - HR/Finance mengunci
    transaction_type tertentu tanpa harus menutup periode secara penuh.

    transaction_type memakai string yang SAMA dengan reference_type yang
    sudah dipakai post_pending_journal() di seluruh sistem: 'purchase_invoice',
    'sales_invoice', 'payment', 'expense', 'reimbursement', 'asset',
    'asset_disposal', 'payroll', 'journal_entry' (manual), 'stock_opname',
    'goods_receipt', 'purchase_return', 'sales_delivery', 'work_order',
    'recurring_payment', 'customer_deposit_usage'. Nilai bebas string (bukan
    FK/enum) sengaja - sama seperti reference_type yang sudah begini di
    seluruh codebase, supaya modul baru bisa pakai transaction_type baru
    tanpa migrasi skema.
    """
    __tablename__ = 'period_transaction_type_locks'

    id = db.Column(db.Integer, primary_key=True)
    period_year = db.Column(db.Integer, nullable=False)
    period_month = db.Column(db.Integer, nullable=False)
    transaction_type = db.Column(db.String(50), nullable=False)
    locked_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    locked_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    notes = db.Column(db.Text, nullable=True)

    __table_args__ = (
        db.UniqueConstraint('period_year', 'period_month', 'transaction_type', name='uq_period_txn_type_lock'),
    )


class PeriodAccountTypeLock(db.Model):
    """Kunci per Account Type ala SAP (2026-10-06, SAP-equivalence plan item
    #2) - lapisan TAMBAHAN di atas PeriodTransactionTypeLock, bukan
    pengganti. SAP mengunci posting period per 5 bucket subledger asal
    dokumen: D=Debitur/AR, K=Kreditur/AP, M=Material/Inventory,
    S=GL langsung, A=Aset Tetap.

    transaction_type yang sudah dipakai di seluruh codebase (lihat
    PeriodTransactionTypeLock) sebenarnya sudah merepresentasikan sumbu
    yang SAMA (subledger asal dokumen) - lihat
    utils.finance_helpers.TRANSACTION_TYPE_TO_SAP_BUCKET untuk mapping
    statisnya. Lock ini dicek SETELAH PeriodTransactionTypeLock di
    is_period_locked() - kalau admin cukup mengunci satu transaction_type
    spesifik, pakai lock yang lama; kalau mau mengunci satu bucket SAP
    penuh (mis. seluruh AP, apa pun transaction_type persisnya), pakai ini.

    PENTING: jangan ketukar dengan Account.account_type (asset/liability/
    equity/revenue/expense) - itu kategori neraca per AKUN GL, sumbu yang
    sama sekali berbeda dari bucket subledger D/K/M/S/A di sini.
    """
    __tablename__ = 'period_account_type_locks'

    id = db.Column(db.Integer, primary_key=True)
    period_year = db.Column(db.Integer, nullable=False)
    period_month = db.Column(db.Integer, nullable=False)
    account_type_bucket = db.Column(db.String(1), nullable=False)  # D/K/M/S/A
    locked_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    locked_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    notes = db.Column(db.Text, nullable=True)

    __table_args__ = (
        db.UniqueConstraint('period_year', 'period_month', 'account_type_bucket', name='uq_period_acct_type_lock'),
    )


class ClosingTaskDefinition(db.Model):
    """Daftar tugas checklist closing yang harus/boleh diselesaikan sebelum
    periode ditutup (2026-09-28) - versi ringan dari "Closing Cockpit" SAP.
    Satu tabel definisi GLOBAL (bukan per-periode) - status per-periode ada
    di PeriodClosingTaskStatus. Admin bisa tambah/nonaktifkan task lewat
    endpoint CRUD tanpa perlu migrasi kalau kebijakan closing berubah."""
    __tablename__ = 'closing_task_definitions'

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(50), unique=True, nullable=False)
    label = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    is_required = db.Column(db.Boolean, default=True, nullable=False)  # blokir closing kalau belum selesai (bisa di-force override, lihat routes)
    display_order = db.Column(db.Integer, default=0, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class PeriodClosingTaskStatus(db.Model):
    """Status satu task checklist untuk satu periode tertentu."""
    __tablename__ = 'period_closing_task_statuses'

    id = db.Column(db.Integer, primary_key=True)
    period_year = db.Column(db.Integer, nullable=False)
    period_month = db.Column(db.Integer, nullable=False)
    task_code = db.Column(db.String(50), db.ForeignKey('closing_task_definitions.code'), nullable=False)
    is_completed = db.Column(db.Boolean, default=False, nullable=False)
    completed_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)
    notes = db.Column(db.Text, nullable=True)

    task_definition = db.relationship('ClosingTaskDefinition')

    __table_args__ = (
        db.UniqueConstraint('period_year', 'period_month', 'task_code', name='uq_period_closing_task'),
    )


class BankStatement(db.Model):
    """One imported bank mutation/statement file (2026-09-17, closes the SAP
    FI bank-reconciliation gap - previously zero code anywhere matched GL
    cash/bank postings against real bank transactions). Header row per
    import; the actual mutation rows are BankStatementLine."""
    __tablename__ = 'bank_statements'

    id = db.Column(db.Integer, primary_key=True)
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False)  # must be Account.is_cash_bank
    period_start = db.Column(db.Date, nullable=False)
    period_end = db.Column(db.Date, nullable=False)
    source_filename = db.Column(db.String(255), nullable=True)
    # Berkas rekening korannya benar-benar disimpan (2026-12-11). Sebelumnya
    # berkasnya dibaca lalu dibuang dan hanya namanya tersisa - jadi tidak ada
    # yang bisa membukanya lagi waktu ditanya auditor. Boleh kosong: baris ini
    # juga dipakai impor lama yang tidak menyimpan berkas.
    file_path = db.Column(db.String(500), nullable=True)
    file_size = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    imported_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    imported_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    account = db.relationship('Account')
    lines = db.relationship('BankStatementLine', back_populates='statement', cascade='all, delete-orphan')


class BankStatementLine(db.Model):
    """One row of an imported bank statement - a real bank mutation waiting
    to be matched (manually, via the reconciliation UI) against the
    AccountingEntry that recorded it internally. amount is signed: positive
    = money in (credit/deposit), negative = money out (debit/withdrawal)."""
    __tablename__ = 'bank_statement_lines'

    id = db.Column(db.Integer, primary_key=True)
    statement_id = db.Column(db.Integer, db.ForeignKey('bank_statements.id', ondelete='CASCADE'), nullable=False)
    line_date = db.Column(db.Date, nullable=False, index=True)
    description = db.Column(db.String(500), nullable=True)
    reference_number = db.Column(db.String(100), nullable=True)
    amount = db.Column(db.Numeric(15, 2), nullable=False)  # signed: +in, -out

    is_matched = db.Column(db.Boolean, default=False, nullable=False)
    matched_accounting_entry_id = db.Column(db.Integer, db.ForeignKey('accounting_entries.id'), nullable=True)
    matched_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    matched_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    statement = db.relationship('BankStatement', back_populates='lines')
    matched_accounting_entry = db.relationship('AccountingEntry')
