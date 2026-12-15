"""Beranda Pemilik: rincian angka dan daftar Izin ditolak (2026-12-15)."""
from datetime import date, timedelta

import pytest

from models import db
from models.user import Permission, Role, RolePermission, User, UserRole
from tests.test_beranda_pemilik import _token, pemilik, super_admin_lain  # noqa: F401

API = '/api/beranda-pemilik'


@pytest.fixture
def staf(db_session):
    """Akun biasa dengan satu peran; izinnya ditambah lewat beri()."""
    u = User(username='stafuji', email='staf@uji.local', full_name='Staf Uji', is_active=True)
    u.set_password('Rahasia#26')
    r = Role(name='Sales Uji', is_active=True)
    db_session.add_all([u, r])
    db_session.flush()
    db_session.add(UserRole(user_id=u.id, role_id=r.id))
    db_session.commit()

    def beri(nama):
        p = Permission.query.filter_by(name=nama).first()
        if not p:
            p = Permission(name=nama, resource=nama.split('.')[0], action=nama.split('.')[1], is_active=True)
            db_session.add(p)
            db_session.flush()
        db_session.add(RolePermission(role_id=r.id, permission_id=p.id))
        db_session.commit()
    return u, beri


def _ditolak(client, h):
    r = client.get(f'{API}/izin-ditolak', headers=h)
    assert r.status_code == 200, r.get_json()
    return [x for x in r.get_json()['ditolak'] if x['username'] == 'stafuji']


def test_tombol_yang_ditolak_tercatat_dan_menyebut_izinnya(client, db_session, pemilik, staf):
    h = _token(client, 'stafuji')
    for n in (8, 8, 9):
        assert client.post(f'/api/sales/orders/{n}/confirm-and-start-production', headers=h,
                           json={'kata_sandi': 'RAHASIA'}).status_code == 403
    client.get('/api/sales/orders', headers=h)

    hp = _token(client, pemilik.username)
    d = _ditolak(client, hp)
    tombol = d[0]       # yang menekan tombol didahulukan
    assert tombol['menekan_tombol'] and tombol['jumlah'] == 3       # nomor SO beda = satu masalah
    assert tombol['alamat'] == '/api/sales/orders/<id>/confirm-and-start-production'
    assert [i['nama'] for i in tombol['izin']] == ['sales_orders.confirm']
    assert tombol['peran'] == ['Sales Uji'] and tombol['sudah_beres'] is False
    assert any(not x['menekan_tombol'] for x in d)

    from models.settings_extended import AuditLog
    log = AuditLog.query.filter_by(request_method='POST', status='failed').first()
    assert 'RAHASIA' not in ((log.new_values or '') + (log.error_message or ''))

    # Izinnya diberikan -> ditandai beres, dan pindah ke bawah.
    staf[1]('sales_orders.confirm')
    t = next(x for x in _ditolak(client, hp) if x['menekan_tombol'])
    assert t['sudah_beres'] is True and t['izin'][0]['peran'] == ['Sales Uji']


def test_penolakan_lama_tanpa_pesan_tetap_disebut_izinnya(client, db_session, pemilik, staf):
    from datetime import datetime
    from models.settings_extended import AuditLog
    db_session.add(AuditLog(user_id=staf[0].id, action='view', resource_type='finance', request_method='GET',
                            request_url='http://api.x.com/api/finance/chart-of-accounts?a=1', status='failed',
                            error_message='HTTP 403', timestamp=datetime.utcnow()))
    db_session.commit()
    b = _ditolak(client, _token(client, pemilik.username))[0]
    assert b['izin'] and b['alasan'] is None and b['alamat'] == '/api/finance/chart-of-accounts'


def test_cetakan_berharga_ditolak_dengan_alasannya(client, db_session, pemilik, staf):
    """Ditolak gerbang harga, sebelum pencatat permintaan sempat jalan."""
    staf[1]('documents.create')
    r = client.post('/api/documents/generate-sales-order/1', headers=_token(client, 'stafuji'))
    assert r.status_code == 403 and 'memuat harga' in r.get_json()['error']
    b = _ditolak(client, _token(client, pemilik.username))[0]
    assert b['menekan_tombol'] and 'memuat harga' in b['alasan'] and b['izin'] == []
    assert b['sudah_beres'] is False


