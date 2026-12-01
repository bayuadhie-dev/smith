import io

import pytest

PO_TEXT = """MERCHANDISING INDOMARCO GROUP                                FALMACO NONWOVEN INDUSTRI PT.
NO.PO : 6HBQ92208 DIV : 8 TOP : 30                         (34445)(PKP)(0226866808)
TGL : 06-NOV-26
20142611 INDOMARET WET TISSUE ALCOHOL 75% FOOD GRADE BDD 2X10S                               CTN/54
20142611 5 0                280,800.00 351,000.00                   115,830.00 1,168,830.00
DISC: 04:25.0000%
KRM KE: DC MEDAN                                  W.P : PT. INDOMARCO PRISMATAMA
"""


def test_parse_indomaret_po():
    from utils.customer_po_import import parse_customer_po
    po = parse_customer_po(PO_TEXT)
    assert po['po_number'] == '6HBQ92208' and po['po_date'] == '2026-11-06' and po['terms_days'] == 30 and po['ship_to'] == 'DC MEDAN'
    it = po['items'][0]
    assert it['plu'] == '20142611' and it['uom'] == 'CTN' and it['pack'] == 54 and it['quantity'] == 5
    assert it['unit_price'] == 280800 and it['discount_percent'] == 25.0 and it['total'] == 1168830


def test_import_preview_and_create_saves_customer_code(client, auth_headers, db_session, test_product, monkeypatch):
    from models import Customer, SalesOrder
    from models.sales import CustomerMaterialInfo
    c1 = Customer(code='C-MDN', company_name='PT INDOMARCO PRISMATAMA - MEDAN', is_active=True)
    c2 = Customer(code='C-BDG', company_name='PT INDOMARCO PRISMATAMA - BANDUNG', is_active=True)
    db_session.add_all([c1, c2]); db_session.commit()
    monkeypatch.setattr('utils.customer_po_import.pdf_to_text', lambda b: PO_TEXT)
    r = client.post('/api/sales/orders/import-po/preview', data={'file': (io.BytesIO(b'%PDF-x'), 'po.pdf')}, headers=auth_headers, content_type='multipart/form-data')
    assert r.status_code == 200, r.get_json()
    j = r.get_json()
    assert j['customer_id'] == c1.id and j['customers'][0]['name'].endswith('MEDAN')
    body = {'customer_id': c1.id, 'po_number': '6HBQ92208', 'po_date': '2026-11-06', 'terms_days': 30,
            'items': [{'plu': '20142611', 'product_id': test_product.id, 'quantity': 270, 'unit_price': 5200, 'discount_percent': 25, 'uom': 'PCK'}]}
    r2 = client.post('/api/sales/orders/import-po/create', json=body, headers=auth_headers)
    assert r2.status_code == 201, r2.get_json()
    so = db_session.get(SalesOrder, r2.get_json()['order_id'])
    assert so.status == 'draft' and so.customer_po_number == '6HBQ92208' and len(so.items) == 1
    assert CustomerMaterialInfo.query.filter_by(customer_id=c1.id, product_id=test_product.id, customer_material_code='20142611').count() == 1
    assert client.post('/api/sales/orders/import-po/create', json=body, headers=auth_headers).status_code == 400   # PO yang sama ditolak


def test_delete_draft_sales_order_removes_it(client, auth_headers, db_session, test_product):
    from models import Customer, SalesOrder
    c = Customer(code='C-DEL', company_name='Cust Del', is_active=True); db_session.add(c); db_session.commit()
    r = client.post('/api/sales/orders/import-po/create', headers=auth_headers, json={'customer_id': c.id, 'po_number': 'X1', 'items': [
        {'plu': '1', 'product_id': test_product.id, 'quantity': 1, 'unit_price': 10, 'uom': 'PCS'}]})
    oid = r.get_json()['order_id']
    d = client.delete(f'/api/sales/orders/{oid}', headers=auth_headers)
    assert d.status_code == 200 and d.get_json()['deleted'] is True
    db_session.expire_all()
    assert db_session.get(SalesOrder, oid) is None


