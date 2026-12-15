"""Beberapa PO pelanggan dalam satu SO: qty jadi SATU baris, rincian per PO
jadi keterangan (2026-12-15, "keterangan dipisah namun jumlahnya jadi satu").

Menggantikan bentuk 2 Des (satu baris per PO). Server tetap menerima bentuk
lama; penggabungan dilakukan layar impor dan rinciannya dikirim di
`po_rincian`.
"""
import pytest

from models import db


@pytest.fixture
def produk(db_session):
    from models.product import Product

    p = Product(code='FG-GAB-A', name='OCTENIC GAB', material_type='finished_goods',
                primary_uom='PCK', is_active=True)
    db_session.add(p)
    db_session.commit()
    return p


POS = [{'po_number': f'PO-GAB-{n}', 'po_date': '2026-12-01', 'required_date': '2026-12-20'}
       for n in (1, 2, 3)]
RINCIAN = [{'po_number': 'PO-GAB-1', 'qty': 80000}, {'po_number': 'PO-GAB-2', 'qty': 70000},
           {'po_number': 'PO-GAB-3', 'qty': 50000}]


def _impor(client, headers, cid, items):
    return client.post('/api/sales/orders/import-po/create', headers=headers, json={
        'customer_id': cid, 'pos': POS, 'po_date': '2026-12-01', 'items': items})


def _baris(p, qty=200000, rincian=RINCIAN):
    return {'product_id': p.id, 'quantity': qty, 'unit_price': 5000, 'uom': 'PCK',
            'customer_po_number': '', 'po_rincian': rincian}


def test_tiga_po_jadi_satu_baris_dengan_rincian(client, auth_headers, db_session,
                                                test_customer, produk):
    from models.sales import SalesOrderItem

    r = _impor(client, auth_headers, test_customer.id, [_baris(produk)])
    assert r.status_code == 201, r.get_json()
    oid = r.get_json()['order_id']

    baris = SalesOrderItem.query.filter_by(order_id=oid).all()
    assert len(baris) == 1
    assert float(baris[0].quantity) == 200000
    assert baris[0].customer_po_number is None
    assert [x['po_number'] for x in baris[0].po_rincian] == ['PO-GAB-1', 'PO-GAB-2', 'PO-GAB-3']

    d = client.get(f'/api/sales/orders/{oid}', headers=auth_headers).get_json()
    assert d['items'][0]['po_rincian'][1] == {'po_number': 'PO-GAB-2', 'qty': 70000}
    # Rekap per PO tetap benar walau barisnya cuma satu.
    assert [(x['po_number'], x['qty']) for x in d['qty_per_po']] == [
        ('PO-GAB-1', 80000.0), ('PO-GAB-2', 70000.0), ('PO-GAB-3', 50000.0)]


def test_cetakan_mencantumkan_rincian_sebagai_keterangan(client, auth_headers, db_session,
                                                         test_customer, produk):
    from models.sales import SalesOrder
    from utils.document_generator import build_so_document_data

    r = _impor(client, auth_headers, test_customer.id, [_baris(produk)])
    so = db.session.get(SalesOrder, r.get_json()['order_id'])

    for dengan_harga in (True, False):
        b = build_so_document_data(so, dengan_harga=dengan_harga)['line_items']
        assert len(b) == 1 and b[0]['quantity'] == 200000
        assert b[0]['po_number'] == '3 PO'
        assert 'PO PO-GAB-1: 80.000 PCK' in b[0]['item_name']
        assert 'PO PO-GAB-3: 50.000 PCK' in b[0]['item_name']


def test_rincian_yang_tidak_cocok_dengan_qty_dibuang(client, auth_headers, db_session,
                                                     test_customer, produk):
    """Rincian yang jumlahnya beda dari qty baris = angka yang tidak benar."""
    from models.sales import SalesOrderItem

    r = _impor(client, auth_headers, test_customer.id, [_baris(produk, qty=190000)])
    assert r.status_code == 201, r.get_json()
    b = SalesOrderItem.query.filter_by(order_id=r.get_json()['order_id']).one()
    assert b.po_rincian is None and b.customer_po_number is None


def test_edit_so_membawa_rincian_dan_membuangnya_kalau_qty_diubah(client, auth_headers,
                                                                  db_session, test_customer,
                                                                  produk):
    from models.sales import SalesOrderItem

    oid = _impor(client, auth_headers, test_customer.id, [_baris(produk)]).get_json()['order_id']
    semula = client.get(f'/api/sales/orders/{oid}', headers=auth_headers).get_json()['items']
    kirim = [{k: i[k] for k in ('product_id', 'quantity', 'uom', 'unit_price',
                                'customer_po_number', 'po_rincian')} for i in semula]

    r = client.put(f'/api/sales/orders/{oid}', headers=auth_headers, json={'items': kirim})
    assert r.status_code == 200, r.get_json()
    b = SalesOrderItem.query.filter_by(order_id=oid).one()
    assert len(b.po_rincian) == 3

    kirim[0]['quantity'] = 210000
    r = client.put(f'/api/sales/orders/{oid}', headers=auth_headers, json={'items': kirim})
    assert r.status_code == 200, r.get_json()
    db.session.expire_all()
    assert SalesOrderItem.query.filter_by(order_id=oid).one().po_rincian is None


def test_rincian_satu_po_jadi_nomor_po_biasa(client, auth_headers, db_session, test_customer,
                                             produk):
    from models.sales import SalesOrderItem

    r = _impor(client, auth_headers, test_customer.id,
               [_baris(produk, qty=80000, rincian=[{'po_number': 'PO-GAB-1', 'qty': 80000}])])
    b = SalesOrderItem.query.filter_by(order_id=r.get_json()['order_id']).one()
    assert b.customer_po_number == 'PO-GAB-1' and b.po_rincian is None


def _impor_tanggal(client, headers, cid, p, tanggal):
    pos = [{'po_number': f'PO-TGL-{n}', 'po_date': '2026-12-01', 'required_date': t}
           for n, t in enumerate(tanggal, 1)]
    rincian = [{'po_number': po['po_number'], 'qty': 10} for po in pos]
    return client.post('/api/sales/orders/import-po/create', headers=headers, json={
        'customer_id': cid, 'pos': pos, 'po_date': '2026-12-01',
        'items': [_baris(p, qty=10 * len(pos), rincian=rincian)]})


def test_tanggal_kirim_berselisih_30_hari_masih_boleh_digabung(client, auth_headers, db_session,
                                                               test_customer, produk):
    r = _impor_tanggal(client, auth_headers, test_customer.id, produk,
                       ['2026-12-20', '2027-01-05', '2027-01-19'])
    assert r.status_code == 201, r.get_json()


def test_tanggal_kirim_lebih_dari_30_hari_ditolak(client, auth_headers, db_session,
                                                  test_customer, produk):
    from models.sales import SalesOrder

    sebelum = SalesOrder.query.count()
    r = _impor_tanggal(client, auth_headers, test_customer.id, produk,
                       ['2026-12-20', '2027-01-20'])
    assert r.status_code == 400
    assert '31 hari' in r.get_json()['error']
    assert SalesOrder.query.count() == sebelum
