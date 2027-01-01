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

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from models import db
from models.user import User
from utils.pemilik import adalah_pemilik, beranda_pemilik_aktif
from utils import rincian_pemilik as rincian
from utils.timezone import get_local_now, utc_to_local

beranda_pemilik_bp = Blueprint('beranda_pemilik', __name__)

# Berapa lama seseorang masih dihitung "sedang aktif" sejak gerakan terakhirnya.
MENIT_AKTIF = 15


def _pemilik_atau_tolak():
    """Gerbangnya di sini, bukan lewat izin: izin bisa diberikan ke peran lain,
    sedangkan halaman ini memang untuk satu akun."""
    if not beranda_pemilik_aktif():
        return None, (jsonify({'error': 'Halaman ini tidak ada di server ini'}), 404)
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
             'nilai': round(float(p.total_amount or 0) * (float(p.exchange_rate or 1) if (p.currency or 'IDR') != 'IDR' else 1), 2),
             'tautan': f'/app/purchasing/orders/{p.id}', 'hari': rincian.umur_hari(p.order_date),
             'sejak': _tanggal_saja(p.order_date)} for p in rows]


JENIS_DOKUMEN = {
    'purchase_order': 'Pesanan Pembelian', 'sales_order': 'Pesanan Penjualan',
    'stock_transfer': 'Pemindahan Stok', 'stock_opname': 'Stok Opname',
    'inventory_adjustment': 'Penyesuaian Stok',
}


def _persetujuan_menggantung():
    from models.approval_workflow import ApprovalWorkflow
    rows = ApprovalWorkflow.query.filter(
        ApprovalWorkflow.status.in_(['pending_review', 'pending_approval'])
    ).order_by(ApprovalWorkflow.submitted_at).all()
    tahap = {'pending_review': 'menunggu ditinjau', 'pending_approval': 'menunggu disetujui'}
    return [{'nomor': w.transaction_number or f'#{w.transaction_id}',
             'keterangan': f'{JENIS_DOKUMEN.get(w.transaction_type, w.transaction_type)}, {tahap.get(w.status, w.status)}',
             'tautan': f'/app/approval/{w.id}', 'hari': rincian.umur_hari(w.submitted_at),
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
             'keterangan': (f'{w.product.name} - ' if w.product else '')
                           + f'{float(w.quantity_produced or 0):,.0f} dari {float(w.quantity or 0):,.0f} {w.uom or ""}'.replace(',', '.'),
             'tautan': f'/app/production/work-orders/{w.id}', 'hari': rincian.umur_hari(w.scheduled_end_date),
             'sejak': _tanggal_saja(w.scheduled_end_date)} for w in rows]


def _penerimaan_belum_diperiksa():
    from models.purchasing import GoodsReceivedNote
    rows = GoodsReceivedNote.query.filter(GoodsReceivedNote.status == 'pending').order_by(
        GoodsReceivedNote.receipt_date).all()
    return [{'nomor': g.grn_number,
             'keterangan': g.supplier.company_name if g.supplier else '',
             'tautan': f'/app/purchasing/grn/{g.id}', 'hari': rincian.umur_hari(g.receipt_date),
             'sejak': _tanggal_saja(g.receipt_date)} for g in rows]


def _faktur_ditahan():
    from models.finance import Invoice
    rows = Invoice.query.filter(Invoice.invoice_type == 'purchase', Invoice.on_hold.is_(True)).all()
    return [{'nomor': i.invoice_number, 'keterangan': i.hold_reason or 'selisih harga',
             'nilai': round(float(i.total_amount or 0) * (float(i.exchange_rate or 1) if (i.currency or 'IDR') != 'IDR' else 1), 2),
             'tautan': f'/app/purchasing/invoices/{i.id}', 'hari': rincian.umur_hari(i.invoice_date),
             'sejak': _tanggal_saja(i.invoice_date)} for i in rows]


