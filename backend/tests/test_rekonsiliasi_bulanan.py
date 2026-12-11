"""Rekonsiliasi bank per bulan - diminta pemilik 2026-12-11.

"itu menu yg berada di list mutasi kas/bank nya, pilih bulan aja jangan periode
tanggal, nah untuk merekonnya ceklis atau sudah rekon dan boleh ada upload
rekening koran tiap bank tiap bulan."

Yang dijaga di sini:
- memilih BULAN, bukan rentang tanggal, dan saldo awalnya benar-benar dari
  mutasi sebelum tanggal 1 (bukan 0);
- tanda "sudah rekon" menempel di MUTASI BUKU, jadi terbaca juga dari jurnalnya;
- rekening koran satu berkas per bank per bulan, yang lama diganti bukan
  ditumpuk, dan berkasnya betul-betul tersimpan (dulu dibaca lalu dibuang);
- dua jalur rekonsiliasi (centang bulanan vs cocokkan baris rekening koran)
  memakai tanda yang SAMA.
"""
import io
from datetime import date

import pytest

from models import db


@pytest.fixture
def bank(db_session):
    from models.finance import Account, AccountingEntry

    kas = Account(account_code='1-1100', account_name='Bank BCA', account_type='asset',
                  normal_balance='debit', is_active=True, is_cash_bank=True)
    lain = Account(account_code='5-1000', account_name='Biaya Lain', account_type='expense',
                   normal_balance='debit', is_active=True)
    db_session.add_all([kas, lain])
    db_session.commit()

    def jurnal(nomor, tgl, debit=0, kredit=0, akun=None):
        e = AccountingEntry(entry_number=nomor, entry_date=tgl, entry_type='general',
                            account_id=(akun or kas).id,
                            account_code=(akun or kas).account_code,
                            account_name=(akun or kas).account_name,
                            debit_amount=debit, credit_amount=kredit, status='posted',
                            description=f'Uji {nomor}')
        db_session.add(e)
        return e

    # Bulan sebelumnya - jadi saldo awal.
    jurnal('JV-11-01', date(2026, 11, 20), debit=1_000_000)
    # Bulan yang direkonsiliasi.
    a = jurnal('JV-12-01', date(2026, 12, 3), debit=500_000)
    b = jurnal('JV-12-02', date(2026, 12, 9), kredit=200_000)
    c = jurnal('JV-12-03', date(2026, 12, 28), kredit=50_000)
    # Bulan berikutnya - tidak boleh ikut.
    jurnal('JV-01-01', date(2027, 1, 5), debit=777_000)
    # Rekening non kas/bank - tidak boleh bisa dicentang.
    biaya = jurnal('JV-12-99', date(2026, 12, 10), debit=90_000, akun=lain)
    db_session.commit()
    return {'kas': kas, 'lain': lain, 'a': a, 'b': b, 'c': c, 'biaya': biaya}


def _mutasi(client, headers, bank, bulan='2026-12'):
    return client.get('/api/finance/bank-reconciliation/mutasi', headers=headers,
                      query_string={'account_id': bank['kas'].id, 'bulan': bulan})


# ── Bulan, bukan rentang tanggal ────────────────────────────────────────────

def test_mutasi_hanya_bulan_yang_diminta(client, auth_headers, bank):
    d = _mutasi(client, auth_headers, bank).get_json()
    assert [b['entry_number'] for b in d['entries']] == ['JV-12-01', 'JV-12-02', 'JV-12-03']
    assert d['periode'] == {'awal': '2026-12-01', 'akhir': '2026-12-31'}


def test_saldo_awal_dari_mutasi_sebelum_tanggal_satu(client, auth_headers, bank):
    """Saldo awal bulan bukan nol - ada mutasi November yang mendahuluinya."""
    r = _mutasi(client, auth_headers, bank).get_json()['ringkasan']
    assert r['saldo_awal'] == 1_000_000
    assert r['masuk'] == 500_000 and r['keluar'] == 250_000
    assert r['saldo_akhir'] == 1_250_000


def test_saldo_berjalan_tiap_baris(client, auth_headers, bank):
    d = _mutasi(client, auth_headers, bank).get_json()
    assert [b['saldo'] for b in d['entries']] == [1_500_000, 1_300_000, 1_250_000]


def test_bulan_tidak_terbaca_ditolak(client, auth_headers, bank):
    r = _mutasi(client, auth_headers, bank, bulan='Desember')
    assert r.status_code == 400 and 'YYYY-MM' in r.get_json()['error']


def test_rekening_bukan_kas_bank_ditolak(client, auth_headers, bank):
    r = client.get('/api/finance/bank-reconciliation/mutasi', headers=auth_headers,
                   query_string={'account_id': bank['lain'].id, 'bulan': '2026-12'})
    assert r.status_code == 400 and 'bukan rekening Kas/Bank' in r.get_json()['error']


# ── Centang "sudah rekon" ───────────────────────────────────────────────────

def test_centang_menempel_di_mutasi_bukunya(client, auth_headers, bank):
    from models.finance import AccountingEntry

    r = client.post('/api/finance/bank-reconciliation/mutasi/tandai', headers=auth_headers,
                    json={'entry_ids': [bank['a'].id, bank['b'].id], 'reconciled': True})
    assert r.status_code == 200, r.get_json()

    e = db.session.get(AccountingEntry, bank['a'].id)
    assert e.reconciled is True and e.reconciled_at and e.reconciled_by

    ring = _mutasi(client, auth_headers, bank).get_json()['ringkasan']
    assert ring['baris_sudah_rekon'] == 2 and ring['jumlah_baris'] == 3
    # Yang belum: tinggal JV-12-03 sebesar -50.000.
    assert ring['belum_rekon'] == -50_000


