"""Logika Pemindahan & Penerimaan Barang - delapan lubang yang ditutup 2026-12-09.

Semuanya ditemukan saat pemilik minta "coba cek logikanya dulu", dan masing-masing
dibuktikan dulu lewat probe sebelum dibetulkan:

1. barang karantina lebur jadi stok tersedia begitu diterima di gudang tujuan;
2. barang yang diterima masuk ke baris stok nonaktif - hilang dari semua laporan;
3. barang dalam perjalanan tidak ada di gudang mana pun dan pengirimannya tidak
   bisa ditutup kalau tidak sampai;
4. Permintaan Barang yang sudah dikeluarkan masih ditawarkan sebagai sumber;
5. jumlah bebas melebihi sisa dokumen sumbernya (900 atas penerimaan berisi 10);
6. barang jadi tidak bisa dipindah antar gudang sama sekali - padahal Packing
   List itu dokumen pengiriman (nomor karton, bobot, batch per karton), bukan
   serah terima produksi ke gudang;
7. tidak ada tanggal dokumen, mutasinya selalu bertanggal hari pencatatan;
8. layar Penerimaan Barang menampilkan pengirimannya, bukan penerimaannya.
"""
from datetime import date, timedelta

import pytest

from models import db


@pytest.fixture
def gudang(db_session):
    from models.product import Material, Product
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    bahan = Material(code='BHN-LOG', name='Serat Logika', material_type='raw_materials',
                     category='BAHAN BAKU', primary_uom='KG', cost_per_unit=1000, is_active=True)
    fg = Product(code='FG-LOG', name='Tisu Logika', material_type='finished_goods',
                 primary_uom='KARTON', is_active=True)
    za = WarehouseZone(code='WH-LOG-A', name='Gudang A Logika', zone_type='storage', material_type='all')
    zb = WarehouseZone(code='WH-LOG-B', name='Gudang B Logika', zone_type='storage', material_type='all')
    db_session.add_all([bahan, fg, za, zb])
    db_session.commit()
    la = WarehouseLocation(zone_id=za.id, location_code='LOG-A-01', rack='R', level='L', position='P',
                           capacity=10000, capacity_uom='KG')
    lb = WarehouseLocation(zone_id=zb.id, location_code='LOG-B-01', rack='R', level='L', position='P',
                           capacity=10000, capacity_uom='KG')
    db_session.add_all([la, lb])
    db_session.commit()
    db_session.add_all([
        Inventory(material_id=bahan.id, location_id=la.id, batch_number='LOG-1',
                  quantity_on_hand=1000, quantity_available=1000, stock_status='available', is_active=True),
        Inventory(product_id=fg.id, location_id=la.id, batch_number='FG-1',
                  quantity_on_hand=500, quantity_available=500, stock_status='available', is_active=True),
    ])
    db_session.commit()
    return {'bahan': bahan, 'fg': fg, 'la': la, 'lb': lb}


def _buat(client, headers, g, **ubah):
    body = {'from_location_id': g['la'].id, 'to_location_id': g['lb'].id, 'source_type': 'manual',
            'lines': [{'material_id': g['bahan'].id, 'item_name': 'Serat Logika', 'uom': 'KG',
                       'quantity': 100, 'batch_number': 'LOG-1'}]}
    body.update(ubah)
    return client.post('/api/stock-transfers', headers=headers, json=body)


def _kirim(client, headers, tid):
    return client.post(f'/api/stock-transfers/{tid}/ship', headers=headers, json={})


def _terima(client, headers, tid, **ubah):
    d = client.get(f'/api/stock-transfers/{tid}', headers=headers).get_json()
    body = {'lines': [{'line_id': l['id'], 'quantity': l['outstanding']} for l in d['lines']]}
    body.update(ubah)
    return client.post(f'/api/stock-transfers/{tid}/receive', headers=headers, json=body)


def _stok(g, lok, **saring):
    from models.warehouse import Inventory
    q = Inventory.query.filter_by(material_id=g['bahan'].id, location_id=lok.id, **saring)
    return sum(float(r.quantity_on_hand or 0) for r in q.all())


# ── 1. Status stok ikut berjalan ─────────────────────────────────────────────

def test_barang_karantina_tetap_karantina_di_gudang_tujuan(client, auth_headers, gudang, db_session):
    """Dipindah gudang tidak boleh meluluskan barang yang ditahan QC."""
    from models.warehouse import Inventory

    db_session.add_all([
        Inventory(material_id=gudang['bahan'].id, location_id=gudang['la'].id, batch_number='KRN',
                  quantity_on_hand=200, quantity_available=200, stock_status='quarantine', is_active=True),
        Inventory(material_id=gudang['bahan'].id, location_id=gudang['lb'].id, batch_number='KRN',
                  quantity_on_hand=5, quantity_available=5, stock_status='available', is_active=True),
    ])
    db_session.commit()
    tid = _buat(client, auth_headers, gudang,
                lines=[{'material_id': gudang['bahan'].id, 'item_name': 'Serat Logika', 'uom': 'KG',
                        'quantity': 50, 'batch_number': 'KRN'}]).get_json()['id']
    _kirim(client, auth_headers, tid)
    assert _terima(client, auth_headers, tid).status_code == 200

    rows = {r.stock_status: float(r.quantity_on_hand) for r in Inventory.query.filter_by(
        material_id=gudang['bahan'].id, location_id=gudang['lb'].id, batch_number='KRN').all()}
    assert rows == {'available': 5.0, 'quarantine': 50.0}, \
        'barang karantina tidak boleh dijumlahkan ke baris stok tersedia'