def test_branch_match_prefers_exact_dc_name(client, auth_headers, db_session, monkeypatch):
    from models import Customer
    db_session.add_all([Customer(code='J1', company_name='PT INDOMARCO PRISMATAMA - JAKARTA', is_active=True),
                        Customer(code='J2', company_name='PT INDOMARCO PRISMATAMA - JAKARTA 2', is_active=True)]); db_session.commit()
    from routes.sales import _match_customers
    assert _match_customers('PT. INDOMARCO PRISMATAMA', 'DC JAKARTA 2')[0]['name'].endswith('JAKARTA 2')
    assert _match_customers('PT. INDOMARCO PRISMATAMA', 'DC JAKARTA')[0]['name'].endswith('- JAKARTA')


# --------------------------------------------- pembaca cadangan (PO lain/scan)

def test_angka_format_indonesia_maupun_inggris_terbaca():
    """Jawaban AI datang sebagai teks berformat; salah baca di sini berarti
    harga satuan masuk ke SO dengan nilai yang salah."""
    from utils.customer_po_import import _angka_longgar

    assert _angka_longgar('1.234.567,89') == 1234567.89     # Indonesia
    assert _angka_longgar('1,234,567.89') == 1234567.89     # Inggris
    assert _angka_longgar('12.500') == 12500                # ribuan Indonesia
    assert _angka_longgar('12,5') == 12.5
    assert _angka_longgar('0.515') == 0.515                 # berawalan nol = desimal, bukan ribuan
    assert _angka_longgar('1.25') == 1.25
    assert _angka_longgar('Rp 8.000') == 8000
    assert _angka_longgar(None) == 0 and _angka_longgar('') == 0
    assert _angka_longgar('bukan angka') == 0


def test_hasil_ai_dipetakan_ke_bentuk_yang_sama():
    """Bentuknya harus sama persis dengan pembaca pola - layar pratinjau dan
    endpoint pembuatan SO tidak boleh tahu bedanya."""
    import json

    import utils.customer_po_import as modul

    jawaban = {
        'po_number': 'PO-AI-001', 'po_date': '2026-12-01', 'expired_date': None,
        'terms_days': '30', 'ship_to': 'Gudang Cikarang', 'customer_hint': 'PT Pelanggan Uji',
        'items': [
            {'plu': '998877', 'name': 'Tisu Basah 50s', 'uom': 'ctn', 'quantity': '100',
             'unit_price': '12.500', 'discount_amount': '50.000', 'ppn_amount': '137.500',
             'total': '1.200.000'},
            {'name': 'Baris tanpa jumlah', 'quantity': 0, 'unit_price': '1.000'},
        ],
    }
    hasil = modul._dari_jawaban_ai(json.dumps(jawaban))

    assert hasil['sumber'] == 'ai'
    assert hasil['po_number'] == 'PO-AI-001' and hasil['terms_days'] == 30
    assert hasil['customer_hint'] == 'PT Pelanggan Uji'
    # Baris tanpa jumlah dibuang, bukan masuk sebagai nol.
    assert len(hasil['items']) == 1
    b = hasil['items'][0]
    assert b['plu'] == '998877' and b['uom'] == 'CTN'
    assert b['quantity'] == 100 and b['unit_price'] == 12500
    assert b['discount_amount'] == 50000
    assert b['discount_percent'] == round(50000 / (100 * 12500) * 100, 4)
    assert b['total'] == 1200000
    # Selalu ada peringatan supaya tidak ditelan mentah.
    assert any('AI' in w for w in hasil['warnings'])


