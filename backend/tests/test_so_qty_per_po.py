"""Beberapa PO pelanggan dalam satu SO: qty dirinci per PO, bukan digabung.

Masukan Pak Hizkia 2026-12-02 (MBF = Mahakam Beta Farma = Octenic):
"Multiple PO mbf minta di list ke bawah qty nya per PO" ... "td kan 200rb 1
baris tapi di kanan atas di list nomor² PO nya".

Sebelumnya impor menjumlahkan qty lintas PO kalau produk+harga+diskonnya sama,
jadi tiga PO jadi SATU baris dan nomor-nomor PO-nya cuma diringkas di pojok
kanan atas cetakan. Sekarang satu baris per (PO, barang), barisnya membawa
nomor PO-nya sendiri, dan cetakannya diurut per PO.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def produk_dua(db_session):
    from models.product import Product

    a = Product(code='FG-PO-A', name='OCTENIC A', material_type='finished_goods',
                primary_uom='PCK', is_active=True)
    b = Product(code='FG-PO-B', name='OCTENIC B', material_type='finished_goods',
                primary_uom='PCK', is_active=True)
    db_session.add_all([a, b])
    db_session.commit()
    return a, b


def _impor(client, headers, customer_id, produk, pos, items):
    return client.post('/api/sales/orders/import-po/create', headers=headers, json={
        'customer_id': customer_id,
        'pos': pos,
        'po_date': pos[0]['po_date'],
        'required_date': pos[0].get('required_date'),
        'items': items,
    })


def test_tiga_po_jadi_tiga_baris_bukan_satu(client, auth_headers, db_session, test_customer,
                                            produk_dua):
    """Inti permintaannya: 200rb dari tiga PO tidak boleh jadi satu baris."""
    from models.sales import SalesOrder, SalesOrderItem

    a, _ = produk_dua
    pos = [{'po_number': f'PO-MBF-{n}', 'po_date': '2026-12-01', 'required_date': '2026-12-20'}
           for n in (1, 2, 3)]
    r = _impor(client, auth_headers, test_customer.id, a, pos, [
        {'product_id': a.id, 'quantity': 80000, 'unit_price': 5000, 'uom': 'PCK',
         'customer_po_number': 'PO-MBF-1'},
        {'product_id': a.id, 'quantity': 70000, 'unit_price': 5000, 'uom': 'PCK',
         'customer_po_number': 'PO-MBF-2'},
        {'product_id': a.id, 'quantity': 50000, 'unit_price': 5000, 'uom': 'PCK',
         'customer_po_number': 'PO-MBF-3'},
    ])

    assert r.status_code == 201, r.get_json()
    so = db.session.get(SalesOrder, r.get_json()['order_id'])
    baris = SalesOrderItem.query.filter_by(order_id=so.id).order_by(
        SalesOrderItem.line_number).all()

    assert len(baris) == 3, 'qty dari tiga PO tidak boleh dijumlahkan jadi satu baris'
    assert [float(b.quantity) for b in baris] == [80000, 70000, 50000]
    assert [b.customer_po_number for b in baris] == ['PO-MBF-1', 'PO-MBF-2', 'PO-MBF-3']
    assert sum(float(b.quantity) for b in baris) == 200000


def test_detail_so_memberi_rekap_qty_per_po(client, auth_headers, db_session, test_customer,
                                            produk_dua):
    a, b = produk_dua
    pos = [{'po_number': 'PO-MBF-9', 'po_date': '2026-12-01', 'required_date': '2026-12-20'},
           {'po_number': 'PO-MBF-8', 'po_date': '2026-12-02', 'required_date': '2026-12-22'}]
    r = _impor(client, auth_headers, test_customer.id, a, pos, [
        {'product_id': a.id, 'quantity': 100, 'unit_price': 1000, 'uom': 'PCK',
         'customer_po_number': 'PO-MBF-9'},
        {'product_id': b.id, 'quantity': 40, 'unit_price': 2000, 'uom': 'PCK',
         'customer_po_number': 'PO-MBF-9'},
        {'product_id': a.id, 'quantity': 60, 'unit_price': 1000, 'uom': 'PCK',
         'customer_po_number': 'PO-MBF-8'},
    ])
    assert r.status_code == 201, r.get_json()
    oid = r.get_json()['order_id']

    d = client.get(f'/api/sales/orders/{oid}', headers=auth_headers).get_json()

    rekap = d['qty_per_po']
    assert [x['po_number'] for x in rekap] == ['PO-MBF-8', 'PO-MBF-9']   # urut nomor
    assert [x['qty'] for x in rekap] == [60.0, 140.0]
    assert [x['jumlah_baris'] for x in rekap] == [1, 2]
    assert rekap[1]['required_date'] == '2026-12-20'
    # Tiap baris juga membawa nomor PO-nya sendiri.
    assert {i['customer_po_number'] for i in d['items']} == {'PO-MBF-8', 'PO-MBF-9'}


def test_satu_po_saja_nomornya_tetap_terisi(client, auth_headers, db_session, test_customer,
                                            produk_dua):
    """Impor satu PO tidak perlu menyebut nomor per baris - diisikan sendiri."""
    from models.sales import SalesOrderItem

    a, _ = produk_dua
    r = _impor(client, auth_headers, test_customer.id, a,
               [{'po_number': 'PO-MBF-TUNGGAL', 'po_date': '2026-12-01'}],
               [{'product_id': a.id, 'quantity': 10, 'unit_price': 100, 'uom': 'PCK'}])

    assert r.status_code == 201, r.get_json()
    baris = SalesOrderItem.query.filter_by(order_id=r.get_json()['order_id']).all()
    assert [b.customer_po_number for b in baris] == ['PO-MBF-TUNGGAL']


def test_cetakan_mengurut_baris_per_po_dan_mencantumkan_nomornya(client, auth_headers,
                                                                 db_session, test_customer,
                                                                 produk_dua):
    """Nomor PO dicetak di baris pertama tiap kelompok, bukan diulang-ulang."""
    from models.sales import SalesOrder
    from utils.document_generator import build_so_document_data

    a, b = produk_dua
    pos = [{'po_number': 'PO-MBF-B', 'po_date': '2026-12-01'},
           {'po_number': 'PO-MBF-A', 'po_date': '2026-12-01'}]
    r = _impor(client, auth_headers, test_customer.id, a, pos, [
        {'product_id': a.id, 'quantity': 10, 'unit_price': 100, 'uom': 'PCK',
         'customer_po_number': 'PO-MBF-B'},
        {'product_id': a.id, 'quantity': 20, 'unit_price': 100, 'uom': 'PCK',
         'customer_po_number': 'PO-MBF-A'},
        {'product_id': b.id, 'quantity': 30, 'unit_price': 100, 'uom': 'PCK',
         'customer_po_number': 'PO-MBF-A'},
    ])
    assert r.status_code == 201, r.get_json()
    so = db.session.get(SalesOrder, r.get_json()['order_id'])

    data = build_so_document_data(so, dengan_harga=True)
    baris = data['line_items']

    assert [x['quantity'] for x in baris] == [20, 30, 10]      # PO-MBF-A dulu
    assert [x['po_number'] for x in baris] == ['PO-MBF-A', '', 'PO-MBF-B']
    # Ringkasan di pojok kanan atas tetap ada - Pak H tidak minta itu dibuang.
    assert data['customer_po_number'] == 'PO-MBF-A, PO-MBF-B'


def test_cetakan_produksi_juga_dirinci_per_po_tanpa_harga(client, auth_headers, db_session,
                                                          test_customer, produk_dua):
    from models.sales import SalesOrder
    from utils.document_generator import build_so_document_data

    a, _ = produk_dua
    pos = [{'po_number': 'PO-MBF-P1', 'po_date': '2026-12-01'},
           {'po_number': 'PO-MBF-P2', 'po_date': '2026-12-01'}]
    r = _impor(client, auth_headers, test_customer.id, a, pos, [
        {'product_id': a.id, 'quantity': 10, 'unit_price': 999, 'uom': 'PCK',
         'customer_po_number': 'PO-MBF-P1'},
        {'product_id': a.id, 'quantity': 20, 'unit_price': 999, 'uom': 'PCK',
         'customer_po_number': 'PO-MBF-P2'},
    ])
    assert r.status_code == 201, r.get_json()
    so = db.session.get(SalesOrder, r.get_json()['order_id'])

    data = build_so_document_data(so, dengan_harga=False)

    assert [x['po_number'] for x in data['line_items']] == ['PO-MBF-P1', 'PO-MBF-P2']
    assert all('unit_price_text' not in x and 'subtotal_text' not in x
               for x in data['line_items'])
    assert 'total_text' not in data


def test_baris_tanpa_nomor_po_ditaruh_paling_akhir_bukan_dibagi_rata(db_session, test_customer,
                                                                     produk_dua):
    """Baris yang asal PO-nya tidak diketahui tidak boleh ditempelkan ke PO mana
    pun - itu akan jadi angka karangan."""
    from models.sales import SalesOrder, SalesOrderItem
    from utils.document_generator import build_so_document_data

    a, _ = produk_dua
    o = SalesOrder(order_number='SO-PO-X', customer_id=test_customer.id, order_date=date.today(),
                   status='draft', total_amount=0)
    db_session.add(o)
    db_session.commit()
    db_session.add_all([
        SalesOrderItem(order_id=o.id, line_number=1, product_id=a.id, quantity=5, uom='PCK',
                       unit_price=0, total_price=0, customer_po_number=None),
        SalesOrderItem(order_id=o.id, line_number=2, product_id=a.id, quantity=7, uom='PCK',
                       unit_price=0, total_price=0, customer_po_number='PO-ADA'),
    ])
    db_session.commit()

    baris = build_so_document_data(o, dengan_harga=False)['line_items']
    assert [x['quantity'] for x in baris] == [7, 5]
    assert [x['po_number'] for x in baris] == ['PO-ADA', '']


def test_mengedit_so_tidak_menghapus_rincian_per_po(client, auth_headers, db_session,
                                                    test_customer, produk_dua):
    """Jalur edit menghapus lalu membuat ulang seluruh barisnya - nomor PO
    harus ikut terbawa, kalau tidak satu kali edit menghapus rinciannya."""
    from models.sales import SalesOrderItem

    a, _ = produk_dua
    pos = [{'po_number': 'PO-EDIT-1', 'po_date': '2026-12-01'},
           {'po_number': 'PO-EDIT-2', 'po_date': '2026-12-01'}]
    r = _impor(client, auth_headers, test_customer.id, a, pos, [
        {'product_id': a.id, 'quantity': 10, 'unit_price': 100, 'uom': 'PCK',
         'customer_po_number': 'PO-EDIT-1'},
        {'product_id': a.id, 'quantity': 20, 'unit_price': 100, 'uom': 'PCK',
         'customer_po_number': 'PO-EDIT-2'},
    ])
    oid = r.get_json()['order_id']
    semula = client.get(f'/api/sales/orders/{oid}', headers=auth_headers).get_json()

    r = client.put(f'/api/sales/orders/{oid}', headers=auth_headers, json={
        'items': [{k: i[k] for k in ('product_id', 'quantity', 'uom', 'unit_price',
                                     'customer_po_number')} for i in semula['items']],
    })
    assert r.status_code == 200, r.get_json()

    baris = SalesOrderItem.query.filter_by(order_id=oid).order_by(
        SalesOrderItem.line_number).all()
    assert [b.customer_po_number for b in baris] == ['PO-EDIT-1', 'PO-EDIT-2']
