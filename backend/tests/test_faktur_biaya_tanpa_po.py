"""Faktur pembelian jasa/biaya TANPA PO dan tanpa GRN.

2026-12-14: "mau buat PI angkutan, tapi itemnya ga muncul". Pemasok angkutan
(PT FM Global Logistics) tidak punya PO; formulir hanya menampilkan tabel baris
kalau ada PO atau GRN, dan server menolak faktur tanpa keduanya ("Purchase
Order not found"). Sekarang boleh - asal semua barisnya baris biaya berakun.
"""
import pytest


@pytest.fixture
def biaya(db_session):
    from models.finance import GlobalAccountDefault
    from models.purchasing import Supplier
    from tests.test_finance_sync_regressions import _acc

    beban, hutang = _acc(db_session, '9-1000'), _acc(db_session, '2-1000')
    for key, acc in (('accounts_payable', hutang), ('akun_beban_id', beban), ('akun_persediaan_id', beban)):
        if not GlobalAccountDefault.query.filter_by(transaction_key=key).first():
            db_session.add(GlobalAccountDefault(transaction_key=key, account_id=acc.id))
    sup = Supplier(code='80019', company_name='PT Angkutan Uji')
    db_session.add(sup)
    db_session.commit()
    return {'beban': beban, 'hutang': hutang, 'sup': sup}


def _faktur(client, h, b, **ubah):
    body = {'supplier_id': b['sup'].id, 'supplier_invoice_number': 'INV-ANG-1', 'invoice_date': '2026-12-14',
            'items': [{'account_id': b['beban'].id, 'description': 'Ongkos angkutan Jakarta - Serang',
                       'quantity': 1, 'unit_price': 750000}]}
    body.update(ubah)
    return client.post('/api/purchasing/purchase-invoices', json=body, headers=h)


def test_faktur_angkutan_tanpa_po_tersimpan_dan_dijurnal(client, auth_headers, biaya):
    from models.finance import AccountingEntry

    r = _faktur(client, auth_headers, biaya)
    assert r.status_code == 201, r.get_json()
    inv = r.get_json()['invoice']
    from models.finance import Invoice
    assert float(Invoice.query.get(inv['id']).total_amount) == 750000

    baris = AccountingEntry.query.filter_by(reference_number=inv['invoice_number']).all()
    debit = {b.account_code: float(b.debit_amount or 0) for b in baris if float(b.debit_amount or 0)}
    kredit = {b.account_code: float(b.credit_amount or 0) for b in baris if float(b.credit_amount or 0)}
    assert debit == {'9-1000': 750000.0}
    assert kredit == {'2-1000': 750000.0}


def test_faktur_tanpa_po_wajib_pemasok(client, auth_headers, biaya):
    r = _faktur(client, auth_headers, biaya, supplier_id=None)
    assert r.status_code == 400
    assert 'pemasok' in r.get_json()['error']


def test_baris_biaya_wajib_akun_dan_keterangan(client, auth_headers, biaya):
    r = _faktur(client, auth_headers, biaya, items=[{'description': 'Ongkos', 'quantity': 1, 'unit_price': 5}])
    assert r.status_code == 400
    r = _faktur(client, auth_headers, biaya, items=[{'account_id': biaya['beban'].id, 'quantity': 1, 'unit_price': 5}])
    assert r.status_code == 400


def test_barang_persediaan_tetap_harus_lewat_po_atau_grn(client, auth_headers, biaya, test_material):
    r = _faktur(client, auth_headers, biaya, items=[{'material_id': test_material.id, 'quantity': 1,
                                                       'unit_price': 5, 'description': 'Kain'}])
    assert r.status_code == 400
    assert 'PO atau Penerimaan Barang' in r.get_json()['error']


def test_po_yang_tidak_ada_tetap_ditolak(client, auth_headers, biaya):
    r = _faktur(client, auth_headers, biaya, po_id=999999)
    assert r.status_code == 404
