"""Isi di balik angka-angka Beranda Pemilik.

Aturannya satu: total kartu dihitung dari daftar yang sama dengan rinciannya,
jadi angka di kartu dan jumlah barisnya tidak mungkin berbeda.
"""
from datetime import date, datetime

from models import db
from utils.timezone import get_local_today


def _f(v):
    return float(v or 0)


def _tgl(nilai):
    if nilai is None:
        return None
    return (nilai.date() if isinstance(nilai, datetime) else nilai).isoformat()


# ------------------------------------------------------------------- kas/bank

def kas_bank():
    """Saldo tiap akun kas/bank dari buku besar, dalam Rupiah."""
    from models.finance import Account, AccountingEntry as E

    awal_bulan = get_local_today().replace(day=1)
    masuk = db.case((E.entry_date >= awal_bulan, E.debit_amount), else_=0)
    keluar = db.case((E.entry_date >= awal_bulan, E.credit_amount), else_=0)
    rows = (db.session.query(Account, db.func.sum(E.debit_amount), db.func.sum(E.credit_amount),
                             db.func.sum(masuk), db.func.sum(keluar), db.func.max(E.entry_date),
                             db.func.count(E.id))
            .outerjoin(E, db.and_(E.account_id == Account.id, E.status == 'posted'))
            .filter(Account.is_cash_bank.is_(True), Account.is_header.is_(False))
            .group_by(Account.id).order_by(Account.account_code).all())
    return [{'id': a.id, 'kode': a.account_code, 'nama': a.account_name, 'mata_uang': a.currency or 'IDR',
             'saldo': round(_f(d) - _f(k), 2), 'masuk_bulan_ini': round(_f(m), 2),
             'keluar_bulan_ini': round(_f(kl), 2), 'terakhir': _tgl(t), 'jumlah_mutasi': int(n or 0)}
            for a, d, k, m, kl, t, n in rows]


def mutasi(akun_id, batas=50):
    """Mutasi terakhir satu akun kas/bank."""
    from models.finance import Account, AccountingEntry as E

    akun = db.session.get(Account, akun_id)
    if not akun or not akun.is_cash_bank:
        return None
    rows = E.query.filter(E.account_id == akun_id, E.status == 'posted').order_by(
        E.entry_date.desc(), E.id.desc()).limit(batas).all()
    return {'kode': akun.account_code, 'nama': akun.account_name, 'mutasi': [
        {'id': e.id, 'tanggal': _tgl(e.entry_date), 'nomor': e.reference_number or e.entry_number,
         'keterangan': e.description or '', 'masuk': _f(e.debit_amount), 'keluar': _f(e.credit_amount)}
        for e in rows]}


# -------------------------------------------------------------- piutang / utang

def faktur_terbuka(jenis):
    """Faktur yang masih ada sisanya, dalam Rupiah. jenis: 'sales' / 'purchase'.

    Faktur berstatus draft ikut kalau jurnalnya sudah masuk buku besar: faktur
    penjualan berstatus 'draft' sampai dibayar, padahal piutangnya sudah ada.
    """
    from models.finance import AccountingEntry as E, Invoice

    dijurnal = db.session.query(E.id).filter(
        E.reference_type == f'{jenis}_invoice', E.reference_id == Invoice.id, E.status == 'posted').exists()
    rows = Invoice.query.filter(
        Invoice.invoice_type == jenis, Invoice.balance_due > 0,
        Invoice.status.notin_(['cancelled', 'paid']),
        db.or_(Invoice.status != 'draft', dijurnal)).all()
    hari_ini = get_local_today()
    hasil = []
    for i in rows:
        pihak = i.customer if jenis == 'sales' else i.supplier
        ccy = i.currency or 'IDR'
        kurs = (_f(i.exchange_rate) or 1.0) if ccy != 'IDR' else 1.0
        tempo = i.due_date.date() if isinstance(i.due_date, datetime) else i.due_date
        hasil.append({
            'id': i.id, 'nomor': i.invoice_number, 'pihak_id': pihak.id if pihak else None,
            'pihak': pihak.company_name if pihak else 'Tanpa nama', 'tanggal': _tgl(i.invoice_date),
            'jatuh_tempo': _tgl(tempo), 'telat_hari': max(0, (hari_ini - tempo).days) if tempo else 0,
            'mata_uang': ccy, 'sisa_asli': _f(i.balance_due),
            'total': round(_f(i.total_amount) * kurs, 2), 'dibayar': round(_f(i.paid_amount) * kurs, 2),
            'sisa': round(_f(i.balance_due) * kurs, 2), 'uang_muka': bool(i.is_down_payment),
            'ditahan': bool(i.on_hold),
            'tautan': f"/app/{'sales' if jenis == 'sales' else 'purchasing'}/invoices/{i.id}",
        })
    hasil.sort(key=lambda x: (x['jatuh_tempo'] or '9999', x['nomor']))
    return hasil


UMUR = (('Belum jatuh tempo', 0, 0), ('Telat 1-30 hari', 1, 30), ('Telat 31-60 hari', 31, 60),
        ('Telat 61-90 hari', 61, 90), ('Telat lebih dari 90 hari', 91, 10**9))


def tagihan(jenis):
    """Faktur terbuka dikelompokkan per pihak dan per umur keterlambatan."""
    faktur = faktur_terbuka(jenis)
    pihak = {}
    for f in faktur:
        p = pihak.setdefault(f['pihak_id'], {'pihak': f['pihak'], 'sisa': 0.0, 'telat': 0.0, 'faktur': []})
        p['sisa'] = round(p['sisa'] + f['sisa'], 2)
        if f['telat_hari']:
            p['telat'] = round(p['telat'] + f['sisa'], 2)
        p['faktur'].append(f)
    return {
        'total': round(sum(f['sisa'] for f in faktur), 2),
        'telat': round(sum(f['sisa'] for f in faktur if f['telat_hari']), 2),
        'jumlah': len(faktur),
        'umur': [{'label': label, 'jumlah': len(isi), 'sisa': round(sum(f['sisa'] for f in isi), 2)}
                 for label, a, b in UMUR for isi in [[f for f in faktur if a <= f['telat_hari'] <= b]]],
        'pihak': sorted(pihak.values(), key=lambda p: -p['sisa']),
    }


# ---------------------------------------------------------------- izin ditolak

def izin_diperlukan(aplikasi, method, alamat):
    """Izin yang dijaga di satu alamat API, dibaca dari penjaganya langsung.

    Dengan begini penolakan lama - yang catatannya cuma "HTTP 403" - tetap bisa
    disebut izin apa yang kurang.
    """
    from urllib.parse import urlsplit
    try:
        endpoint, _ = aplikasi.url_map.bind('').match(urlsplit(alamat or '').path, method=method or 'GET')
    except Exception:       # alamat sudah tidak ada, atau minta dialihkan
        return ()
    return tuple(getattr(aplikasi.view_functions.get(endpoint), '_izin_diperlukan', ()) or ())


def umur_hari(nilai):
    if nilai is None:
        return None
    d = nilai.date() if isinstance(nilai, datetime) else nilai
    return max(0, (get_local_today() - d).days) if isinstance(d, date) else None
