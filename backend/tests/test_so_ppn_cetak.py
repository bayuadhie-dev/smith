"""PPN di SO: baris = DPP, PPN muncul sendiri di total (Finance, 2026-12-15).

Sebelumnya kolom Jumlah sudah termasuk PPN sedangkan baris PPN tertulis Rp 0.
"""
import pytest

from models import db


@pytest.fixture
def so(client, auth_headers, db_session, test_customer):
    from models.product import Product
    from models.sales import SalesOrder

    p = Product(code='FG-PPN-A', name='HYGIENE PPN', material_type='finished_goods',
                primary_uom='PCS', is_active=True)
    test_customer.credit_limit = 10**12
    db_session.add(p)
    db_session.commit()

    def buat(**lain):
        isi = {'customer_id': test_customer.id, 'order_date': '2026-12-14', 'required_date': '2026-12-30',
               'items': [{'product_id': p.id, 'quantity': 900000, 'unit_price': 290, 'uom': 'PCS',
                          'tax_percent': 11, 'discount_percent': lain.pop('diskon', 0)}], **lain}
        r = client.post('/api/sales/orders', headers=auth_headers, json=isi)
        assert r.status_code == 201, r.get_json()
        return SalesOrder.query.order_by(SalesOrder.id.desc()).first()
    return buat


def test_cetakan_baris_dpp_dan_ppn_di_total(so):
    from utils.document_generator import build_so_document_data
    d = build_so_document_data(so())
    assert d['line_items'][0]['subtotal_text'] == 'Rp 261.000.000'
    assert d['subtotal_text'] == 'Rp 261.000.000'
    assert (d['tax_label'], d['tax_text']) == ('PPN 11%', 'Rp 28.710.000')
    assert d['total_text'] == 'Rp 289.710.000'


def test_so_lama_yang_kepalanya_nol_tetap_benar(client, auth_headers, so):
    from utils.document_generator import build_so_document_data
    o = so()
    o.tax_amount = 0
    db.session.commit()
    assert build_so_document_data(o)['tax_text'] == 'Rp 28.710.000'
    d = client.get(f'/api/sales/orders/{o.id}', headers=auth_headers).get_json()
    assert d['tax_amount'] == 28710000
    assert d['items'][0]['dpp'] == 261000000


def test_kepala_terisi_dan_angkanya_bertaut_dengan_diskon_dan_ongkir(so):
    from utils.document_generator import build_so_document_data
    o = so(diskon=10, shipping_cost=1000000, shipping_ppn_code='Y')
    sub, disk, ppn = float(o.subtotal), float(o.discount_amount), float(o.tax_amount)
    assert disk == 26100000
    assert ppn == pytest.approx(234900000 * .11 + 110000)
    assert sub - disk + 1000000 + ppn == pytest.approx(float(o.total_amount))
    d = build_so_document_data(o)
    assert d['subtotal_text'] == 'Rp 262.000.000'
    assert d['line_items'][-1]['item_name'] == 'Ongkos kirim'


def test_cetakan_produksi_tetap_tanpa_rupiah(so):
    from utils.document_generator import build_so_document_data
    d = build_so_document_data(so(shipping_cost=1000000), dengan_harga=False)
    assert 'Rp' not in str(d['line_items']) and 'tax_text' not in d and len(d['line_items']) == 1
