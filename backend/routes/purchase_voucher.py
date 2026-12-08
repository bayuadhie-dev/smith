"""Bon Pembelian Barang - belanja di luar jalur PO -> Penerimaan -> Faktur.

Barang boleh diketik bebas (nama sebagaimana tertulis di nota) atau dipilih
dari daftar barang. Yang dipilih dari daftar DAN diberi gudang akan menambah
stok, dinilai dari harga di bon itu; sisanya jadi biaya.

Empat cara bayar: langsung kas/bank, ditalangi karyawan, jadi hutang pemasok,
atau dari kas kecil. Diminta 2026-12-08.
"""
from datetime import datetime

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from models import db
from models.purchase_voucher import CARA_BAYAR, SUMBER, PurchaseVoucher, PurchaseVoucherItem
from utils import generate_number_v2, tanggal_dokumen
from utils.auth_decorators import require_permission

purchase_voucher_bp = Blueprint('purchase_voucher', __name__)


class BonError(Exception):
    def __init__(self, pesan, status=400):
        super().__init__(pesan)
        self.pesan, self.status = pesan, status


@purchase_voucher_bp.errorhandler(BonError)
def _tangani(e):
    db.session.rollback()
    return jsonify({'error': e.pesan}), e.status


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        raise BonError(f'"{v}" bukan angka')


def _akun(account_id, label):
    from models.finance import Account

    a = db.session.get(Account, int(account_id)) if account_id else None
    if not a:
        raise BonError(f'{label} belum dipilih atau tidak ditemukan')
    return a


