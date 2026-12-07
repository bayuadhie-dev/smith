"""Uang muka USD dan rupiah tidak boleh dijumlahkan jadi satu angka.

Masukan Giwa (GMS) 2026-12-07: "saya kemarin bikin transaksi bulan Oktober yg
USD di kas/bank untuk uang muka lainnya nah muncul mata uangnya masih Rp. Tp
secara transaksi sudah USD. Dan di laporan sisa uang muka munculnya USD, klo
bisa muncul rupiah sama USDnya ya."

Dua hal: (1) daftar pembayaran tidak pernah mengirim `currency`, jadi transaksi
USD tampil seolah rupiah; (2) rekap uang muka menjumlahkan PaymentLine.amount
apa adanya, jadi USD dan rupiah ke pihak yang sama menyatu dan totalnya
mencampur dua mata uang.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def bank_usd(db_session):
    from models.finance import Account

    dibuat = {}
    for kode, nama, ccy in (('100103-U', 'BANK USD Uji', 'USD'), ('100101-U', 'BANK IDR Uji', 'IDR')):
        a = Account.query.filter_by(account_code=kode).first()
        if not a:
            a = Account(account_code=kode, account_name=nama, account_type='asset',
                        normal_balance='debit', is_cash_bank=True, currency=ccy)
            db_session.add(a)
        dibuat[ccy] = a
    muka = Account.query.filter_by(account_code='100604-U').first()
    if not muka:
        muka = Account(account_code='100604-U', account_name='Uang Muka Lainnya Uji',
                       account_type='asset', normal_balance='debit')
        db_session.add(muka)
    db_session.commit()
    dibuat['muka'] = muka
    return dibuat


def _bayar(db_session, bank, nomor, nilai, ccy, kurs, pihak, akun_muka):
    from models.finance import Payment, PaymentLine

    p = Payment(payment_number=nomor, payment_date=date(2026, 10, 30), payment_type='payment',
                payment_method='bank_transfer', amount=nilai, currency=ccy,
                exchange_rate=kurs, bank_account_id=bank.id, status='pending')
    db_session.add(p)
    db_session.commit()
    db_session.add(PaymentLine(payment_id=p.id, account_id=akun_muka.id, amount=nilai,
                               description='Uang muka', party_type='supplier', party_id=pihak))
    db.session.commit()
    return p


def test_daftar_pembayaran_membawa_mata_uang_dan_nilai_rupiahnya(client, auth_headers, db_session,
                                                                 bank_usd):
    _bayar(db_session, bank_usd['USD'], 'UJI-USD-1', 5000, 'USD', 18128, 1, bank_usd['muka'])

    r = client.get('/api/finance/payments', headers=auth_headers,
                   query_string={'type': 'payment'})
    baris = next(x for x in r.get_json()['payments'] if x['payment_number'] == 'UJI-USD-1')

    assert baris['currency'] == 'USD'
    assert baris['exchange_rate'] == 18128.0
    assert baris['amount'] == 5000.0
    assert baris['amount_idr'] == 5000 * 18128.0


def test_pembayaran_rupiah_tetap_rupiah_tanpa_kurs(client, auth_headers, db_session, bank_usd):
    _bayar(db_session, bank_usd['IDR'], 'UJI-IDR-1', 1000000, 'IDR', None, 1, bank_usd['muka'])

    r = client.get('/api/finance/payments', headers=auth_headers,
                   query_string={'type': 'payment'})
    baris = next(x for x in r.get_json()['payments'] if x['payment_number'] == 'UJI-IDR-1')

    assert baris['currency'] == 'IDR'
    assert baris['exchange_rate'] is None
    assert baris['amount_idr'] == 1000000.0


def test_rekap_uang_muka_memisahkan_mata_uang(client, auth_headers, db_session, bank_usd):
    """Pihak yang sama, dua mata uang - harus dua baris, bukan satu."""
    _bayar(db_session, bank_usd['USD'], 'UJI-USD-2', 5000, 'USD', 18128, 77, bank_usd['muka'])
    _bayar(db_session, bank_usd['IDR'], 'UJI-IDR-2', 2000000, 'IDR', None, 77, bank_usd['muka'])

    r = client.get('/api/finance/advances-summary', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    milik = [x for x in d['advances'] if x['party_id'] == 77]

    assert len(milik) == 2, 'USD dan rupiah tidak boleh menyatu jadi satu baris'
    usd = next(x for x in milik if x['currency'] == 'USD')
    idr = next(x for x in milik if x['currency'] == 'IDR')
    assert usd['outstanding'] == 5000.0
    assert usd['outstanding_idr'] == 5000 * 18128.0
    assert usd['exchange_rate'] == 18128.0
    assert idr['outstanding'] == 2000000.0
    assert idr['outstanding_idr'] == 2000000.0
    assert idr['exchange_rate'] is None


def test_total_rekap_dalam_rupiah_bukan_campuran(client, auth_headers, db_session, bank_usd):
    """Menjumlahkan 5.000 USD + 2.000.000 IDR jadi 2.005.000 adalah angka palsu."""
    _bayar(db_session, bank_usd['USD'], 'UJI-USD-3', 5000, 'USD', 18128, 88, bank_usd['muka'])
    _bayar(db_session, bank_usd['IDR'], 'UJI-IDR-3', 2000000, 'IDR', None, 88, bank_usd['muka'])

    d = client.get('/api/finance/advances-summary', headers=auth_headers).get_json()

    milik = [x for x in d['advances'] if x['party_id'] == 88]
    harusnya = sum(x['outstanding_idr'] for x in milik)
    assert harusnya == 5000 * 18128.0 + 2000000.0
    assert d['total_outstanding_idr'] >= harusnya
    assert d['total_outstanding'] == d['total_outstanding_idr']
    # Rinciannya tetap per mata uang.
    assert 'USD' in d['total_per_mata_uang'] and 'IDR' in d['total_per_mata_uang']