def _daftar_mandek():
    bagian = [
        ('PO menunggu persetujuan', '/app/purchasing/orders', _po_menunggu()),
        ('Dokumen menunggu persetujuan', '/app/approval', _persetujuan_menggantung()),
        ('SPK lewat tanggal rencana', '/app/production/work-orders', _spk_lewat_tanggal()),
        ('Penerimaan belum diperiksa', '/app/purchasing/grn', _penerimaan_belum_diperiksa()),
        ('Faktur pembelian ditahan', '/app/purchasing/invoices', _faktur_ditahan()),
    ]
    return [{'judul': judul, 'tautan': tautan, 'jumlah': len(isi), 'contoh': isi[:5], 'semua': isi}
            for judul, tautan, isi in bagian if isi]


# ---------------------------------------------------------------- lubang data

def _kode_nama(query, model):
    return [{'kode': x.code, 'nama': x.name} for x in query.order_by(model.code).all()]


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
                      'kenapa': 'Kategori dipakai laporan dan akun persediaan.',
                      'semua': _kode_nama(Product.query.filter(
                          Product.is_active.is_(True), Product.category_id.is_(None)), Product)})

    bahan_aktif = hitung(Material.query.filter(Material.is_active.is_(True)))
    tanpa_minimum = hitung(Material.query.filter(
        Material.is_active.is_(True),
        db.or_(Material.min_stock_level.is_(None), Material.min_stock_level == 0)))
    if tanpa_minimum:
        hasil.append({'judul': 'Bahan tanpa stok minimum', 'jumlah': tanpa_minimum,
                      'dari': bahan_aktif, 'tautan': '/app/master-data',
                      'kenapa': 'Tanpa ini peringatan stok menipis tidak pernah berbunyi.',
                      'semua': _kode_nama(Material.query.filter(
                          Material.is_active.is_(True),
                          db.or_(Material.min_stock_level.is_(None), Material.min_stock_level == 0)), Material)})

    mesin_aktif = hitung(Machine.query.filter(Machine.is_active.is_(True)))
    tanpa_kapasitas = hitung(Machine.query.filter(
        Machine.is_active.is_(True),
        db.or_(Machine.capacity_per_hour.is_(None), Machine.capacity_per_hour == 0)))
    if tanpa_kapasitas:
        hasil.append({'judul': 'Mesin tanpa kapasitas per jam', 'jumlah': tanpa_kapasitas,
                      'dari': mesin_aktif, 'tautan': '/app/production/machines',
                      'kenapa': 'Perencanaan kapasitas dan OEE memakai angka ini.',
                      'semua': _kode_nama(Machine.query.filter(
                          Machine.is_active.is_(True),
                          db.or_(Machine.capacity_per_hour.is_(None), Machine.capacity_per_hour == 0)), Machine)})

    pengguna_aktif = hitung(User.query.filter(User.is_active.is_(True)))
    tanpa_peran = User.query.filter(User.is_active.is_(True)).all()
    tanpa_peran = [u for u in tanpa_peran if not u.is_super_admin and not getattr(u, 'roles', None)]
    if tanpa_peran:
        hasil.append({'judul': 'Pengguna tanpa peran', 'jumlah': len(tanpa_peran),
                      'dari': pengguna_aktif, 'tautan': '/app/settings/pengguna',
                      'kenapa': 'Bisa masuk tapi hampir semua menu tertutup.',
                      'contoh': [u.username for u in tanpa_peran[:5]],
                      'semua': [{'kode': u.username, 'nama': u.full_name or ''} for u in tanpa_peran]})

    tertaut = {e.user_id for e in Employee.query.filter(Employee.user_id.isnot(None)).all()}
    belum_tertaut = [u for u in User.query.filter(User.is_active.is_(True)).all()
                     if u.id not in tertaut and not u.is_super_admin]
    if belum_tertaut:
        hasil.append({'judul': 'Akun belum tertaut data karyawan', 'jumlah': len(belum_tertaut),
                      'dari': pengguna_aktif, 'tautan': '/app/hr/employees',
                      'kenapa': 'Pengajuan biaya dan cuti mencari data karyawannya - tanpa tautan ini gagal.',
                      'contoh': [u.username for u in belum_tertaut[:5]],
                      'semua': [{'kode': u.username, 'nama': u.full_name or ''} for u in belum_tertaut]})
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
    if log.status == 'failed' and log.request_method != 'GET':
        return f'mencoba {KEGIATAN.get(log.action, log.action)} {halaman}, ditolak atau gagal'
    return f'{KEGIATAN.get(log.action, log.action)} {halaman}'.strip()


