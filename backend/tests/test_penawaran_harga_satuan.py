"""Penawaran harga satuan seperti surat Word Sales (2026-12-16): tanpa qty,
ada komposisi, nomor mulai lagi tiap tahun, qty baru diminta saat jadi SO."""
import pytest


@pytest.fixture
def produk(db_session, test_customer):
    from models.product import Product
    p = Product(code='FG-QUO', name='Indomaret Alcohol Wipes 10s', material_type='finished_goods',
                primary_uom='PCS', ppn_code='Y', is_active=True)
    test_customer.credit_limit = 10**12
    db_session.add(p)
    db_session.commit()
    return p


@pytest.fixture
def buat(client, auth_headers, test_customer, produk):
    def _buat(kode=201, **lain):
        isi = {'customer_id': test_customer.id, 'quote_date': '2026-10-01', 'attention': 'Ibu Chuanny',
               'notes': 'Term of Payment: 30 hari\nHarga belum termasuk:\nLaboratorium',
               'signer_name': 'Nama Sales', 'signer_title': 'Business Development',
               'approver_name': 'Nama Direktur', 'approver_title': 'Direktur Utama',
               'items': [{'product_id': produk.id, 'composition': '18x13 cm, 40 GSM\n20% Viscose', 'uom': 'PACK', 'unit_price': 4223},
                         {'product_id': None, 'description': 'Serbet Baru', 'uom': 'BANDED', 'unit_price': 15250.5}], **lain}
        r = client.post('/api/sales/quotations', headers=auth_headers, json=isi)
        assert r.status_code == kode, r.get_json()
        return r.get_json()
    return _buat


def test_nomor_lanjut_dan_mulai_lagi_tiap_tahun(buat):
    assert buat()['quote_number'] == 'QUO-2026-001'
    assert buat(quote_date='2026-12-30')['quote_number'] == 'QUO-2026-002'
    assert buat(quote_date='2027-01-02')['quote_number'] == 'QUO-2027-001'


def test_daftar_detail_dan_isian_awal(client, auth_headers, buat, produk):
    q = buat()['quotation_id']
    ambil = lambda u: client.get(u, headers=auth_headers).get_json()
    baris = ambil('/api/sales/quotations')['quotations'][0]
    assert baris['items'] == ['Indomaret Alcohol Wipes 10s', 'Serbet Baru'] and baris['quote_number']
    assert ambil('/api/sales/quotations?date_from=2026-11-01')['quotations'] == []
    d = ambil(f'/api/sales/quotations/{q}')['quotation']
    assert d['items'][1]['product_id'] is None and d['items'][1]['unit_price'] == 15250.5
    awal = ambil('/api/sales/quotations/isian-awal')
    assert awal['penanda_tangan']['approver_name'] == 'Nama Direktur'
    assert awal['komposisi'][str(produk.id)].startswith('18x13')


@pytest.mark.parametrize('rusak', [
    {'items': []}, {'customer_id': None}, {'quote_date': ''},
    {'items': [{'description': 'X', 'unit_price': 0}]}, {'items': [{'unit_price': 10}]},
    {'items': [{'description': 'X', 'unit_price': 'NaN'}]}])
def test_isian_kurang_ditolak_dengan_jelas(buat, rusak):
    assert buat(kode=400, **rusak)['error']


def test_ubah_mengganti_baris_tanpa_menyentuh_kepala(client, auth_headers, buat):
    q = buat()['quotation_id']
    r = client.put(f'/api/sales/quotations/{q}', headers=auth_headers,
                   json={'items': [{'description': 'Satu saja', 'unit_price': 10}]})
    assert r.status_code == 200, r.get_json()
    d = client.get(f'/api/sales/quotations/{q}', headers=auth_headers).get_json()['quotation']
    assert [i['description'] for i in d['items']] == ['Satu saja'] and d['attention'] == 'Ibu Chuanny'


