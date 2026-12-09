"""Cetakan PO bermata uang asing.

Finance 2026-12-09: "ini kan ada bikin PO USD tp cetakannya masih IDR, bantu
buat versi USD nya yaa". Nilainya sebenarnya sudah dicetak US$, yang bergaya
Indonesia adalah ANGKA dan bahasanya: "US$ 23.713,92" di dokumen yang dibaca
pemasok Tiongkok bisa terbaca dua puluh tiga ribu ATAU dua puluh tiga koma
sekian, dan baris terbilangnya berbahasa Indonesia.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def po_usd(db_session):
    from models.product import Product
    from models.purchasing import PurchaseOrder, PurchaseOrderItem, Supplier

    sup = Supplier(code='SUP-FX', company_name='HANGZHOU TEXTILE CO', is_active=True)
    prod = Product(code='FX-001', name='MR 80 GSM 50%R 50%P', primary_uom='KG',
                   material_type='finished_goods', is_active=True)
    db_session.add_all([sup, prod])
    db_session.commit()
    po = PurchaseOrder(po_number='26-12-FX-001', supplier_id=sup.id, order_date=date.today(),
                       status='draft', currency='USD', exchange_rate=1,
                       manual_exchange_rate=18404, is_taxable=False,
                       subtotal=23713.92, tax_amount=0, total_amount=23713.92, created_by=1)
    db_session.add(po)
    db_session.commit()
    db_session.add(PurchaseOrderItem(po_id=po.id, line_number=1, product_id=prod.id, description='MR 80 GSM',
                                     quantity=2212, unit_price=2.48, uom='KG',
                                     total_price=5485.76))
    db_session.commit()
    return po


def _data(po):
    from utils.document_generator import build_po_document_data
    return build_po_document_data(po)


def test_angka_pakai_gaya_internasional(po_usd):
    d = _data(po_usd)
    assert d['subtotal_text'] == 'US$ 23,713.92', d['subtotal_text']
    assert d['total_text'] == 'US$ 23,713.92'
    assert d['line_items'][0]['unit_price_text'] == 'US$ 2.48'
    assert d['line_items'][0]['subtotal_text'] == 'US$ 5,485.76'


def test_terbilang_bahasa_inggris_beserta_sennya(po_usd, db_session):
    po_usd.total_amount = 26322.45
    db_session.commit()
    d = _data(po_usd)
    assert d['terbilang'].startswith('Twenty-six thousand three hundred twenty-two')
    assert 'and forty-five/100' in d['terbilang']
    assert d['terbilang'].endswith('US Dollars')


def test_label_dan_catatan_bahasa_inggris(po_usd):
    d = _data(po_usd)
    assert d['tax_label'] == 'VAT'
    assert d['tax_note'].startswith('No tax')
    assert 'Equivalent to Rp' in d['tax_note'], 'nilai setara rupiah tetap gaya Indonesia'
    assert d['hdr_extra'].startswith('Currency: USD')
    assert 'Rate 1 USD = Rp 18.404,00' in d['hdr_extra']


def test_po_rupiah_tidak_ikut_berubah(db_session):
    """Perilaku lama harus tetap: titik ribuan, koma desimal, terbilang Indonesia."""
    from models.purchasing import PurchaseOrder, Supplier

    sup = Supplier(code='SUP-IDR', company_name='Pemasok Lokal', is_active=True)
    db_session.add(sup)
    db_session.commit()
    po = PurchaseOrder(po_number='26-12-IDR-001', supplier_id=sup.id, order_date=date.today(),
                       status='draft', currency='IDR', exchange_rate=1, is_taxable=False,
                       subtotal=1500000, tax_amount=0, total_amount=1500000, created_by=1)
    db_session.add(po)
    db_session.commit()
    d = _data(po)
    assert d['total_text'] == 'Rp 1.500.000'
    assert d['tax_label'] == 'PPN' and d['tax_note'] == 'Tanpa pajak'
    assert d['terbilang'].endswith('rupiah')


def test_template_asing_berlabel_inggris():
    from utils.default_templates import build_po, build_po_fx

    def kolom(objs):
        for o in objs:
            if o.get('elementType') == 'repeating_table':
                return [c.get('label') for c in o.get('columns', [])]
        return []

    assert kolom(build_po()[0]) == ['No.', 'Kode', 'Deskripsi', 'Qty', 'Satuan', 'Harga', 'Jumlah']
    assert kolom(build_po_fx()[0]) == ['No.', 'Code', 'Description', 'Qty', 'Unit', 'Price', 'Amount']

    teks = [o.get('text') for o in build_po_fx()[0] if o.get('elementType') == 'label']
    assert 'TO SUPPLIER' in teks and 'Say:' in teks and 'Prepared by,' in teks
    assert 'KEPADA SUPPLIER' not in teks and 'Terbilang:' not in teks


def test_po_asing_memakai_template_asing(client, auth_headers, po_usd):
    from models.document_management import Document
    from utils.document_generator import generate_purchase_order_document

    doc = generate_purchase_order_document(po_usd.id, 1)
    d = db.session.get(Document, doc.id)
    assert 'Description' in d.html_content and 'Deskripsi' not in d.html_content
    assert 'US$ 23,713.92' in d.html_content