# ── 2. Baris stok nonaktif ───────────────────────────────────────────────────

def test_barang_diterima_tidak_masuk_baris_stok_nonaktif(client, auth_headers, gudang, db_session):
    """Baris nonaktif tidak terbaca laporan mana pun - barangnya akan hilang."""
    from models.warehouse import Inventory

    db_session.add(Inventory(material_id=gudang['bahan'].id, location_id=gudang['lb'].id,
                             batch_number='LOG-1', quantity_on_hand=0, quantity_available=0,
                             stock_status='available', is_active=False))
    db_session.commit()
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    assert _terima(client, auth_headers, tid).status_code == 200

    assert _stok(gudang, gudang['lb'], is_active=True) == pytest.approx(100)
    assert _stok(gudang, gudang['lb'], is_active=False) == 0


def test_stok_di_baris_nonaktif_tidak_ikut_dikuras_saat_dikirim(client, auth_headers, gudang, db_session):
    from models.warehouse import Inventory

    db_session.add(Inventory(material_id=gudang['bahan'].id, location_id=gudang['la'].id,
                             batch_number='NONAKTIF', quantity_on_hand=500, quantity_available=500,
                             stock_status='available', is_active=False))
    db_session.commit()
    tid = _buat(client, auth_headers, gudang,
                lines=[{'material_id': gudang['bahan'].id, 'item_name': 'Serat Logika', 'uom': 'KG',
                        'quantity': 300, 'batch_number': 'NONAKTIF'}]).get_json()['id']
    r = _kirim(client, auth_headers, tid)
    assert r.status_code == 400 and 'tidak cukup' in r.get_json()['error']
    assert _stok(gudang, gudang['la'], is_active=False) == pytest.approx(500)


# ── 3. Barang dalam perjalanan ───────────────────────────────────────────────

def test_barang_dalam_perjalanan_bisa_dibaca_jumlahnya(client, auth_headers, gudang):
    """Barangnya tidak dipegang baris stok mana pun, jadi harus ada tempat
    membacanya - kalau tidak, stok fisik dan laporan selisih tanpa sebab."""
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    d = client.get('/api/stock-transfers/in-transit', headers=auth_headers).get_json()
    assert d['total_quantity'] == pytest.approx(100)
    assert d['document_count'] == 1
    assert d['lines'][0]['item_name'] == 'Serat Logika'

    _terima(client, auth_headers, tid)
    assert client.get('/api/stock-transfers/in-transit',
                      headers=auth_headers).get_json()['total_quantity'] == 0


def test_pengiriman_yang_tidak_sampai_bisa_dikembalikan_ke_asal(client, auth_headers, gudang):
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    assert _stok(gudang, gudang['la']) == pytest.approx(900)

    r = client.post(f'/api/stock-transfers/{tid}/return', headers=auth_headers,
                    json={'reason': 'truk tidak sampai, barang kembali ke gudang'})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['status'] == 'returned'
    assert _stok(gudang, gudang['la']) == pytest.approx(1000)
    assert client.get('/api/stock-transfers/in-transit',
                      headers=auth_headers).get_json()['total_quantity'] == 0


def test_pengembalian_wajib_beralasan_dan_hanya_yang_sudah_dikirim(client, auth_headers, gudang):
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    r = client.post(f'/api/stock-transfers/{tid}/return', headers=auth_headers, json={'reason': 'x'})
    assert r.status_code == 400, 'draft belum mengeluarkan barang - batalkan saja'
    _kirim(client, auth_headers, tid)
    assert client.post(f'/api/stock-transfers/{tid}/return', headers=auth_headers,
                       json={}).status_code == 400


def test_sisa_setelah_terima_sebagian_bisa_dikembalikan(client, auth_headers, gudang):
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    d = client.get(f'/api/stock-transfers/{tid}', headers=auth_headers).get_json()
    client.post(f'/api/stock-transfers/{tid}/receive', headers=auth_headers,
                json={'lines': [{'line_id': d['lines'][0]['id'], 'quantity': 40}]})
    r = client.post(f'/api/stock-transfers/{tid}/return', headers=auth_headers,
                    json={'reason': 'sisanya rusak di jalan'})
    assert r.status_code == 200, r.get_json()
    assert _stok(gudang, gudang['la']) == pytest.approx(960)   # 900 + 60 sisa
    assert _stok(gudang, gudang['lb']) == pytest.approx(40)


# ── 4 & 5. Sisa dokumen sumber ───────────────────────────────────────────────

