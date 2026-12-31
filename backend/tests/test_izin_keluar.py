"""Surat Ijin Keluar Barang: exists as soon as its delivery note does, printed by the warehouse."""
from datetime import date

import pytest

from tests.test_izin_master_barang import _login, _user_peran


@pytest.fixture
def sj(db_session, test_customer, test_product, test_user):
    from models.sales import SalesOrder
    from models.shipping import ShippingItem, ShippingOrder
    so = SalesOrder(order_number='SO-SIK', customer_id=test_customer.id, order_date=date.today(), status='confirmed',
                    customer_po_number='PO-77', subtotal=0, total_amount=0, created_by=test_user.id)
    db_session.add(so)
    db_session.flush()
    o = ShippingOrder(shipping_number='SHP-202612-00009', sales_order_id=so.id, customer_id=test_customer.id,
                      shipping_date=date(2026, 12, 25), driver_name='Budi', vehicle_number='B 1 XY')
    db_session.add(o)
    db_session.flush()
    db_session.add_all([ShippingItem(shipping_id=o.id, product_id=test_product.id, quantity=q, uom='PCS', batch_number=b)
                        for q, b in ((30, 'B1'), (20, 'B2'))])
    db_session.commit()
    return o


def _cetak(client, h, sj):
    return client.post(f'/api/documents/generate-exit-permit/{sj.id}', headers=h)


def test_gudang_mencetak_izin_keluar_dan_surat_jalan(client, app, db_session, sj):
    from models.document_management import Document
    _user_peran(app, db_session, 'gudangsik', ['shipping.create', 'shipping.view', 'documents.view'])
    h = _login(client, 'gudangsik')
    r = _cetak(client, h, sj)
    assert r.status_code == 201, r.get_json()
    assert r.get_json()['document_number'] == 'SIK-202612-00009'
    d = db_session.get(Document, r.get_json()['document_id'])
    assert [(x['quantity'], x['uom']) for x in d.document_data['items']] == [(50, 'PCS')]
    assert 'B1' in d.document_data['items'][0]['batch_text'] and 'B2' in d.document_data['items'][0]['batch_text']
    assert (d.document_data['po_number'], d.document_data['delivery_note_number']) == ('PO-77', 'SHP-202612-00009')
    html = client.get(f'/api/documents/{d.id}/preview', headers=h).get_json()['document']['html_content']
    for teks in ('SURAT IJIN KELUAR', 'SIK-202612-00009', 'B 1 XY', 'Checker', 'Security', 'Inventory', 'Ekspedisi'):
        assert teks in html, teks
    assert 'Rp' not in html
    assert client.post(f'/api/shipping/orders/{sj.id}/cetak', headers=h, json={'kertas': 'a4'}).status_code == 200


def test_cetak_ulang_memperbarui_dokumen_yang_sama(client, auth_headers, db_session, sj):
    from models.document_management import Document
    a = _cetak(client, auth_headers, sj).get_json()
    sj.vehicle_number = 'D 99 ZZ'
    db_session.commit()
    b = _cetak(client, auth_headers, sj).get_json()
    assert a['document_id'] == b['document_id']
    assert 'D 99 ZZ' in db_session.get(Document, b['document_id']).html_content


def test_surat_jalan_batal_dan_akun_tanpa_izin_ditolak(client, app, auth_headers, db_session, sj):
    _user_peran(app, db_session, 'lihatsaja', ['shipping.view', 'documents.view'])
    assert _cetak(client, _login(client, 'lihatsaja'), sj).status_code == 403
    sj.status = 'cancelled'
    db_session.commit()
    r = _cetak(client, auth_headers, sj)
    assert r.status_code == 400 and 'dibatalkan' in r.get_json()['error']


def test_bahan_tanpa_so_tercetak_per_baris_dengan_namanya(client, auth_headers, db_session, test_customer):
    from models.document_management import Document
    from models.product import Material
    from models.shipping import ShippingItem, ShippingOrder
    m = [Material(code=f'WS-{n}', name=f'Waste {n}', material_type='raw_materials', category='waste', primary_uom=u,
                  cost_per_unit=1, is_active=True) for n, u in ((1, 'KG'), (2, 'PCS'))]
    o = ShippingOrder(shipping_number='SHP-202612-00010', customer_id=test_customer.id, shipping_date=date(2026, 12, 25))
    db_session.add_all([*m, o])
    db_session.flush()
    db_session.add_all([ShippingItem(shipping_id=o.id, material_id=x.id, quantity=5, uom=x.primary_uom) for x in m]
                       + [ShippingItem(shipping_id=o.id, description='Drum bekas', quantity=2, uom='PCS')])
    db_session.commit()
    r = _cetak(client, auth_headers, o)
    data = db_session.get(Document, r.get_json()['document_id']).document_data
    assert sorted((x['code'], x['product_name'], x['quantity']) for x in data['items']) == [
        ('', 'Drum bekas', 2), ('WS-1', 'Waste 1', 5), ('WS-2', 'Waste 2', 5)]
    assert data['total_text'] == '-'      # KG and PCS are never added up