def test_jadi_so_hanya_yang_diisi_qty(client, auth_headers, buat, produk):
    from models.sales import SalesOrder
    q = buat()['quotation_id']
    url = f'/api/sales/quotations/{q}'
    a, b = client.get(url, headers=auth_headers).get_json()['quotation']['items']
    jadi = lambda *isi: client.post(url + '/convert', headers=auth_headers,
                                    json={'items': [{'id': i, 'quantity': n} for i, n in isi]})
    assert jadi((a['id'], 1000)).status_code == 400          # belum diterima
    assert client.put(url, headers=auth_headers, json={'status': 'accepted'}).status_code == 200
    assert jadi().status_code == 400
    assert 'Serbet Baru' in jadi((b['id'], 5)).get_json()['error']
    r = jadi((a['id'], 1000), (b['id'], 0))
    assert r.status_code == 201, r.get_json()
    o = SalesOrder.query.order_by(SalesOrder.id.desc()).first()
    assert (o.status, o.quotation_id, len(o.items)) == ('draft', q, 1)
    assert float(o.subtotal) == 4223000 and float(o.tax_amount) == pytest.approx(464530)
    assert float(o.total_amount) == pytest.approx(4687530)
    assert jadi((a['id'], 1)).status_code == 400
    assert client.put(url, headers=auth_headers, json={'notes': 'x'}).status_code == 400


def test_cetakan(client, auth_headers, buat):
    from models.document_management import Document
    r = client.post(f"/api/documents/generate-from-quotation/{buat()['quotation_id']}", headers=auth_headers)
    assert r.status_code == 201, r.get_json()
    html = Document.query.order_by(Document.id.desc()).first().html_content
    for teks in ('QUOTATION', 'QUO-2026-001', 'October 1, 2026', 'Ibu Chuanny', 'Rp 4.223 / pack',
                 'Rp 15.250,50 / banded', '•  Term of Payment: 30 hari', '•  Laboratorium', 'Direktur Utama'):
        assert teks in html, teks
    assert '•  Harga belum termasuk:' not in html


def test_catatan_panjang_mendorong_tanda_tangan():
    from utils.default_templates import build_quotation
    from utils.template_render_engine import render_template_version_to_html
    from types import SimpleNamespace
    import re
    objek, kertas, arah, l, t = build_quotation()
    v = SimpleNamespace(canvas_data={'objects': objek}, paper_size=kertas, orientation=arah,
                        canvas_width_mm=l, canvas_height_mm=t)

    def atas(catatan):
        html = render_template_version_to_html(v, {'notes_text': catatan, 'line_items': [], 'signer_name': 'TTD-SALES'})
        return float(re.search(r'top:([\d.]+)mm[^>]*>TTD-SALES', html).group(1))
    assert atas('\n'.join(['baris'] * 30)) - atas('satu') > 100


def test_produksi_dan_ppic_tidak_bisa_membaca_harga_penawaran(app, client, auth_headers, db_session, buat):
    from tests.test_sembunyi_harga import _akun
    q = buat()['quotation_id']
    dok = client.post(f'/api/documents/generate-from-quotation/{q}', headers=auth_headers).get_json()['document_id']
    ppic = _akun(app, db_session, 'ppic_uji', ['sales.view', 'sales_orders.view', 'documents.view',
                                               'documents.create', 'documents.print'])
    # Di tes, `g` hidup melintasi permintaan; akun pembuatnya jangan terbawa.
    from flask import g
    g.pop('_harga_user', None)
    for jalur in ('/api/sales/quotations', f'/api/sales/quotations/{q}', '/api/sales/quotations/isian-awal',
                  f'/api/documents/{dok}/preview', f'/api/documents/{dok}/pdf', f'/api/documents/{dok}/excel'):
        assert client.get(jalur, headers=ppic).status_code == 403, jalur
    for jalur in (f'generate-from-quotation/{q}', 'generate-kwitansi-from-invoice/1', f'{dok}/print'):
        assert client.post(f'/api/documents/{jalur}', headers=ppic).status_code == 403, jalur
