"""Bon Pembelian Barang - belanja di luar jalur PO -> Penerimaan -> Faktur.

Satu bon, dua tahap - karena "minta dibelikan perusahaan" dan "saya sudah
beli, ganti uang saya" itu dua kejadian berbeda. Mewajibkan nota di setiap bon
membuat yang pertama mustahil diisi: barangnya belum dibeli, notanya memang
belum ada, jadi yang tersisa cuma jalur penggantian uang (koreksi pemilik
2026-12-09: "kalo pembelian barang terus harus menyertakan setiap nota,
bukankah itu malah masuknya reimburse?").

    diminta -> disetujui -> dibelikan -> posted

Yang barangnya sudah terlanjur dibeli sendiri lahir langsung di 'dibelikan'.

1. Yang mengajukan (siapa pun yang punya akun - staff admin, gudang, IT) hanya
   mengisi apa yang dia tahu: tanggal, beli di mana, barangnya apa saja beserta
   DESKRIPSINYA, harganya (perkiraan kalau belum dibeli), untuk keperluan apa,
   dan - kalau sudah dibeli - uangnya dari mana. TIDAK ada akun perkiraan,
   TIDAK ada gudang, TIDAK ada jurnal.

2. Finance memproses: menentukan akun beban per baris (sudah terisi dari
   pemetaan keperluan), menentukan barang mana yang masuk gudang, dan
   bagaimana uangnya diselesaikan. Saat diproses itulah jurnal terbentuk dan
   stok masuk.

Barang boleh diketik bebas (nama sebagaimana tertulis di nota) atau dipilih
dari daftar barang. Hanya yang dipilih dari daftar yang bisa masuk stok -
nama yang belum terdaftar tidak punya stok untuk ditambah.

Diminta 2026-12-08.
"""
import os
from datetime import datetime

from flask import Blueprint, current_app, jsonify, request, send_from_directory
from werkzeug.utils import secure_filename
from flask_jwt_extended import get_jwt_identity, jwt_required

from models import db
from models.purchase_voucher import (CARA_BAYAR, KEPERLUAN, KEPERLUAN_LABEL, STATUS_BERNOTA,
                                    SUMBER, UANG_DARI, PurchaseVoucher,
                                    PurchaseVoucherAttachment, PurchaseVoucherItem)
from utils import generate_number_v2, tanggal_dokumen
from utils.auth_decorators import require_permission

purchase_voucher_bp = Blueprint('purchase_voucher', __name__)

# Bukti belanja: gambar atau PDF. Batasnya sama dengan unggahan nota di modul
# Pengeluaran supaya orang tidak menemui aturan yang beda-beda per layar.
EKSTENSI_BUKTI = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'heic', 'pdf'}
UKURAN_BUKTI_MAKS = 5 * 1024 * 1024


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


def _boleh(*izin):
    """Punya salah satu izin ini? Dipakai untuk memutuskan apa yang boleh
    dilihat/dilakukan di dalam satu layar, bukan untuk memblokir di pintu
    masuk. Pakai penyelesai yang SAMA dengan @require_permission - termasuk
    is_admin yang sengaja TIDAK menembus pemeriksaan (lihat alasannya di
    utils/auth_decorators.py)."""
    from models.user import User
    from utils.auth_decorators import _get_user_permissions

    u = db.session.get(User, int(get_jwt_identity()))
    if not u:
        return False
    if getattr(u, 'is_super_admin', False):
        return True
    punya = _get_user_permissions(u)
    return any(i in punya for i in izin)


def _boleh_proses():
    return _boleh('finance.create', 'finance.post')


def _boleh_lihat_semua():
    return _boleh('purchasing.view', 'finance.view')


def _perkiraan(v):
    """Nilai perkiraan bon yang barangnya belum dibeli."""
    return round(sum(float(b.estimated_unit_price or 0) * float(b.quantity or 0)
                     for b in v.items), 2)


def _kabari_finance(v):
    """Beri tahu yang boleh memproses bahwa ada bon menunggu.

    Tanpa ini bon hanya menumpuk di satu halaman yang mungkin tidak dibuka
    siapa pun berhari-hari, dan yang menalangi uangnya tidak tahu harus
    menagih siapa."""
    from models.user import Permission, Role, RolePermission, User, UserRole
    from utils.send_notification import send_notification_bulk

    try:
        ids = [uid for (uid,) in db.session.query(UserRole.user_id)
               .join(Role, Role.id == UserRole.role_id)
               .join(RolePermission, RolePermission.role_id == Role.id)
               .join(Permission, Permission.id == RolePermission.permission_id)
               .filter(Permission.name.in_(('finance.create', 'finance.post')))
               .distinct().all()]
        ids += [u.id for u in User.query.filter(User.is_super_admin.is_(True),
                                                User.is_active.is_(True)).all()]
        ids = sorted(set(ids))
        if not ids:
            return
        # Pesannya mengikuti tahapnya: permintaan yang belum dibeli menunggu
        # PERSETUJUAN dan nilainya masih perkiraan; yang sudah dibelanjakan
        # menunggu dijurnalkan dengan nilai sebenarnya.
        if v.status == 'diminta':
            judul = f'Permintaan belanja {v.number} menunggu persetujuan'
            nilai = f'perkiraan Rp {_perkiraan(v):,.0f}'.replace(',', '.')
        else:
            judul = f'Bon pembelian {v.number} menunggu dijurnalkan'
            nilai = f'Rp {float(v.total_amount or 0):,.0f}'.replace(',', '.')
        send_notification_bulk(
            ids, judul,
            f'{v.source_name} - {nilai}. {KEPERLUAN_LABEL.get(v.expense_kind, v.expense_kind)}.',
            category='finance', notification_type='info',
            action_url='/app/purchasing/bon-pembelian',
            reference_type='purchase_voucher', reference_id=v.id)
    except Exception as e:                                  # noqa: BLE001
        # Bonnya sudah tersimpan; gagal mengabari tidak boleh menggagalkan
        # pengajuannya.
        print(f'[BonPembelian] gagal mengabari Finance soal {v.number}: {e}')