def test_permintaan_yang_sudah_dikeluarkan_tidak_lagi_jadi_sumber(client, auth_headers,
                                                                  gudang, db_session):
    from models.material_issue import MaterialIssue, MaterialIssueItem

    mi = MaterialIssue(issue_number='MI-LOG-1', issue_date=date.today(), status='issued',
                       requested_by=1)
    db_session.add(mi)
    db_session.commit()
    db_session.add(MaterialIssueItem(material_issue_id=mi.id, line_number=1,
                                     material_id=gudang['bahan'].id, description='Serat Logika',
                                     uom='KG', required_quantity=50, issued_quantity=50,
                                     status='issued'))
    db_session.commit()
    sumber = client.get('/api/stock-transfers/sources', headers=auth_headers).get_json()['sources']
    assert not [s for s in sumber if s['source_number'] == 'MI-LOG-1'], \
        'qty-nya sudah dipotong FIFO sebagai pemakaian - menawarkannya lagi berarti pindah dua kali'


def test_permintaan_yang_baru_sebagian_keluar_menawarkan_sisanya_saja(client, auth_headers,
                                                                      gudang, db_session):
    from models.material_issue import MaterialIssue, MaterialIssueItem

    mi = MaterialIssue(issue_number='MI-LOG-2', issue_date=date.today(), status='approved',
                       requested_by=1)
    db_session.add(mi)
    db_session.commit()
    db_session.add(MaterialIssueItem(material_issue_id=mi.id, line_number=1,
                                     material_id=gudang['bahan'].id, description='Serat Logika',
                                     uom='KG', required_quantity=50, issued_quantity=20,
                                     status='partial'))
    db_session.commit()
    sumber = client.get('/api/stock-transfers/sources', headers=auth_headers).get_json()['sources']
    mis = [s for s in sumber if s['source_number'] == 'MI-LOG-2']
    assert mis and mis[0]['lines'][0]['quantity'] == pytest.approx(30)


def _grn(db_session, gudang, nomor='GRN-LOG-1', qty=10, lokasi=None):
    from models.purchasing import GoodsReceivedNote, GRNItem, Supplier

    sup = Supplier.query.filter_by(code='SUP-LOG').first()
    if not sup:
        sup = Supplier(code='SUP-LOG', company_name='Pemasok Logika', is_active=True)
        db_session.add(sup)
        db_session.commit()
    g = GoodsReceivedNote(grn_number=nomor, supplier_id=sup.id, receipt_date=date.today(),
                          status='approved')
    db_session.add(g)
    db_session.commit()
    db_session.add(GRNItem(grn_id=g.id, material_id=gudang['bahan'].id, item_name='Serat Logika',
                           uom='KG', quantity_ordered=qty, quantity_received=qty,
                           quantity_accepted=qty, location_id=(lokasi or gudang['la']).id,
                           batch_number='LOG-1'))
    db_session.commit()
    return g


def test_tidak_bisa_memindahkan_lebih_dari_sisa_dokumen_sumbernya(client, auth_headers,
                                                                  gudang, db_session):
    g = _grn(db_session, gudang, qty=10)
    r = _buat(client, auth_headers, gudang, source_type='grn', source_id=g.id,
              lines=[{'material_id': gudang['bahan'].id, 'item_name': 'Serat Logika', 'uom': 'KG',
                      'quantity': 900, 'batch_number': 'LOG-1'}])
    assert r.status_code == 400
    assert 'sisa yang belum dipindahkan' in r.get_json()['error']


def test_pemindahan_kedua_hanya_boleh_sebesar_sisanya(client, auth_headers, gudang, db_session):
    g = _grn(db_session, gudang, nomor='GRN-LOG-2', qty=10)
    isian = {'source_type': 'grn', 'source_id': g.id,
             'lines': [{'material_id': gudang['bahan'].id, 'item_name': 'Serat Logika',
                        'uom': 'KG', 'quantity': 6, 'batch_number': 'LOG-1'}]}
    assert _buat(client, auth_headers, gudang, **isian).status_code == 201
    r = _buat(client, auth_headers, gudang, **isian)
    assert r.status_code == 400 and 'hanya 4' in r.get_json()['error']


def test_penerimaan_dengan_barang_di_dua_gudang_dipecah_per_gudang(client, auth_headers,
                                                                   gudang, db_session):
    """Dulu lokasi item pertama dipakai untuk semua baris, jadi baris dari gudang
    lain pasti gagal saat dikirim tanpa petunjuk apa pun."""
    from models.purchasing import GRNItem

    g = _grn(db_session, gudang, nomor='GRN-LOG-3', qty=10)
    db_session.add(GRNItem(grn_id=g.id, material_id=gudang['bahan'].id, item_name='Serat Logika',
                           uom='KG', quantity_ordered=7, quantity_received=7, quantity_accepted=7,
                           location_id=gudang['lb'].id, batch_number='LOG-1'))
    db_session.commit()
    sumber = [s for s in client.get('/api/stock-transfers/sources',
                                    headers=auth_headers).get_json()['sources']
              if s['source_id'] == g.id and s['source_type'] == 'grn']
    assert len(sumber) == 2, 'satu penerimaan di dua gudang harus jadi dua sumber'
    assert {s['from_location_id'] for s in sumber} == {gudang['la'].id, gudang['lb'].id}
    assert len({s['key'] for s in sumber}) == 2, 'kuncinya harus beda, kalau sama layar akan tertukar'


