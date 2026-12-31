"""Pembayaran yang tanggalnya di luar periode tidak boleh hilang diam-diam.

Masukan Giwa 2026-12-02: "ini kan saya ada pembayaran PI/26/11/019 sebagian
belum dilunasi dengan no pembayaran PP/26/11/007 ... tapi dilist pembayaran
pembelian ini gaada nomor PP/26/11/007".

Sebabnya: daftar menyaring periode bawaan "tanggal 1 bulan ini s/d HARI INI",
sementara pembayaran itu bertanggal 24 Desember - di depan hari ini. Barisnya
tersaring keluar tanpa satu pun petunjuk bahwa ia ada.

Dua perbaikan dijaga di sini: batas atas periode bawaan jadi AKHIR BULAN, dan
daftarnya melaporkan berapa baris yang tersaring keluar.
"""
from datetime import date, timedelta

import pytest

from models import db


@pytest.fixture
def pembayaran(db_session, test_user):
    from models.finance import Account, Payment

    bank = Account.query.filter_by(account_code='1102-UJI').first()
    if not bank:
        bank = Account(account_code='1102-UJI', account_name='Bank Uji', account_type='asset',
                       normal_balance='debit', is_cash_bank=True)
        db_session.add(bank)
        db_session.commit()

    hari_ini = date.today()
    awal_bulan = hari_ini.replace(day=1)
    akhir_bulan = (awal_bulan + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    dibuat = {}
    # On the 1st, yesterday is last month: keep the row inside this month.
    for nama, tgl in (('kemarin', max(hari_ini - timedelta(days=1), awal_bulan)),
                      ('akhir_bulan', akhir_bulan),
                      ('bulan_lalu', awal_bulan - timedelta(days=5))):
        p = Payment(payment_number=f'UJI-{nama}', payment_date=tgl, payment_type='payment',
                    payment_method='bank_transfer', amount=1000, bank_account_id=bank.id,
                    status='pending')
        db_session.add(p)
        dibuat[nama] = p
    db_session.commit()
    return dibuat, awal_bulan, akhir_bulan


def test_pembayaran_bertanggal_akhir_bulan_ikut_tampil(client, auth_headers, pembayaran):
    """Inti keluhannya: tanggal di depan hari ini, tapi masih di bulan yang sama."""
    _, awal, akhir = pembayaran

    r = client.get('/api/finance/payments', headers=auth_headers, query_string={
        'type': 'payment', 'date_from': awal.isoformat(), 'date_to': akhir.isoformat()})

    assert r.status_code == 200, r.get_json()
    nomor = [x['payment_number'] for x in r.get_json()['payments']]
    assert 'UJI-akhir_bulan' in nomor
    assert 'UJI-kemarin' in nomor


def test_yang_tersaring_keluar_dihitung_dan_dilaporkan(client, auth_headers, pembayaran):
    _, awal, akhir = pembayaran

    r = client.get('/api/finance/payments', headers=auth_headers, query_string={
        'type': 'payment', 'date_from': awal.isoformat(), 'date_to': akhir.isoformat()})

    d = r.get_json()
    assert d['di_luar_periode'] >= 1, 'pembayaran bulan lalu seharusnya terhitung'
    assert all(x['payment_number'] != 'UJI-bulan_lalu' for x in d['payments'])


def test_tanpa_saringan_periode_hitungannya_nol(client, auth_headers, pembayaran):
    r = client.get('/api/finance/payments', headers=auth_headers,
                   query_string={'type': 'payment'})

    d = r.get_json()
    assert d['di_luar_periode'] == 0
    nomor = [x['payment_number'] for x in d['payments']]
    assert 'UJI-bulan_lalu' in nomor


def test_hitungannya_ikut_saringan_lain_bukan_seluruh_tabel(client, auth_headers, db_session,
                                                            pembayaran):
    """Kalau hitungannya mengabaikan saringan jenis, angkanya akan menakut-nakuti
    dengan baris yang memang bukan urusan layar itu."""
    from models.finance import Payment

    _, awal, akhir = pembayaran
    db_session.add(Payment(payment_number='UJI-penerimaan-lama', payment_date=awal - timedelta(days=40),
                           payment_type='receipt', payment_method='cash', amount=5, status='pending'))
    db.session.commit()

    r = client.get('/api/finance/payments', headers=auth_headers, query_string={
        'type': 'payment', 'date_from': awal.isoformat(), 'date_to': akhir.isoformat()})

    # Penerimaan tadi tidak boleh ikut terhitung di layar Pembayaran.
    sebelum = r.get_json()['di_luar_periode']
    r2 = client.get('/api/finance/payments', headers=auth_headers, query_string={
        'type': 'receipt', 'date_from': awal.isoformat(), 'date_to': akhir.isoformat()})
    assert r2.get_json()['di_luar_periode'] >= 1
    assert sebelum == 1, 'hanya pembayaran bulan lalu yang boleh dihitung'
