"""Printed invoice and Surat Jalan show the carton count next to the sales unit."""
from datetime import date
from types import SimpleNamespace as NS

import pytest

from utils.karton import hitung_karton, teks_karton, total_karton


def _p(isi, uom='ROL'):
    return NS(primary_uom=uom, packaging=NS(packs_per_karton=isi) if isi is not None else None)


@pytest.mark.parametrize('isi, stok, qty, uom, teks', [
    (9, 'ROL', 630, 'ROL', '70'), (9, 'ROL', 450, 'Roll', '50'), (9, 'ROL', 455, 'ROL', '50 + 5 ROL'),
    (9, 'ROL', 5, 'ROL', '5 ROL'), (39, 'PCK', 50000, 'PACKAG', '1.282 + 2 PACKAG'), (750, 'PCS', 900000, 'PCS', '1.200'),
    (9, 'ROL', 12, 'CTN', '12'), (9, 'ROL', 100, 'KG', '-'), (None, 'ROL', 10, 'ROL', '-'), (0, 'ROL', 10, 'ROL', '-'),
])
def test_carton_text(isi, stok, qty, uom, teks):
    assert teks_karton(hitung_karton(_p(isi, stok), qty, uom), uom) == teks


def test_total_is_not_guessed_when_a_line_is_unknown():
    a, b = hitung_karton(_p(9), 630, 'ROL'), hitung_karton(_p(9), 455, 'ROL')
    assert total_karton([(a, 'ROL'), (b, 'ROL')]) == '120 + 5 ROL'
    assert total_karton([(a, 'ROL'), (None, 'KG')]) == '-'


def test_invoice_and_surat_jalan_print(client, auth_headers, db_session, test_customer, test_product, test_user):
    from models.document_management import Document
    from models.finance import Invoice, InvoiceItem
    from models.product import ProductPackaging
    from models.sales import SalesOrder
    from models.shipping import ShippingItem, ShippingOrder
    test_product.primary_uom = 'ROL'
    db_session.add(ProductPackaging(product_id=test_product.id, packs_per_karton=9))
    so = SalesOrder(order_number='SO-KRT', customer_id=test_customer.id, order_date=date.today(), status='confirmed',
                    subtotal=0, total_amount=0, created_by=test_user.id)
    inv = Invoice(invoice_number='INV-KRT', invoice_type='sales', invoice_date=date.today(), customer_id=test_customer.id,
                  subtotal=630000, tax_amount=0, total_amount=630000, status='draft', created_by=test_user.id)
    db_session.add_all([so, inv]); db_session.commit()
    sj = ShippingOrder(shipping_number='SHP-KRT', sales_order_id=so.id, customer_id=test_customer.id,
                       shipping_date=date.today(), status='preparing', prepared_by=test_user.id)
    db_session.add(sj); db_session.commit()
    db_session.add_all([
        InvoiceItem(invoice_id=inv.id, line_number=1, product_id=test_product.id, description='BLUE', quantity=630, uom='ROL',
                    unit_price=1000, total_amount=630000),
        # two batches of one line print as one row
        ShippingItem(shipping_id=sj.id, product_id=test_product.id, quantity=400, uom='ROL', batch_number='A'),
        ShippingItem(shipping_id=sj.id, product_id=test_product.id, quantity=230, uom='ROL', batch_number='B')])
    db_session.commit()
    for url, ref in ((f'/api/documents/generate-from-invoice/{inv.id}', ('invoice', inv.id)),
                     (f'/api/shipping/orders/{sj.id}/cetak', ('shipping_order', sj.id))):
        r = client.post(url, headers=auth_headers, json={'kertas': 'a4'})
        assert r.status_code in (200, 201), r.get_json()
        doc = Document.query.filter_by(reference_type=ref[0], reference_id=ref[1]).first()
        baris = (doc.document_data.get('line_items') or doc.document_data.get('items'))[0]
        assert (baris['karton'], baris['quantity'], baris['uom']) == ('70', 630, 'ROL')
        assert '>Karton<' in doc.html_content
        if ref[0] == 'shipping_order':
            assert doc.document_data['total_karton'] == '70' and 'TOTAL KARTON' in doc.html_content