# ── 6. Barang jadi ───────────────────────────────────────────────────────────

def test_barang_jadi_boleh_dipindah_antar_gudang(client, auth_headers, gudang):
    """Packing List itu dokumen PENGIRIMAN - pemeriksaan per karton (nomor
    karton, bobot, batch di karton), bukan serah terima produksi ke gudang.
    Mewajibkannya membuat relokasi barang jadi tidak mungkin dilakukan."""
    r = _buat(client, auth_headers, gudang,
              lines=[{'product_id': gudang['fg'].id, 'item_name': 'Tisu Logika', 'uom': 'KARTON',
                      'quantity': 10, 'batch_number': 'FG-1'}])
    assert r.status_code == 201, r.get_json()
    tid = r.get_json()['id']
    assert _kirim(client, auth_headers, tid).status_code == 200
    assert _terima(client, auth_headers, tid).status_code == 200

    from models.warehouse import Inventory
    tujuan = Inventory.query.filter_by(product_id=gudang['fg'].id,
                                       location_id=gudang['lb'].id).first()
    assert tujuan and float(tujuan.quantity_on_hand) == pytest.approx(10)


# ── 7. Tanggal dokumen ───────────────────────────────────────────────────────

def test_pemindahan_kemarin_tercatat_bertanggal_kemarin(client, auth_headers, gudang):
    from models.wms_advanced import InventoryTransaction

    kemarin = date.today() - timedelta(days=1)
    tid = _buat(client, auth_headers, gudang,
                transfer_date=kemarin.isoformat()).get_json()['id']
    _kirim(client, auth_headers, tid)
    tr = InventoryTransaction.query.filter_by(reference_type='stock_transfer',
                                              transaction_type='transfer_out').first()
    assert tr.transaction_date.date() == kemarin, 'mutasinya harus ikut tanggal dokumennya'


def test_nomor_ikut_tanggal_dokumennya(client, auth_headers, gudang):
    tgl = date.today().replace(day=1)
    no = _buat(client, auth_headers, gudang, transfer_date=tgl.isoformat()).get_json()['transfer_number']
    assert no.startswith(f'KB/{tgl:%y}/{tgl:%m}/')


def test_tanggal_masa_depan_ditolak(client, auth_headers, gudang):
    besok = (date.today() + timedelta(days=1)).isoformat()
    assert _buat(client, auth_headers, gudang, transfer_date=besok).status_code == 400


def test_tanggal_terima_tidak_boleh_mendahului_pengiriman(client, auth_headers, gudang):
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    r = _terima(client, auth_headers, tid,
                receipt_date=(date.today() - timedelta(days=3)).isoformat())
    assert r.status_code == 400


# ── 8. Layar penerimaan ──────────────────────────────────────────────────────

def test_daftar_penerimaan_memuat_dokumen_penerimaannya(client, auth_headers, gudang):
    """Nomor penerimaannya = NOMOR KIRIM + "-1", dan bertanggal TERIMA.

    Sempat saya ubah ke seri sendiri (TB/YY/MM/NNN) pada 2026-12-10 atas dugaan
    bahwa begitulah Accurate membentuknya. Tangkapan layar Accurate milik
    Falmaco menunjukkan sebaliknya - kirimnya IT-26/12/007, terimanya
    IT-26/12/007-1 - jadi dikembalikan, dan tes ini sekarang menjaga yang benar.
    """
    kemarin = (date.today() - timedelta(days=1))
    tid = _buat(client, auth_headers, gudang,
                transfer_date=kemarin.isoformat()).get_json()['id']
    _kirim(client, auth_headers, tid)
    nomor = client.get(f'/api/stock-transfers/{tid}', headers=auth_headers).get_json()['transfer_number']
    _terima(client, auth_headers, tid, receipt_date=date.today().isoformat())

    rows = client.get('/api/stock-transfers/receipts?origin=transfer',
                      headers=auth_headers).get_json()['receipts']
    penerimaan = [r for r in rows if r['number'] == f'{nomor}-1']
    assert penerimaan, 'dokumen penerimaannya tidak muncul di layar Terima Barang'
    assert penerimaan[0]['source_number'] == nomor
    assert penerimaan[0]['date'] == date.today().isoformat()


def test_penerimaan_kedua_bernomor_lanjutan(client, auth_headers, gudang):
    """Diterima dua kali = dua dokumen terima: -1 lalu -2."""
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    nomor = client.get(f'/api/stock-transfers/{tid}', headers=auth_headers).get_json()['transfer_number']
    baris = client.get(f'/api/stock-transfers/{tid}', headers=auth_headers).get_json()['lines'][0]
    _terima(client, auth_headers, tid, lines=[{'line_id': baris['id'], 'quantity': 40}])
    _terima(client, auth_headers, tid, lines=[{'line_id': baris['id'], 'quantity': 60}])

    d = client.get(f'/api/stock-transfers/{tid}', headers=auth_headers).get_json()
    assert [r['receipt_number'] for r in d['receipts']] == [f'{nomor}-1', f'{nomor}-2']


