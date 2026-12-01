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


# --------------------------------------- pemilih pelanggan & produk tidak kosong

def test_pelanggan_tak_dikenal_tetap_memberi_daftar(client, auth_headers, db_session, monkeypatch):
    """PO dari pelanggan baru: dulu daftar calon kosong, dan dropdown di layar
    ikut kosong sehingga impornya buntu di situ."""
    from models import Customer

    db_session.add_all([
        Customer(code='C-A', company_name='PT Pelanggan Satu', is_active=True),
        Customer(code='C-B', company_name='PT Pelanggan Dua', is_active=True),
    ])
    db_session.commit()
    monkeypatch.setattr('utils.customer_po_import.pdf_to_text', lambda b: PO_OCTENIC)

    r = client.post('/api/sales/orders/import-po/preview',
                    data={'file': (io.BytesIO(b'%PDF-x'), 'po.pdf')},
                    headers=auth_headers, content_type='multipart/form-data')

    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    nama = [c['name'] for c in d['customers']]
    assert 'PT Pelanggan Satu' in nama and 'PT Pelanggan Dua' in nama
    # Tidak ada yang cocok, jadi tidak boleh dipilihkan otomatis.
    assert d['customer_id'] is None
    assert all(c['score'] == 0 for c in d['customers'])


def test_pelanggan_yang_cocok_tetap_didahulukan(client, auth_headers, db_session, monkeypatch):
    from models import Customer

    db_session.add_all([
        Customer(code='C-MBF2', company_name='PT MAHAKAM BETA FARMA', is_active=True),
        Customer(code='C-LAIN', company_name='PT Pelanggan Lain', is_active=True),
    ])
    db_session.commit()
    monkeypatch.setattr('utils.customer_po_import.pdf_to_text', lambda b: PO_OCTENIC)

    d = client.post('/api/sales/orders/import-po/preview',
                    data={'file': (io.BytesIO(b'%PDF-x'), 'po.pdf')},
                    headers=auth_headers, content_type='multipart/form-data').get_json()

    assert [c['name'] for c in d['customers']] == ['PT MAHAKAM BETA FARMA']


def test_nama_barang_dicari_bertingkat(client, auth_headers, db_session, monkeypatch):
    """"FIG QRT OCTENIC BWG 1S GMST" dulu dicari sebagai %OCTENIC% DAN %GMST%
    sekaligus - nol hasil. Harus turun ke kata yang paling khas."""
    from models import Customer
    from models.product import Product

    db_session.add(Customer(code='C-MBF3', company_name='PT MAHAKAM BETA FARMA', is_active=True))
    db_session.add(Product(code='FG-OCT-1', name='OCTENIC BWG 1S', material_type='finished_goods',
                           primary_uom='PACKAG', is_active=True))
    db_session.commit()
    monkeypatch.setattr('utils.customer_po_import.pdf_to_text', lambda b: PO_OCTENIC)

    d = client.post('/api/sales/orders/import-po/preview',
                    data={'file': (io.BytesIO(b'%PDF-x'), 'po.pdf')},
                    headers=auth_headers, content_type='multipart/form-data').get_json()

    kandidat = d['po']['items'][0]['candidates']
    assert any(c['code'] == 'FG-OCT-1' for c in kandidat), kandidat


def test_daftar_produk_terisi_walau_tanpa_kata_kunci(client, auth_headers, test_product):
    """Pemilih produk di layar memakai daftar ini sebagai isi bawaan."""
    r = client.get('/api/sales/orders/import-po/products', headers=auth_headers)

    assert r.status_code == 200
    assert len(r.get_json()['products']) >= 1
    assert all({'id', 'code', 'name', 'uom'} <= set(p) for p in r.get_json()['products'])


