"""Transfer Kas/Bank bisa diubah, dengan jurnalnya ikut dibetulkan.

Masukan Finance 2026-12-08: "Ini transaksi transfer kas/bank belum ada fitur
edit mas". Yang ada cuma buat, lihat, dan batal - jadi salah ketik nominal
berarti membatalkan lalu membuat ulang dengan nomor baru.

Transfer ini SUDAH dijurnal, jadi mengubahnya harus membalik jurnal lama lalu
memposting yang baru - bukan menambal angkanya diam-diam.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def akun(db_session):
    from models.finance import Account

    dibuat = {}
    for kode, nama in (('1101-T', 'Kas Uji'), ('1102-T', 'Bank Uji'), ('6201-T', 'Biaya Adm Bank')):
        a = Account.query.filter_by(account_code=kode).first()
        if not a:
            a = Account(account_code=kode, account_name=nama,
                        account_type='expense' if kode.startswith('62') else 'asset',
                        normal_balance='debit', is_cash_bank=not kode.startswith('62'),
                        currency='IDR')
            db_session.add(a)
        dibuat[kode] = a
    db_session.commit()
    return dibuat


def _buat(client, headers, akun, nilai=1_000_000, tgl=None):
    return client.post('/api/finance/bank-transfers', headers=headers, json={
        'from_account_id': akun['1101-T'].id, 'to_account_id': akun['1102-T'].id,
        'amount': nilai, 'transfer_date': (tgl or date.today()).isoformat(),
        'notes': 'uji'})


def _saldo(kode):
    from models.finance import AccountingEntry
    from sqlalchemy import func
    return float(db.session.query(
        func.coalesce(func.sum(AccountingEntry.debit_amount - AccountingEntry.credit_amount), 0)
    ).filter(AccountingEntry.account_code == kode,
             AccountingEntry.status == 'posted').scalar() or 0)


def test_nominal_bisa_diubah_dan_nomornya_tetap(client, auth_headers, akun):
    r = _buat(client, auth_headers, akun, 1_000_000)
    assert r.status_code == 201, r.get_json()
    t = r.get_json()

    u = client.put(f"/api/finance/bank-transfers/{t['id']}", headers=auth_headers, json={
        'from_account_id': akun['1101-T'].id, 'to_account_id': akun['1102-T'].id,
        'amount': 750_000, 'transfer_date': date.today().isoformat(), 'notes': 'sudah dibetulkan'})

    assert u.status_code == 200, u.get_json()
    d = u.get_json()
    assert d['number'] == t['number'], 'nomornya tidak boleh berubah'
    assert float(d['amount']) == 750_000
    assert d['notes'] == 'sudah dibetulkan'


def test_jurnalnya_ikut_dibetulkan_bukan_ditumpuk(client, auth_headers, akun):
    """Saldo akhir harus mencerminkan nilai BARU, bukan jumlah keduanya."""
    awal_kas = _saldo('1101-T')
    r = _buat(client, auth_headers, akun, 1_000_000)
    t = r.get_json()
    assert _saldo('1101-T') == pytest.approx(awal_kas - 1_000_000)

    client.put(f"/api/finance/bank-transfers/{t['id']}", headers=auth_headers, json={
        'from_account_id': akun['1101-T'].id, 'to_account_id': akun['1102-T'].id,
        'amount': 750_000, 'transfer_date': date.today().isoformat()})

    assert _saldo('1101-T') == pytest.approx(awal_kas - 750_000), (
        'jurnal lama harus dibalik, bukan ditumpuk jurnal baru')
    assert _saldo('1102-T') == pytest.approx(750_000, abs=1)


def test_transfer_yang_sudah_dibatalkan_tidak_bisa_diubah(client, auth_headers, akun):
    t = _buat(client, auth_headers, akun).get_json()
    client.post(f"/api/finance/bank-transfers/{t['id']}/cancel", headers=auth_headers,
                json={'reason': 'salah'})

    u = client.put(f"/api/finance/bank-transfers/{t['id']}", headers=auth_headers, json={
        'from_account_id': akun['1101-T'].id, 'to_account_id': akun['1102-T'].id,
        'amount': 500_000, 'transfer_date': date.today().isoformat()})

    assert u.status_code == 409
    assert 'sudah dibatalkan' in u.get_json()['error']


def test_aturan_isian_sama_dengan_saat_membuat(client, auth_headers, akun):
    """Satu fungsi pembaca isian dipakai dua pintu - jangan sampai mengubah
    bisa menembus aturan yang menjaga pembuatan."""
    t = _buat(client, auth_headers, akun).get_json()

    sama = client.put(f"/api/finance/bank-transfers/{t['id']}", headers=auth_headers, json={
        'from_account_id': akun['1101-T'].id, 'to_account_id': akun['1101-T'].id,
        'amount': 500_000, 'transfer_date': date.today().isoformat()})
    assert sama.status_code >= 400
    assert 'tidak boleh sama' in sama.get_json()['error']

    nol = client.put(f"/api/finance/bank-transfers/{t['id']}", headers=auth_headers, json={
        'from_account_id': akun['1101-T'].id, 'to_account_id': akun['1102-T'].id,
        'amount': 0, 'transfer_date': date.today().isoformat()})
    assert nol.status_code >= 400
    assert 'lebih dari 0' in nol.get_json()['error']
