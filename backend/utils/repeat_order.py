"""Pengingat repeat order: pelanggan mana yang waktunya dihubungi lagi.

Sales (2026-12-16): kebanyakan order datang dari pelanggan lama, jaraknya beda
per pelanggan dan tidak pasti (sebulan, kadang dua bulan), dan Sales yang
mengingatkan karena produksinya harus diatur dulu. Jadi jaraknya DIATUR Sales
per pelanggan; hitungan dari riwayat SO hanya saran.

Tanggal mengingatkan, berurutan:
  1. tanggal yang dijanjikan saat terakhir dihubungi, selama belum ada SO baru
     sesudahnya;
  2. order terakhir + jarak yang diatur.
Order baru otomatis memulai hitungan dari awal lagi.
"""
from datetime import date, timedelta
from statistics import median

from models import db
from models.sales import Customer, SalesActivity, SalesOrder
from utils.timezone import get_local_today

JENIS_KONTAK = 'repeat_order'
MIN_ORDER_UNTUK_SARAN = 3


def _tanggal(nilai):
    return nilai.date() if hasattr(nilai, 'date') else nilai


def _riwayat():
    """{customer_id: [(order_date, created_at, order_number)]} dari SO yang tidak batal."""
    hasil = {}
    for cid, tgl, dibuat, nomor in (db.session.query(
            SalesOrder.customer_id, SalesOrder.order_date, SalesOrder.created_at, SalesOrder.order_number)
            .filter(SalesOrder.status != 'cancelled').order_by(SalesOrder.order_date, SalesOrder.id)):
        hasil.setdefault(cid, []).append((_tanggal(tgl), dibuat, nomor))
    return hasil


def saran_jarak(tanggal):
    """Jarak order yang biasa (hari), atau None kalau riwayatnya belum cukup."""
    unik = sorted(set(tanggal))
    if len(unik) < MIN_ORDER_UNTUK_SARAN:
        return None
    return int(round(median((b - a).days for a, b in zip(unik, unik[1:]))))


def daftar_pengingat(hari_ini: date = None):
    """(pengingat, belum_diatur). Yang paling telat di atas."""
    hari_ini = hari_ini or get_local_today()
    riwayat = _riwayat()
    kontak = {}
    for a in (SalesActivity.query.filter_by(activity_type=JENIS_KONTAK).order_by(SalesActivity.id)):
        kontak[a.customer_id] = a

    pengingat, belum = [], []
    for c in Customer.query.filter(Customer.is_active.is_(True)).all():
        order = riwayat.get(c.id, [])
        if c.repeat_every_days is None and c.next_contact_date is None and not order:
            continue
        di_erp = order[-1] if order else None
        terakhir = max((d for d in (di_erp and di_erp[0], c.repeat_last_order_date) if d), default=None)

        # Dua-duanya UTC (created_at dan last_contact_date), jadi bisa dibandingkan.
        order_sesudah_kontak = c.last_contact_date and any(o[1] and o[1] > c.last_contact_date for o in order)
        jatuh, sebab = None, None
        if c.next_contact_date and not order_sesudah_kontak:
            jatuh, sebab = _tanggal(c.next_contact_date), 'janji'
        elif c.repeat_every_days and terakhir:
            jatuh, sebab = terakhir + timedelta(days=c.repeat_every_days), 'jarak'

        k = kontak.get(c.id)
        baris = {
            'customer_id': c.id, 'kode': c.code, 'pelanggan': c.company_name,
            'kontak': c.contact_person, 'telepon': c.mobile or c.phone,
            'order_terakhir': terakhir.isoformat() if terakhir else None,
            'nomor_so': di_erp[2] if di_erp and di_erp[0] == terakhir else None,
            'tiap_hari': c.repeat_every_days,
            'order_terakhir_manual': c.repeat_last_order_date.isoformat() if c.repeat_last_order_date else None,
            'saran_hari': saran_jarak([o[0] for o in order]),
            'jatuh_tempo': jatuh.isoformat() if jatuh else None,
            'telat_hari': (hari_ini - jatuh).days if jatuh else None,
            'sebab': sebab,
            'catatan_terakhir': k.outcome if k else None,
            'dihubungi': k.completed_date.date().isoformat() if k and k.completed_date else None,
            'assigned_to': c.assigned_to,
        }
        (pengingat if jatuh else belum).append(baris)
    pengingat.sort(key=lambda b: (b['jatuh_tempo'], b['pelanggan']))
    belum.sort(key=lambda b: b['pelanggan'])
    return pengingat, belum


def kirim_pengingat_harian(hari_ini: date = None):
    """Satu notifikasi per orang, hanya di hari kerja: Senin semua yang belum
    beres, hari lain yang baru jatuh tempo - supaya tidak jadi bunyi harian
    yang lama-lama diabaikan. Mengembalikan jumlah notifikasi."""
    from models.notification import Notification
    from models.user import User
    from utils.auth_decorators import _get_user_permissions
    from utils.send_notification import send_notification

    hari_ini = hari_ini or get_local_today()
    if hari_ini.weekday() == 6:
        return 0
    perlu = [b for b in daftar_pengingat(hari_ini)[0]
             if b['telat_hari'] == 0 or (hari_ini.weekday() == 0 and b['telat_hari'] > 0)]
    if not perlu:
        return 0
    sales = [u for u in User.query.filter(User.is_active.is_(True), User.is_super_admin.is_(False)).all()
             if {'customers.edit', 'sales_orders.create'} <= _get_user_permissions(u)]
    ada = {u.id for u in sales}
    kunci = f'repeat_order:{hari_ini.isoformat()}'
    kirim = 0
    for u in sales:
        # Pelanggan yang dipegang seseorang hanya mengingatkan orang itu.
        milik = [b for b in perlu if b['assigned_to'] not in ada or b['assigned_to'] == u.id]
        if not milik or Notification.query.filter_by(user_id=u.id, reference_type=kunci).first():
            continue
        nama = ', '.join(b['pelanggan'] for b in milik[:3]) + (f' dan {len(milik) - 3} lainnya' if len(milik) > 3 else '')
        send_notification(u.id, f'{len(milik)} pelanggan waktunya ditanya order', nama, category='sales',
                          action_url='/app/sales/repeat-order', reference_type=kunci)
        kirim += 1
    return kirim