def _sedang_apa_ditolak(log):
    halaman = HALAMAN.get(log.resource_type, (log.resource_type or '').replace('-', ' ').title())
    return f"{'Membuka' if log.request_method == 'GET' else 'Menekan tombol di'} {halaman}"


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
            'terakhir': utc_to_local(log.timestamp).isoformat(),     # log memakai UTC
            'dari_ip': log.ip_address,
            'terekam': True,
        })

    # Akun yang tidak dicatat: tidak ada jejaknya di audit log, jadi dipakai waktu masuk.
    # last_login sudah jam WIB, berbeda dengan log yang UTC.
    batas_masuk = get_local_now() - timedelta(minutes=menit)
    for u in User.query.filter(User.is_active.is_(True), User.catat_aktivitas.is_(False)).all():
        if u.id in terakhir or not u.last_login or u.last_login < batas_masuk:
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
    return {
        'kas_bank': round(sum(a['saldo'] for a in rincian.kas_bank()), 2),
        'piutang': rincian.tagihan('sales')['total'],
        'utang': rincian.tagihan('purchase')['total'],
    }


@beranda_pemilik_bp.route('/rincian/<jenis>', methods=['GET'])
@jwt_required()
def rincian_uang(jenis):
    """Isi di balik kartu Kas & bank, Piutang, dan Utang."""
    _, tolak = _pemilik_atau_tolak()
    if tolak:
        return tolak
    if jenis == 'kas-bank':
        akun = rincian.kas_bank()
        return jsonify({'akun': akun, 'total': round(sum(a['saldo'] for a in akun), 2)})
    if jenis in ('piutang', 'utang'):
        return jsonify(rincian.tagihan('sales' if jenis == 'piutang' else 'purchase'))
    return jsonify({'error': 'Rincian tidak dikenal'}), 404


@beranda_pemilik_bp.route('/rincian/kas-bank/<int:akun_id>', methods=['GET'])
@jwt_required()
def mutasi_kas_bank(akun_id):
    _, tolak = _pemilik_atau_tolak()
    if tolak:
        return tolak
    hasil = rincian.mutasi(akun_id)
    if hasil is None:
        return jsonify({'error': 'Akun kas/bank tidak ditemukan'}), 404
    return jsonify(hasil)