def _kabari_pengaju(v, judul, pesan):
    """Beri tahu yang mengajukan hasil bonnya - diproses atau ditolak."""
    from utils.send_notification import send_notification

    try:
        send_notification(v.created_by, judul, pesan, category='finance',
                          notification_type='info',
                          action_url='/app/purchasing/bon-pembelian',
                          reference_type='purchase_voucher', reference_id=v.id)
    except Exception as e:                                  # noqa: BLE001
        print(f'[BonPembelian] gagal mengabari pengaju {v.number}: {e}')


def _jadikan_klaim_reimburse(v, akun_beban_id, user_id):
    """Sambungkan bon yang ditalangi karyawan ke alur Reimbursement yang sudah ada.

    Penggantian uang karyawan sudah punya jalurnya sendiri di sistem ini:
    Biaya (Expense) yang disetujui dikumpulkan jadi satu batch Reimbursement,
    lalu dibayar - dan pembayarannya mendebit `hutang_karyawan`, akun yang sama
    yang dikredit bon ini. Jadi bon tidak membuat jalur kedua: dia menitipkan
    klaimnya ke jalur itu sebagai Biaya yang SUDAH disetujui.

    Jurnalnya tidak diulang di sini - bon sudah menjurnalnya (Dr biaya/persediaan,
    Cr hutang karyawan), persis apa yang biasa dilakukan persetujuan Biaya. Yang
    tersisa cuma pelunasannya.

    Mengembalikan (expense, pesan). `expense` None kalau tidak bisa dibuat -
    dan `pesan` menjelaskan kenapa, supaya Finance tahu harus apa.
    """
    from models.expense import Expense
    from models.hr import Employee

    emp = Employee.query.filter_by(user_id=v.created_by).first()
    if not emp:
        nama = getattr(v.creator, 'full_name', None) or getattr(v.creator, 'username', 'pengaju')
        return None, (f'Bon tercatat sebagai hutang ke karyawan, tapi penggantiannya belum bisa '
                      f'lewat Reimbursement: akun {nama} belum ditautkan ke data karyawan. '
                      f'Tautkan dulu di Data Karyawan, atau lunasi lewat pembayaran biasa '
                      f'ke akun hutang karyawan.')
    e = Expense(
        employee_id=emp.id, employee_name=emp.full_name,
        expense_date=v.voucher_date,
        expense_category=KEPERLUAN_LABEL.get(v.expense_kind, 'Lainnya'),
        expense_type='Company Card',   # bukan 'Cash': uangnya belum keluar dari kas perusahaan
        description=f'Bon pembelian {v.number} - {v.source_name}',
        amount=v.total_amount, currency='IDR', exchange_rate=1,
        amount_base=v.total_amount,
        reference_number=v.reference_number or v.number,
        vendor_name=v.source_name,
        account_id=akun_beban_id,
        status='approved', approved_by=user_id, approved_at=datetime.utcnow(),
        approval_notes=f'Disetujui melalui Bon Pembelian {v.number}',
        submitted_by=v.created_by, submitted_at=v.created_at,
        manager_status='skipped', created_by=user_id)
    db.session.add(e)
    db.session.flush()
    return e, (f'Klaim {e.expense_number} dibuat untuk {emp.full_name} - tinggal dimasukkan ke '
               f'batch Reimbursement untuk dilunasi.')


def _saldo_stok(b, lokasi_id, tambah, user_id):
    """Ubah saldo stok di satu lokasi.

    record_inventory_transaction() hanya menulis buku besar stok; saldo yang
    dilihat orang gudang ada di tabel `inventory`, dan harus diubah terpisah -
    sama seperti yang dilakukan GRN. Tanpa ini "masuk stok" cuma catatan,
    barangnya tidak pernah muncul di stok.
    """
    from models.product import Material, Product
    from models.warehouse import Inventory
    from utils.inventory_helpers import resolve_initial_stock_status
    from utils.timezone import get_local_now

    q = Inventory.query.filter_by(location_id=lokasi_id, batch_number=None)
    q = q.filter_by(product_id=b.product_id) if b.product_id else q.filter_by(material_id=b.material_id)
    row = q.first()
    if not row:
        if tambah < 0:
            raise BonError(f'Stok {b.item_name} di gudang itu tidak ada, tidak bisa dikeluarkan')
        row = Inventory(
            product_id=b.product_id, material_id=b.material_id, location_id=lokasi_id,
            quantity_on_hand=0, quantity_available=0, quantity_reserved=0,
            min_stock_level=0, max_stock_level=0,
            stock_status=resolve_initial_stock_status(
                'available',
                product=db.session.get(Product, b.product_id) if b.product_id else None,
                material=db.session.get(Material, b.material_id) if b.material_id else None),
            created_by=user_id)
        db.session.add(row)
    sisa = float(row.quantity_on_hand or 0) + tambah
    if sisa < 0:
        raise BonError(f'Stok {b.item_name} di gudang itu tinggal '
                       f'{float(row.quantity_on_hand or 0):g}, tidak cukup untuk dikeluarkan '
                       f'{abs(tambah):g}')
    row.quantity_on_hand = sisa
    row.quantity_available = float(row.quantity_available or 0) + tambah
    row.updated_at = get_local_now()
    return row


def _akun_keperluan(keperluan):
    """Akun beban usulan untuk satu keperluan belanja. Pemetaannya disimpan di
    GlobalAccountDefault dengan kunci 'bon_<keperluan>' supaya bisa disetel di
    Pengaturan Akun, dan ikut tersimpan saat Finance memilih akun pertama kali
    untuk keperluan itu. Belum disetel -> None, bukan akun karangan."""
    from models.finance import GlobalAccountDefault

    if not keperluan:
        return None
    row = GlobalAccountDefault.query.filter_by(transaction_key=f'bon_{keperluan}').first()
    return row.account_id if row else None


