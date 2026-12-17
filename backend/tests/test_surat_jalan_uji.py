"""Surat jalan uji coba: Sales menyusun, gudang mengecek, tanpa potong stok."""
from datetime import date

import pytest

from models import db


@pytest.fixture
def siap(db_session, test_customer):
    from models.product import Product, ProductPackaging
    from models.sales import Customer, SalesOrder, SalesOrderItem
    p = Product(code='FG-SJ', name='Octenic Body Wash Glove 4s @39', material_type='finished_goods', primary_uom='PACK', is_active=True)
    db_session.add(p)
    db_session.flush()
    db_session.add(ProductPackaging(product_id=p.id, packs_per_karton=39, karton_weight_kg=4.8, karton_dimensions='50 x 40 x 30'))
    o = SalesOrder(order_number='SO-SJ-1', customer_id=test_customer.id, order_date=date.today(), status='in_production')
    draft = SalesOrder(order_number='SO-SJ-2', customer_id=test_customer.id, order_date=date.today(), status='draft')
    lain = Customer(code='C-LAIN', company_name='PT Lain')
    db_session.add_all([o, draft, lain])
    db_session.flush()
    it = SalesOrderItem(order_id=o.id, line_number=1, product_id=p.id, quantity=1000, uom='PACK', unit_price=5300, total_price=5300000,
                        po_rincian=[{'po_number': 'PO-A', 'quantity': 600}, {'po_number': 'PO-B', 'quantity': 400}])
    it2 = SalesOrderItem(order_id=draft.id, line_number=1, product_id=p.id, quantity=5, uom='PACK', unit_price=1, total_price=5)
    db_session.add_all([it, it2])
    db_session.commit()
    return {'c': test_customer, 'item': it, 'draft_item': it2, 'lain': lain, 'p': p}


def _buat(client, h, siap, **lain):
    isi = {'customer_id': siap['c'].id, 'tanggal_kirim': '2026-08-22', 'bentuk': 'rinci', 'ekspedisi': '',
           'lampiran': {'po': True, 'invoice': True, 'packing_list': True},
           'baris': [{'sales_order_item_id': siap['item'].id, 'po_number': 'PO-A', 'qty': 600, 'karton': 15.38,
                      'batch': '1112 13H 26', 'karton_dari': 3933, 'karton_sampai': 3948, 'exp': 'Agustus 2028'}], **lain}
    return client.post('/api/surat-jalan', headers=h, json=isi)


def test_sumber_per_po_tanpa_harga_dan_bawaan_diingat(client, auth_headers, siap):
    d = client.get(f"/api/surat-jalan/sumber?customer_id={siap['c'].id}", headers=auth_headers).get_json()
    assert [(b['po_number'], b['qty_po']) for b in d['barang']] == [('PO-A', 600), ('PO-B', 400)]
    assert d['barang'][0]['isi_karton'] == 39 and d['barang'][0]['m3_karton'] == 0.06
    assert 'unit_price' not in str(d) and 'harga' not in str(d)
    r = _buat(client, auth_headers, siap)
    assert r.status_code == 201, r.get_json()
    assert r.get_json()['nomor'] == 'SJ/26/08/0001'
    d = client.get(f"/api/surat-jalan/sumber?customer_id={siap['c'].id}", headers=auth_headers).get_json()
    assert d['bawaan']['bentuk'] == 'rinci' and d['bawaan']['lampiran']['packing_list'] is True
    assert d['barang'][0]['sisa_barang'] == 400


@pytest.mark.parametrize('rusak, pesan', [
    ({'baris': []}, 'minimal'), ({'customer_id': None}, 'Pelanggan'), ({'tanggal_kirim': ''}, 'Tanggal'),
    ({'baris': [{'sales_order_item_id': 0, 'qty': 1}]}, 'tidak ditemukan'),
    ({'baris': [{'qty': 1001}]}, 'sisa'), ({'baris': [{'qty': -1}]}, 'minus'),
    ({'baris': [{'qty': 1, 'karton_dari': 10, 'karton_sampai': 2}]}, 'karton'),
])
def test_isian_salah_ditolak(client, auth_headers, siap, rusak, pesan):
    if 'baris' in rusak and rusak['baris'] and 'sales_order_item_id' not in rusak['baris'][0]:
        rusak = {'baris': [{'sales_order_item_id': siap['item'].id, **rusak['baris'][0]}]}
    r = _buat(client, auth_headers, siap, **rusak)
    assert r.status_code == 400 and pesan in r.get_json()['error'], r.get_json()


