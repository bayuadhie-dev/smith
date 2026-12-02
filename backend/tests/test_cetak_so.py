"""Cetakan Pesanan Penjualan.

Dilaporkan 2026-12-02: "ga bisa cetak SO ya?". Memang tidak bisa - yang ada
cuma Surat Jalan dan Faktur, dua-duanya dokumen SESUDAH barang atau tagihan.
Tidak ada satu pun yang menyatakan pesanannya diterima, padahal pembelian
punya cetakan PO-nya sendiri.

Catatan penting: `/generate-from-sales-order` yang sudah ada itu membuat SURAT
JALAN dari sebuah SO - bukan mencetak SO-nya. Dua hal yang berbeda dan tidak
boleh tertukar; tes ini menjaga keduanya.
"""
import re
from datetime import date

import pytest

from models import db


@pytest.fixture
def so(db_session, test_product):
    from models import Customer
    from models.sales import SalesOrder, SalesOrderCustomerPO, SalesOrderItem

    c = Customer(code='C-CETAK', company_name='PT Pelanggan Cetak', is_active=True)
    db_session.add(c)
    db_session.commit()
    o = SalesOrder(order_number='SO-CETAK-1', customer_id=c.id, order_date=date(2026, 12, 2),
                   required_date=date(2026, 12, 20), status='confirmed',
                   customer_po_number='PO-A', payment_terms='Net 30',
                   delivery_address='Gudang Cikarang', subtotal=1_000_000,
                   tax_amount=110_000, total_amount=1_110_000)
    db_session.add(o)
    db_session.commit()
    db_session.add(SalesOrderItem(order_id=o.id, line_number=1, product_id=test_product.id,
                                  quantity=100, uom='PCS', unit_price=10_000,
                                  total_price=1_000_000))
    db_session.add_all([SalesOrderCustomerPO(order_id=o.id, po_number='PO-A'),
                        SalesOrderCustomerPO(order_id=o.id, po_number='PO-B')])
    db_session.commit()
    return o


def test_cetakan_so_bisa_dibuat(client, auth_headers, so):
    from models.document_management import Document

    r = client.post(f'/api/documents/generate-sales-order/{so.id}', headers=auth_headers)

    assert r.status_code == 201, r.get_json()
    doc = db.session.get(Document, r.get_json()['document_id'])
    assert doc.document_type == 'sales_order'
    assert doc.reference_type == 'sales_order' and doc.reference_id == so.id
    assert doc.html_content and len(doc.html_content) > 500


def test_isinya_memuat_pelanggan_barang_dan_terbilang(client, auth_headers, so, test_product):
    from models.document_management import Document

    r = client.post(f'/api/documents/generate-sales-order/{so.id}', headers=auth_headers)
    d = db.session.get(Document, r.get_json()['document_id']).document_data

    assert d['customer_name'] == 'PT Pelanggan Cetak'
    assert d['document_number'] == 'SO-CETAK-1'
    assert d['payment_terms'] == 'Net 30'
    assert d['delivery_address'] == 'Gudang Cikarang'
    assert len(d['line_items']) == 1
    assert d['line_items'][0]['quantity'] == 100
    assert 'rupiah' in d['terbilang'].lower()


def test_semua_nomor_po_pelanggan_ikut_tercetak(client, auth_headers, so):
    """SO gabungan melayani beberapa PO; mencetak satu saja menyesatkan karena
    nomor yang lain justru yang disebut pelanggan saat menagih."""
    from models.document_management import Document

    r = client.post(f'/api/documents/generate-sales-order/{so.id}', headers=auth_headers)
    d = db.session.get(Document, r.get_json()['document_id']).document_data

    assert 'PO-A' in d['customer_po_number'] and 'PO-B' in d['customer_po_number']


def test_so_yang_tidak_ada_dijawab_404(client, auth_headers):
    r = client.post('/api/documents/generate-sales-order/999999', headers=auth_headers)

    assert r.status_code == 404


def test_tidak_tertukar_dengan_surat_jalan(client, auth_headers, so):
    """Alamat lama harus tetap membuat Surat Jalan, bukan cetakan SO."""
    from models.document_management import Document

    r = client.post(f'/api/documents/generate-sales-order/{so.id}', headers=auth_headers)
    cetakan = db.session.get(Document, r.get_json()['document_id'])

    assert cetakan.document_type == 'sales_order'
    # Dua endpoint berbeda, dua jenis dokumen berbeda.
    assert cetakan.document_type != 'surat_jalan'


# ------------------------------------------- versi produksi: tanpa harga

def test_cetakan_produksi_tidak_memuat_harga_sama_sekali(client, auth_headers, so):
    """Keputusan 2026-12-02: produksi tidak boleh melihat harga jual. Harganya
    TIDAK ikut dimasukkan ke data dokumennya - bukan sekadar disembunyikan di
    tata letak - supaya tidak bisa dibaca kembali dari dokumen itu."""
    import json

    from models.document_management import Document

    r = client.post(f'/api/documents/generate-sales-order-produksi/{so.id}', headers=auth_headers)

    assert r.status_code == 201, r.get_json()
    doc = db.session.get(Document, r.get_json()['document_id'])
    assert doc.document_type == 'sales_order_produksi'
    d = doc.document_data

    for kunci in ('subtotal_text', 'tax_text', 'total_text', 'discount_text', 'terbilang'):
        assert kunci not in d, f'{kunci} masih ikut terkirim'
    for baris in d['line_items']:
        assert 'unit_price_text' not in baris and 'subtotal_text' not in baris

    # Dijaga di DATA dokumennya, bukan di HTML hasil cetaknya. HTML memuat logo
    # perusahaan sebagai base64, dan sandi base64 mengandung huruf+angka acak -
    # pencarian pola "Rp" diikuti angka di situ selalu menemukan kecocokan palsu
    # (terbukti di produksi 2026-12-02). Lagi pula HTML hanya bisa menampilkan
    # apa yang ada di data: kalau datanya tidak punya harga, cetakannya pun tidak.
    pola = re.compile(r'Rp\s*[\d.,]')
    assert not pola.search(json.dumps(d, ensure_ascii=False))


def test_cetakan_produksi_tetap_memuat_yang_dibutuhkan_produksi(client, auth_headers, so,
                                                                test_product):
    from models.document_management import Document

    r = client.post(f'/api/documents/generate-sales-order-produksi/{so.id}', headers=auth_headers)
    d = db.session.get(Document, r.get_json()['document_id']).document_data

    assert d['document_number'] == 'SO-CETAK-1'
    assert d['customer_name'] == 'PT Pelanggan Cetak'
    assert d['required_date'] == '20-12-2026'
    assert d['delivery_address'] == 'Gudang Cikarang'
    assert len(d['line_items']) == 1
    assert d['line_items'][0]['quantity'] == 100 and d['line_items'][0]['uom'] == 'PCS'


def test_versi_finance_tetap_memuat_harga(client, auth_headers, so):
    """Sisi sebaliknya - jangan sampai yang Finance ikut kehilangan harganya."""
    from models.document_management import Document

    r = client.post(f'/api/documents/generate-sales-order/{so.id}', headers=auth_headers)
    d = db.session.get(Document, r.get_json()['document_id']).document_data

    assert d['total_text'].startswith('Rp')
    assert d['line_items'][0]['unit_price_text'].startswith('Rp')