def _ingat_akun_keperluan(keperluan, account_id):
    """Simpan pilihan akun Finance supaya bon berikutnya dengan keperluan sama
    sudah terisi sendiri. Yang sudah ada tidak ditimpa - kalau mau ganti,
    gantinya di Pengaturan Akun, bukan diam-diam dari satu bon."""
    from models.finance import GlobalAccountDefault

    if not keperluan or not account_id:
        return
    if GlobalAccountDefault.query.filter_by(transaction_key=f'bon_{keperluan}').first():
        return
    db.session.add(GlobalAccountDefault(
        transaction_key=f'bon_{keperluan}', account_id=account_id,
        description=f'Bon pembelian - {KEPERLUAN_LABEL.get(keperluan, keperluan)}'))


# ─────────────────────────────────────────────
# Pilihan untuk formulir
# ─────────────────────────────────────────────
@purchase_voucher_bp.route('/pilihan', methods=['GET'])
@jwt_required()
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

    # Yang mengisi bon tidak butuh daftar akun - dia butuh kalimat yang bisa
    # dia jawab. Daftar akun & gudang hanya dikirim ke yang memproses.
    hasil = {
        'sumber': [{'key': 'supplier', 'label': 'Pemasok terdaftar'},
                   {'key': 'online', 'label': 'Online / e-commerce'},
                   {'key': 'toko', 'label': 'Toko / pasar'},
                   {'key': 'lainnya', 'label': 'Lainnya'}],
        'keperluan': [{'key': k, 'label': v} for k, v in KEPERLUAN],
        'uang_dari': [
            {'key': 'bayar_sendiri', 'label': 'Saya bayar sendiri dulu, minta diganti'},
            {'key': 'kas_kecil', 'label': 'Ambil dari uang kas kecil'},
            {'key': 'kas_bank', 'label': 'Dibayar langsung oleh perusahaan (transfer/kas)'},
            {'key': 'tagih_pemasok', 'label': 'Belum dibayar, nanti ditagih pemasok'},
        ],
        'suppliers': [{'id': s.id, 'code': s.code, 'name': s.company_name}
                      for s in Supplier.query.filter(Supplier.is_active.is_(True)).order_by(Supplier.company_name).all()],
        'boleh_proses': _boleh_proses(),
    }
    if hasil['boleh_proses']:
        hasil.update({
            'cara_bayar': [{'key': 'kas_bank', 'label': 'Langsung dari kas/bank'},
                           {'key': 'talangan_karyawan', 'label': 'Ditalangi karyawan'},
                           {'key': 'hutang_pemasok', 'label': 'Hutang ke pemasok'},
                           {'key': 'kas_kecil', 'label': 'Dari kas kecil'}],
            'akun_kas': [ak(a) for a in kas],
            'akun_beban': [ak(a) for a in beban],
            'akun_hutang': [ak(a) for a in hutang],
            'kas_kecil': [{'id': f.id, 'code': f.code, 'name': f.name}
                          for f in PettyCashFund.query.filter(PettyCashFund.is_active.is_(True)).all()],
            'gudang': [{'id': l.id, 'label': f'{z.name} - {l.location_code}'} for l, z in gudang],
        })
    return jsonify(hasil)


@purchase_voucher_bp.route('/barang', methods=['GET'])
@jwt_required()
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
def daftar():
    # Tanpa izin lihat-semua, orang tetap melihat bon yang dia ajukan sendiri -
    # kalau tidak, dia tidak bisa tahu bonnya sudah diproses atau ditolak.
    q = PurchaseVoucher.query
    if not _boleh_lihat_semua():
        q = q.filter(PurchaseVoucher.created_by == int(get_jwt_identity()))
    if request.args.get('status'):
        q = q.filter(PurchaseVoucher.status == request.args['status'])
    dari, sampai = request.args.get('dari'), request.args.get('sampai')
    if dari:
        q = q.filter(PurchaseVoucher.voucher_date >= dari)
    if sampai:
        q = q.filter(PurchaseVoucher.voucher_date <= sampai)
    baris = q.order_by(PurchaseVoucher.voucher_date.desc(), PurchaseVoucher.id.desc()).limit(500).all()
    return jsonify({'vouchers': [v.to_dict(with_items=False) for v in baris],
                    'boleh_proses': _boleh_proses(),
                    'total': round(sum(float(v.total_amount or 0) for v in baris
                                       if v.status not in ('cancelled', 'ditolak')), 2)})


@purchase_voucher_bp.route('/<int:vid>', methods=['GET'])
@jwt_required()
def detail(vid):
    v = db.session.get(PurchaseVoucher, vid)
    if not v:
        raise BonError('Bon tidak ditemukan', 404)
    if not _boleh_lihat_semua() and v.created_by != int(get_jwt_identity()):
        raise BonError('Bon ini bukan milik Anda', 403)
    d = v.to_dict()
    d['boleh_proses'] = _boleh_proses()
    # Usulan akun beban dari keperluan belanjanya, supaya layar Finance sudah
    # terisi dan tidak perlu menebak-nebak tiap bon.
    if d['boleh_proses'] and v.status in STATUS_BERNOTA and v.status != 'posted':
        usul = _akun_keperluan(v.expense_kind)
        d['usulan_akun_beban'] = usul
        d['usulan_cara_bayar'] = UANG_DARI.get(v.settlement_request)
    return jsonify(d)