def test_pembaca_pola_tetap_didahulukan(client, auth_headers, monkeypatch, db_session):
    """Untuk tata letak yang sudah dikenali, AI tidak boleh dipanggil sama
    sekali - hasilnya harus sama setiap kali dan tanpa layanan luar."""
    import utils.customer_po_import as modul

    dipanggil = []
    monkeypatch.setattr(modul, 'baca_po_dengan_ai',
                        lambda *a, **k: dipanggil.append(1) or {'items': [], 'warnings': []})
    monkeypatch.setattr(modul, 'pdf_to_text', lambda data: PO_TEXT)

    r = client.post('/api/sales/orders/import-po/preview',
                    data={'file': (io.BytesIO(b'%PDF-1.4 palsu'), 'po.pdf')},
                    headers=auth_headers, content_type='multipart/form-data')

    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d['po']['sumber'] == 'indomaret'
    assert d['po']['items'], 'pembaca pola harus menghasilkan baris'
    assert dipanggil == [], 'AI dipanggil padahal tata letaknya sudah dikenali'


def test_pdf_hasil_pindaian_dicoba_dibaca_ai(client, auth_headers, monkeypatch):
    """PDF tanpa teks: dulu langsung 422 dan diketik ulang manual."""
    import utils.customer_po_import as modul

    monkeypatch.setattr(modul, 'pdf_to_text', lambda data: '')
    monkeypatch.setattr(modul, 'baca_po_dengan_ai', lambda *a, **k: {
        'po_number': 'PO-SCAN-1', 'po_date': None, 'expired_date': None, 'terms_days': None,
        'ship_to': None, 'customer_hint': None, 'sumber': 'ai', 'warnings': ['Dibaca AI'],
        'items': [{'plu': '', 'name': 'Tisu', 'uom': 'CTN', 'pack': None, 'quantity': 10,
                   'free_qty': 0, 'unit_price': 1000, 'discount_amount': 0,
                   'discount_percent': 0, 'ppn_amount': 0, 'total': 10000}],
    })

    r = client.post('/api/sales/orders/import-po/preview',
                    data={'file': (io.BytesIO(b'%PDF-1.4 hasil scan'), 'po.pdf')},
                    headers=auth_headers, content_type='multipart/form-data')

    assert r.status_code == 200, r.get_json()
    assert r.get_json()['po']['sumber'] == 'ai'
    assert r.get_json()['po']['items'][0]['quantity'] == 10


def test_pindaian_tanpa_ai_tetap_memberi_pesan_yang_jelas(client, auth_headers, monkeypatch):
    """Kalau kunci AI tidak ada, pesannya harus menyebutkan itu - bukan diam."""
    import utils.customer_po_import as modul

    def gagal(*a, **k):
        raise RuntimeError('GEMINI_API_KEY tidak ada')

    monkeypatch.setattr(modul, 'pdf_to_text', lambda data: '')
    monkeypatch.setattr(modul, 'baca_po_dengan_ai', gagal)

    r = client.post('/api/sales/orders/import-po/preview',
                    data={'file': (io.BytesIO(b'%PDF-1.4 hasil scan'), 'po.pdf')},
                    headers=auth_headers, content_type='multipart/form-data')

    assert r.status_code == 422
    assert 'manual' in r.get_json()['error'].lower()


# ------------------------------------------------- PO Octenic (Mahakam Beta Farma)