def test_nomor_po_tetap_terbaca_saat_urutan_teks_kacau():
    """Tanpa poppler-utils, PyPDF2 mengeluarkan ": TMF/2611/0001 P/O No" -
    nilainya mendahului labelnya. Itu yang terjadi di VPS 2026-12-01."""
    from utils.customer_po_import import _parse_octenic

    assert _parse_octenic(': TMF/2611/0001 P/O No')['po_number'] == 'TMF/2611/0001'
    assert _parse_octenic('P/O No        : TMF/2611/0001')['po_number'] == 'TMF/2611/0001'


def test_server_tanpa_poppler_menyebutkan_sebabnya(client, auth_headers, monkeypatch):
    """Keluhan aslinya: layar cuma bilang "Nomor PO tidak terbaca" padahal
    sebabnya paket yang belum terpasang di server."""
    import utils.customer_po_import as modul

    monkeypatch.setattr(modul, 'tata_letak_terjaga', lambda: False)
    monkeypatch.setattr(modul, 'pdf_to_text', lambda b: 'teks kacau tanpa nomor PO')

    r = client.post('/api/sales/orders/import-po/preview',
                    data={'file': (io.BytesIO(b'%PDF-x'), 'po.pdf')},
                    headers=auth_headers, content_type='multipart/form-data')

    assert r.status_code == 200, r.get_json()
    peringatan = ' '.join(r.get_json()['po']['warnings'])
    assert 'poppler-utils' in peringatan and 'server' in peringatan.lower()


def test_server_dengan_poppler_tidak_menakut_nakuti(client, auth_headers, monkeypatch):
    import utils.customer_po_import as modul

    monkeypatch.setattr(modul, 'tata_letak_terjaga', lambda: True)
    monkeypatch.setattr(modul, 'pdf_to_text', lambda b: PO_OCTENIC)

    d = client.post('/api/sales/orders/import-po/preview',
                    data={'file': (io.BytesIO(b'%PDF-x'), 'po.pdf')},
                    headers=auth_headers, content_type='multipart/form-data').get_json()

    assert all('poppler' not in w for w in d['po']['warnings'])


# ----------------------------------------------------------- termin pembayaran

def test_termin_berbentuk_kalimat_dibawa_apa_adanya():
    """PO Octenic: "DP 30% dari PO, 70% 14 hari setelah pengiriman barang".
    Bukan Net 14 - angkanya tidak boleh ditebak, kalimatnya tidak boleh hilang."""
    from utils.customer_po_import import parse_customer_po

    po = parse_customer_po(PO_OCTENIC)

    assert po['terms_days'] is None
    assert po['terms_text'] == 'DP 30% dari PO, 70% 14 hari setelah pengiriman barang'


def test_syarat_pembayaran_kosong_tidak_mencuri_baris_berikutnya():
    """Label kosong pernah mengambil isi baris di bawahnya, sehingga terminnya
    terbaca "Metode Pengiriman : PICK-UP"."""
    from utils.customer_po_import import parse_customer_po

    teks = PO_OCTENIC + '\n'.join([
        '', 'Syarat Pembayaran         :', '', 'Metode Pengiriman         : PICK-UP'])
    po = parse_customer_po(teks)

    assert 'PICK-UP' not in (po['terms_text'] or '')
    assert po['terms_text'] == 'DP 30% dari PO, 70% 14 hari setelah pengiriman barang'


def test_syarat_pembayaran_berangka_tetap_jadi_net():
    from utils.customer_po_import import parse_customer_po

    teks = PO_OCTENIC.replace(
        'Catatan Khusus            : DP 30% dari PO, 70% 14 hari setelah pengiriman barang',
        'Syarat Pembayaran         : 45 hari')
    po = parse_customer_po(teks)

    assert po['terms_days'] == 45
    assert po['terms_text'] == '45 hari'


def test_termin_indomaret_tetap_net_dari_top():
    from utils.customer_po_import import parse_customer_po

    po = parse_customer_po(PO_TEXT)

    assert po['terms_days'] == 30
    assert po['terms_text'] == 'Net 30'