# ─────────────────────────────────────────────
# Buat + jurnal
# ─────────────────────────────────────────────
def _baca_baris(data, sudah_dibeli=True):
    """Baca baris barang. Tiap baris wajib punya nama, deskripsi, dan nilai."""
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
        # `or 1` akan menelan nol: 0 jadi 1, dan bon tercatat dengan jumlah yang
        # tidak pernah diisi siapa pun. Hanya yang benar-benar kosong yang
        # dianggap 1.
        mentah = b.get('quantity')
        qty = _f(1 if mentah in (None, '') else mentah)
        if qty <= 0:
            raise BonError(f'Baris {n}: jumlah harus lebih dari 0')
        # Kosong berarti belum tahu harganya - sah untuk permintaan, tidak sah
        # untuk barang yang sudah dibeli.
        harga_mentah = b.get('unit_price')
        harga = _f(harga_mentah)
        if harga < 0:
            raise BonError(f'Baris {n}: harga tidak boleh minus')
        if sudah_dibeli and harga <= 0:
            raise BonError(f'Baris {n}: isi harga yang Anda bayar')

        # Deskripsi wajib: yang belanja bukan yang minta, jadi "obeng set" saja
        # tidak cukup untuk dibawa ke toko (diminta pemilik 2026-12-09).
        deskripsi = (b.get('notes') or '').strip()
        if not deskripsi:
            raise BonError(f'Baris {n}: isi deskripsi barangnya - ukuran, merek, bahan, '
                           'atau untuk apa. Yang belanja belum tentu Anda sendiri.')

        # Akun beban dan gudang TIDAK diisi di sini - itu keputusan Finance saat
        # memproses. Yang belanja cuma tahu barang, jumlah, dan harganya.
        keluar.append(PurchaseVoucherItem(
            line_number=n, product_id=pid, material_id=mid, item_name=nama[:255],
            quantity=qty, uom=(b.get('uom') or getattr(barang, 'primary_uom', None)),
            estimated_unit_price=(harga if harga_mentah not in (None, '') else None),
            # Barang yang belum dibeli belum punya harga sebenarnya - angka yang
            # diisi sekarang baru perkiraan, dan nilai bonnya nol sampai
            # betul-betul dibelanjakan.
            unit_price=harga if sudah_dibeli else 0,
            total_price=round(qty * harga, 2) if sudah_dibeli else 0,
            notes=deskripsi[:255]))
    return keluar


def _baca_kepala(data, sudah_dibeli=True):
    from models.purchasing import Supplier

    sumber = (data.get('source_type') or 'toko').lower()
    if sumber not in SUMBER:
        raise BonError(f'Sumber pembelian harus salah satu dari: {", ".join(SUMBER)}')

    keperluan = (data.get('expense_kind') or '').lower() or None
    if keperluan and keperluan not in KEPERLUAN_LABEL:
        raise BonError(f'Keperluan belanja tidak dikenal: {keperluan}')
    if not keperluan:
        raise BonError('Pilih keperluan belanjanya - itu yang menentukan akun biayanya nanti')

    uang = (data.get('settlement_request') or '').lower() or None
    if uang and uang not in UANG_DARI:
        raise BonError(f'Pilihan "uangnya dari mana" tidak dikenal: {uang}')
    if not uang and sudah_dibeli:
        raise BonError('Isi uangnya dari mana - dibayar sendiri dulu, kas kecil, '
                       'dibayar perusahaan, atau ditagih pemasok')

    supplier = db.session.get(Supplier, int(data['supplier_id'])) if data.get('supplier_id') else None
    if sumber == 'supplier' and not supplier:
        raise BonError('Pilih pemasoknya, atau ganti sumber pembelian ke Toko/Online/Lainnya')
    if uang == 'tagih_pemasok' and not supplier:
        raise BonError('Kalau nanti ditagih pemasok, pemasoknya harus disebut')

    nama_sumber = (data.get('source_name') or (supplier.company_name if supplier else '')).strip()
    if not nama_sumber:
        raise BonError('Isi beli di mana - nama toko, lapak online, atau pemasoknya')

    tanggal = tanggal_dokumen(data.get('voucher_date'))
    if not tanggal:
        raise BonError('Tanggal bon tidak valid')

    return {'source_type': sumber, 'supplier': supplier, 'expense_kind': keperluan,
            'settlement_request': uang,
            'source_name': nama_sumber[:200], 'tanggal': tanggal,
            'reference_number': (data.get('reference_number') or '').strip()[:100] or None,
            'notes': (data.get('notes') or '').strip() or None}


def _akun_kredit(v, cara, data):
    """Akun yang dikredit, menurut cara bayar yang dipilih Finance.
    Mengembalikan (akun, catatan)."""
    from models.petty_cash import PettyCashFund
    from utils.finance_helpers import resolve_accounts_payable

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
        akun_id = data.get('credit_account_id')
        if not akun_id:
            from models.finance import GlobalAccountDefault
            bawaan = GlobalAccountDefault.query.filter_by(transaction_key='hutang_karyawan').first()
            akun_id = bawaan.account_id if bawaan else None
            if not akun_id:
                raise BonError('Akun hutang ke karyawan belum diatur. Pilih akunnya di sini, '
                               'atau setel kunci "hutang_karyawan" di Pengaturan Akun supaya '
                               'bon berikutnya terisi sendiri.')
        a = _akun(akun_id, 'Akun hutang ke karyawan')
        if a.account_type != 'liability':
            raise BonError(f'{a.account_code} {a.account_name} bukan akun hutang')
        return a, {'credit_account_id': a.id}
    # hutang_pemasok
    if not v.supplier_id:
        raise BonError('Hutang ke pemasok harus menyebut pemasoknya - bon ini tidak '
                       'menyebut pemasok, pilih cara bayar lain')
    try:
        akun_id = resolve_accounts_payable(v.supplier_id)
    except ValueError:
        # Jangan dilempar sebagai galat 500 - ini pengaturan yang kurang, dan
        # orang yang mengisi bon perlu tahu persis apa yang harus diatur.
        raise BonError(f'Akun hutang usaha untuk {v.supplier.company_name} belum diatur. '
                       'Atur di data pemasok, atau atur akun hutang usaha bawaan di '
                       'Pengaturan Akun.')
    return _akun(akun_id, 'Akun hutang usaha'), {'credit_account_id': akun_id}