# Disalin apa adanya dari `pdftotext -layout` atas PO asli
# "REVISI TOP TMF-2611-0001 FIG QRT OCTENIC BWG 1S GMST" (2026-12-01).
# Spasinya JANGAN dirapikan: kolom kanan (alamat pengiriman) dibaca dari posisi
# kolomnya, bukan dari urutan kata.
PO_OCTENIC = '\n'.join([
    '                              PT MAHAKAM BETA FARMA                                                      PURCHASE ORDER',
    '                              Jl. Pulo Kambing II No. 20, KIP, Rawa Terate                               P/O No        : TMF/2611/0001',
    '',
    '    NAMA SUPPLIER & ALAMAT :                                                                      ALAMAT PENGIRIMAN :',
    '',
    '    FALMACO NONWOVEN INDUSTRI,                                                                    PT. MAHAKAM BETA FARMA',
    '    PT                                                                                            Jl. Pulo Kambing II No. 20 , KIP',
    '    IBU PIPIT                                                                                     Blok I 39B Jatinegara, Cakung',
    '    089656577731                                                                                  Jakarta Timur 13930, Indonesia',
    '                                                                                                  NPWP : 0013098892007000',
    '                                                                                                  NPPKP : 0013098892007000',
    '',
    '                                                                                                  CURRENCY : IDR',
    '                                                                                                    Tanggal',
    'No           Kode                    Nama Barang                            Qty             UOM               Harga Satuan             Jumlah',
    '                                                                                                   Dibutuhkan',
    '    1   011200239-AH FIG QRT OCTENIC BWG 1S GMST                              50.000 PACKAG            17/12/26              5.300   265.000.000.00',
    '                        PT. GRATIA MAKMUR SENTOSA',
    '                                                                                                    Total Harga Jual                 265.000.000.00',
    '                                                                                                    PPN                               29.150.000,00',
    '                                                                                                    Grand Total                      294.150.000,00',
    'Catatan Khusus            : DP 30% dari PO, 70% 14 hari setelah pengiriman barang',
])


def test_parse_po_octenic():
    from utils.customer_po_import import parse_customer_po

    po = parse_customer_po(PO_OCTENIC)

    assert po['sumber'] == 'octenic'
    assert po['po_number'] == 'TMF/2611/0001'
    assert po['customer_hint'] == 'PT. MAHAKAM BETA FARMA'
    assert po['required_date'] == '2026-12-17'
    assert po['catatan'] == 'DP 30% dari PO, 70% 14 hari setelah pengiriman barang'
    assert po['warnings'] == []

    assert len(po['items']) == 1
    b = po['items'][0]
    assert b['plu'] == '011200239-AH'
    assert b['name'] == 'FIG QRT OCTENIC BWG 1S GMST'
    assert b['uom'] == 'PACKAG'
    assert b['quantity'] == 50000          # 50.000 = lima puluh ribu, bukan 50
    assert b['unit_price'] == 5300         # 5.300 = lima ribu tiga ratus
    assert b['total'] == 265_000_000       # 265.000.000.00
    assert b['required_date'] == '2026-12-17'
    assert b['quantity'] * b['unit_price'] == b['total']


def test_alamat_kirim_bukan_alamat_pabrik_sendiri():
    """Kolom kiri berisi nama dan alamat PABRIK SENDIRI pada baris fisik yang
    sama. Kalau dibaca per baris, yang masuk ke SO adalah alamat sendiri."""
    from utils.customer_po_import import parse_customer_po

    po = parse_customer_po(PO_OCTENIC)

    assert 'FALMACO' not in (po['ship_to'] or '')
    assert 'IBU PIPIT' not in (po['ship_to'] or '')
    assert po['ship_to'].startswith('Jl. Pulo Kambing II No. 20 , KIP')
    assert 'Jakarta Timur 13930, Indonesia' in po['ship_to']
    # NPWP/NPPKP bukan bagian alamat.
    assert 'NPWP' not in po['ship_to']


def test_angka_gaya_dokumen_octenic():
    from utils.customer_po_import import _angka_octenic

    assert _angka_octenic('265.000.000.00') == 265_000_000     # titik ribuan + ".00" di ekor
    assert _angka_octenic('29.150.000,00') == 29_150_000       # gaya Indonesia biasa
    assert _angka_octenic('50.000') == 50_000
    assert _angka_octenic('5.300') == 5_300
    assert _angka_octenic('-') == 0 and _angka_octenic('') == 0


def test_salah_baca_angka_diberi_peringatan():
    """Penjaga: kalau qty x harga tidak sama dengan kolom Jumlah, yang salah
    pembacaan kita - dan itu harus kelihatan, bukan diam-diam masuk SO."""
    from utils.customer_po_import import parse_customer_po

    rusak = PO_OCTENIC.replace('              5.300   265.000.000.00',
                               '              5.300   111.000.000.00')
    po = parse_customer_po(rusak)

    assert len(po['items']) == 1
    assert any('tidak sama dengan' in w for w in po['warnings'])


