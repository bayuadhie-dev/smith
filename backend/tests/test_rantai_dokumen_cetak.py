"""One order printed from quotation to exit permit, by the accounts that do it in real life."""
import os
from datetime import date

import pytest

from tests.test_invoice_dp_penjualan import siap, so  # noqa: F401
from tests.test_izin_master_barang import _login, _user_peran

SALES = ['documents.create', 'documents.view', 'invoices.create', 'invoices.view', 'sales.view', 'harga.lihat']
GUDANG = ['documents.view', 'shipping.create', 'shipping.view']


@pytest.fixture
def pesanan(db_session, siap, so, test_user):  # noqa: F811
    from models.product import ProductPackaging
    from models.sales import Quotation, QuotationItem
    from models.shipping import ShippingItem, ShippingOrder
    p = so.items[0].product
    db_session.add(ProductPackaging(product_id=p.id, packs_per_karton=750))
    so.customer_po_number, so.status, so.payment_terms = 'PO-UJI-77', 'confirmed', 'DP 50%, lunas sebelum kirim'
    q = Quotation(quote_number='QUO-T-1', customer_id=so.customer_id, quote_date=date.today(), status='sent')
    db_session.add(q)
    db_session.flush()
    db_session.add(QuotationItem(quotation_id=q.id, line_number=1, product_id=p.id, description=p.name, quantity=900000,
                                 uom='PCS', unit_price=290, total_price=261000000))
    sj = ShippingOrder(shipping_number='SHP-202612-00077', sales_order_id=so.id, customer_id=so.customer_id,
                       shipping_date=date.today(), driver_name='Budi', vehicle_number='B 1 XY', shipping_address='Jl. Kirim 1')
    db_session.add(sj)
    db_session.flush()
    db_session.add_all([ShippingItem(shipping_id=sj.id, product_id=p.id, quantity=n, uom='PCS', batch_number=b)
                        for n, b in ((600000, 'BT-A'), (300000, 'BT-B'))])
    db_session.commit()
    return {'q': q, 'so': so, 'sj': sj}


def _cetak(client, h, url, **isi):
    from flask import g
    from models import db
    from models.document_management import Document
    g.pop('_harga_user', None)
    r = client.post(f'/api/documents/{url}', headers=h, json=isi)
    assert r.status_code == 201, (url, r.get_json())
    d = db.session.get(Document, r.get_json()['document_id'])
    pdf = client.get(f'/api/documents/{d.id}/pdf', headers=h)
    assert pdf.status_code == 200 and pdf.data[:4] == b'%PDF', url
    tujuan = os.environ.get('SIMPAN_CETAKAN')
    if tujuan:
        n = len(os.listdir(tujuan)) + 1
        with open(os.path.join(tujuan, f'{n:02d}-{d.document_type}.pdf'), 'wb') as f:
            f.write(pdf.data)
    return d


def test_satu_pesanan_dari_penawaran_sampai_izin_keluar(client, app, auth_headers, db_session, pesanan):
    _user_peran(app, db_session, 'salesuji', SALES)
    _user_peran(app, db_session, 'gudanguji', GUDANG)
    sales, gudang = _login(client, 'salesuji'), _login(client, 'gudanguji')
    q, so, sj = pesanan['q'], pesanan['so'], pesanan['sj']  # noqa: F811

    awal = [_cetak(client, sales, f'generate-from-quotation/{q.id}'),
            _cetak(client, sales, f'generate-sales-order/{so.id}'),
            _cetak(client, sales, f'generate-proforma/{so.id}', percent=50),
            _cetak(client, sales, f'generate-kwitansi-from-proforma/{so.id}')]
    dp = client.post('/api/finance/down-payment-invoices', headers=sales,
                     json={'invoice_date': date.today().isoformat(), 'sales_order_id': so.id, 'customer_id': so.customer_id,
                           'percent': 50, 'amount': 130500000, 'tax_percent': 11})
    assert dp.status_code == 201, dp.get_json()
    dp_id = dp.get_json()['invoice_id']
    faktur = client.post('/api/finance/invoices', headers=sales, json={
        'invoice_type': 'sales', 'customer_id': so.customer_id, 'invoice_date': date.today().isoformat(), 'sales_order_id': so.id,
        'items': [{'description': 'HYGIENE DP', 'quantity': 900000, 'unit_price': 290, 'product_id': so.items[0].product_id}],
        'down_payments': [{'dp_invoice_id': dp_id, 'amount': 130500000}]})
    assert faktur.status_code == 201, faktur.get_json()
    for i in (dp_id, faktur.get_json()['invoice_id']):
        awal += [_cetak(client, sales, f'generate-from-invoice/{i}'), _cetak(client, sales, f'generate-kwitansi-from-invoice/{i}')]
    r = client.post(f'/api/shipping/orders/{sj.id}/cetak', headers=gudang, json={'kertas': 'a4'})
    assert r.status_code == 200 and r.data[:4] == b'%PDF'
    from models.document_management import Document
    keluar = [Document.query.filter_by(document_type='surat_jalan', reference_id=sj.id).one()]
    keluar += [_cetak(client, gudang, f'{u}/{sj.id}') for u in
              ('generate-packing-list', 'generate-exit-permit')]

    for d in awal + keluar:
        assert 'PT Uji Uang Muka' in d.html_content, d.document_type
    # The three papers of the delivery name the same delivery note, order number and quantity.
    for d in keluar:
        assert 'SHP-202612-00077' in d.html_content and 'PO-UJI-77' in d.html_content, d.document_type
        assert 'Rp' not in d.html_content and '290' not in d.html_content, d.document_type
        assert d.document_data['total_karton'] == '1.200', d.document_type
        for teks in ('Inventory', 'Checker'):
            assert teks in d.html_content, (d.document_type, teks)
    for teks in ('Ekspedisi', 'Pembeli'):
        assert teks in keluar[0].html_content
    assert [d.document_number for d in keluar[1:]] == ['PL-202612-00077', 'SIK-202612-00077']


def test_packing_list_satu_baris_per_batch(client, auth_headers, pesanan):
    d = _cetak(client, auth_headers, f"generate-packing-list/{pesanan['sj'].id}")
    assert [(b['batch'], b['quantity'], b['karton']) for b in d.document_data['batches']] == [('BT-A', 600000, '800'), ('BT-B', 300000, '400')]
    assert 'BT-A' in d.html_content and 'BT-B' in d.html_content


def test_packing_list_surat_jalan_batal_ditolak(client, auth_headers, db_session, pesanan):
    pesanan['sj'].status = 'cancelled'
    db_session.commit()
    r = client.post(f"/api/documents/generate-packing-list/{pesanan['sj'].id}", headers=auth_headers)
    assert r.status_code == 400 and 'Packing List' in r.get_json()['error']