@beranda_pemilik_bp.route('/izin-ditolak', methods=['GET'])
@jwt_required()
def izin_ditolak():
    """Siapa yang ditolak, waktu melakukan apa, dan izin apa yang kurang.

    Izin dan peran dibaca saat ini juga, jadi penolakan yang izinnya sudah
    diberikan setelahnya ditandai sudah beres. Tombol yang ditolak baru
    terekam sejak 2026-12-15; sebelumnya hanya pembukaan halaman.
    """
    _, tolak = _pemilik_atau_tolak()
    if tolak:
        return tolak
    from models.settings_extended import AuditLog
    from models.user import Permission
    from utils.auth_decorators import _get_user_permissions

    hari = min(max(request.args.get('hari', 7, type=int), 1), 90)
    batas = datetime.utcnow() - timedelta(days=hari)
    rows = (AuditLog.query.filter(AuditLog.timestamp >= batas, AuditLog.status != 'success',
                                  AuditLog.user_id.isnot(None),
                                  AuditLog.error_message.like('HTTP 403%'))
            .order_by(AuditLog.timestamp.desc()).limit(5000).all())

    kelompok = {}
    for log in rows:
        alamat = (log.request_url or '').split('?')[0]
        if '://' in alamat:
            alamat = '/' + alamat.split('://', 1)[1].partition('/')[2]
        pola = '/'.join('<id>' if b.isdigit() else b for b in alamat.split('/'))
        metode = log.request_method or 'GET'
        # Baris pertama yang ditemui adalah yang terbaru.
        k = kelompok.setdefault((log.user_id, metode, pola), {
            'log': log, 'metode': metode, 'alamat': pola, 'alamat_asli': alamat, 'jumlah': 0})
        k['jumlah'] += 1

    izin_db = {p.name: p for p in Permission.query.all()}
    punya = {}      # user_id -> izin saat ini
    hasil = []
    for (user_id, metode, pola), k in kelompok.items():
        u = db.session.get(User, user_id)
        if not u:
            continue
        if user_id not in punya:
            punya[user_id] = _get_user_permissions(u)
        izin = rincian.izin_diperlukan(current_app, metode, k['alamat_asli'])
        pesan = (k['log'].error_message or '').partition(': ')[2]
        # Penolakan yang bukan soal izin peran (pemisahan tugas, cetakan
        # berharga, khusus super admin) dijelaskan oleh pesannya sendiri.
        soal_izin = bool(izin) and (not pesan or 'belum punya izin' in pesan)
        hasil.append({
            'pengguna': u.full_name or u.username, 'username': u.username,
            'peran': sorted(r.role.name for r in u.roles if r.role),
            'menekan_tombol': metode != 'GET',
            'kegiatan': _sedang_apa_ditolak(k['log']), 'alamat': pola, 'jumlah': k['jumlah'],
            'terakhir': utc_to_local(k['log'].timestamp).isoformat(),
            'izin': [{'nama': n, 'keterangan': izin_db[n].description if n in izin_db else None,
                      'peran': sorted({rp.role.name for rp in izin_db[n].roles if rp.role}) if n in izin_db else []}
                     for n in izin] if soal_izin else [],
            'alasan': None if soal_izin else (pesan or 'Khusus akun tertentu, tidak diatur lewat izin peran'),
            'sudah_beres': soal_izin and (bool(u.is_super_admin) or any(n in punya[user_id] for n in izin)),
        })
    hasil.sort(key=lambda x: x['terakhir'], reverse=True)
    hasil.sort(key=lambda x: (x['sudah_beres'], not x['menekan_tombol']))
    return jsonify({'hari': hari, 'ditolak': hasil[:200], 'total': len(rows)})


def _catat(user_id, action, resource_type, resource_id, keterangan):
    """Tulis satu baris audit untuk tindakan pemilik.

    Gerakan akun super admin tidak dicatat middleware, jadi tindakan dari
    halaman ini ditulis sendiri - supaya tetap ada jejaknya.
    """
    from models.settings_extended import AuditLog
    try:
        db.session.add(AuditLog(
            user_id=user_id, action=action, resource_type=resource_type,
            resource_id=str(resource_id), resource_name=keterangan,
            ip_address=request.remote_addr, request_method=request.method,
            request_url=request.url, status='success', timestamp=datetime.utcnow()))
        db.session.commit()
    except Exception:
        db.session.rollback()


@beranda_pemilik_bp.route('/kesalahan', methods=['GET'])
@jwt_required()
def kesalahan():
    """Permintaan yang gagal, dikelompokkan per alamat.

    Supaya kesalahan ketahuan dari halaman ini, bukan dari staf yang mengeluh
    lewat WhatsApp. Catatan jujurnya: gerakan akun super admin tidak dicatat
    audit log, jadi kesalahan yang hanya dialami akun super admin tidak muncul.
    """
    _, tolak = _pemilik_atau_tolak()
    if tolak:
        return tolak
    from models.settings_extended import AuditLog

    hari = min(max(request.args.get('hari', 7, type=int), 1), 90)
    batas = datetime.utcnow() - timedelta(days=hari)
    rows = (AuditLog.query.filter(AuditLog.timestamp >= batas, AuditLog.status != 'success')
            .order_by(AuditLog.timestamp.desc()).limit(5000).all())

    kelompok = {}
    for log in rows:
        alamat = (log.request_url or '').split('?')[0]
        # Angka di alamat (id dokumen) dibuang supaya 50 kesalahan pada 50
        # dokumen tidak tampil sebagai 50 masalah berbeda.
        pola = '/'.join('<id>' if bagian.isdigit() else bagian for bagian in alamat.split('/'))
        kunci = (pola, log.error_message or '-')
        k = kelompok.setdefault(kunci, {
            'alamat': pola, 'pesan': log.error_message or '-', 'jumlah': 0,
            'terakhir': log.timestamp,
            'modul': HALAMAN.get(log.resource_type, log.resource_type), 'pengguna': set()})
        k['jumlah'] += 1
        k['terakhir'] = max(k['terakhir'], log.timestamp)
        if log.user_id:
            k['pengguna'].add(log.user_id)

    nama = {u.id: (u.full_name or u.username) for u in User.query.all()}
    hasil = [{'alamat': k['alamat'], 'pesan': k['pesan'], 'modul': k['modul'],
              'jumlah': k['jumlah'], 'terakhir': utc_to_local(k['terakhir']).isoformat(),
              'pengguna': sorted(nama.get(i, f'#{i}') for i in k['pengguna'])[:5]}
             for k in kelompok.values()]
    hasil.sort(key=lambda x: (-x['jumlah'], x['terakhir']))
    return jsonify({'hari': hari, 'kesalahan': hasil[:100], 'total': len(rows)})


