"""Mengubah jurnal manual yang sudah tersimpan.

Finance melaporkan 2026-11-30: menyimpan perubahan jurnal JE-202611-00011
(6 baris, diubah jadi 5) gagal dengan
"duplicate key value violates unique constraint ix_accounting_entries_entry_number".

Jurnal itu mempertahankan nomornya: baris lama dibuang, baris baru dibuat, lalu
dinomori ulang memakai nomor lama. Tes ini menjaga perpindahan nomor itu -
termasuk kasus jumlah barisnya berubah, yang paling gampang menyisakan nomor
lama lalu bertabrakan.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def akun(db_session):
    from models.finance import Account
    dibuat = []
    for kode, nama, jenis, saldo in (('100101', 'Kas Uji', 'asset', 'debit'),
                                     ('100102', 'Bank Uji', 'asset', 'debit'),
                                     ('300007', 'Modal Uji', 'equity', 'credit')):
        a = Account.query.filter_by(account_code=kode).first()
        if not a:
            a = Account(account_code=kode, account_name=nama, account_type=jenis,
                        normal_balance=saldo, is_active=True)
            db_session.add(a)
            db_session.commit()
        dibuat.append(a)
    return dibuat


def _baris(akun, pasangan):
    kas, bank, modal = akun
    peta = {'kas': kas.id, 'bank': bank.id, 'modal': modal.id}
    return [{'account_id': peta[nama], 'debit': d, 'credit': k, 'description': 'uji'}
            for nama, d, k in pasangan]


def _buat(client, auth_headers, akun, pasangan, tanggal='2026-10-31'):
    r = client.post('/api/finance/general-ledger', headers=auth_headers, json={
        'entry_date': tanggal, 'description': 'Saldo bank Oktober', 'reference_number': 'UJI-1',
        'lines': _baris(akun, pasangan),
    })
    assert r.status_code == 201, r.get_json()
    return r.get_json()['entry_number']


def test_jumlah_baris_berkurang_saat_diubah(client, auth_headers, akun):
    """Yang dilaporkan Finance: jurnal 6 baris diubah jadi 5."""
    from models.finance import AccountingEntry

    nomor = _buat(client, auth_headers, akun, [
        ('kas', 400, 0), ('modal', 0, 400),
        ('bank', 300, 0), ('modal', 0, 300),
        ('kas', 100, 0), ('modal', 0, 100),
    ])
    satu = AccountingEntry.query.filter(AccountingEntry.entry_number.like(f'{nomor}-%')).first()

    r = client.put(f'/api/finance/general-ledger/{satu.id}', headers=auth_headers, json={
        'entry_date': '2026-10-31', 'description': 'Saldo bank Oktober (revisi)',
        'reference_number': 'UJI-1',
        'lines': _baris(akun, [('kas', 500, 0), ('modal', 0, 500),
                               ('bank', 200, 0), ('modal', 0, 200)]),
    })

    assert r.status_code == 200, r.get_json()
    sisa = AccountingEntry.query.filter(AccountingEntry.entry_number.like(f'{nomor}-%')).all()
    # Nomornya tetap, barisnya tinggal 4 - tidak ada baris lama yang menggantung.
    assert len(sisa) == 4, [e.entry_number for e in sisa]
    assert sorted(e.entry_number for e in sisa) == [f'{nomor}-0{i}' for i in range(1, 5)]
    assert round(sum(float(e.debit_amount) for e in sisa), 2) == 700
    assert round(sum(float(e.credit_amount) for e in sisa), 2) == 700


def test_jumlah_baris_bertambah_saat_diubah(client, auth_headers, akun):
    from models.finance import AccountingEntry

    nomor = _buat(client, auth_headers, akun, [('kas', 100, 0), ('modal', 0, 100)])
    satu = AccountingEntry.query.filter(AccountingEntry.entry_number.like(f'{nomor}-%')).first()

    r = client.put(f'/api/finance/general-ledger/{satu.id}', headers=auth_headers, json={
        'entry_date': '2026-10-31', 'description': 'ditambah baris', 'reference_number': 'UJI-1',
        'lines': _baris(akun, [('kas', 100, 0), ('bank', 50, 0), ('modal', 0, 150)]),
    })

    assert r.status_code == 200, r.get_json()
    sisa = AccountingEntry.query.filter(AccountingEntry.entry_number.like(f'{nomor}-%')).all()
    assert len(sisa) == 3
    assert round(sum(float(e.debit_amount) for e in sisa), 2) == 150


def test_nomor_jurnal_tidak_berubah_dan_tidak_bentrok(client, auth_headers, akun):
    """Jurnal lain yang dibuat di antara keduanya tidak boleh ikut tertimpa."""
    from models.finance import AccountingEntry

    nomor = _buat(client, auth_headers, akun, [('kas', 100, 0), ('modal', 0, 100)])
    nomor_lain = _buat(client, auth_headers, akun, [('bank', 70, 0), ('modal', 0, 70)])
    satu = AccountingEntry.query.filter(AccountingEntry.entry_number.like(f'{nomor}-%')).first()

    r = client.put(f'/api/finance/general-ledger/{satu.id}', headers=auth_headers, json={
        'entry_date': '2026-10-31', 'description': 'revisi', 'reference_number': 'UJI-1',
        'lines': _baris(akun, [('kas', 120, 0), ('modal', 0, 120)]),
    })

    assert r.status_code == 200, r.get_json()
    assert r.get_json()['entry_number'] == nomor
    lain = AccountingEntry.query.filter(AccountingEntry.entry_number.like(f'{nomor_lain}-%')).all()
    assert len(lain) == 2 and round(sum(float(e.debit_amount) for e in lain), 2) == 70


def test_jurnal_yang_sudah_hilang_dijawab_kalimat_bukan_pesan_database(client, auth_headers, akun):
    """Kalau barisnya sudah tidak ada (dihapus/diubah dari tempat lain), yang
    muncul harus kalimat yang bisa ditindaklanjuti - bukan tumpahan SQL seperti
    yang dilihat Finance 2026-11-30."""
    from models.finance import AccountingEntry

    nomor = _buat(client, auth_headers, akun, [('kas', 100, 0), ('modal', 0, 100)])
    baris = AccountingEntry.query.filter(AccountingEntry.entry_number.like(f'{nomor}-%')).all()
    satu = baris[0]
    # Tiru perubahan dari tempat lain: barisnya sudah bukan jurnal manual lagi.
    for e in baris[1:]:
        db.session.delete(e)
    db.session.commit()
    satu.reference_type = 'manual_journal'
    db.session.commit()
    sisa_id = satu.id
    db.session.delete(satu)
    db.session.commit()

    r = client.put(f'/api/finance/general-ledger/{sisa_id}', headers=auth_headers, json={
        'entry_date': '2026-10-31', 'description': 'revisi', 'reference_number': 'UJI-1',
        'lines': _baris(akun, [('kas', 50, 0), ('modal', 0, 50)]),
    })

    assert r.status_code == 404
    isi = str(r.get_json()).lower()
    assert 'duplicate key' not in isi and 'psycopg2' not in isi

