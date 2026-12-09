"""Bon Pembelian Barang.

Belanja yang tidak lewat jalur PO -> Penerimaan -> Faktur: beli di toko, di
pasar, di e-commerce, atau ambil langsung ke pemasok. Dua hal yang membuatnya
berbeda dari Pengeluaran (Expense) dan Kas Kecil, yang sama-sama satu nilai per
transaksi tanpa rincian:

- barangnya DIRINCI per baris, dan tiap baris boleh diketik bebas (nama apa pun
  yang tertulis di nota) ATAU dipilih dari daftar barang. Yang dipilih dari
  daftar bisa masuk stok; yang diketik bebas jadi biaya.
- yang mengisi BUKAN orang akuntansi. Staff yang belanja obeng set atau
  toolkit jaringan cuma mengisi apa yang dia tahu: beli apa, di mana, berapa,
  untuk keperluan apa, dan uangnya dari mana ("saya bayar sendiri dulu").
  Akun perkiraan, gudang, dan jurnalnya ditentukan Finance saat memproses -
  memaksa orang gudang atau admin memilih akun beban hanya membuat bonnya
  tidak pernah diisi.

Alurnya: diajukan (belum menyentuh buku besar) -> Finance memproses (jurnal
terbentuk, stok masuk kalau barangnya terdaftar) atau ditolak.

Diminta 2026-12-08, dirombak hari yang sama setelah pertanyaan yang benar:
"emang kalo yg input staff admin biasa butuh obeng set gimana?"
"""
from datetime import datetime

from . import db

SUMBER = ('supplier', 'online', 'toko', 'lainnya')
CARA_BAYAR = ('kas_bank', 'talangan_karyawan', 'hutang_pemasok', 'kas_kecil')
# Satu bon, dua tahap - karena "minta dibelikan perusahaan" dan "saya sudah
# beli, ganti uang saya" itu dua kejadian yang berbeda:
#
#   diminta    belum dibeli. Deskripsi barang + harga PERKIRAAN + tautan kalau
#              mau beli online. TIDAK ada nota, karena memang belum ada - inilah
#              yang dulu salah: mewajibkan nota membuat permintaan "tolong
#              belikan" mustahil diisi (koreksi pemilik 2026-12-09).
#   disetujui  Finance setuju barangnya dibeli.
#   dibelikan  sudah dibeli: harga SEBENARNYA sudah diisi dan notanya ada.
#              Bon yang barangnya sudah terlanjur dibeli sendiri lahir langsung
#              di tahap ini.
#   posted     Finance sudah menjurnalkannya.
STATUS = ('diminta', 'disetujui', 'dibelikan', 'posted', 'ditolak', 'cancelled')

# Tahap yang notanya sudah harus ada. Sebelum ini, memintanya tidak masuk akal.
STATUS_BERNOTA = ('dibelikan', 'posted')

# Bukti yang wajib sebelum Finance boleh menjurnalkan, menurut cara belanjanya:
#   - beli online           -> tautan lapaknya (pesanan/produk)
#   - beli di toko/pasar    -> foto nota toko
#   - dibayar sendiri dulu  -> invoice/nota, PDF atau tangkapan layar
# Bisa berlaku sekaligus (belanja online yang ditalangi sendiri butuh tautan
# DAN bukti bayarnya), dan itu memang maksudnya. Tautan untuk belanja online
# diminta sejak tahap `diminta` - bukan sebagai bukti, tapi supaya yang
# belanja tahu persis barang mana yang dimaksud.

# Jawaban "uangnya dari mana" dalam bahasa orang yang belanja, bukan bahasa
# akuntansi. Finance yang menerjemahkannya jadi cara bayar + akun saat
# memproses; nilai di sini cuma usulan.
UANG_DARI = {
    'bayar_sendiri': 'talangan_karyawan',
    'kas_kecil': 'kas_kecil',
    'kas_bank': 'kas_bank',
    'tagih_pemasok': 'hutang_pemasok',
}