@beranda_pemilik_bp.route('/pemakaian', methods=['GET'])
@jwt_required()
def pemakaian():
    """Modul mana yang benar-benar dipakai, dan akun mana yang tidak pernah masuk.

    Menjawab pertanyaan yang selama ini dijawab dengan tebakan: fitur mana yang
    dibangun tapi tidak pernah disentuh, dan akun mana yang dibuat lalu
    dilupakan.
    """
    _, tolak = _pemilik_atau_tolak()
    if tolak:
        return tolak
    from models.settings_extended import AuditLog

    hari = min(max(request.args.get('hari', 30, type=int), 1), 365)
    batas = datetime.utcnow() - timedelta(days=hari)

    rows = (db.session.query(AuditLog.resource_type,
                             db.func.count(AuditLog.id),
                             db.func.count(db.distinct(AuditLog.user_id)),
                             db.func.max(AuditLog.timestamp))
            .filter(AuditLog.timestamp >= batas)
            .group_by(AuditLog.resource_type).all())
    modul = sorted(({'modul': HALAMAN.get(r[0], (r[0] or '').replace('-', ' ').title()),
                     'kode': r[0], 'gerakan': int(r[1] or 0), 'orang': int(r[2] or 0),
                     'terakhir': utc_to_local(r[3]).isoformat() if r[3] else None} for r in rows),
                   key=lambda x: -x['gerakan'])

    tidur = []
    for u in User.query.filter(User.is_active.is_(True)).order_by(User.username).all():
        if adalah_pemilik(u):
            continue
        if u.last_login is None:
            tidur.append({'username': u.username, 'nama': u.full_name or u.username,
                          'terakhir_masuk': None, 'keterangan': 'belum pernah masuk'})
        elif u.last_login < batas:
            tidur.append({'username': u.username, 'nama': u.full_name or u.username,
                          'terakhir_masuk': u.last_login.isoformat(),
                          'keterangan': f'tidak masuk sejak {u.last_login:%d/%m/%Y}'})
    return jsonify({'hari': hari, 'modul': modul, 'akun_tidur': tidur})


@beranda_pemilik_bp.route('/pengumuman', methods=['POST'])
@jwt_required()
def pengumuman():
    """Kirim satu pesan ke semua orang yang memakai sistem.

    Untuk hal yang tidak bisa menunggu grup WhatsApp: sistem akan direstart,
    data sedang diperbaiki, jangan input dulu.
    """
    pemilik, tolak = _pemilik_atau_tolak()
    if tolak:
        return tolak
    from utils.send_notification import send_notification_bulk

    data = request.get_json() or {}
    judul = (data.get('judul') or '').strip()
    pesan = (data.get('pesan') or '').strip()
    if not judul or not pesan:
        return jsonify({'error': 'Judul dan pesan wajib diisi'}), 400

    penerima = [u.id for u in User.query.filter(User.is_active.is_(True)).all()
                if not adalah_pemilik(u)]
    if not penerima:
        return jsonify({'error': 'Tidak ada pengguna aktif'}), 400

    send_notification_bulk(penerima, judul, pesan, category='system',
                           notification_type=data.get('jenis') or 'info')
    _catat(pemilik.id, 'pengumuman', 'notifikasi', 0, f'{judul} ({len(penerima)} penerima)')
    return jsonify({'terkirim': len(penerima)})