# ─────────────────────────────────────────────
# Langkah 1: yang belanja mengajukan bon (belum menyentuh buku besar)
# ─────────────────────────────────────────────
@purchase_voucher_bp.route('', methods=['POST'])
@purchase_voucher_bp.route('/', methods=['POST'])
@jwt_required()
def buat():
    """Siapa pun yang punya akun boleh mengajukan bon atas belanjanya sendiri.
    Tidak ada izin khusus: staff admin yang beli obeng set tidak punya - dan
    tidak perlu punya - izin pembelian atau keuangan. Bonnya belum menjurnal
    apa pun, jadi tidak ada yang bisa rusak dari sini."""
    user_id = int(get_jwt_identity())
    data = request.get_json() or {}
    # Dua jalur dalam satu bon. "Minta dibelikan" belum punya nota dan belum
    # punya harga sebenarnya; "sudah saya beli" punya keduanya sejak awal.
    sudah_dibeli = bool(data.get('sudah_dibeli'))
    kepala = _baca_kepala(data, sudah_dibeli)
    baris = _baca_baris(data, sudah_dibeli)
    # Harga TIDAK wajib di tahap permintaan: yang minta sering tidak tahu harga
    # pemasok - itu yang tahu Finance/Purchasing (pemilik, 2026-12-09). Harga
    # sebenarnya tetap wajib saat barangnya dicatat sudah dibelanjakan.
    total = round(sum(float(b.total_price) for b in baris), 2) if sudah_dibeli else 0
    if sudah_dibeli and total <= 0:
        raise BonError('Isi harga barangnya - bonnya menyebut barang sudah dibeli')

    v = PurchaseVoucher(
        number=generate_number_v2('purchase_voucher', 'BON', PurchaseVoucher, 'number',
                                  style='slash', tanggal=kepala['tanggal']),
        voucher_date=kepala['tanggal'].date(),
        source_type=kepala['source_type'],
        supplier_id=kepala['supplier'].id if kepala['supplier'] else None,
        source_name=kepala['source_name'],
        expense_kind=kepala['expense_kind'],
        settlement_request=kepala['settlement_request'],
        reference_number=kepala['reference_number'],
        notes=kepala['notes'], total_amount=total,
        status='dibelikan' if sudah_dibeli else 'diminta', created_by=user_id)
    if sudah_dibeli:
        v.bought_by, v.bought_at = user_id, datetime.utcnow()
    v.items = baris
    db.session.add(v)
    db.session.commit()
    _kabari_finance(v)
    return jsonify(v.to_dict()), 201


# ─────────────────────────────────────────────
# Langkah 1b: Finance menyetujui permintaan, lalu barangnya dibelanjakan
# ─────────────────────────────────────────────
@purchase_voucher_bp.route('/<int:vid>/setujui', methods=['POST'])
@jwt_required()
@require_permission('finance.create', 'finance.post')
def setujui(vid):
    """Finance menyetujui bahwa barangnya boleh dibeli.

    Belum ada jurnal dan belum ada uang keluar - ini cuma izin belanja.
    Notanya menyusul setelah betul-betul dibelanjakan.
    """
    user_id = int(get_jwt_identity())
    v = db.session.get(PurchaseVoucher, vid)
    if not v:
        raise BonError('Bon tidak ditemukan', 404)
    if v.status != 'diminta':
        raise BonError(f'Bon ini berstatus {v.status}, hanya permintaan yang belum '
                       'disetujui yang bisa disetujui', 409)
    kurang = v.kurang_untuk_diminta
    if kurang:
        raise BonError('Belum bisa disetujui: ' + '; '.join(kurang) +
                       '. Tanpa itu yang belanja harus menebak barang mana yang dimaksud.')
    v.status, v.approved_by, v.approved_at = 'disetujui', user_id, datetime.utcnow()
    db.session.commit()
    nilai = f'Rp {_perkiraan(v):,.0f}'.replace(',', '.')
    _kabari_pengaju(v, f'Bon {v.number} disetujui',
                    f'{nilai} - silakan dibelanjakan, lalu isi harga sebenarnya '
                    f'dan lampirkan notanya.')
    return jsonify(v.to_dict())


@purchase_voucher_bp.route('/<int:vid>/dibelanjakan', methods=['POST'])
@jwt_required()
def dibelanjakan(vid):
    """Barangnya sudah dibeli: isi harga SEBENARNYA per baris.

    Boleh diisi yang mengajukan atau siapa pun yang biasa belanja - yang minta
    dan yang belanja sering bukan orang yang sama. Notanya dilampirkan lewat
    endpoint bukti seperti biasa; Finance tetap tidak bisa menjurnalkan sebelum
    buktinya lengkap.
    """
    user_id = int(get_jwt_identity())
    data = request.get_json() or {}
    v = db.session.get(PurchaseVoucher, vid)
    if not v:
        raise BonError('Bon tidak ditemukan', 404)
    if v.status not in ('diminta', 'disetujui'):
        raise BonError(f'Bon ini berstatus {v.status}, sudah lewat tahap belanja', 409)
    if v.created_by != user_id and not (_boleh_proses() or _boleh('purchasing.create')):
        raise BonError('Bon ini diajukan orang lain', 403)

    harga = {str(k): val for k, val in (data.get('prices') or {}).items()}
    if not harga:
        raise BonError('Isi harga sebenarnya untuk tiap barang')
    total = 0.0
    for b in v.items:
        nilai = harga.get(str(b.id), harga.get(str(b.line_number)))
        if nilai in (None, ''):
            raise BonError(f'Baris {b.line_number} ({b.item_name}) belum diisi harga sebenarnya')
        nilai = _f(nilai)
        if nilai < 0:
            raise BonError(f'Baris {b.line_number}: harga tidak boleh minus')
        b.unit_price = nilai
        b.total_price = round(float(b.quantity) * nilai, 2)
        total += b.total_price
    if total <= 0:
        raise BonError('Nilai belanjanya harus lebih dari 0')

    uang = (data.get('settlement_request') or v.settlement_request or '').lower() or None
    if uang and uang not in UANG_DARI:
        raise BonError(f'Pilihan "uangnya dari mana" tidak dikenal: {uang}')
    if not uang:
        raise BonError('Isi uangnya dari mana - dibayar sendiri dulu, kas kecil, '
                       'dibayar perusahaan, atau ditagih pemasok')
    v.settlement_request = uang
    nota = (data.get('reference_number') or '').strip()
    if nota:
        v.reference_number = nota[:100]
    v.total_amount = round(total, 2)
    v.status, v.bought_by, v.bought_at = 'dibelikan', user_id, datetime.utcnow()
    db.session.commit()
    _kabari_finance(v)
    return jsonify(v.to_dict())