def test_perubahan_setengah_jadi_tidak_ikut_tersimpan(app, client, db_session, staf):
    """Mencatat kegagalan tidak boleh meng-commit sisa pekerjaan route yang gagal."""
    from flask import g, jsonify
    from models.sales import Customer
    from utils.audit_middleware import log_response
    with app.test_request_context('/api/sales/customers', method='POST'):
        g.user_id = staf[0].id
        db.session.add(Customer(code='SETENGAH', company_name='PT Setengah Jadi'))
        db.session.flush()
        r = jsonify({'error': 'gagal di tengah'})
        r.status_code = 400
        log_response(r)
    assert Customer.query.filter_by(code='SETENGAH').first() is None


def test_riwayat_dokumen_tidak_menampilkan_yang_gagal(client, auth_headers, db_session, staf):
    from datetime import datetime
    from models.settings_extended import AuditLog
    db_session.add(AuditLog(user_id=staf[0].id, action='create', resource_type='expenses', resource_id='5',
                            request_method='POST', status='failed', timestamp=datetime.utcnow()))
    db_session.commit()
    ada = [u for u in client.application.url_map.iter_rules() if u.endpoint.endswith('get_history')
           and 'record' in u.endpoint][0].rule
    assert client.get(f'{ada}?table=expenses&id=5', headers=auth_headers).get_json()['history'] == []


@pytest.fixture
def keuangan(db_session):
    from models.finance import Account, AccountingEntry, Invoice
    from models.purchasing import Supplier
    from models.sales import Customer
    hari = date.today()
    bank = Account(account_code='BP-BANK', account_name='Bank Uji', account_type='asset', normal_balance='debit',
                   is_active=True, is_header=False, is_cash_bank=True)
    s1, s2 = Supplier(code='S-BP1', company_name='PT Pemasok Besar'), Supplier(code='S-BP2', company_name='PT Pemasok Kecil')
    c = Customer(code='C-BP', company_name='PT Pelanggan')
    db_session.add_all([bank, s1, s2, c])
    db_session.flush()

    def jurnal(n, d, k, acc=bank, tgl=hari, **lain):
        db_session.add(AccountingEntry(entry_number=f'JE-BP-{n}', entry_date=tgl, entry_type='uji', account_id=acc.id,
                                       account_code=acc.account_code, account_name=acc.account_name,
                                       debit_amount=d, credit_amount=k, description=f'Mutasi {n}',
                                       status=lain.pop('status', 'posted'), **lain))

    def faktur(no, jenis, sisa, tempo, **lain):
        i = Invoice(invoice_number=no, invoice_type=jenis, invoice_date=hari - timedelta(days=60),
                    due_date=hari + timedelta(days=tempo), total_amount=sisa, balance_due=sisa,
                    status=lain.pop('status', 'sent'), **lain)
        db_session.add(i)
        db_session.flush()
        return i
    jurnal(1, 1000, 0)
    jurnal(2, 0, 300)
    jurnal(3, 9999, 0, status='draft')
    faktur('PI-A', 'purchase', 500, -10, supplier_id=s1.id)
    faktur('PI-B', 'purchase', 10, 5, supplier_id=s1.id, currency='USD', exchange_rate=100)
    faktur('PI-C', 'purchase', 200, -45, supplier_id=s2.id)
    faktur('PI-BATAL', 'purchase', 777, 0, supplier_id=s2.id, status='cancelled')
    faktur('PI-DRAF', 'purchase', 888, 0, supplier_id=s2.id, status='draft')
    f = faktur('INV-DRAF', 'sales', 400, 3, customer_id=c.id, status='draft')
    jurnal(4, 400, 0, acc=s_ar(db_session), reference_type='sales_invoice', reference_id=f.id)
    db_session.commit()
    return bank


def s_ar(db_session):
    from models.finance import Account
    a = Account(account_code='BP-AR', account_name='Piutang Uji', account_type='asset', normal_balance='debit',
                is_active=True, is_header=False)
    db_session.add(a)
    db_session.flush()
    return a