# Keperluan belanja dalam bahasa awam. Dipetakan ke akun beban lewat
# GlobalAccountDefault dengan kunci 'bon_<slug>' - Finance menyetelnya sekali
# (di Pengaturan Akun, atau langsung saat memproses bon pertama kategori itu),
# sesudah itu bon berikutnya terisi sendiri.
KEPERLUAN = (
    ('peralatan_kerja', 'Peralatan dan perkakas kerja'),
    ('perlengkapan_kantor', 'Perlengkapan kantor dan ATK'),
    ('sparepart', 'Sparepart dan perbaikan'),
    ('sampling', 'Bahan untuk sampling atau percobaan'),
    ('it_jaringan', 'Keperluan IT dan jaringan'),
    ('k3_kebersihan', 'Perlengkapan K3 dan kebersihan'),
    ('bahan_produksi', 'Bahan untuk produksi'),
    ('lainnya', 'Lainnya'),
)
KEPERLUAN_LABEL = dict(KEPERLUAN)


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

    # Keperluan belanja (bahasa awam) + jawaban staff soal uangnya. Keduanya
    # diisi yang belanja; keduanya cuma usulan untuk Finance.
    expense_kind = db.Column(db.String(50), nullable=True)
    settlement_request = db.Column(db.String(30), nullable=True)

    # Ditentukan Finance saat memproses, bukan saat bon diajukan.
    payment_method = db.Column(db.String(30), nullable=True)
    bank_account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    credit_account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    petty_cash_fund_id = db.Column(db.Integer, db.ForeignKey('petty_cash_funds.id'), nullable=True)

    reference_number = db.Column(db.String(100), nullable=True)   # no. nota/struk toko
    notes = db.Column(db.Text, nullable=True)
    total_amount = db.Column(db.Numeric(18, 2), nullable=False, default=0)

    status = db.Column(db.String(20), nullable=False, default='diminta', index=True)
    journal_number = db.Column(db.String(50), nullable=True)

    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    # Finance menyetujui bahwa barangnya boleh dibeli (tahap `diminta`).
    approved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    # Siapa yang akhirnya belanja dan kapan - bisa orang lain dari yang minta.
    bought_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    bought_at = db.Column(db.DateTime, nullable=True)
    posted_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    posted_at = db.Column(db.DateTime, nullable=True)
    rejected_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    rejected_at = db.Column(db.DateTime, nullable=True)
    reject_reason = db.Column(db.Text, nullable=True)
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
    attachments = db.relationship('PurchaseVoucherAttachment', back_populates='voucher',
                                  cascade='all, delete-orphan',
                                  order_by='PurchaseVoucherAttachment.id')

    @property
    def kurang_untuk_diminta(self):
        """Yang masih kurang supaya permintaannya bisa dikerjakan orang lain.
        Belanja online tanpa tautan berarti yang belanja harus menebak barang
        mana yang dimaksud."""
        kurang = []
        if self.source_type == 'online' and not any(a.kind == 'link' for a in self.attachments):
            kurang.append('tautan lapak/pesanan online')
        return kurang

    @property
    def bukti_kurang(self):
        """Bukti apa yang masih kurang sebelum bon ini boleh dijurnalkan.
        Daftar kosong berarti lengkap.

        Bon yang barangnya BELUM dibeli tidak dinilai di sini - notanya memang
        belum ada, dan memintanya di tahap itu yang membuat permintaan "tolong
        belikan" mustahil diisi.
        """
        if self.status not in STATUS_BERNOTA:
            return []
        ada_berkas = any(a.kind == 'file' for a in self.attachments)
        ada_tautan = any(a.kind == 'link' for a in self.attachments)
        kurang = []
        if self.source_type == 'online' and not ada_tautan:
            kurang.append('tautan lapak/pesanan online')
        if self.settlement_request == 'bayar_sendiri' and not ada_berkas:
            kurang.append('invoice atau nota yang dibayar sendiri (PDF atau tangkapan layar)')
        elif self.source_type in ('toko', 'lainnya') and not ada_berkas:
            kurang.append('foto nota toko')
        elif self.source_type == 'supplier' and not ada_berkas:
            kurang.append('nota atau invoice pemasok')
        return kurang

    def to_dict(self, with_items=True):
        d = {
            'id': self.id, 'number': self.number,
            'voucher_date': self.voucher_date.isoformat() if self.voucher_date else None,
            'source_type': self.source_type,
            'supplier_id': self.supplier_id,
            'supplier_name': self.supplier.company_name if self.supplier else None,
            'source_name': self.source_name,
            'expense_kind': self.expense_kind,
            'expense_kind_label': KEPERLUAN_LABEL.get(self.expense_kind, self.expense_kind),
            'settlement_request': self.settlement_request,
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
            'created_by': self.created_by,
            'created_by_name': getattr(self.creator, 'full_name', None) if self.creator else None,
            'posted_at': self.posted_at.isoformat() if self.posted_at else None,
            'reject_reason': self.reject_reason,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'cancel_reason': self.cancel_reason,
        }
        d['bukti_kurang'] = self.bukti_kurang
        d['kurang_untuk_diminta'] = self.kurang_untuk_diminta
        # Bon yang belum dibelanjakan bernilai 0 - benar, tapi di daftar itu
        # terbaca seperti bon kosong. Perkiraannya ikut dikirim supaya layar
        # bisa menulis "perkiraan Rp 150.000" alih-alih "Rp 0".
        d['estimated_amount'] = round(sum(float(i.estimated_unit_price or 0) * float(i.quantity or 0)
                                          for i in self.items), 2)
        d['sudah_dibeli'] = self.status in STATUS_BERNOTA
        d['approved_at'] = self.approved_at.isoformat() if self.approved_at else None
        d['bought_at'] = self.bought_at.isoformat() if self.bought_at else None
        if with_items:
            d['items'] = [i.to_dict() for i in self.items]
            d['attachments'] = [a.to_dict() for a in self.attachments]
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
    # Harga PERKIRAAN diisi saat barangnya belum dibeli; `unit_price` baru
    # terisi setelah betul-betul dibelanjakan. Untuk bon yang barangnya sudah
    # terlanjur dibeli, keduanya sama sejak awal.
    estimated_unit_price = db.Column(db.Numeric(18, 2), nullable=True)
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

    @property
    def bisa_masuk_stok(self):
        """Boleh diberi gudang oleh Finance? Hanya kalau barangnya terdaftar -
        nama yang diketik bebas tidak ada stoknya untuk ditambah."""
        return bool(self.product_id or self.material_id)

    def to_dict(self):
        barang = self.product or self.material
        return {
            'id': self.id, 'line_number': self.line_number,
            'product_id': self.product_id, 'material_id': self.material_id,
            'item_code': getattr(barang, 'code', None),
            'item_name': self.item_name,
            'quantity': float(self.quantity or 0), 'uom': self.uom,
            'estimated_unit_price': (float(self.estimated_unit_price)
                                     if self.estimated_unit_price is not None else None),
            'unit_price': float(self.unit_price or 0),
            'total_price': float(self.total_price or 0),
            'location_id': self.location_id,
            'account_id': self.account_id,
            'account_label': (f'{self.account.account_code} - {self.account.account_name}'
                              if self.account else None),
            'masuk_stok': self.masuk_stok,
            'bisa_masuk_stok': self.bisa_masuk_stok,
            'notes': self.notes,
        }