def test_so_menyimpan_termin_kalimat(client, auth_headers, db_session, test_product):
    from models import Customer, SalesOrder

    c = Customer(code='C-TRM', company_name='PT Termin Uji', is_active=True)
    db_session.add(c)
    db_session.commit()

    r = client.post('/api/sales/orders/import-po/create', headers=auth_headers, json={
        'customer_id': c.id, 'po_number': 'TRM-1',
        'terms_text': 'DP 30% dari PO, 70% 14 hari setelah pengiriman barang',
        'items': [{'plu': 'X', 'product_id': test_product.id, 'quantity': 1,
                   'unit_price': 1000, 'uom': 'PCS'}],
    })

    assert r.status_code == 201, r.get_json()
    so = db_session.get(SalesOrder, r.get_json()['order_id'])
    assert so.payment_terms == 'DP 30% dari PO, 70% 14 hari setelah pengiriman barang'


def test_termin_berangka_tetap_disimpan_sebagai_net(client, auth_headers, db_session, test_product):
    from models import Customer, SalesOrder

    c = Customer(code='C-TRM2', company_name='PT Termin Dua', is_active=True)
    db_session.add(c)
    db_session.commit()

    r = client.post('/api/sales/orders/import-po/create', headers=auth_headers, json={
        'customer_id': c.id, 'po_number': 'TRM-2', 'terms_days': 30, 'terms_text': 'Net 30',
        'items': [{'plu': 'X', 'product_id': test_product.id, 'quantity': 1,
                   'unit_price': 1000, 'uom': 'PCS'}],
    })

    assert r.status_code == 201
    so = db_session.get(SalesOrder, r.get_json()['order_id'])
    assert so.payment_terms == 'Net 30'


# ------------------------------------------- beberapa PO sekali unggah

def _unggah(client, headers, berkas):
    """berkas: daftar (nama, isi bytes)."""
    data = {'file': [(io.BytesIO(isi), nama) for nama, isi in berkas]}
    return client.post('/api/sales/orders/import-po/preview', data=data,
                       headers=headers, content_type='multipart/form-data')


@pytest.fixture
def pdf_octenic():
    """Dua PO Octenic asli dari pelanggan yang sama, nomor berbeda."""
    import os

    folder = '/home/superadmin/Downloads/WhatSie'
    nama = ['REVISI TOP TMF-2611-0001 FIG QRT OCTENIC BWG 1S GMST-FALMACO NONWOVEN INDUSTRI,PT.pdf',
            'REVISI TOP TMF-2611-0003 FIG QRT OCTENIC BWG 1S GMST-FALMACO NONWOVEN INDUSTRI,PT.pdf']
    jalur = [os.path.join(folder, n) for n in nama]
    if not all(os.path.exists(j) for j in jalur):
        pytest.skip('PDF contoh tidak ada di mesin ini')
    return [(os.path.basename(j), open(j, 'rb').read()) for j in jalur]


def test_dua_po_sekali_unggah_dibaca_sendiri_sendiri(client, auth_headers, pdf_octenic):
    r = _unggah(client, auth_headers, pdf_octenic)

    assert r.status_code == 200, r.get_json()
    dok = r.get_json()['dokumen']
    assert len(dok) == 2
    nomor = sorted(d['po']['po_number'] for d in dok)
    assert nomor == ['TMF/2611/0001', 'TMF/2611/0003']
    # Tiap dokumen membawa nama berkasnya sendiri supaya bisa dibedakan di layar.
    assert all(d['nama_berkas'].endswith('.pdf') for d in dok)
    assert all(d['po']['items'] and not d['po']['warnings'] for d in dok)


def test_satu_berkas_tetap_bentuk_lama(client, auth_headers, pdf_octenic):
    """Halaman lama yang masih tersimpan di peramban tidak boleh ikut rusak."""
    r = _unggah(client, auth_headers, pdf_octenic[:1])

    d = r.get_json()
    assert d['po']['po_number'] == 'TMF/2611/0001'      # bentuk lama
    assert len(d['dokumen']) == 1                        # bentuk baru