def test_so_draft_dan_pelanggan_lain_ditolak(client, auth_headers, siap):
    assert 'belum dikonfirmasi' in _buat(client, auth_headers, siap, baris=[{'sales_order_item_id': siap['draft_item'].id, 'qty': 1}]).get_json()['error']
    assert _buat(client, auth_headers, siap, customer_id=siap['lain'].id).status_code == 400


def test_alur_gudang_tanpa_potong_stok_dan_cetak(client, auth_headers, siap):
    from models.sales import SalesOrderItem
    from models.surat_jalan import SuratJalanUji
    sj = _buat(client, auth_headers, siap, kirim_ke_gudang=True).get_json()
    u = f"/api/surat-jalan/{sj['id']}"
    assert sj['status'] == 'di_gudang'
    assert client.put(u, headers=auth_headers, json={}).status_code == 400            # tidak bisa diubah di gudang
    assert 'Centang' in client.post(u + '/keluar', headers=auth_headers, json={'sopir': 'A', 'no_polisi': 'B 1'}).get_json()['error']
    assert 'alasan' in client.post(u + '/kembalikan', headers=auth_headers, json={}).get_json()['error']
    assert client.post(u + '/kembalikan', headers=auth_headers, json={'alasan': 'Di truk cuma 14 karton'}).get_json()['status'] == 'draft'
    assert client.post(u + '/kirim-gudang', headers=auth_headers).status_code == 200
    b = client.get(u, headers=auth_headers).get_json()['baris'][0]
    client.put(u + '/cek', headers=auth_headers, json={str(b['id']): True})
    assert 'sopir' in client.post(u + '/keluar', headers=auth_headers, json={}).get_json()['error']
    r = client.post(u + '/keluar', headers=auth_headers, json={'sopir': 'Budi', 'no_polisi': 'g 1234 ab'})
    assert r.status_code == 200 and r.get_json()['no_polisi'] == 'G 1234 AB'
    assert float(db.session.get(SalesOrderItem, siap['item'].id).quantity_shipped or 0) == 0   # stok/kirim SO tidak disentuh
    d = client.get(u, headers=auth_headers).get_json()
    assert d['amplop'][0]['po_number'] == 'PO-A'
    assert client.put(u + '/amplop', headers=auth_headers, json={'PO-A': True}).get_json()['amplop_cek'] == {'PO-A': True}
    html = client.get(u + '/cetak/surat-jalan', headers=auth_headers).get_json()['html']
    for teks in ('SURAT JALAN BARANG', 'SJ/26/08/0001', '22 Agustus 2026', 'PO-A', 'Batch 1112 13H 26 3933-3948 = 15,38 ctn',
                 'Exp. Agustus 2028', 'Budi', 'G 1234 AB'):
        assert teks in html, teks
    assert '241.3mm' in html.replace(' ', '') or '241.3' in html
    pl = client.get(u + '/cetak/packing-list', headers=auth_headers).get_json()['html']
    assert 'PACKING LIST' in pl and '3933-3948' in pl
    assert client.post(u + '/batal', headers=auth_headers).status_code == 400            # sudah keluar
    assert SuratJalanUji.query.count() == 1


def test_bentuk_ringkas_lewat_ekspedisi(client, auth_headers, siap):
    sj = _buat(client, auth_headers, siap, bentuk='ringkas', ekspedisi='PT INTI PAKET PRIMA', alamat_tujuan='Jl. Ancol 8',
               baris=[{'sales_order_item_id': siap['item'].id, 'po_number': 'PO-A', 'qty': 300, 'berat_kg': 39.04, 'kubikasi_m3': 0.18},
                      {'sales_order_item_id': siap['item'].id, 'po_number': 'PO-B', 'qty': 400, 'berat_kg': 61.2, 'kubikasi_m3': 0.3}]).get_json()
    html = client.get(f"/api/surat-jalan/{sj['id']}/cetak/surat-jalan", headers=auth_headers).get_json()['html']
    for teks in ('PT INTI PAKET PRIMA', 'Alamat lengkap tujuan', 'Jl. Ancol 8', 'FG-SJ', '39,04 kg', '100,24 kg', 'PO PO-B'):
        assert teks in html, teks
