"""Beranda Pemilik - satu halaman yang menjawab "apa yang sedang mandek?".

Dikunci ke satu akun (utils/pemilik.py), bukan ke semua super admin: akun super
admin lebih dari satu, dan isi halaman ini - angka uang perusahaan dan siapa
sedang mengerjakan apa - memang hanya untuk pemilik.

Semua yang ditampilkan di sini sebenarnya sudah ada di halaman masing-masing.
Masalahnya hal yang mandek baru ketahuan kalau kebetulan halamannya dibuka:
PO yang tidak ada penyetujunya, SPK lewat tanggal, faktur ditahan, pengguna
tanpa peran. Halaman ini mengumpulkannya jadi satu daftar pagi.
"""
from datetime import datetime, timedelta

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from models import db
from models.user import User
from utils.pemilik import adalah_pemilik
from utils.timezone import get_local_now

beranda_pemilik_bp = Blueprint('beranda_pemilik', __name__)

# Berapa lama seseorang masih dihitung "sedang aktif" sejak gerakan terakhirnya.
MENIT_AKTIF = 15


def _pemilik_atau_tolak():
    """Gerbangnya di sini, bukan lewat izin: izin bisa diberikan ke peran lain,
    sedangkan halaman ini memang untuk satu akun."""
    user = db.session.get(User, get_jwt_identity())
    if not adalah_pemilik(user):
        return None, (jsonify({'error': 'Halaman ini hanya untuk akun pemilik'}), 403)
    return user, None


# ---------------------------------------------------------------- yang mandek

def _tanggal_saja(nilai):
    """Kolom tanggal di sistem ini campur: ada Date, ada DateTime."""
    if nilai is None:
        return None
    return (nilai.date() if isinstance(nilai, datetime) else nilai).isoformat()


def _po_menunggu():
    from models.purchasing import PurchaseOrder
    rows = PurchaseOrder.query.filter(PurchaseOrder.status == 'pending_approval').order_by(
        PurchaseOrder.order_date).all()
    return [{'nomor': p.po_number,
             'keterangan': p.supplier.company_name if p.supplier else '',
             'sejak': _tanggal_saja(p.order_date)} for p in rows]


def _persetujuan_menggantung():
    from models.approval_workflow import ApprovalWorkflow
    rows = ApprovalWorkflow.query.filter(
        ApprovalWorkflow.status.in_(['pending_review', 'pending_approval'])
    ).order_by(ApprovalWorkflow.submitted_at).all()
    tahap = {'pending_review': 'menunggu ditinjau', 'pending_approval': 'menunggu disetujui'}
    return [{'nomor': w.transaction_number or f'#{w.transaction_id}',
             'keterangan': f'{w.transaction_type} - {tahap.get(w.status, w.status)}',
             'sejak': _tanggal_saja(w.submitted_at)} for w in rows]


def _jenis_tanpa_konfigurasi():
    """Dokumen yang tidak ada yang bisa menyetujuinya selain akun pemilik.

    user_can_act_on() gagal tertutup kalau ApprovalConfiguration untuk jenis itu
    belum ada - dan belum ada layar untuk membuatnya. Akibatnya dokumennya
    menggantung tanpa ada pesan kesalahan di mana pun.
    """
    from models.approval_workflow import ApprovalConfiguration, ApprovalWorkflow
    jenis = {w.transaction_type for w in ApprovalWorkflow.query.filter(
        ApprovalWorkflow.status.in_(['pending_review', 'pending_approval'])).all()}
    if not jenis:
        return []
    ada = {c.transaction_type for c in ApprovalConfiguration.query.filter(
        ApprovalConfiguration.transaction_type.in_(list(jenis)),
        ApprovalConfiguration.is_active.is_(True)).all()}
    return sorted(jenis - ada)


def _spk_lewat_tanggal():
    from models.production import WorkOrder
    hari_ini = get_local_now().date()
    rows = WorkOrder.query.filter(
        WorkOrder.status.in_(['planned', 'released', 'in_progress']),
        WorkOrder.scheduled_end_date.isnot(None),
        WorkOrder.scheduled_end_date < hari_ini,
    ).order_by(WorkOrder.scheduled_end_date).all()
    return [{'nomor': w.wo_number,
             'keterangan': f'rencana selesai {w.scheduled_end_date:%d/%m/%Y}',
             'sejak': _tanggal_saja(w.scheduled_end_date)} for w in rows]


def _penerimaan_belum_diperiksa():
    from models.purchasing import GoodsReceivedNote
    rows = GoodsReceivedNote.query.filter(GoodsReceivedNote.status == 'pending').order_by(
        GoodsReceivedNote.receipt_date).all()
    return [{'nomor': g.grn_number,
             'keterangan': g.supplier.company_name if g.supplier else '',
             'sejak': _tanggal_saja(g.receipt_date)} for g in rows]


def _faktur_ditahan():
    from models.finance import Invoice
    rows = Invoice.query.filter(Invoice.invoice_type == 'purchase', Invoice.on_hold.is_(True)).all()
    return [{'nomor': i.invoice_number, 'keterangan': i.hold_reason or 'selisih harga',
             'sejak': _tanggal_saja(i.invoice_date)} for i in rows]