# ─────────────────────────────────────────────
# Pilihan untuk formulir
# ─────────────────────────────────────────────
@purchase_voucher_bp.route('/pilihan', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view', 'finance.view')
def pilihan():
    from models.finance import Account
    from models.petty_cash import PettyCashFund
    from models.purchasing import Supplier
    from models.warehouse import WarehouseLocation, WarehouseZone

    kas = Account.query.filter(Account.is_cash_bank.is_(True), Account.is_active.is_(True)).order_by(Account.account_code).all()
    beban = Account.query.filter(Account.account_type == 'expense', Account.is_active.is_(True),
                                 Account.is_header.is_(False)).order_by(Account.account_code).all()
    hutang = Account.query.filter(Account.account_type == 'liability', Account.is_active.is_(True),
                                  Account.is_header.is_(False)).order_by(Account.account_code).all()
    gudang = db.session.query(WarehouseLocation, WarehouseZone).join(
        WarehouseZone, WarehouseZone.id == WarehouseLocation.zone_id).filter(
        WarehouseLocation.is_active.is_(True), WarehouseZone.is_active.is_(True)
    ).order_by(WarehouseZone.code, WarehouseLocation.location_code).all()

    def ak(a):
        return {'id': a.id, 'code': a.account_code, 'name': a.account_name}

    return jsonify({
        'sumber': [{'key': 'supplier', 'label': 'Pemasok terdaftar'},
                   {'key': 'online', 'label': 'Online / e-commerce'},
                   {'key': 'toko', 'label': 'Toko / pasar'},
                   {'key': 'lainnya', 'label': 'Lainnya'}],
        'cara_bayar': [{'key': 'kas_bank', 'label': 'Langsung dari kas/bank'},
                       {'key': 'talangan_karyawan', 'label': 'Ditalangi karyawan'},
                       {'key': 'hutang_pemasok', 'label': 'Hutang ke pemasok'},
                       {'key': 'kas_kecil', 'label': 'Dari kas kecil'}],
        'akun_kas': [ak(a) for a in kas],
        'akun_beban': [ak(a) for a in beban],
        'akun_hutang': [ak(a) for a in hutang],
        'suppliers': [{'id': s.id, 'code': s.code, 'name': s.company_name}
                      for s in Supplier.query.filter(Supplier.is_active.is_(True)).order_by(Supplier.company_name).all()],
        'kas_kecil': [{'id': f.id, 'code': f.code, 'name': f.name}
                      for f in PettyCashFund.query.filter(PettyCashFund.is_active.is_(True)).all()],
        'gudang': [{'id': l.id, 'label': f'{z.name} - {l.location_code}'} for l, z in gudang],
    })


@purchase_voucher_bp.route('/barang', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view', 'finance.view')
def cari_barang():
    """Dropdown barang: produk DAN bahan sekaligus, karena yang dibeli bisa
    keduanya. Tanpa kata kunci pun mengembalikan isi - dropdown kosong membuat
    orang mengira barangnya memang tidak ada."""
    from models.product import Material, Product

    q = (request.args.get('q') or '').strip()
    hasil = []
    for model, jenis in ((Product, 'product'), (Material, 'material')):
        qq = model.query.filter(model.is_active.is_(True))
        if q:
            qq = qq.filter(db.or_(model.code.ilike(f'%{q}%'), model.name.ilike(f'%{q}%')))
        # Tanpa batas: dropdown-nya menyaring di sisi layar, jadi barang yang
        # tidak ikut terkirim tidak akan pernah bisa dipilih sama sekali. Ini
        # masterdata (ratusan baris, bukan transaksi), jadi kirim semuanya.
        for it in qq.order_by(model.name).all():
            hasil.append({'kind': jenis, 'id': it.id, 'code': it.code, 'name': it.name,
                          'uom': it.primary_uom})
    return jsonify({'barang': hasil})


# ─────────────────────────────────────────────
# Daftar & detail
# ─────────────────────────────────────────────
@purchase_voucher_bp.route('', methods=['GET'])
@purchase_voucher_bp.route('/', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view', 'finance.view')
def daftar():
    q = PurchaseVoucher.query
    if request.args.get('status'):
        q = q.filter(PurchaseVoucher.status == request.args['status'])
    dari, sampai = request.args.get('dari'), request.args.get('sampai')
    if dari:
        q = q.filter(PurchaseVoucher.voucher_date >= dari)
    if sampai:
        q = q.filter(PurchaseVoucher.voucher_date <= sampai)
    baris = q.order_by(PurchaseVoucher.voucher_date.desc(), PurchaseVoucher.id.desc()).limit(500).all()
    return jsonify({'vouchers': [v.to_dict(with_items=False) for v in baris],
                    'total': round(sum(float(v.total_amount or 0) for v in baris
                                       if v.status != 'cancelled'), 2)})


@purchase_voucher_bp.route('/<int:vid>', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view', 'finance.view')
def detail(vid):
    v = db.session.get(PurchaseVoucher, vid)
    if not v:
        raise BonError('Bon tidak ditemukan', 404)
    return jsonify(v.to_dict())


# ─────────────────────────────────────────────
# Buat + jurnal
# ─────────────────────────────────────────────
def _baca_baris(data):
    """Baca baris barang. Tiap baris wajib punya nama dan nilai."""
    from models.product import Material, Product

    masuk = data.get('items') or []
    if not masuk:
        raise BonError('Tambahkan minimal satu baris barang')
    keluar = []
    for n, b in enumerate(masuk, start=1):
        pid = b.get('product_id') or None
        mid = b.get('material_id') or None
        if pid and mid:
            raise BonError(f'Baris {n}: pilih produk ATAU bahan, bukan dua-duanya')
        barang = db.session.get(Product, pid) if pid else (db.session.get(Material, mid) if mid else None)
        if (pid or mid) and not barang:
            raise BonError(f'Baris {n}: barang yang dipilih tidak ditemukan')

        nama = (b.get('item_name') or (barang.name if barang else '')).strip()
        if not nama:
            raise BonError(f'Baris {n}: nama barang wajib diisi')
        qty = _f(b.get('quantity') or 1)
        if qty <= 0:
            raise BonError(f'Baris {n}: jumlah harus lebih dari 0')
        harga = _f(b.get('unit_price'))
        if harga < 0:
            raise BonError(f'Baris {n}: harga tidak boleh minus')

        lokasi = b.get('location_id') or None
        if lokasi and not barang:
            raise BonError(f'Baris {n}: barang ketik bebas tidak bisa masuk stok. '
                           'Pilih barang dari daftar dulu, atau kosongkan gudangnya.')
        akun = b.get('account_id') or None
        if not lokasi and not akun:
            raise BonError(f'Baris {n}: pilih gudang (kalau masuk stok) atau akun beban '
                           '(kalau langsung jadi biaya)')
        if lokasi:
            from models.warehouse import WarehouseLocation
            if not db.session.get(WarehouseLocation, int(lokasi)):
                raise BonError(f'Baris {n}: gudang tidak ditemukan')
        if akun and not lokasi:
            _akun(akun, f'Baris {n}: akun beban')

        keluar.append(PurchaseVoucherItem(
            line_number=n, product_id=pid, material_id=mid, item_name=nama[:255],
            quantity=qty, uom=(b.get('uom') or getattr(barang, 'primary_uom', None)),
            unit_price=harga, total_price=round(qty * harga, 2),
            location_id=int(lokasi) if lokasi else None,
            account_id=int(akun) if akun and not lokasi else None,
            notes=(b.get('notes') or '').strip() or None))
    return keluar


def _baca_kepala(data):
    from models.purchasing import Supplier

    sumber = (data.get('source_type') or 'toko').lower()
    if sumber not in SUMBER:
        raise BonError(f'Sumber pembelian harus salah satu dari: {", ".join(SUMBER)}')
    cara = (data.get('payment_method') or 'kas_bank').lower()
    if cara not in CARA_BAYAR:
        raise BonError(f'Cara bayar harus salah satu dari: {", ".join(CARA_BAYAR)}')

    supplier = db.session.get(Supplier, int(data['supplier_id'])) if data.get('supplier_id') else None
    if sumber == 'supplier' and not supplier:
        raise BonError('Pilih pemasoknya, atau ganti sumber pembelian ke Toko/Online/Lainnya')
    if cara == 'hutang_pemasok' and not supplier:
        raise BonError('Hutang ke pemasok harus menyebut pemasoknya')

    nama_sumber = (data.get('source_name') or (supplier.company_name if supplier else '')).strip()
    if not nama_sumber:
        raise BonError('Isi beli di mana - nama toko, lapak online, atau pemasoknya')

    tanggal = tanggal_dokumen(data.get('voucher_date'))
    if not tanggal:
        raise BonError('Tanggal bon tidak valid')

    from utils.finance_helpers import is_period_locked
    if is_period_locked(tanggal.date(), transaction_type='journal_entry'):
        raise BonError(f'Periode {tanggal:%Y-%m} sudah ditutup, bon tidak bisa dicatat di tanggal itu', 409)

    return {'source_type': sumber, 'payment_method': cara, 'supplier': supplier,
            'source_name': nama_sumber[:200], 'tanggal': tanggal,
            'reference_number': (data.get('reference_number') or '').strip()[:100] or None,
            'notes': (data.get('notes') or '').strip() or None}


def _akun_kredit(v, data):
    """Akun yang dikredit, menurut cara bayarnya. Mengembalikan (akun, catatan)."""
    from models.petty_cash import PettyCashFund
    from utils.finance_helpers import resolve_accounts_payable

    cara = v['payment_method']
    if cara == 'kas_bank':
        a = _akun(data.get('bank_account_id'), 'Akun kas/bank')
        if not a.is_cash_bank:
            raise BonError(f'{a.account_code} {a.account_name} bukan akun kas/bank')
        return a, {'bank_account_id': a.id}
    if cara == 'kas_kecil':
        fund = db.session.get(PettyCashFund, int(data['petty_cash_fund_id'])) if data.get('petty_cash_fund_id') else None
        if not fund or not fund.is_active:
            raise BonError('Pilih kas kecil yang dipakai')
        if not fund.cash_account_id:
            raise BonError(f'Kas kecil {fund.name} belum punya akun kas - atur dulu di Kas Kecil')
        return _akun(fund.cash_account_id, 'Akun kas kecil'), {'petty_cash_fund_id': fund.id,
                                                               'bank_account_id': fund.cash_account_id}
    if cara == 'talangan_karyawan':
        # Tidak minta ID karyawan: yang menalangi ditulis di keterangan bon.
        # Memaksa pilih dari master karyawan cuma menghambat - yang belanja
        # sering orang yang tidak sedang dibuka datanya.
        a = _akun(data.get('credit_account_id'), 'Akun hutang ke karyawan')
        if a.account_type != 'liability':
            raise BonError(f'{a.account_code} {a.account_name} bukan akun hutang')
        return a, {'credit_account_id': a.id}
    # hutang_pemasok
    try:
        akun_id = resolve_accounts_payable(v['supplier'].id)
    except ValueError:
        # Jangan dilempar sebagai galat 500 - ini pengaturan yang kurang, dan
        # orang yang mengisi bon perlu tahu persis apa yang harus diatur.
        raise BonError(f'Akun hutang usaha untuk {v["supplier"].company_name} belum diatur. '
                       'Atur di data pemasok, atau atur akun hutang usaha bawaan di '
                       'Pengaturan Akun.')
    return _akun(akun_id, 'Akun hutang usaha'), {'credit_account_id': akun_id}


@purchase_voucher_bp.route('', methods=['POST'])
@purchase_voucher_bp.route('/', methods=['POST'])
@jwt_required()
@require_permission('purchasing.create', 'finance.create')
def buat():
    from models.approval_workflow import PendingJournalEntry
    from utils.finance_helpers import post_pending_journal, resolve_account
    from utils.inventory_helpers import record_inventory_transaction

    user_id = int(get_jwt_identity())
    data = request.get_json() or {}
    kepala = _baca_kepala(data)
    baris = _baca_baris(data)
    akun_kredit, tambahan = _akun_kredit(kepala, data)
    total = round(sum(float(b.total_price) for b in baris), 2)
    if total <= 0:
        raise BonError('Nilai bon harus lebih dari 0')

    v = PurchaseVoucher(
        number=generate_number_v2('purchase_voucher', 'BON', PurchaseVoucher, 'number',
                                  style='slash', tanggal=kepala['tanggal']),
        voucher_date=kepala['tanggal'].date(),
        source_type=kepala['source_type'],
        supplier_id=kepala['supplier'].id if kepala['supplier'] else None,
        source_name=kepala['source_name'],
        payment_method=kepala['payment_method'],
        reference_number=kepala['reference_number'],
        notes=kepala['notes'], total_amount=total,
        status='posted', created_by=user_id, **tambahan)
    v.items = baris
    db.session.add(v)
    db.session.flush()

    # Sisi debit: barang yang masuk stok -> akun persediaannya (penyelesai yang
    # SAMA dengan jurnal lain, lihat resolve_account); sisanya -> akun beban
    # yang dipilih. Digabung per akun supaya jurnalnya tidak berisi sepuluh
    # baris ke akun yang sama.
    per_akun = {}
    for b in baris:
        if b.masuk_stok:
            akun = resolve_account('akun_persediaan_id', product_id=b.product_id,
                                   material_id=b.material_id, category_id=None)
            record_inventory_transaction(
                transaction_type='stock_in', direction='in', quantity=float(b.quantity),
                product_id=b.product_id, material_id=b.material_id,
                to_location_id=b.location_id,
                reference_type='purchase_voucher', reference_id=v.id, reference_number=v.number,
                unit_cost=float(b.unit_price), total_cost=float(b.total_price),
                notes=f'Bon pembelian {v.number} - {kepala["source_name"]}',
                created_by=user_id)
        else:
            akun = b.account_id
        per_akun[akun] = round(per_akun.get(akun, 0.0) + float(b.total_price), 2)

    lines = [{'account_id': a, 'debit': n, 'credit': 0,
              'description': f'Bon pembelian {v.number} - {kepala["source_name"]}'}
             for a, n in sorted(per_akun.items())]
    lines.append({'account_id': akun_kredit.id, 'debit': 0, 'credit': total,
                  'description': f'Pembayaran bon {v.number} ({kepala["payment_method"]})'})

    pending = PendingJournalEntry(
        workflow_id=None, entry_date=v.voucher_date,
        description=f'Bon Pembelian Barang {v.number} - {kepala["source_name"]}',
        reference=v.number, lines=lines, total_debit=total, total_credit=total,
        created_by=user_id)
    db.session.add(pending)
    db.session.flush()
    entries = post_pending_journal(pending.id, posted_by_user_id=user_id,
                                   reference_type='purchase_voucher', reference_id=v.id)
    if entries:
        v.journal_number = entries[0].entry_number.rsplit('-', 1)[0]
    db.session.commit()
    return jsonify(v.to_dict()), 201


@purchase_voucher_bp.route('/<int:vid>/cancel', methods=['POST'])
@jwt_required()
@require_permission('purchasing.create', 'finance.create')
def batalkan(vid):
    """Batalkan bon: jurnalnya dibalik dan stok yang masuk dikeluarkan lagi."""
    from utils.finance_helpers import is_period_locked, reverse_accounting_entries
    from utils.inventory_helpers import record_inventory_transaction

    user_id = int(get_jwt_identity())
    v = db.session.get(PurchaseVoucher, vid)
    if not v:
        raise BonError('Bon tidak ditemukan', 404)
    if v.status == 'cancelled':
        raise BonError('Bon ini sudah dibatalkan', 409)
    if is_period_locked(v.voucher_date, transaction_type='journal_entry'):
        raise BonError(f'Periode {v.voucher_date:%Y-%m} sudah ditutup, jurnalnya tidak bisa dibalik', 409)

    alasan = ((request.get_json(silent=True) or {}).get('reason') or '').strip()
    reverse_accounting_entries('purchase_voucher', v.id, v.voucher_date, user_id,
                               description=f'Pembatalan Bon Pembelian {v.number}')
    for b in v.items:
        if b.masuk_stok:
            record_inventory_transaction(
                transaction_type='stock_out', direction='out', quantity=float(b.quantity),
                product_id=b.product_id, material_id=b.material_id,
                from_location_id=b.location_id,
                reference_type='purchase_voucher_cancel', reference_id=v.id,
                reference_number=v.number,
                unit_cost=float(b.unit_price), total_cost=float(b.total_price),
                notes=f'Pembatalan bon {v.number}', created_by=user_id)
    v.status = 'cancelled'
    v.cancelled_by, v.cancelled_at, v.cancel_reason = user_id, datetime.utcnow(), alasan or None
    db.session.commit()
    return jsonify(v.to_dict())
