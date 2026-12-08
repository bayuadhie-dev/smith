"""Bon Pembelian Barang.

Belanja yang tidak lewat jalur PO -> Penerimaan -> Faktur: beli di toko, di
pasar, di e-commerce, atau ambil langsung ke pemasok. Dua hal yang membuatnya
berbeda dari Pengeluaran (Expense) dan Kas Kecil, yang sama-sama satu nilai per
transaksi tanpa rincian:

- barangnya DIRINCI per baris, dan tiap baris boleh diketik bebas (nama apa pun
  yang tertulis di nota) ATAU dipilih dari daftar barang. Yang dipilih dari
  daftar bisa langsung masuk stok; yang diketik bebas jadi biaya.
- cara bayarnya empat macam: langsung dari kas/bank, ditalangi karyawan,
  jadi hutang ke pemasok, atau dari kas kecil.

Diminta 2026-12-08.
"""
from datetime import datetime

from . import db

SUMBER = ('supplier', 'online', 'toko', 'lainnya')
CARA_BAYAR = ('kas_bank', 'talangan_karyawan', 'hutang_pemasok', 'kas_kecil')


class PurchaseVoucher(db.Model):
    __tablename__ = 'purchase_vouchers'

    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(50), unique=True, nullable=False, index=True)
    voucher_date = db.Column(db.Date, nullable=False, index=True)

    # Beli di mana. `source_name` selalu diisi - untuk pemasok terdaftar pun
    # namanya ikut disalin, supaya bon lama tetap terbaca kalau pemasoknya
    # kelak dinonaktifkan atau berganti nama.
    source_type = db.Column(db.String(20), nullable=False, default='toko')
    supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id'), nullable=True)
    source_name = db.Column(db.String(200), nullable=False)

    payment_method = db.Column(db.String(30), nullable=False, default='kas_bank')
    bank_account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    credit_account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    petty_cash_fund_id = db.Column(db.Integer, db.ForeignKey('petty_cash_funds.id'), nullable=True)

    reference_number = db.Column(db.String(100), nullable=True)   # no. nota/struk toko
    notes = db.Column(db.Text, nullable=True)
    total_amount = db.Column(db.Numeric(18, 2), nullable=False, default=0)

    status = db.Column(db.String(20), nullable=False, default='posted', index=True)
    journal_number = db.Column(db.String(50), nullable=True)

    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    cancelled_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    cancelled_at = db.Column(db.DateTime, nullable=True)
    cancel_reason = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    supplier = db.relationship('Supplier')
    bank_account = db.relationship('Account', foreign_keys=[bank_account_id])
    credit_account = db.relationship('Account', foreign_keys=[credit_account_id])
    creator = db.relationship('User', foreign_keys=[created_by])
    items = db.relationship('PurchaseVoucherItem', back_populates='voucher',
                            cascade='all, delete-orphan', order_by='PurchaseVoucherItem.line_number')

    def to_dict(self, with_items=True):
        d = {
            'id': self.id, 'number': self.number,
            'voucher_date': self.voucher_date.isoformat() if self.voucher_date else None,
            'source_type': self.source_type,
            'supplier_id': self.supplier_id,
            'supplier_name': self.supplier.company_name if self.supplier else None,
            'source_name': self.source_name,
            'payment_method': self.payment_method,
            'bank_account': ({'id': self.bank_account.id, 'code': self.bank_account.account_code,
                              'name': self.bank_account.account_name} if self.bank_account else None),
            'credit_account': ({'id': self.credit_account.id, 'code': self.credit_account.account_code,
                                'name': self.credit_account.account_name} if self.credit_account else None),
            'petty_cash_fund_id': self.petty_cash_fund_id,
            'reference_number': self.reference_number,
            'notes': self.notes,
            'total_amount': float(self.total_amount or 0),
            'status': self.status,
            'journal_number': self.journal_number,
            'created_by_name': getattr(self.creator, 'full_name', None) if self.creator else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'cancel_reason': self.cancel_reason,
        }
        if with_items:
            d['items'] = [i.to_dict() for i in self.items]
            d['jumlah_baris_stok'] = sum(1 for i in self.items if i.masuk_stok)
        return d

    def __repr__(self):
        return f'<PurchaseVoucher {self.number}>'


class PurchaseVoucherItem(db.Model):
    __tablename__ = 'purchase_voucher_items'

    id = db.Column(db.Integer, primary_key=True)
    voucher_id = db.Column(db.Integer, db.ForeignKey('purchase_vouchers.id', ondelete='CASCADE'),
                           nullable=False, index=True)
    line_number = db.Column(db.Integer, nullable=False)

    # Salah satu saja terisi - atau tidak sama sekali kalau barangnya diketik
    # bebas. `item_name` SELALU terisi: itu nama sebagaimana tertulis di nota,
    # yang belum tentu sama dengan nama di master barang.
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    item_name = db.Column(db.String(255), nullable=False)

    quantity = db.Column(db.Numeric(15, 3), nullable=False, default=1)
    uom = db.Column(db.String(20), nullable=True)
    unit_price = db.Column(db.Numeric(18, 2), nullable=False, default=0)
    total_price = db.Column(db.Numeric(18, 2), nullable=False, default=0)

    # Gudang tujuan - terisi hanya kalau barangnya masuk stok.
    location_id = db.Column(db.Integer, db.ForeignKey('warehouse_locations.id'), nullable=True)
    # Akun beban - untuk baris yang TIDAK masuk stok.
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    notes = db.Column(db.Text, nullable=True)

    voucher = db.relationship('PurchaseVoucher', back_populates='items')
    product = db.relationship('Product')
    material = db.relationship('Material')
    account = db.relationship('Account')

    @property
    def masuk_stok(self):
        """Baris ini menambah stok? Hanya barang terdaftar yang punya gudang."""
        return bool((self.product_id or self.material_id) and self.location_id)

    def to_dict(self):
        barang = self.product or self.material
        return {
            'id': self.id, 'line_number': self.line_number,
            'product_id': self.product_id, 'material_id': self.material_id,
            'item_code': getattr(barang, 'code', None),
            'item_name': self.item_name,
            'quantity': float(self.quantity or 0), 'uom': self.uom,
            'unit_price': float(self.unit_price or 0),
            'total_price': float(self.total_price or 0),
            'location_id': self.location_id,
            'account_id': self.account_id,
            'account_label': (f'{self.account.account_code} - {self.account.account_name}'
                              if self.account else None),
            'masuk_stok': self.masuk_stok,
            'notes': self.notes,
        }
