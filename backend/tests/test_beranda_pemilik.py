"""Beranda Pemilik - halaman yang dikunci ke satu akun.

Diminta 2026-12-01: satu halaman yang menampilkan apa yang sedang mandek,
lubang data, angka uang perusahaan, dan siapa yang sedang memakai sistem -
dan yang boleh melihatnya hanya akun pemilik, bukan semua super admin.

Gerbangnya diuji dari tiga sisi sekaligus: pemilik boleh, super admin lain
tidak, pengguna biasa tidak. Kuncinya di username, bukan di izin - izin bisa
diberikan ke peran lain tanpa sengaja.
"""
from datetime import date, datetime, timedelta

import pytest

from models import db
from models.user import User


@pytest.fixture
def pemilik(db_session):
    """Akun pemilik: username-nya persis yang tercatat di utils/pemilik.py."""
    from utils.pemilik import PEMILIK_USERNAME

    u = User.query.filter_by(username=PEMILIK_USERNAME).first()
    if not u:
        u = User(username=PEMILIK_USERNAME, email='pemilik@uji.local', full_name='Pemilik Uji',
                 is_active=True, is_super_admin=True)
        u.set_password('Rahasia#26')
        db_session.add(u)
        db_session.commit()
    return u


@pytest.fixture
def super_admin_lain(db_session):
    u = User.query.filter_by(username='internalaudit').first()
    if not u:
        u = User(username='internalaudit', email='audit@uji.local', full_name='Audit Internal',
                 is_active=True, is_super_admin=True)
        u.set_password('Rahasia#26')
        db_session.add(u)
        db_session.commit()
    return u


def _token(client, username, sandi='Rahasia#26'):
    r = client.post('/api/auth/login', json={'username': username, 'password': sandi})
    assert r.status_code == 200, r.get_json()
    return {'Authorization': f"Bearer {r.get_json()['access_token']}"}


def test_hanya_akun_pemilik_yang_boleh_masuk(client, pemilik, super_admin_lain, auth_headers):
    """Super admin lain pun ditolak - itu inti permintaannya."""
    assert client.get('/api/beranda-pemilik/ringkasan',
                      headers=_token(client, pemilik.username)).status_code == 200

    for headers in (_token(client, 'internalaudit'), auth_headers):
        r = client.get('/api/beranda-pemilik/ringkasan', headers=headers)
        assert r.status_code == 403, r.get_json()
        assert 'pemilik' in r.get_json()['error'].lower()


def test_tanpa_login_ditolak(client):
    assert client.get('/api/beranda-pemilik/ringkasan').status_code in (401, 422)


def test_pengguna_aktif_juga_terkunci(client, pemilik, super_admin_lain):
    assert client.get('/api/beranda-pemilik/pengguna-aktif',
                      headers=_token(client, 'internalaudit')).status_code == 403
    assert client.get('/api/beranda-pemilik/pengguna-aktif',
                      headers=_token(client, pemilik.username)).status_code == 200


def test_po_menggantung_muncul_di_daftar_mandek(client, db_session, pemilik, test_material):
    from models.purchasing import PurchaseOrder, Supplier

    sup = Supplier(code='SUP-BP', company_name='PT Pemasok Beranda', is_active=True)
    db_session.add(sup)
    db_session.commit()
    db_session.add(PurchaseOrder(po_number='PO-BP-001', supplier_id=sup.id,
                                 order_date=date(2026, 11, 20), status='pending_approval',
                                 total_amount=5_000_000))
    db_session.commit()

    d = client.get('/api/beranda-pemilik/ringkasan',
                   headers=_token(client, pemilik.username)).get_json()

    bagian = next(b for b in d['mandek'] if b['judul'] == 'PO menunggu persetujuan')
    assert bagian['jumlah'] == 1
    assert bagian['contoh'][0]['nomor'] == 'PO-BP-001'
    assert bagian['contoh'][0]['sejak'] == '2026-11-20'


