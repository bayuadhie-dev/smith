"""Kurs faktur pembelian valas boleh berbeda dari kurs PO (Pak Giwa, 2026-12-18).

"klo ngga disini masukin kurs aja mas, jangan ikut ke kurs POnya tpi ikut ke
inputan KURS di PI nya. ini juga nanti jadi acuan nilai si persediaannya ga
ikut ke nilai Kurs PO." Barang impor tiba sekitar 30 hari setelah PO.

GRN menilai persediaan dengan kurs PO. Faktur menutup GR/IR dengan kurs PO
juga, selisihnya ke Persediaan, dan nilai penerimaan di buku stok ikut naik,
sehingga persediaan bernilai kurs faktur. Pembatalan mengembalikan semuanya.
"""
from datetime import date

import pytest

from tests.test_gr_ir_produk_wip import siap  # noqa: F401  (fixture)


@pytest.fixture
def rantai_usd(db_session, siap, test_material):
    from models.purchasing import PurchaseOrder, PurchaseOrderItem
    po = PurchaseOrder(po_number='PO-USD-KURS', supplier_id=siap['supplier'].id, order_date=date(2026, 10, 19),
                       status='approved', subtotal=1000, total_amount=1000, currency='USD', exchange_rate=16000)
    db_session.add(po)
    db_session.commit()
    poi = PurchaseOrderItem(po_id=po.id, line_number=1, material_id=test_material.id, quantity=10, uom='KG',
                            unit_price=100, total_price=1000, description='Bahan impor')
    db_session.add(poi)
    db_session.commit()
    return po, poi


def _terima(client, auth_headers, po, poi, siap, test_material):
    r = client.post('/api/purchasing/grn', headers=auth_headers, json={
        'po_id': po.id, 'supplier_id': po.supplier_id, 'receipt_date': '2026-12-15',
        'items': [{'po_item_id': poi.id, 'material_id': test_material.id, 'quantity_ordered': 10,
                   'quantity_received': 10, 'quantity_accepted': 10, 'uom': 'KG',
                   'location_id': siap['lokasi'].id}]})
    assert r.status_code in (200, 201), r.get_json()


def _faktur(client, auth_headers, po, poi, test_material, kurs=None, ganti=None):
    body = {'po_id': po.id, 'supplier_id': po.supplier_id, 'invoice_date': '2026-12-15',
            'items': [{'po_item_id': poi.id, 'material_id': test_material.id, 'quantity': 10, 'uom': 'KG',
                       'unit_price': 100, 'total_price': 1000}]}
    if kurs is not None:
        body['exchange_rate'] = kurs
    if ganti:
        body['replace_invoice_id'] = ganti
    return client.post('/api/purchasing/purchase-invoices', headers=auth_headers, json=body)


def _saldo(akun_id):
    from models.finance import AccountingEntry
    return round(sum(float(e.debit_amount or 0) - float(e.credit_amount or 0)
                     for e in AccountingEntry.query.filter_by(account_id=akun_id, status='posted').all()), 2)


def _nilai_stok(test_material):
    from models.wms_advanced import InventoryTransaction
    t = InventoryTransaction.query.filter_by(material_id=test_material.id, direction='in').one()
    return float(t.total_cost), float(t.unit_cost)


def test_kurs_faktur_sendiri_menilai_persediaan_dan_hutang(client, auth_headers, db_session, siap, rantai_usd, test_material):
    from models.finance import Invoice
    po, poi = rantai_usd
    _terima(client, auth_headers, po, poi, siap, test_material)
    assert _nilai_stok(test_material)[0] == 1000 * 16000

    r = _faktur(client, auth_headers, po, poi, test_material, kurs=17000)
    assert r.status_code == 201, r.get_json()
    inv = db_session.get(Invoice, r.get_json()['invoice']['id'] if 'invoice' in r.get_json() else r.get_json()['id'])
    assert float(inv.exchange_rate) == 17000

    assert _saldo(siap['grir'].id) == 0                         # GR/IR bersih
    assert _saldo(siap['persediaan'].id) == 1000 * 17000         # persediaan ikut kurs faktur
    assert _nilai_stok(test_material) == (1000 * 17000, 1700000)  # buku stok ikut
    hutang = [x for x in (_saldo(a) for a in _akun_hutang()) if x]
    assert hutang == [-1000 * 17000]

    # Ubah ke kurs lain: faktur lama dibatalkan, selisihnya dicabut, yang baru dipasang.
    r2 = _faktur(client, auth_headers, po, poi, test_material, kurs=16500, ganti=inv.id)
    assert r2.status_code == 201, r2.get_json()
    assert _saldo(siap['grir'].id) == 0
    assert _saldo(siap['persediaan'].id) == 1000 * 16500
    assert _nilai_stok(test_material)[0] == 1000 * 16500


def test_tanpa_kurs_tetap_kurs_po(client, auth_headers, db_session, siap, rantai_usd, test_material):
    po, poi = rantai_usd
    _terima(client, auth_headers, po, poi, siap, test_material)
    r = _faktur(client, auth_headers, po, poi, test_material)
    assert r.status_code == 201, r.get_json()
    assert _saldo(siap['grir'].id) == 0
    assert _saldo(siap['persediaan'].id) == 1000 * 16000
    assert _nilai_stok(test_material)[0] == 1000 * 16000


def _akun_hutang():
    from models.finance import Account
    return [a.id for a in Account.query.filter(Account.account_type == 'liability').all()]