def test_centang_bisa_dilepas_lagi(client, auth_headers, bank):
    from models.finance import AccountingEntry

    client.post('/api/finance/bank-reconciliation/mutasi/tandai', headers=auth_headers,
                json={'entry_ids': [bank['a'].id], 'reconciled': True})
    client.post('/api/finance/bank-reconciliation/mutasi/tandai', headers=auth_headers,
                json={'entry_ids': [bank['a'].id], 'reconciled': False})
    e = db.session.get(AccountingEntry, bank['a'].id)
    assert e.reconciled is False and e.reconciled_at is None and e.reconciled_by is None


def test_mutasi_bukan_kas_bank_tidak_bisa_dicentang(client, auth_headers, bank):
    from models.finance import AccountingEntry

    r = client.post('/api/finance/bank-reconciliation/mutasi/tandai', headers=auth_headers,
                    json={'entry_ids': [bank['biaya'].id], 'reconciled': True})
    assert r.status_code == 400 and 'bukan mutasi rekening Kas/Bank' in r.get_json()['error']
    assert db.session.get(AccountingEntry, bank['biaya'].id).reconciled is False


def test_tanpa_baris_terpilih_ditolak(client, auth_headers, bank):
    r = client.post('/api/finance/bank-reconciliation/mutasi/tandai', headers=auth_headers,
                    json={'entry_ids': []})
    assert r.status_code == 400


# ── Rekening koran per bank per bulan ───────────────────────────────────────

def _unggah(client, headers, bank, isi=b'rekening koran desember', nama='koran.pdf',
            bulan='2026-12'):
    return client.post('/api/finance/bank-reconciliation/rekening-koran', headers=headers,
                       data={'account_id': str(bank['kas'].id), 'bulan': bulan,
                             'file': (io.BytesIO(isi), nama)},
                       content_type='multipart/form-data')


def test_rekening_koran_tersimpan_dan_bisa_diunduh_lagi(client, auth_headers, bank):
    """Dulu berkasnya dibaca lalu DIBUANG - hanya namanya tersisa, jadi tidak
    ada yang bisa membukanya lagi waktu ditanya auditor."""
    r = _unggah(client, auth_headers, bank)
    assert r.status_code == 201, r.get_json()
    koran_id = r.get_json()['id']

    d = _mutasi(client, auth_headers, bank).get_json()
    assert d['rekening_koran']['nama_berkas'] == 'koran.pdf'
    assert d['rekening_koran']['ukuran'] > 0

    unduh = client.get(f'/api/finance/bank-reconciliation/rekening-koran/{koran_id}/berkas',
                       headers=auth_headers)
    assert unduh.status_code == 200
    assert unduh.data == b'rekening koran desember'


def test_satu_berkas_per_bank_per_bulan_yang_lama_diganti(client, auth_headers, bank):
    from models.finance import BankStatement

    _unggah(client, auth_headers, bank, isi=b'versi satu', nama='a.pdf')
    _unggah(client, auth_headers, bank, isi=b'versi dua', nama='b.pdf')

    baris = BankStatement.query.filter_by(account_id=bank['kas'].id).all()
    assert len(baris) == 1, 'rekening koran bulan yang sama tidak boleh menumpuk'
    assert baris[0].source_filename == 'b.pdf'

    unduh = client.get(f'/api/finance/bank-reconciliation/rekening-koran/{baris[0].id}/berkas',
                       headers=auth_headers)
    assert unduh.data == b'versi dua'


def test_bulan_lain_berkasnya_sendiri(client, auth_headers, bank):
    from models.finance import BankStatement

    _unggah(client, auth_headers, bank, nama='des.pdf', bulan='2026-12')
    _unggah(client, auth_headers, bank, nama='nov.pdf', bulan='2026-11')
    assert BankStatement.query.filter_by(account_id=bank['kas'].id).count() == 2

    d = _mutasi(client, auth_headers, bank, bulan='2026-11').get_json()
    assert d['rekening_koran']['nama_berkas'] == 'nov.pdf'


def test_bulan_tanpa_rekening_koran_disebutkan_kosong(client, auth_headers, bank):
    assert _mutasi(client, auth_headers, bank).get_json()['rekening_koran'] is None


# ── Satu tanda untuk dua jalur ──────────────────────────────────────────────

def test_mencocokkan_baris_rekening_koran_ikut_menandai_jurnalnya(client, auth_headers, bank,
                                                                  db_session):
    """Mencentang di layar bulanan dan mencocokkan baris rekening koran harus
    menghasilkan jawaban yang sama - kalau tidak, satu baris bisa terbaca
    "sudah" di satu layar dan "belum" di layar sebelahnya."""
    from models.finance import AccountingEntry, BankStatement, BankStatementLine

    st = BankStatement(account_id=bank['kas'].id, period_start=date(2026, 12, 1),
                       period_end=date(2026, 12, 31), source_filename='koran.csv')
    db_session.add(st)
    db_session.commit()
    baris = BankStatementLine(statement_id=st.id, line_date=date(2026, 12, 3),
                              description='Setoran', amount=500_000)
    db_session.add(baris)
    db_session.commit()

    r = client.post(f'/api/finance/bank-reconciliation/lines/{baris.id}/match',
                    headers=auth_headers, json={'accounting_entry_id': bank['a'].id})
    assert r.status_code == 200, r.get_json()
    assert db.session.get(AccountingEntry, bank['a'].id).reconciled is True

    r = client.post(f'/api/finance/bank-reconciliation/lines/{baris.id}/unmatch',
                    headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    assert db.session.get(AccountingEntry, bank['a'].id).reconciled is False