def test_jenis_dokumen_tanpa_konfigurasi_persetujuan_ditandai(client, db_session, pemilik):
    """Kasus nyata: PO menggantung karena tidak ada yang berhak menyetujuinya."""
    from models.approval_workflow import ApprovalWorkflow

    db_session.add(ApprovalWorkflow(transaction_type='purchase_order', transaction_id=1,
                                    transaction_number='PO-BP-002', status='pending_approval',
                                    current_step='approval', submitted_by=pemilik.id,
                                    submitted_at=datetime.utcnow()))
    db_session.commit()

    d = client.get('/api/beranda-pemilik/ringkasan',
                   headers=_token(client, pemilik.username)).get_json()

    assert 'purchase_order' in d['tanpa_konfigurasi_persetujuan']


def test_pengguna_yang_sedang_aktif_dan_sedang_apa(client, db_session, pemilik, test_user):
    from models.settings_extended import AuditLog

    db_session.add_all([
        AuditLog(user_id=test_user.id, action='create', resource_type='purchasing',
                 request_method='POST', request_url='/api/purchasing/grn',
                 ip_address='10.0.0.5', status='success', timestamp=datetime.utcnow()),
        # Gerakan lama: di luar jendela, tidak boleh ikut terhitung aktif.
        AuditLog(user_id=test_user.id, action='view', resource_type='finance',
                 request_method='GET', request_url='/api/finance/x', status='success',
                 timestamp=datetime.utcnow() - timedelta(hours=5)),
    ])
    db_session.commit()

    d = client.get('/api/beranda-pemilik/pengguna-aktif',
                   headers=_token(client, pemilik.username)).get_json()

    baris = [p for p in d['pengguna'] if p['username'] == test_user.username]
    assert len(baris) == 1, d['pengguna']
    assert baris[0]['sedang'] == 'membuat Pembelian'      # gerakan terbaru, bukan yang lama
    assert baris[0]['dari_ip'] == '10.0.0.5'
    assert d['waktu_server']


def test_jendela_waktu_dihormati(client, db_session, pemilik, test_user):
    from models.settings_extended import AuditLog

    db_session.add(AuditLog(user_id=test_user.id, action='view', resource_type='gudang',
                            request_method='GET', request_url='/api/warehouse/x',
                            status='success', timestamp=datetime.utcnow() - timedelta(minutes=40)))
    db_session.commit()
    headers = _token(client, pemilik.username)

    sempit = client.get('/api/beranda-pemilik/pengguna-aktif?menit=15', headers=headers).get_json()
    assert all(p['username'] != test_user.username for p in sempit['pengguna'])

    lebar = client.get('/api/beranda-pemilik/pengguna-aktif?menit=120', headers=headers).get_json()
    assert any(p['username'] == test_user.username for p in lebar['pengguna'])


def test_super_admin_lain_muncul_apa_adanya(client, db_session, pemilik, super_admin_lain):
    """Gerakan super admin memang tidak direkam audit log. Daripada seolah tidak
    ada, dia tetap muncul lewat waktu masuk dan ditandai tidak terekam."""
    super_admin_lain.last_login = datetime.utcnow() - timedelta(minutes=2)
    db_session.commit()

    d = client.get('/api/beranda-pemilik/pengguna-aktif',
                   headers=_token(client, pemilik.username)).get_json()

    baris = next(p for p in d['pengguna'] if p['username'] == 'internalaudit')
    assert baris['terekam'] is False
    assert 'tidak direkam' in baris['sedang']


def test_lubang_data_menyebut_jumlah_dan_alasannya(client, db_session, pemilik, test_material):
    """Angka telanjang tidak menggerakkan siapa pun - harus ada kenapanya."""
    test_material.min_stock_level = 0
    db_session.commit()

    d = client.get('/api/beranda-pemilik/ringkasan',
                   headers=_token(client, pemilik.username)).get_json()

    bahan = next((b for b in d['lubang_data'] if b['judul'] == 'Bahan tanpa stok minimum'), None)
    assert bahan is not None
    assert bahan['jumlah'] >= 1 and bahan['dari'] >= bahan['jumlah']
    assert bahan['kenapa'] and bahan['tautan']


def test_uang_perusahaan_ikut_di_ringkasan(client, pemilik):
    d = client.get('/api/beranda-pemilik/ringkasan',
                   headers=_token(client, pemilik.username)).get_json()

    assert set(d['uang']) == {'kas_bank', 'piutang', 'utang'}
