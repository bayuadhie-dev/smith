"""Menghapus faktur penjualan: yang boleh dan yang harus dibatalkan.

Dilaporkan 2026-12-02: "faktur penjualan ga bisa dihapus". Memang tidak ada
tombolnya di layar, padahal endpoint-nya ada. Tapi menambah tombol hapus begitu
saja berbahaya: faktur yang jurnalnya sudah masuk buku besar kalau dihapus akan
meninggalkan baris Piutang/Hutang menggantung di GL tanpa fakturnya - endpoint
hapus tidak pernah membalik jurnal.

Aturannya sekarang: faktur yang sudah dijurnal hanya bisa DIBATALKAN (void,
jurnalnya dibalik); hapus permanen hanya untuk draf yang belum pernah dijurnal.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def akun(db_session):
    from models.finance import Account
    dibuat = []
    for kode, nama, jenis, saldo in (('1-1200', 'Piutang Uji', 'asset', 'debit'),
                                     ('4-1001', 'Penjualan Uji', 'revenue', 'credit')):
        a = Account.query.filter_by(account_code=kode).first()
        if not a:
            a = Account(account_code=kode, account_name=nama, account_type=jenis,
                        normal_balance=saldo, is_active=True)
            db_session.add(a)
            db_session.commit()
        dibuat.append(a)
    return dibuat


def _faktur(db_session, status='draft', posted=False, dibayar=0):
    from models import Customer
    from models.finance import Invoice

    c = Customer.query.filter_by(code='C-FKT').first()
    if not c:
        c = Customer(code='C-FKT', company_name='PT Faktur Uji', is_active=True)
        db_session.add(c)
        db_session.commit()
    inv = Invoice(invoice_number=f'INV-UJI-{status}-{dibayar}-{int(posted)}', invoice_type='sales',
                  invoice_date=date(2026, 12, 2), customer_id=c.id, status=status,
                  subtotal=1_000_000, total_amount=1_000_000, paid_amount=dibayar,
                  balance_due=1_000_000 - dibayar)
    if posted:
        from utils.timezone import get_local_now
        inv.posted_at = get_local_now()
    db_session.add(inv)
    db_session.commit()
    return inv


def test_faktur_draf_belum_dijurnal_boleh_dihapus(client, auth_headers, db_session):
    from models.finance import Invoice

    inv = _faktur(db_session)

    r = client.delete(f'/api/finance/invoices/{inv.id}', headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    assert db_session.get(Invoice, inv.id) is None


def test_faktur_yang_sudah_dijurnal_ditolak_dan_disuruh_membatalkan(client, auth_headers,
                                                                    db_session, akun):
    """Inti perlindungannya: hapus akan meninggalkan GL menggantung."""
    from models.finance import AccountingEntry, Invoice

    inv = _faktur(db_session, status='sent')
    piutang, penjualan = akun
    for i, (ak, d, k) in enumerate(((piutang, 1_000_000, 0), (penjualan, 0, 1_000_000)), 1):
        db_session.add(AccountingEntry(
            entry_number=f'JU-FKT-{inv.id}-{i:02d}', entry_date=date(2026, 12, 2),
            entry_type='journal', account_id=ak.id, account_code=ak.account_code,
            account_name=ak.account_name, debit_amount=d, credit_amount=k,
            status='posted', description='Uji', reference_type='sales_invoice',
            reference_id=inv.id))
    db_session.commit()

    r = client.delete(f'/api/finance/invoices/{inv.id}', headers=auth_headers)

    assert r.status_code == 400
    pesan = r.get_json()['error']
    assert 'buku besar' in pesan and 'Batalkan' in pesan
    assert r.get_json().get('gunakan') == 'void'
    assert db_session.get(Invoice, inv.id) is not None


def test_faktur_bertanda_posted_juga_ditolak(client, auth_headers, db_session):
    """Penjaga kedua: walau barisnya belum ketemu, posted_at sudah cukup."""
    inv = _faktur(db_session, status='sent', posted=True)

    r = client.delete(f'/api/finance/invoices/{inv.id}', headers=auth_headers)

    assert r.status_code == 400
    assert 'Batalkan' in r.get_json()['error']


def test_faktur_yang_sudah_dibayar_tetap_ditolak(client, auth_headers, db_session):
    inv = _faktur(db_session, status='partial', dibayar=400_000)

    r = client.delete(f'/api/finance/invoices/{inv.id}', headers=auth_headers)

    assert r.status_code == 400
    assert 'pembayaran' in r.get_json()['error'].lower()