class PurchaseVoucherAttachment(db.Model):
    """Bukti bahwa belanjanya benar-benar terjadi.

    Dua bentuk dalam satu tabel: berkas (foto nota, PDF invoice, tangkapan
    layar pesanan) dan tautan (halaman pesanan di lapak online). Satu bon boleh
    punya beberapa - nota tiga lembar, atau tautan plus bukti transfer.

    Diminta 2026-12-08: "intinya harus ada bukti kalo beneran beli".
    """
    __tablename__ = 'purchase_voucher_attachments'

    id = db.Column(db.Integer, primary_key=True)
    voucher_id = db.Column(db.Integer, db.ForeignKey('purchase_vouchers.id', ondelete='CASCADE'),
                           nullable=False, index=True)
    kind = db.Column(db.String(10), nullable=False)        # 'file' | 'link'

    file_path = db.Column(db.String(500), nullable=True)   # hanya untuk 'file'
    file_name = db.Column(db.String(255), nullable=True)
    file_type = db.Column(db.String(100), nullable=True)
    file_size = db.Column(db.Integer, nullable=True)
    url = db.Column(db.Text, nullable=True)                # hanya untuk 'link'

    notes = db.Column(db.String(255), nullable=True)
    uploaded_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    voucher = db.relationship('PurchaseVoucher', back_populates='attachments')
    uploader = db.relationship('User')

    def to_dict(self):
        return {
            'id': self.id, 'kind': self.kind,
            'file_name': self.file_name, 'file_type': self.file_type,
            'file_size': self.file_size, 'url': self.url,
            'notes': self.notes,
            'uploaded_by_name': getattr(self.uploader, 'full_name', None) if self.uploader else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f'<PurchaseVoucherAttachment {self.kind} bon={self.voucher_id}>'