def test_berkas_rusak_tidak_menjatuhkan_yang_lain(client, auth_headers, pdf_octenic):
    """Satu PDF gagal dibaca tidak boleh membatalkan PO lain yang ikut diunggah."""
    r = _unggah(client, auth_headers, [pdf_octenic[0], ('rusak.pdf', b'bukan pdf sama sekali')])

    assert r.status_code == 200, r.get_json()
    dok = r.get_json()['dokumen']
    assert len(dok) == 2
    baik = next(d for d in dok if d.get('po'))
    rusak = next(d for d in dok if d.get('error'))
    assert baik['po']['po_number'] == 'TMF/2611/0001'
    assert 'tidak terbaca' in rusak['error'].lower()


def test_po_yang_sama_diunggah_dua_kali_ditandai(client, auth_headers, pdf_octenic):
    """Kalau tidak ditandai di sini, yang kedua baru ketahuan setelah yang
    pertama tersimpan - dan pesannya jadi membingungkan."""
    satu = pdf_octenic[0]
    r = _unggah(client, auth_headers, [satu, ('salinan.pdf', satu[1])])

    dok = r.get_json()['dokumen']
    ditandai = [d for d in dok if d.get('duplikat_dalam_unggahan')]
    assert len(ditandai) == 1
    assert ditandai[0]['duplikat_dalam_unggahan'] == satu[0]


def test_dua_po_jadi_dua_so_terpisah(client, auth_headers, db_session, test_product, pdf_octenic):
    """Nomor PO pelanggan hanya satu per SO, jadi dua PO = dua SO - bukan
    digabung jadi satu."""
    from models import Customer, SalesOrder

    c = Customer(code='C-MBF4', company_name='PT MAHAKAM BETA FARMA', is_active=True)
    db_session.add(c)
    db_session.commit()

    dok = _unggah(client, auth_headers, pdf_octenic).get_json()['dokumen']
    dibuat = []
    for d in dok:
        r = client.post('/api/sales/orders/import-po/create', headers=auth_headers, json={
            'customer_id': c.id, 'po_number': d['po']['po_number'],
            'required_date': d['po']['required_date'], 'terms_text': d['po']['terms_text'],
            'items': [{'plu': b['plu'], 'product_id': test_product.id,
                       'quantity': b['quantity'], 'unit_price': b['unit_price'], 'uom': b['uom']}
                      for b in d['po']['items']],
        })
        assert r.status_code == 201, r.get_json()
        dibuat.append(r.get_json()['order_number'])

    assert len(set(dibuat)) == 2
    nomor_po = {so.customer_po_number for so in SalesOrder.query.filter(
        SalesOrder.order_number.in_(dibuat)).all()}
    assert nomor_po == {'TMF/2611/0001', 'TMF/2611/0003'}


# ------------------------------------------- beberapa PO digabung jadi satu SO

@pytest.fixture
def pelanggan_mbf(db_session):
    from models import Customer

    c = Customer.query.filter_by(code='C-GAB').first()
    if not c:
        c = Customer(code='C-GAB', company_name='PT MAHAKAM BETA FARMA', is_active=True)
        db_session.add(c)
        db_session.commit()
    return c


def _gabung(client, headers, pelanggan, test_product, nomor, qty=(50000, 50000)):
    return client.post('/api/sales/orders/import-po/create', headers=headers, json={
        'customer_id': pelanggan.id,
        'pos': [{'po_number': n, 'required_date': '2026-12-17'} for n in nomor],
        'required_date': '2026-12-17',
        'items': [{'plu': '011200239-AH', 'product_id': test_product.id,
                   'quantity': sum(qty), 'unit_price': 5300, 'uom': 'PACKAG'}],
    })