# ─────────────────────────────────────────────
# Langkah 2: Finance memproses - akun, gudang, jurnal
# ─────────────────────────────────────────────
@purchase_voucher_bp.route('/<int:vid>/proses', methods=['POST'])
@jwt_required()
@require_permission('finance.create', 'finance.post')
def proses(vid):
    """Jurnal + stok terbentuk di sini, bukan saat bonnya diajukan.

    Finance menentukan tiga hal: akun beban per baris (atau gudang, kalau
    barangnya terdaftar dan memang masuk stok), cara penyelesaian uangnya, dan
    - dengan menyetujui - bahwa bonnya sah. Tanggal jurnalnya tanggal bon, bukan
    tanggal diproses."""
    from models.approval_workflow import PendingJournalEntry
    from models.warehouse import WarehouseLocation
    from utils.finance_helpers import is_period_locked, post_pending_journal, resolve_account
    from utils.inventory_helpers import record_inventory_transaction

    user_id = int(get_jwt_identity())
    data = request.get_json() or {}
    v = db.session.get(PurchaseVoucher, vid)
    if not v:
        raise BonError('Bon tidak ditemukan', 404)
    if v.status == 'diminta':
        raise BonError('Barangnya belum dibeli. Setujui dulu, lalu isi harga sebenarnya '
                       'dan lampirkan notanya lewat "Sudah dibelanjakan".', 409)
    if v.status == 'disetujui':
        raise BonError('Sudah disetujui tapi belum dibelanjakan. Isi harga sebenarnya dan '
                       'lampirkan notanya lewat "Sudah dibelanjakan".', 409)
    if v.status != 'dibelikan':
        raise BonError(f'Bon ini berstatus {v.status}, hanya bon yang sudah dibelanjakan '
                       'yang bisa dijurnalkan', 409)
    if is_period_locked(v.voucher_date, transaction_type='journal_entry'):
        raise BonError(f'Periode {v.voucher_date:%Y-%m} sudah ditutup, bon bertanggal itu '
                       'tidak bisa dijurnal', 409)

    # Bukti dulu. Tanpa ini bon bisa dijurnalkan hanya atas dasar pengakuan,
    # dan tidak ada yang bisa diperiksa belakangan.
    kurang = v.bukti_kurang
    if kurang:
        raise BonError('Bon ini belum ada buktinya: ' + '; '.join(kurang) +
                       '. Minta pengajunya melampirkan dulu, atau lampirkan di rincian bon.')

    cara = (data.get('payment_method') or UANG_DARI.get(v.settlement_request) or '').lower()
    if cara not in CARA_BAYAR:
        raise BonError(f'Cara bayar harus salah satu dari: {", ".join(CARA_BAYAR)}')
    akun_kredit, tambahan = _akun_kredit(v, cara, data)

    # Keputusan per baris: {line_number|id: {account_id, location_id}}. Baris
    # yang tidak disebut memakai akun usulan dari keperluan belanjanya.
    per_baris = {str(k): val for k, val in (data.get('lines') or {}).items()}
    usulan = _akun_keperluan(v.expense_kind)
    for b in v.items:
        pilih = per_baris.get(str(b.id)) or per_baris.get(str(b.line_number)) or {}
        lokasi = pilih.get('location_id') or None
        akun = pilih.get('account_id') or None
        if lokasi:
            if not b.bisa_masuk_stok:
                raise BonError(f'Baris {b.line_number} ({b.item_name}) diketik bebas, '
                               'barangnya belum terdaftar jadi tidak ada stok yang bisa '
                               'ditambah. Kosongkan gudangnya, atau daftarkan barangnya dulu.')
            if not db.session.get(WarehouseLocation, int(lokasi)):
                raise BonError(f'Baris {b.line_number}: gudang tidak ditemukan')
            b.location_id, b.account_id = int(lokasi), None
            continue
        akun = akun or usulan
        if not akun:
            raise BonError(f'Baris {b.line_number} ({b.item_name}) belum ada akun biayanya. '
                           f'Keperluan "{KEPERLUAN_LABEL.get(v.expense_kind, v.expense_kind)}" '
                           'belum dipetakan ke akun - pilih akunnya sekali di sini, nanti bon '
                           'berikutnya terisi sendiri.')
        _akun(akun, f'Baris {b.line_number}: akun biaya')
        b.account_id, b.location_id = int(akun), None
        _ingat_akun_keperluan(v.expense_kind, int(akun))

    total = float(v.total_amount)
    # Sisi debit: barang yang masuk stok -> akun persediaannya (penyelesai yang
    # SAMA dengan jurnal lain, lihat resolve_account); sisanya -> akun biaya
    # yang dipilih. Digabung per akun supaya jurnalnya tidak berisi sepuluh
    # baris ke akun yang sama.
    per_akun = {}
    for b in v.items:
        if b.masuk_stok:
            akun = resolve_account('akun_persediaan_id', product_id=b.product_id,
                                   material_id=b.material_id, category_id=None)
            record_inventory_transaction(
                transaction_type='stock_in', direction='in', quantity=float(b.quantity),
                product_id=b.product_id, material_id=b.material_id,
                to_location_id=b.location_id,
                reference_type='purchase_voucher', reference_id=v.id, reference_number=v.number,
                unit_cost=float(b.unit_price), total_cost=float(b.total_price),
                notes=f'Bon pembelian {v.number} - {v.source_name}',
                created_by=user_id)
            _saldo_stok(b, b.location_id, float(b.quantity), user_id)
        else:
            akun = b.account_id
        per_akun[akun] = round(per_akun.get(akun, 0.0) + float(b.total_price), 2)

    lines = [{'account_id': a, 'debit': n, 'credit': 0,
              'description': f'Bon pembelian {v.number} - {v.source_name}'}
             for a, n in sorted(per_akun.items())]
    lines.append({'account_id': akun_kredit.id, 'debit': 0, 'credit': total,
                  'description': f'Penyelesaian bon {v.number} ({cara})'})

    pending = PendingJournalEntry(
        workflow_id=None, entry_date=v.voucher_date,
        description=f'Bon Pembelian Barang {v.number} - {v.source_name}',
        reference=v.number, lines=lines, total_debit=total, total_credit=total,
        created_by=user_id)
    db.session.add(pending)
    db.session.flush()
    entries = post_pending_journal(pending.id, posted_by_user_id=user_id,
                                   reference_type='purchase_voucher', reference_id=v.id)
    if entries:
        v.journal_number = entries[0].entry_number.rsplit('-', 1)[0]
    v.payment_method = cara
    for k, val in tambahan.items():
        setattr(v, k, val)
    v.status, v.posted_by, v.posted_at = 'posted', user_id, datetime.utcnow()

    # Ditalangi karyawan -> titipkan penggantiannya ke alur Reimbursement yang
    # sudah ada, jangan bikin jalur kedua.
    catatan_reimburse = None
    if cara == 'talangan_karyawan':
        # Akun biaya untuk klaimnya: yang dipakai baris biaya pertama. Kalau
        # semua barisnya masuk stok, klaimnya tetap dibuat tanpa akun biaya -
        # jurnalnya sudah benar (persediaan), yang tersisa cuma pelunasannya.
        akun_biaya = next((b.account_id for b in v.items if b.account_id), None)
        _, catatan_reimburse = _jadikan_klaim_reimburse(v, akun_biaya, user_id)

    db.session.commit()
    nilai = f'Rp {total:,.0f}'.replace(',', '.')
    _kabari_pengaju(v, f'Bon {v.number} sudah diproses',
                    f'{nilai} - dijurnal sebagai {cara.replace("_", " ")}.'
                    + (f' {catatan_reimburse}' if catatan_reimburse else ''))
    hasil = v.to_dict()
    if catatan_reimburse:
        hasil['catatan_reimburse'] = catatan_reimburse
    return jsonify(hasil)