def test_kiriman_yang_menunggu_tetap_muncul_untuk_diambil(client, auth_headers, gudang):
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    nomor = client.get(f'/api/stock-transfers/{tid}', headers=auth_headers).get_json()['transfer_number']
    rows = client.get('/api/stock-transfers/receipts?origin=transfer',
                      headers=auth_headers).get_json()['receipts']
    assert [r for r in rows if r['number'] == nomor and r['status'] == 'shipped']


def test_penerimaan_di_gudang_lain_terbaca_apa_adanya(client, auth_headers, gudang, db_session):
    """Penerimaan boleh dialihkan, tapi daftarnya tidak boleh menyebut tujuan
    rencana yang sudah tidak benar."""
    from models.warehouse import WarehouseLocation

    lc = WarehouseLocation(zone_id=gudang['lb'].zone_id, location_code='LOG-C-01', rack='R',
                           level='L', position='P', capacity=1000, capacity_uom='KG')
    db_session.add(lc)
    db_session.commit()
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    _terima(client, auth_headers, tid, to_location_id=lc.id)

    d = client.get(f'/api/stock-transfers/{tid}', headers=auth_headers).get_json()
    assert any('LOG-C-01' in x for x in d['received_locations'])
    rows = client.get('/api/stock-transfers/receipts?origin=transfer',
                      headers=auth_headers).get_json()['receipts']
    diterima = [r for r in rows if '-1' in (r['number'] or '')][0]
    assert 'LOG-C-01' in (diterima['to_label'] or '')


# ── Isian ngawur ─────────────────────────────────────────────────────────────

def test_barang_yang_tidak_ada_ditolak_dengan_pesan_jelas(client, auth_headers, gudang):
    r = _buat(client, auth_headers, gudang,
              lines=[{'material_id': 999999, 'item_name': 'Hantu', 'uom': 'KG', 'quantity': 5}])
    assert r.status_code == 400
    assert 'tidak ditemukan' in r.get_json()['error']


def test_gudang_nonaktif_ditolak(client, auth_headers, gudang, db_session):
    gudang['lb'].is_active = False
    db_session.commit()
    r = _buat(client, auth_headers, gudang)
    assert r.status_code == 400 and 'tidak aktif' in r.get_json()['error']


# ── Laporan: barang dalam perjalanan punya kolomnya sendiri ──────────────────