def _daftar_mandek():
    bagian = [
        ('PO menunggu persetujuan', '/app/purchasing/orders', _po_menunggu()),
        ('Dokumen menunggu persetujuan', '/app/approval', _persetujuan_menggantung()),
        ('SPK lewat tanggal rencana', '/app/production/work-orders', _spk_lewat_tanggal()),
        ('Penerimaan belum diperiksa', '/app/purchasing/grn', _penerimaan_belum_diperiksa()),
        ('Faktur pembelian ditahan', '/app/purchasing/invoices', _faktur_ditahan()),
    ]
    return [{'judul': judul, 'tautan': tautan, 'jumlah': len(isi), 'contoh': isi[:5]}
            for judul, tautan, isi in bagian if isi]


# ---------------------------------------------------------------- lubang data

def _lubang_data():
    from models.hr import Employee
    from models.product import Material, Product
    from models.production import Machine

    def hitung(query):
        return query.count()

    hasil = []

    produk_tanpa_kategori = hitung(Product.query.filter(
        Product.is_active.is_(True), Product.category_id.is_(None)))
    produk_aktif = hitung(Product.query.filter(Product.is_active.is_(True)))
    if produk_tanpa_kategori:
        hasil.append({'judul': 'Produk tanpa kategori', 'jumlah': produk_tanpa_kategori,
                      'dari': produk_aktif, 'tautan': '/app/products',
                      'kenapa': 'Kategori dipakai laporan dan akun persediaan.'})

    bahan_aktif = hitung(Material.query.filter(Material.is_active.is_(True)))
    tanpa_minimum = hitung(Material.query.filter(
        Material.is_active.is_(True),
        db.or_(Material.min_stock_level.is_(None), Material.min_stock_level == 0)))
    if tanpa_minimum:
        hasil.append({'judul': 'Bahan tanpa stok minimum', 'jumlah': tanpa_minimum,
                      'dari': bahan_aktif, 'tautan': '/app/master-data',
                      'kenapa': 'Tanpa ini peringatan stok menipis tidak pernah berbunyi.'})

    mesin_aktif = hitung(Machine.query.filter(Machine.is_active.is_(True)))
    tanpa_kapasitas = hitung(Machine.query.filter(
        Machine.is_active.is_(True),
        db.or_(Machine.capacity_per_hour.is_(None), Machine.capacity_per_hour == 0)))
    if tanpa_kapasitas:
        hasil.append({'judul': 'Mesin tanpa kapasitas per jam', 'jumlah': tanpa_kapasitas,
                      'dari': mesin_aktif, 'tautan': '/app/production/machines',
                      'kenapa': 'Perencanaan kapasitas dan OEE memakai angka ini.'})

    pengguna_aktif = hitung(User.query.filter(User.is_active.is_(True)))
    tanpa_peran = User.query.filter(User.is_active.is_(True)).all()
    tanpa_peran = [u for u in tanpa_peran if not u.is_super_admin and not getattr(u, 'roles', None)]
    if tanpa_peran:
        hasil.append({'judul': 'Pengguna tanpa peran', 'jumlah': len(tanpa_peran),
                      'dari': pengguna_aktif, 'tautan': '/app/settings/users',
                      'kenapa': 'Bisa masuk tapi hampir semua menu tertutup.',
                      'contoh': [u.username for u in tanpa_peran[:5]]})

    tertaut = {e.user_id for e in Employee.query.filter(Employee.user_id.isnot(None)).all()}
    belum_tertaut = [u for u in User.query.filter(User.is_active.is_(True)).all()
                     if u.id not in tertaut and not u.is_super_admin]
    if belum_tertaut:
        hasil.append({'judul': 'Akun belum tertaut data karyawan', 'jumlah': len(belum_tertaut),
                      'dari': pengguna_aktif, 'tautan': '/app/hr/employees',
                      'kenapa': 'Pengajuan biaya dan cuti mencari data karyawannya - tanpa tautan ini gagal.',
                      'contoh': [u.username for u in belum_tertaut[:5]]})
    return hasil


# ------------------------------------------------------------- pengguna aktif

# Dari alamat API ke nama halaman yang dikenal orang. Yang tidak terdaftar
# ditampilkan apa adanya - lebih baik mentah daripada salah sebut.
HALAMAN = {
    'purchasing': 'Pembelian', 'sales': 'Penjualan', 'finance': 'Keuangan',
    'warehouse': 'Gudang', 'wms': 'Gudang', 'production': 'Produksi', 'spk': 'SPK',
    'quality': 'Mutu', 'hr': 'HR', 'attendance': 'Absensi', 'maintenance': 'Perawatan',
    'inventory': 'Persediaan', 'products': 'Produk', 'materials': 'Bahan',
    'master-data': 'Master Data', 'reports': 'Laporan', 'approval': 'Persetujuan',
    'shipping': 'Pengiriman', 'returns': 'Retur', 'assets': 'Aset', 'settings': 'Pengaturan',
    'dashboard': 'Dasbor', 'notifications': 'Notifikasi', 'search': 'Pencarian',
    'expenses': 'Biaya', 'accounting': 'Akuntansi', 'mrp': 'MRP', 'oee': 'OEE',
    'batch-scheduling': 'Penjadwalan Batch', 'stock-transfers': 'Pemindahan Barang',
    'documents': 'Dokumen', 'users': 'Pengguna', 'rnd': 'R&D', 'waste': 'Waste',
}
KEGIATAN = {'create': 'membuat', 'update': 'mengubah', 'delete': 'menghapus',
            'view': 'membuka', 'list': 'membuka'}