# ─────────────────────────────────────────────
# Bukti belanja
# ─────────────────────────────────────────────
def _bon_untuk_bukti(vid):
    """Bon yang buktinya boleh diubah, beserta pemeriksaan siapa yang boleh."""
    v = db.session.get(PurchaseVoucher, vid)
    if not v:
        raise BonError('Bon tidak ditemukan', 404)
    if v.created_by != int(get_jwt_identity()) and not _boleh_proses():
        raise BonError('Bon ini bukan milik Anda', 403)
    if v.status in ('posted', 'ditolak', 'cancelled'):
        raise BonError(f'Bon ini berstatus {v.status}, buktinya tidak bisa diubah lagi', 409)
    return v


@purchase_voucher_bp.route('/<int:vid>/bukti', methods=['POST'])
@jwt_required()
def tambah_bukti(vid):
    """Lampirkan bukti belanja: berkas (foto nota / PDF invoice / tangkapan
    layar) atau tautan pesanan online.

    Berkasnya disimpan di uploads/bon-pembelian/ dengan nama yang memuat nomor
    bonnya, supaya kalau suatu saat harus dicari dari sisi berkas pun masih
    ketemu asalnya."""
    user_id = int(get_jwt_identity())
    v = _bon_untuk_bukti(vid)

    # Bentuk tautan: tidak ada berkas, hanya alamat halaman pesanannya.
    if 'file' not in request.files:
        data = request.get_json(silent=True) or request.form or {}
        url = (data.get('url') or '').strip()
        if not url:
            raise BonError('Lampirkan berkasnya, atau isi tautan pesanannya')
        if not url.lower().startswith(('http://', 'https://')):
            raise BonError('Tautan harus dimulai dengan http:// atau https://')
        a = PurchaseVoucherAttachment(
            voucher_id=v.id, kind='link', url=url[:2000],
            notes=(data.get('notes') or '').strip()[:255] or None, uploaded_by=user_id)
        db.session.add(a)
        db.session.commit()
        return jsonify(a.to_dict()), 201

    f = request.files['file']
    if not f.filename:
        raise BonError('Berkasnya belum dipilih')
    ext = f.filename.rsplit('.', 1)[-1].lower() if '.' in f.filename else ''
    if ext not in EKSTENSI_BUKTI:
        raise BonError(f'Jenis berkas .{ext or "?"} tidak bisa dipakai. '
                       f'Pakai {", ".join(sorted(EKSTENSI_BUKTI))}.')
    f.seek(0, os.SEEK_END)
    ukuran = f.tell()
    f.seek(0)
    if ukuran == 0:
        raise BonError('Berkasnya kosong')
    if ukuran > UKURAN_BUKTI_MAKS:
        raise BonError(f'Berkasnya {ukuran / 1024 / 1024:.1f} MB, batasnya '
                       f'{UKURAN_BUKTI_MAKS // 1024 // 1024} MB. Perkecil dulu fotonya.')

    bersih = secure_filename(f.filename) or f'bukti.{ext}'
    cap = datetime.now().strftime('%Y%m%d_%H%M%S')
    nama = f'{v.number.replace("/", "-")}_{cap}_{bersih}'[:255]
    # Folder unggahan dibaca dari pengaturan, bukan dipaku ke root aplikasi -
    # tes pun menulis berkas sungguhan, dan folder aslinya ikut disalin
    # Syncthing ke server.
    dasar = current_app.config.get('UPLOAD_FOLDER') or 'uploads'
    if not os.path.isabs(dasar):
        dasar = os.path.join(current_app.root_path, dasar)
    folder = os.path.join(dasar, 'bon-pembelian')
    os.makedirs(folder, exist_ok=True)
    f.save(os.path.join(folder, nama))

    a = PurchaseVoucherAttachment(
        voucher_id=v.id, kind='file', file_path=os.path.join(folder, nama),
        file_name=bersih, file_type=f.content_type, file_size=ukuran,
        notes=(request.form.get('notes') or '').strip()[:255] or None, uploaded_by=user_id)
    db.session.add(a)
    db.session.commit()
    return jsonify(a.to_dict()), 201