def test_laporan_per_gudang_menampilkan_kolom_dalam_perjalanan(client, auth_headers, gudang):
    """Gudang asal sudah berkurang saat dikirim. Tanpa kolom ini, totalnya turun
    tanpa sebab yang kelihatan di laporan."""
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)

    r = client.get('/api/finance/reports/inventory-by-warehouse', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert any(z['id'] == 'jalan' for z in d['zones']), 'kolom Dalam perjalanan tidak muncul'
    baris = [x for x in d['rows'] if x['code'] == 'BHN-LOG']
    assert baris and baris[0]['by_zone']['jalan']['qty'] == pytest.approx(100)


def test_kolom_dalam_perjalanan_hilang_setelah_barangnya_diterima(client, auth_headers, gudang):
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    _terima(client, auth_headers, tid)
    d = client.get('/api/finance/reports/inventory-by-warehouse', headers=auth_headers).get_json()
    assert not any(z['id'] == 'jalan' for z in d['zones'])


def test_yang_dikembalikan_ke_asal_tidak_dihitung_di_perjalanan(client, auth_headers, gudang):
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    client.post(f'/api/stock-transfers/{tid}/return', headers=auth_headers,
                json={'reason': 'tidak sampai'})
    d = client.get('/api/finance/reports/inventory-by-warehouse', headers=auth_headers).get_json()
    assert not any(z['id'] == 'jalan' for z in d['zones'])


# ── Layar harus menjawab "apa yang dipindah" ─────────────────────────────────

def test_daftar_gudang_menyebut_isinya(client, auth_headers, gudang):
    """Pemilik membuka layar pemindahan, memilih Gudang Spunlace, dan layarnya
    diam saja - gudang itu memang kosong, tapi tidak ada yang memberi tahu
    sebelum dipilih (2026-12-09)."""
    r = client.get('/api/stock-transfers/locations', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    lokasi = {l['label']: l for l in r.get_json()['locations']}

    terisi = lokasi['Gudang A Logika / LOG-A-01']
    assert terisi['item_count'] == 2 and terisi['total_qty'] == pytest.approx(1500)
    kosong = lokasi['Gudang B Logika / LOG-B-01']
    assert kosong['item_count'] == 0 and kosong['total_qty'] == 0


def test_daftar_gudang_menyebut_jenis_zonanya(client, auth_headers, gudang, db_session):
    """Kirim Barang atas Permintaan Barang harus bermuara di Area Produksi.

    Layarnya tidak bisa membedakan gudang penyimpanan dari area produksi tanpa
    jenis zonanya, jadi bahan gampang dikirim ke gudang lain dan di sana tidak
    akan pernah bisa dicatat sebagai dipakai.
    """
    from models.warehouse import WarehouseLocation, WarehouseZone

    zp = WarehouseZone(code='PROD-LOG', name='Area Produksi Logika', zone_type='production',
                       material_type='all')
    db_session.add(zp)
    db_session.commit()
    db_session.add(WarehouseLocation(zone_id=zp.id, location_code='LOG-PROD-01', rack='R',
                                     level='L', position='P', capacity=10, capacity_uom='KG'))
    db_session.commit()

    lokasi = {l['label']: l for l in client.get('/api/stock-transfers/locations',
                                                headers=auth_headers).get_json()['locations']}
    assert lokasi['Area Produksi Logika / LOG-PROD-01']['zone_type'] == 'production'
    assert lokasi['Gudang A Logika / LOG-A-01']['zone_type'] == 'storage'


def test_gudang_dengan_stok_nol_dihitung_kosong(client, auth_headers, gudang, db_session):
    from models.warehouse import Inventory

    db_session.add(Inventory(material_id=gudang['bahan'].id, location_id=gudang['lb'].id,
                             batch_number='NOL', quantity_on_hand=0, quantity_available=0,
                             stock_status='available', is_active=True))
    db_session.commit()
    lokasi = {l['label']: l for l in client.get('/api/stock-transfers/locations',
                                                headers=auth_headers).get_json()['locations']}
    assert lokasi['Gudang B Logika / LOG-B-01']['item_count'] == 0


def test_mutasi_bisa_disaring_per_gudang(client, auth_headers, gudang):
    """Rincian mutasi per GUDANG, bukan per lokasi rak.

    Saringannya dulu hanya menerima satu lokasi; satu gudang di Fengsheng punya
    beberapa lokasi, jadi "mutasi Gudang A" harus dicari beberapa kali dan yang
    membacanya harus hafal lokasi mana milik gudang mana (diminta pemilik
    2026-12-10).
    """
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    _terima(client, auth_headers, tid)

    zona_a = gudang['la'].zone_id
    r = client.get('/api/wms/transactions', headers=auth_headers,
                   query_string={'zone_id': zona_a, 'per_page': 100})
    assert r.status_code == 200, r.get_json()
    baris = r.get_json()['transactions']
    assert baris, 'mutasi gudang asal tidak terbaca'
    kode = gudang['la'].location_code
    assert all(kode in (t.get('from_location'), t.get('to_location')) for t in baris)

    # Gudang yang tidak punya mutasi sama sekali harus kosong, bukan seluruh tabel.
    from models.warehouse import WarehouseLocation, WarehouseZone
    zc = WarehouseZone(code='WH-LOG-C', name='Gudang C Logika', zone_type='storage',
                       material_type='all')
    db.session.add(zc)
    db.session.commit()
    db.session.add(WarehouseLocation(zone_id=zc.id, location_code='LOG-C-01', rack='R', level='L',
                                     position='P', capacity=10, capacity_uom='KG'))
    db.session.commit()
    kosong = client.get('/api/wms/transactions', headers=auth_headers,
                        query_string={'zone_id': zc.id}).get_json()
    assert kosong['transactions'] == []


def test_ringkasan_mutasi_ikut_saringan_gudang(client, auth_headers, gudang):
    """Ringkasan di atas tabel memakai saringan yang sama - kalau tidak,
    totalnya bercerita lain dari baris di bawahnya."""
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)

    from models.warehouse import WarehouseLocation, WarehouseZone
    zd = WarehouseZone(code='WH-LOG-D', name='Gudang D Logika', zone_type='storage',
                       material_type='all')
    db.session.add(zd)
    db.session.commit()
    db.session.add(WarehouseLocation(zone_id=zd.id, location_code='LOG-D-01', rack='R', level='L',
                                     position='P', capacity=10, capacity_uom='KG'))
    db.session.commit()

    punya = client.get('/api/wms/transactions/summary', headers=auth_headers,
                       query_string={'zone_id': gudang['la'].zone_id}).get_json()
    tidak = client.get('/api/wms/transactions/summary', headers=auth_headers,
                       query_string={'zone_id': zd.id}).get_json()
    assert punya['total_out'] > 0
    assert tidak['total_in'] == 0 and tidak['total_out'] == 0


@pytest.fixture
def area_produksi(db_session, gudang):
    """Satu Area Produksi berisi sisa bahan, siap dikembalikan ke gudang."""
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    zp = WarehouseZone(code='PROD-KBL', name='Area Produksi Kembali', zone_type='production',
                       material_type='all')
    db_session.add(zp)
    db_session.commit()
    lp = WarehouseLocation(zone_id=zp.id, location_code='KBL-SPUNLACE', rack='R', level='L',
                           position='P', capacity=9999, capacity_uom='KG')
    db_session.add(lp)
    db_session.commit()
    db_session.add(Inventory(material_id=gudang['bahan'].id, location_id=lp.id,
                             batch_number='SISA-1', quantity_on_hand=40, quantity_available=40,
                             stock_status='available', is_active=True))
    db_session.commit()
    return lp


def _kembalikan(client, headers, gudang, area, **ubah):
    body = {'source_type': 'production_return', 'handover_reference': 'FPB-001',
            'from_location_id': area.id, 'to_location_id': gudang['la'].id,
            'lines': [{'material_id': gudang['bahan'].id, 'item_name': 'Serat Logika',
                       'uom': 'KG', 'quantity': 15, 'batch_number': 'SISA-1'}]}
    body.update(ubah)
    return client.post('/api/stock-transfers', headers=headers, json=body)


def test_pengembalian_dari_produksi_baru_masuk_setelah_gudang_menerima(
        client, auth_headers, gudang, area_produksi):
    """Produksi menyerahkan sisa bahan; GUDANG yang menerimanya.

    "Barang hanya dipindahkan dan diterima oleh pihak gudang setelah pihak
    produksi menyerahkan barang fisik dan dokumen pendukung" (pemilik,
    2026-12-10) - jadi pengembalian tidak boleh langsung menambah stok gudang.
    """
    r = _kembalikan(client, auth_headers, gudang, area_produksi)
    assert r.status_code == 201, r.get_json()
    d = r.get_json()
    tid = d['id']
    assert d['status'] == 'draft'
    assert d['source_number'] == 'Form Pengembalian FPB-001'
    assert _stok(gudang, gudang['la'], batch_number='SISA-1') == 0, 'gudang belum menerima apa pun'

    _kirim(client, auth_headers, tid)
    assert _stok(gudang, area_produksi, batch_number='SISA-1') == pytest.approx(25)
    assert _stok(gudang, gudang['la'], batch_number='SISA-1') == 0, 'masih di perjalanan'

    _terima(client, auth_headers, tid)
    assert _stok(gudang, gudang['la'], batch_number='SISA-1') == pytest.approx(15)


def test_pengembalian_wajib_menyebut_nomor_formnya(client, auth_headers, gudang, area_produksi):
    r = _kembalikan(client, auth_headers, gudang, area_produksi, handover_reference='')
    assert r.status_code == 400
    assert 'form pengembalian' in r.get_json()['error']


def test_pengembalian_harus_berangkat_dari_area_produksi(client, auth_headers, gudang,
                                                         area_produksi):
    """Dari gudang ke gudang itu pemindahan biasa, bukan pengembalian produksi."""
    r = _kembalikan(client, auth_headers, gudang, area_produksi,
                    from_location_id=gudang['la'].id, to_location_id=gudang['lb'].id)
    assert r.status_code == 400
    assert 'Area Produksi' in r.get_json()['error']


def test_pengembalian_tidak_boleh_ke_area_produksi_lain(client, auth_headers, gudang,
                                                        area_produksi, db_session):
    from models.warehouse import WarehouseLocation, WarehouseZone

    z2 = WarehouseZone(code='PROD-KBL2', name='Area Produksi Kembali 2', zone_type='production',
                       material_type='all')
    db_session.add(z2)
    db_session.commit()
    l2 = WarehouseLocation(zone_id=z2.id, location_code='KBL-EPD', rack='R', level='L',
                           position='P', capacity=10, capacity_uom='KG')
    db_session.add(l2)
    db_session.commit()

    r = _kembalikan(client, auth_headers, gudang, area_produksi, to_location_id=l2.id)
    assert r.status_code == 400
    assert 'gudang penyimpanan' in r.get_json()['error']


def test_pengembalian_tidak_boleh_lebih_dari_isi_areanya(client, auth_headers, gudang,
                                                         area_produksi):
    r = _kembalikan(client, auth_headers, gudang, area_produksi,
                    lines=[{'material_id': gudang['bahan'].id, 'item_name': 'Serat Logika',
                            'uom': 'KG', 'quantity': 500, 'batch_number': 'SISA-1'}])
    tid = r.get_json().get('id')
    assert r.status_code == 201, r.get_json()
    # Dokumennya boleh dibuat; yang dijaga adalah saat barangnya betul-betul keluar.
    k = _kirim(client, auth_headers, tid)
    assert k.status_code == 400
    assert _stok(gudang, area_produksi, batch_number='SISA-1') == pytest.approx(40)


# ── Layar Mutasi (WMS) ───────────────────────────────────────────────────────

def test_mutasi_pemindahan_berkode_gerakan_311(client, auth_headers, gudang):
    """Di layar Mutasi, pemindahan harus terbaca sebagai gerakan 311 - bukan
    "999 - Lainnya". Dulu hanya tipe 'transfer' gaya lama yang dikenali,
    padahal layar Pemindahan Barang menulis transfer_out/transfer_in."""
    from models.wms_advanced import InventoryTransaction

    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    _terima(client, auth_headers, tid)
    kode = {t.transaction_type: t.movement_type for t in
            InventoryTransaction.query.filter_by(reference_type='stock_transfer').all()}
    assert kode == {'transfer_out': '311', 'transfer_in': '311'}, kode


def test_pengembalian_kiriman_juga_berkode_311(client, auth_headers, gudang):
    from models.wms_advanced import InventoryTransaction

    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    client.post(f'/api/stock-transfers/{tid}/return', headers=auth_headers,
                json={'reason': 'tidak sampai'})
    t = InventoryTransaction.query.filter_by(reference_type='stock_transfer_return').first()
    assert t and t.movement_type == '311'


# ── Satu daftar berisi Kirim DAN Terima (bentuk Accurate) ───────────────────

def test_daftar_pemindahan_memuat_kirim_dan_terima_sekaligus(client, auth_headers, gudang):
    """Di Accurate dokumen Kirim dan Terima ada di SATU layar, dibedakan kolom
    "Tipe Proses", dan nomornya berpasangan. Layar kita memisahnya jadi dua tab,
    jadi "sudah dikirim, sudah diterima belum?" harus dijawab pindah tab."""
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    nomor = client.get(f'/api/stock-transfers/{tid}', headers=auth_headers).get_json()['transfer_number']
    _terima(client, auth_headers, tid)

    r = client.get('/api/stock-transfers/pemindahan', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    baris = {b['number']: b for b in r.get_json()['rows']}

    kirim = baris[nomor]
    assert kirim['tipe_proses'] == 'Kirim Barang'
    assert kirim['status_pengiriman'] == 'Diterima Seluruhnya'
    # Gudang = yang MELAKUKAN, lawannya di kolom Gudang Tujuan/Dari.
    assert 'LOG-A-01' in kirim['gudang'] and 'LOG-B-01' in kirim['lawan']

    terima = baris[f'{nomor}-1']
    assert terima['tipe_proses'] == 'Terima Barang'
    assert 'LOG-B-01' in terima['gudang'] and 'LOG-A-01' in terima['lawan']
    # Yang punya status pengiriman adalah kirimannya, bukan terimanya.
    assert terima['status_pengiriman'] == '-'


def test_daftar_pemindahan_bisa_disaring_per_tipe_proses(client, auth_headers, gudang):
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    _terima(client, auth_headers, tid)

    hanya_kirim = client.get('/api/stock-transfers/pemindahan?tipe=kirim',
                             headers=auth_headers).get_json()['rows']
    hanya_terima = client.get('/api/stock-transfers/pemindahan?tipe=terima',
                              headers=auth_headers).get_json()['rows']
    assert hanya_kirim and all(b['tipe_proses'] == 'Kirim Barang' for b in hanya_kirim)
    assert hanya_terima and all(b['tipe_proses'] == 'Terima Barang' for b in hanya_terima)


def test_daftar_pemindahan_bisa_disaring_per_gudang(client, auth_headers, gudang, db_session):
    from models.warehouse import WarehouseLocation, WarehouseZone

    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)

    zc = WarehouseZone(code='WH-LOG-X', name='Gudang X Logika', zone_type='storage',
                       material_type='all')
    db_session.add(zc)
    db_session.commit()
    db_session.add(WarehouseLocation(zone_id=zc.id, location_code='LOG-X-01', rack='R', level='L',
                                     position='P', capacity=10, capacity_uom='KG'))
    db_session.commit()

    punya = client.get(f'/api/stock-transfers/pemindahan?zone_id={gudang["la"].zone_id}',
                       headers=auth_headers).get_json()['rows']
    kosong = client.get(f'/api/stock-transfers/pemindahan?zone_id={zc.id}',
                        headers=auth_headers).get_json()['rows']
    assert punya and not kosong


def test_daftar_pemindahan_menyaring_status_pengiriman(client, auth_headers, gudang):
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)

    menunggu = client.get('/api/stock-transfers/pemindahan?status=shipped',
                          headers=auth_headers).get_json()['rows']
    sudah = client.get('/api/stock-transfers/pemindahan?status=received',
                       headers=auth_headers).get_json()['rows']
    assert menunggu and all(b['status_pengiriman'] == 'Menunggu diterima' for b in menunggu)
    assert not sudah