def _sedang_apa(log):
    halaman = HALAMAN.get(log.resource_type, (log.resource_type or '').replace('-', ' ').title())
    return f'{KEGIATAN.get(log.action, log.action)} {halaman}'.strip()


def _pengguna_aktif(menit):
    """Siapa yang sedang memakai sistem, dari gerakan terakhirnya.

    Dibaca dari audit log. Akun super admin sengaja TIDAK dicatat di audit log
    (aturan lama, utils/audit_middleware.py), jadi mereka hanya muncul lewat
    waktu masuk terakhirnya dan ditandai apa adanya - bukan disembunyikan
    seolah tidak ada.
    """
    from models.settings_extended import AuditLog

    batas = datetime.utcnow() - timedelta(minutes=menit)
    terakhir = {}
    rows = (AuditLog.query.filter(AuditLog.timestamp >= batas, AuditLog.user_id.isnot(None))
            .order_by(AuditLog.timestamp.desc()).limit(2000).all())
    for log in rows:
        if log.user_id not in terakhir:
            terakhir[log.user_id] = log

    hasil = []
    for user_id, log in terakhir.items():
        u = db.session.get(User, user_id)
        if not u:
            continue
        hasil.append({
            'username': u.username, 'nama': u.full_name or u.username,
            'sedang': _sedang_apa(log),
            'terakhir': log.timestamp.isoformat(),
            'dari_ip': log.ip_address,
            'terekam': True,
        })

    # Super admin: tidak ada jejaknya di audit log, jadi dipakai waktu masuk.
    for u in User.query.filter(User.is_active.is_(True), User.is_super_admin.is_(True)).all():
        if u.id in terakhir or not u.last_login or u.last_login < batas:
            continue
        hasil.append({
            'username': u.username, 'nama': u.full_name or u.username,
            'sedang': 'baru masuk (gerakannya tidak direkam)',
            'terakhir': u.last_login.isoformat(), 'dari_ip': None, 'terekam': False,
        })

    hasil.sort(key=lambda x: x['terakhir'], reverse=True)
    return hasil


# ------------------------------------------------------------------ endpoint

@beranda_pemilik_bp.route('/pengguna-aktif', methods=['GET'])
@jwt_required()
def pengguna_aktif():
    """Dipanggil berulang oleh halaman - sengaja dipisah dari ringkasan supaya
    yang berdenyut tiap belasan detik cuma bagian yang ringan ini."""
    _, tolak = _pemilik_atau_tolak()
    if tolak:
        return tolak
    menit = min(max(request.args.get('menit', MENIT_AKTIF, type=int), 1), 1440)
    sekarang = get_local_now()
    return jsonify({
        'waktu_server': sekarang.isoformat(),
        'menit': menit,
        'pengguna': _pengguna_aktif(menit),
    })


@beranda_pemilik_bp.route('/ringkasan', methods=['GET'])
@jwt_required()
def ringkasan():
    user, tolak = _pemilik_atau_tolak()
    if tolak:
        return tolak

    sekarang = get_local_now()
    data = {
        'waktu_server': sekarang.isoformat(),
        'nama': user.full_name or user.username,
        'mandek': _daftar_mandek(),
        'lubang_data': _lubang_data(),
        'tanpa_konfigurasi_persetujuan': _jenis_tanpa_konfigurasi(),
        'uang': _uang_perusahaan(),
    }
    return jsonify(data)


def _uang_perusahaan():
    """Angka yang di dasbor bersama sengaja disembunyikan dari semua orang.

    Kas/bank dibaca dari buku besar yang sudah diposting - bukan dari kolom
    ringkasan di dokumen, yang bisa tertinggal kalau ada yang diubah belakangan.
    """
    from models.finance import Account, AccountingEntry, Invoice

    debit, kredit = (db.session.query(db.func.sum(AccountingEntry.debit_amount),
                                      db.func.sum(AccountingEntry.credit_amount))
                     .join(Account, AccountingEntry.account_id == Account.id)
                     .filter(AccountingEntry.status == 'posted',
                             Account.is_cash_bank.is_(True))
                     .first()) or (0, 0)

    def sisa(jenis):
        nilai = db.session.query(db.func.sum(Invoice.balance_due)).filter(
            Invoice.invoice_type == jenis,
            Invoice.status.notin_(['draft', 'cancelled', 'paid'])).scalar()
        return round(float(nilai or 0), 2)

    return {
        'kas_bank': round(float(debit or 0) - float(kredit or 0), 2),
        'piutang': sisa('sales'),
        'utang': sisa('purchase'),
    }