def test_termin_tidak_ditebak_dari_catatan():
    """"DP 30%, 70% 14 hari setelah pengiriman" BUKAN Net 14. Menebaknya berarti
    tanggal jatuh tempo di SO salah sejak awal."""
    from utils.customer_po_import import parse_customer_po

    po = parse_customer_po(PO_OCTENIC)

    assert po['terms_days'] is None
    assert '14 hari' in po['catatan']


def test_po_indomaret_tidak_tertukar_dengan_octenic():
    """Dua pembaca berjalan atas dokumen yang sama - polanya harus cukup khas
    sehingga tidak saling menyerobot."""
    from utils.customer_po_import import parse_customer_po

    assert parse_customer_po(PO_TEXT)['sumber'] == 'indomaret'
    assert parse_customer_po(PO_OCTENIC)['sumber'] == 'octenic'


def test_pdf_octenic_asli_terbaca_lewat_endpoint(client, auth_headers):
    """Dokumen aslinya, bukan teks yang sudah disalin ke tes.

    Dilewati kalau berkasnya tidak ada di mesin ini - tes tidak boleh
    bergantung pada isi folder Downloads seseorang.
    """
    import os

    berkas = ('/home/superadmin/Downloads/WhatSie/REVISI TOP TMF-2611-0001 '
              'FIG QRT OCTENIC BWG 1S GMST-FALMACO NONWOVEN INDUSTRI,PT.pdf')
    if not os.path.exists(berkas):
        pytest.skip('PDF contoh tidak ada di mesin ini')

    with open(berkas, 'rb') as f:
        isi = f.read()
    r = client.post('/api/sales/orders/import-po/preview',
                    data={'file': (io.BytesIO(isi), 'po.pdf')},
                    headers=auth_headers, content_type='multipart/form-data')

    assert r.status_code == 200, r.get_json()
    po = r.get_json()['po']
    assert po['sumber'] == 'octenic'
    assert po['po_number'] == 'TMF/2611/0001'
    assert len(po['items']) == 1
    assert po['items'][0]['quantity'] == 50000 and po['items'][0]['unit_price'] == 5300
    assert po['warnings'] == []


def test_so_octenic_membawa_tanggal_dibutuhkan_alamat_dan_catatan(client, auth_headers, db_session,
                                                                  test_product):
    """Tiga hal yang tertulis di PO tapi dulu hilang waktu diimpor, lalu
    diketik ulang: kapan barangnya dibutuhkan, dikirim ke mana, dan termin
    pembayaran yang tidak berbentuk Net N."""
    from models import Customer, SalesOrder

    c = Customer(code='C-MBF', company_name='PT MAHAKAM BETA FARMA', is_active=True)
    db_session.add(c)
    db_session.commit()

    r = client.post('/api/sales/orders/import-po/create', headers=auth_headers, json={
        'customer_id': c.id, 'po_number': 'TMF/2611/0001',
        'required_date': '2026-12-17',
        'delivery_address': 'Jl. Pulo Kambing II No. 20 , KIP, Jakarta Timur 13930',
        'catatan': 'DP 30% dari PO, 70% 14 hari setelah pengiriman barang',
        'items': [{'plu': '011200239-AH', 'product_id': test_product.id, 'quantity': 50000,
                   'unit_price': 5300, 'uom': 'PACKAG'}],
    })

    assert r.status_code == 201, r.get_json()
    so = db_session.get(SalesOrder, r.get_json()['order_id'])
    assert so.required_date.strftime('%Y-%m-%d') == '2026-12-17'
    assert 'Pulo Kambing' in so.delivery_address
    assert 'DP 30%' in so.notes and 'TMF/2611/0001' in so.notes
    assert float(so.items[0].quantity) == 50000