def test_kategori_barang_ikut_terbaca_di_baris_pemindahan(client, auth_headers, gudang):
    """Kolom "Kategori Barang" ada di tabel Pemindahan Barang Accurate, dan
    formulir Terima Barang membacanya dari sini."""
    tid = _buat(client, auth_headers, gudang).get_json()['id']
    d = client.get(f'/api/stock-transfers/{tid}', headers=auth_headers).get_json()
    assert d['lines'][0]['category'] == 'BAHAN BAKU'


def test_penerimaan_bisa_diarahkan_ke_gudang_lain_lewat_formulirnya(client, auth_headers,
                                                                    gudang, db_session):
    """Formulir Terima Barang menanyakan "Gudang" penerimaannya sendiri, jadi
    barang yang ternyata dibongkar di gudang lain tetap tercatat apa adanya."""
    from models.warehouse import WarehouseLocation, WarehouseZone

    zc = WarehouseZone(code='WH-LOG-T', name='Gudang T Logika', zone_type='storage',
                       material_type='all')
    db_session.add(zc)
    db_session.commit()
    lain = WarehouseLocation(zone_id=zc.id, location_code='LOG-T-01', rack='R', level='L',
                             position='P', capacity=1000, capacity_uom='KG')
    db_session.add(lain)
    db_session.commit()

    tid = _buat(client, auth_headers, gudang).get_json()['id']
    _kirim(client, auth_headers, tid)
    r = _terima(client, auth_headers, tid, to_location_id=lain.id)
    assert r.status_code == 200, r.get_json()

    assert _stok(gudang, lain) == pytest.approx(100)
    assert _stok(gudang, gudang['lb']) == 0, 'tujuan rencana tidak ikut terisi'