@purchase_voucher_bp.route('/<int:vid>/bukti/<int:aid>', methods=['GET'])
@jwt_required()
def ambil_bukti(vid, aid):
    """Buka/unduh satu bukti. Tautan tidak diunduh - alamatnya ikut di rincian."""
    v = db.session.get(PurchaseVoucher, vid)
    if not v:
        raise BonError('Bon tidak ditemukan', 404)
    if not _boleh_lihat_semua() and v.created_by != int(get_jwt_identity()):
        raise BonError('Bon ini bukan milik Anda', 403)
    a = db.session.get(PurchaseVoucherAttachment, aid)
    if not a or a.voucher_id != v.id:
        raise BonError('Bukti tidak ditemukan', 404)
    if a.kind != 'file' or not a.file_path or not os.path.exists(a.file_path):
        raise BonError('Berkas buktinya tidak ada di server', 404)
    return send_from_directory(os.path.dirname(a.file_path), os.path.basename(a.file_path),
                               as_attachment=False, download_name=a.file_name)


@purchase_voucher_bp.route('/<int:vid>/bukti/<int:aid>', methods=['DELETE'])
@jwt_required()
def hapus_bukti(vid, aid):
    """Hapus bukti yang salah unggah. Hanya selama bonnya masih diajukan -
    bukti bon yang sudah dijurnal adalah bagian dari jejak audit."""
    v = _bon_untuk_bukti(vid)
    a = db.session.get(PurchaseVoucherAttachment, aid)
    if not a or a.voucher_id != v.id:
        raise BonError('Bukti tidak ditemukan', 404)
    if a.kind == 'file' and a.file_path and os.path.exists(a.file_path):
        try:
            os.remove(a.file_path)
        except OSError as e:                                # noqa: PERF203
            # Barisnya tetap dihapus: yang penting bonnya tidak lagi mengaku
            # punya bukti yang tidak bisa dibuka.
            print(f'[BonPembelian] berkas {a.file_path} gagal dihapus: {e}')
    db.session.delete(a)
    db.session.commit()
    return jsonify({'dihapus': aid})


@purchase_voucher_bp.route('/<int:vid>/tolak', methods=['POST'])
@jwt_required()
@require_permission('finance.create', 'finance.post')
def tolak(vid):
    """Tolak bon yang diajukan. Alasannya wajib - yang mengajukan harus tahu
    kenapa, kalau tidak dia akan mengajukan bon yang sama lagi."""
    user_id = int(get_jwt_identity())
    v = db.session.get(PurchaseVoucher, vid)
    if not v:
        raise BonError('Bon tidak ditemukan', 404)
    if v.status in ('posted', 'ditolak', 'cancelled'):
        raise BonError(f'Bon ini berstatus {v.status}, sudah tidak bisa ditolak lagi', 409)
    alasan = ((request.get_json(silent=True) or {}).get('reason') or '').strip()
    if not alasan:
        raise BonError('Tulis alasan penolakannya')
    v.status, v.rejected_by, v.rejected_at = 'ditolak', user_id, datetime.utcnow()
    v.reject_reason = alasan
    db.session.commit()
    _kabari_pengaju(v, f'Bon {v.number} ditolak', alasan)
    return jsonify(v.to_dict())


@purchase_voucher_bp.route('/<int:vid>/cancel', methods=['POST'])
@jwt_required()
def batalkan(vid):
    """Batalkan bon.

    Bon yang masih diajukan boleh dibatalkan oleh yang mengajukannya sendiri -
    salah ketik, atau barangnya dikembalikan ke toko; tidak ada jurnal yang
    perlu dibalik. Bon yang sudah diproses hanya boleh dibatalkan oleh Finance,
    dan di situ jurnalnya dibalik sekaligus stoknya dikeluarkan lagi."""
    from utils.finance_helpers import is_period_locked, reverse_accounting_entries
    from utils.inventory_helpers import record_inventory_transaction

    user_id = int(get_jwt_identity())
    v = db.session.get(PurchaseVoucher, vid)
    if not v:
        raise BonError('Bon tidak ditemukan', 404)
    if v.status == 'cancelled':
        raise BonError('Bon ini sudah dibatalkan', 409)
    if v.status == 'ditolak':
        raise BonError('Bon ini sudah ditolak, tidak perlu dibatalkan lagi', 409)

    alasan = ((request.get_json(silent=True) or {}).get('reason') or '').strip()

    if v.status != 'posted':
        if v.created_by != user_id and not _boleh_proses():
            raise BonError('Bon ini diajukan orang lain', 403)
        v.status = 'cancelled'
        v.cancelled_by, v.cancelled_at, v.cancel_reason = user_id, datetime.utcnow(), alasan or None
        db.session.commit()
        return jsonify(v.to_dict())

    if not _boleh_proses():
        raise BonError('Bon yang sudah dijurnal hanya bisa dibatalkan oleh Finance', 403)
    if is_period_locked(v.voucher_date, transaction_type='journal_entry'):
        raise BonError(f'Periode {v.voucher_date:%Y-%m} sudah ditutup, jurnalnya tidak bisa dibalik', 409)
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
            _saldo_stok(b, b.location_id, -float(b.quantity), user_id)
    v.status = 'cancelled'
    v.cancelled_by, v.cancelled_at, v.cancel_reason = user_id, datetime.utcnow(), alasan or None
    db.session.commit()
    return jsonify(v.to_dict())
