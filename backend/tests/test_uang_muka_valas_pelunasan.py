"""Melunasi faktur valas dengan Uang Muka Lainnya (Pak Giwa, 2026-12-18).

Kasus nyata: faktur USD dari pemasok Tiongkok sudah dibayar di muka (saldo
awal, kurs 18.128), fakturnya dijurnal dengan kurs 17.897. Pembayaran faktur
valas dulu menolak baris potongan sama sekali. Sekarang: hutang didebit kurs
faktur, uang muka dikredit kurs saat uang mukanya dibayar (terlama dulu), dan
bedanya masuk akun Selisih Kurs. Uang muka berikutnya (11 Des) tidak ikut
terpakai dan tetap tercatat dengan kursnya sendiri.
"""
from datetime import date

from models import db
from tests.test_finance_sync_regressions import _bank, _foreign_ap


def _uang_muka(db_session, bank, nomor, tanggal, nilai, kurs, pemasok, akun):
    from models.finance import Payment, PaymentLine
    p = Payment(payment_number=nomor, payment_date=tanggal, payment_type='payment', payment_method='bank_transfer',
                amount=nilai, currency='USD', exchange_rate=kurs, bank_account_id=bank.id, status='pending')
    db_session.add(p)
    db_session.commit()
    db_session.add(PaymentLine(payment_id=p.id, account_id=akun.id, amount=nilai, description='Uang muka',
                               party_type='supplier', party_id=pemasok))
    db.session.commit()


def _akun_muka(db_session):
    from models.finance import Account
    a = Account.query.filter_by(account_code='100604-V').first()
    if not a:
        a = Account(account_code='100604-V', account_name='Uang Muka Lainnya', account_type='asset',
                    normal_balance='debit', is_active=True)
        db_session.add(a)
        db_session.commit()
    return a


def test_pelunasan_dari_uang_muka_valas_memakai_kurs_uang_muka_dan_selisih_ke_kurs(client, auth_headers, db_session):
    from models.finance import AccountingEntry, Payment
    from utils.finance_helpers import get_fx_gain_loss_account
    bank = _bank(db_session)
    muka = _akun_muka(db_session)
    _, inv = _foreign_ap(db_session, currency='USD', rate=17897, amount=1000)
    _uang_muka(db_session, bank, 'UM-LAMA', date(2026, 10, 19), 400, 18128, inv.supplier_id, muka)
    _uang_muka(db_session, bank, 'UM-LAMA-2', date(2026, 10, 30), 600, 18128, inv.supplier_id, muka)
    _uang_muka(db_session, bank, 'UM-DES', date(2026, 12, 11), 500, 18387, inv.supplier_id, muka)

    r = client.post('/api/finance/payments', headers=auth_headers, json={
        'payment_date': '2026-12-15T10:00:00', 'payment_type': 'payment', 'payment_method': 'bank_transfer',
        'bank_account_id': bank.id, 'allocations': [{'invoice_id': inv.id, 'amount': 1000}],
        'adjustments': [{'account_id': muka.id, 'amount': -1000, 'description': 'Pemakaian uang muka'}]})
    assert r.status_code == 201, r.get_json()
    pay = db_session.get(Payment, r.get_json()['payment_id'])
    e = AccountingEntry.query.filter_by(reference_type='payment', reference_id=pay.id).all()
    per_akun = {}
    for x in e:
        per_akun[x.account_id] = per_akun.get(x.account_id, 0) + float(x.debit_amount or 0) - float(x.credit_amount or 0)

    assert per_akun[muka.id] == -1000 * 18128          # dua uang muka terlama, kurs saat dibayar
    assert per_akun[get_fx_gain_loss_account().id] == 1000 * (18128 - 17897)   # rugi kurs
    assert bank.id not in per_akun                       # tidak ada uang keluar
    assert round(sum(per_akun.values()), 2) == 0
    db_session.refresh(inv)
    assert inv.status == 'paid'

    rekap = client.get('/api/finance/advances-summary', headers=auth_headers).get_json()['advances']
    g = next(a for a in rekap if a['party_id'] == inv.supplier_id and a['account_id'] == muka.id)
    assert g['outstanding'] == 500
    assert g['outstanding_idr'] == 500 * 18387           # sisa = uang muka Desember dengan kursnya
    assert [t['payment_number'] for t in g['terbuka']] == ['UM-DES']


def test_potongan_biasa_pada_faktur_valas_memakai_kurs_faktur(client, auth_headers, db_session):
    from models.finance import Account, AccountingEntry, Payment
    bank = _bank(db_session)
    biaya = Account(account_code='600002-V', account_name='Biaya Bank Uji', account_type='expense',
                    normal_balance='debit', is_active=True)
    db_session.add(biaya)
    db_session.commit()
    _, inv = _foreign_ap(db_session, currency='USD', rate=16000, amount=100)
    r = client.post('/api/finance/payments', headers=auth_headers, json={
        'payment_date': '2026-12-15T10:00:00', 'payment_type': 'payment', 'payment_method': 'bank_transfer',
        'bank_account_id': bank.id, 'allocations': [{'invoice_id': inv.id, 'amount': 100}],
        'adjustments': [{'account_id': biaya.id, 'amount': -2}]})
    assert r.status_code == 201, r.get_json()
    pay = db_session.get(Payment, r.get_json()['payment_id'])
    e = AccountingEntry.query.filter_by(reference_type='payment', reference_id=pay.id).all()
    kredit_bank = sum(float(x.credit_amount or 0) for x in e if x.account_id == bank.id)
    kredit_biaya = sum(float(x.credit_amount or 0) for x in e if x.account_id == biaya.id)
    assert kredit_bank == 98 * 16000 and kredit_biaya == 2 * 16000
    assert round(sum(float(x.debit_amount or 0) - float(x.credit_amount or 0) for x in e), 2) == 0
