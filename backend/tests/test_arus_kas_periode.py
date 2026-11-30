"""Laporan Arus Kas untuk satu bulan, bukan hanya setahun penuh.

Permintaan Finance 2026-11-26: "pilihan periodenya hanya tahun ya? minta
tambahin bulannya". Yang mudah terlewat waktu menambah periode: kas AWAL harus
ikut bergeser. Kalau tidak, laporan bulan Maret menyebut kas awalnya saldo 31
Desember dan selisihnya lari entah ke mana.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def kas_dengan_mutasi(db_session):
    """Dua penerimaan kas: Januari dan Maret, lewat jurnal yang sudah posted."""
    from models.finance import Account, AccountingEntry

    kas = Account.query.filter_by(account_code='1-1110').first()
    if not kas:
        kas = Account(account_code='1-1110', account_name='Kas Uji', account_type='asset',
                      normal_balance='debit', is_cash_bank=True, is_active=True)
        db_session.add(kas)
        db_session.commit()
    lawan = Account.query.filter_by(account_code='4-1000').first()
    if not lawan:
        lawan = Account(account_code='4-1000', account_name='Pendapatan Uji', account_type='revenue',
                        normal_balance='credit', is_active=True)
        db_session.add(lawan)
        db_session.commit()

    for tgl, jumlah, nomor in ((date(2026, 1, 15), 1_000_000, 'JU-UJI-1'),
                               (date(2026, 3, 10), 250_000, 'JU-UJI-2')):
        db_session.add_all([
            AccountingEntry(entry_number=f'{nomor}-D', entry_date=tgl, entry_type='journal',
                            account_id=kas.id, account_code=kas.account_code,
                            account_name=kas.account_name, debit_amount=jumlah, credit_amount=0,
                            status='posted', description='Uji arus kas'),
            AccountingEntry(entry_number=f'{nomor}-K', entry_date=tgl, entry_type='journal',
                            account_id=lawan.id, account_code=lawan.account_code,
                            account_name=lawan.account_name, debit_amount=0, credit_amount=jumlah,
                            status='posted', description='Uji arus kas'),
        ])
    db_session.commit()
    return kas


def test_satu_bulan_hanya_menghitung_mutasi_bulan_itu(client, auth_headers, kas_dengan_mutasi):
    r = client.get('/api/finance/reports/cash-flow?date_from=2026-03-01&date_to=2026-03-31',
                   headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d['date_from'] == '2026-03-01' and d['date_to'] == '2026-03-31'
    arus = d['cash_flow']
    # Kas awal Maret = hasil Januari, bukan nol dan bukan saldo akhir tahun.
    assert arus['beginning_cash'] == 1_000_000
    assert arus['net_change_in_cash'] == 250_000
    assert arus['ending_cash'] == 1_250_000


def test_setahun_penuh_tetap_seperti_sebelumnya(client, auth_headers, kas_dengan_mutasi):
    r = client.get('/api/finance/reports/cash-flow?year=2026', headers=auth_headers)

    assert r.status_code == 200
    d = r.get_json()
    assert d['period'] == 'Year 2026'
    assert d['cash_flow']['beginning_cash'] == 0
    assert d['cash_flow']['net_change_in_cash'] == 1_250_000


def test_tanggal_terbalik_ditolak(client, auth_headers):
    r = client.get('/api/finance/reports/cash-flow?date_from=2026-03-31&date_to=2026-03-01',
                   headers=auth_headers)

    assert r.status_code == 400
    assert 'akhir' in r.get_json()['error'].lower()