def test_rincian_berjumlah_sama_dengan_kartu(client, pemilik, keuangan):
    h = _token(client, pemilik.username)
    kartu = client.get(f'{API}/ringkasan', headers=h).get_json()['uang']
    kas = client.get(f'{API}/rincian/kas-bank', headers=h).get_json()
    utang = client.get(f'{API}/rincian/utang', headers=h).get_json()
    piutang = client.get(f'{API}/rincian/piutang', headers=h).get_json()

    assert kartu['kas_bank'] == kas['total'] == sum(a['saldo'] for a in kas['akun'])
    bank = next(a for a in kas['akun'] if a['kode'] == 'BP-BANK')
    assert (bank['saldo'], bank['masuk_bulan_ini'], bank['keluar_bulan_ini'], bank['jumlah_mutasi']) == (700, 1000, 300, 2)

    assert kartu['utang'] == utang['total'] == 1700         # 500 + 10 USD x 100 + 200; batal & draf tidak ikut
    assert [(p['pihak'], p['sisa'], p['telat']) for p in utang['pihak']] == [
        ('PT Pemasok Besar', 1500, 500), ('PT Pemasok Kecil', 200, 200)]
    assert utang['telat'] == 700 and sum(u['sisa'] for u in utang['umur']) == 1700
    assert {u['label']: u['sisa'] for u in utang['umur']}['Telat 31-60 hari'] == 200

    # Faktur penjualan 'draft' yang sudah dijurnal adalah piutang sungguhan.
    assert kartu['piutang'] == piutang['total'] == 400

    m = client.get(f"{API}/rincian/kas-bank/{bank['id']}", headers=h).get_json()
    assert [(x['masuk'], x['keluar']) for x in m['mutasi']] == [(0, 300), (1000, 0)]


def test_rincian_terkunci_dan_akun_lain_tidak_bisa_diintip(client, pemilik, super_admin_lain, keuangan):
    lain = _token(client, 'internalaudit')
    for u in ('izin-ditolak', 'rincian/utang', 'rincian/kas-bank', f'rincian/kas-bank/{keuangan.id}'):
        assert client.get(f'{API}/{u}', headers=lain).status_code == 403
    h = _token(client, pemilik.username)
    assert client.get(f'{API}/rincian/ngawur', headers=h).status_code == 404
    from models.finance import Account
    ar = Account.query.filter_by(account_code='BP-AR').first().id
    assert client.get(f'{API}/rincian/kas-bank/{ar}', headers=h).status_code == 404


def test_mandek_dan_lubang_data_dirinci_penuh(client, db_session, pemilik, test_material):
    from models.purchasing import PurchaseOrder, Supplier
    s = Supplier(code='S-MD', company_name='PT Mandek')
    db_session.add(s)
    db_session.flush()
    for n in range(7):
        db_session.add(PurchaseOrder(po_number=f'PO-MD-{n}', supplier_id=s.id, status='pending_approval',
                                     order_date=date.today() - timedelta(days=n), total_amount=1000))
    db_session.commit()
    d = client.get(f'{API}/ringkasan', headers=_token(client, pemilik.username)).get_json()
    po = next(m for m in d['mandek'] if m['judul'] == 'PO menunggu persetujuan')
    assert po['jumlah'] == len(po['semua']) == 7 and len(po['contoh']) == 5
    assert po['semua'][0]['nilai'] == 1000 and po['semua'][0]['tautan'].startswith('/app/purchasing/orders/')
    for l in d['lubang_data']:
        assert len(l['semua']) == l['jumlah'], l['judul']


def test_saklar_per_server(client, pemilik, super_admin_lain, monkeypatch):
    """Server kantor: halamannya tidak ada sama sekali, untuk pemilik sekalipun."""
    h = _token(client, pemilik.username)
    saya = lambda hh: client.get('/api/auth/me', headers=hh).get_json()['user']['beranda_pemilik']  # noqa: E731
    assert saya(h) is True and saya(_token(client, 'internalaudit')) is False
    monkeypatch.setenv('BERANDA_PEMILIK', 'off')
    assert saya(h) is False
    for u in ('ringkasan', 'izin-ditolak', 'rincian/utang', 'kesalahan', 'pemakaian', 'pengguna-aktif'):
        assert client.get(f'{API}/{u}', headers=h).status_code == 404