def test_beberapa_po_jadi_satu_so_tanpa_kehilangan_nomornya(client, auth_headers, db_session,
                                                            pelanggan_mbf, test_product):
    """Pesanan yang dipecah pelanggan jadi beberapa PO tapi dikirim sekali.
    Nomor PO tidak boleh hilang - itu yang disebut pelanggan saat menagih."""
    from models.sales import SalesOrder, SalesOrderCustomerPO

    r = _gabung(client, auth_headers, pelanggan_mbf, test_product,
                ['TMF/2611/0001', 'TMF/2611/0003'])

    assert r.status_code == 201, r.get_json()
    assert sorted(r.get_json()['po_numbers']) == ['TMF/2611/0001', 'TMF/2611/0003']
    so = db_session.get(SalesOrder, r.get_json()['order_id'])
    assert len(so.items) == 1 and float(so.items[0].quantity) == 100000
    # Kolom lama tetap terisi supaya layar dan cetakan lama jalan terus.
    assert so.customer_po_number == 'TMF/2611/0001'
    tersimpan = {p.po_number for p in SalesOrderCustomerPO.query.filter_by(order_id=so.id).all()}
    assert tersimpan == {'TMF/2611/0001', 'TMF/2611/0003'}
    assert 'TMF/2611/0003' in (so.notes or '')


def test_po_kedua_dari_so_gabungan_tidak_bisa_diimpor_lagi(client, auth_headers, db_session,
                                                           pelanggan_mbf, test_product):
    """Penjaga PO ganda harus membaca tabel nomor PO juga - kalau hanya kolom
    lama yang dibaca, PO kedua bisa masuk dua kali tanpa ketahuan."""
    _gabung(client, auth_headers, pelanggan_mbf, test_product, ['TMF/2611/0010', 'TMF/2611/0011'])

    r = client.post('/api/sales/orders/import-po/create', headers=auth_headers, json={
        'customer_id': pelanggan_mbf.id, 'po_number': 'TMF/2611/0011',
        'items': [{'plu': 'X', 'product_id': test_product.id, 'quantity': 1,
                   'unit_price': 1000, 'uom': 'PCS'}],
    })

    assert r.status_code == 400
    assert 'TMF/2611/0011' in r.get_json()['error'] and 'sudah dibuat' in r.get_json()['error']


def test_nomor_po_kembar_dalam_satu_permintaan_disatukan(client, auth_headers, db_session,
                                                         pelanggan_mbf, test_product):
    from models.sales import SalesOrderCustomerPO

    r = _gabung(client, auth_headers, pelanggan_mbf, test_product,
                ['TMF/2611/0020', 'TMF/2611/0020'])

    assert r.status_code == 201, r.get_json()
    assert SalesOrderCustomerPO.query.filter_by(order_id=r.get_json()['order_id']).count() == 1


def test_bentuk_lama_satu_po_tetap_jalan(client, auth_headers, db_session, pelanggan_mbf,
                                         test_product):
    """Permintaan lama (po_number tunggal) tidak boleh rusak - dan nomornya
    tetap ikut tercatat di tabel baru supaya penjaga gandanya menemukannya."""
    from models.sales import SalesOrderCustomerPO

    r = client.post('/api/sales/orders/import-po/create', headers=auth_headers, json={
        'customer_id': pelanggan_mbf.id, 'po_number': 'TMF/2611/0030', 'po_date': '2026-12-01',
        'items': [{'plu': 'X', 'product_id': test_product.id, 'quantity': 5,
                   'unit_price': 1000, 'uom': 'PCS'}],
    })

    assert r.status_code == 201, r.get_json()
    assert r.get_json()['po_numbers'] == ['TMF/2611/0030']
    assert SalesOrderCustomerPO.query.filter_by(order_id=r.get_json()['order_id'],
                                                po_number='TMF/2611/0030').count() == 1


def test_detail_so_menyebut_semua_nomor_po(client, auth_headers, db_session, pelanggan_mbf,
                                           test_product):
    r = _gabung(client, auth_headers, pelanggan_mbf, test_product,
                ['TMF/2611/0040', 'TMF/2611/0041'])
    oid = r.get_json()['order_id']

    d = client.get(f'/api/sales/orders/{oid}', headers=auth_headers).get_json()

    isi = d.get('order', d)
    assert sorted(isi['customer_po_numbers']) == ['TMF/2611/0040', 'TMF/2611/0041']
