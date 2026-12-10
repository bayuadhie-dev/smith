"""Permintaan Barang -> Kirim Barang -> Terima Barang di Area Produksi.

Dirombak 2026-12-10 atas permintaan pemilik (Lisa minta mirip Accurate):

    Permintaan Barang   produksi minta ke gudang, belum ada stok bergerak
    Kirim Barang        gudang mengeluarkan dari gudang penyimpanan
    Terima Barang       Area Produksi menerimanya - DI SINI "sudah diserahkan"
                        pada permintaan terisi
    Pemakaian Barang    produksi mencatat yang benar-benar dipakai (tahap
                        berikutnya; di situlah Dr BDP / Cr Persediaan)

Sebelumnya tombol "Keluarkan" pada Permintaan Barang memotong stok langsung
dari gudang penyimpanan lewat FIFO sekaligus menjurnalnya sebagai pemakaian:
barangnya lenyap dari sistem tanpa pernah mampir ke Area Produksi (yang di
produksi memang berdiri kosong sepanjang waktu), dan bahan yang baru diantar
sudah terhitung terpakai.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def dunia(db_session):
    from models.material_issue import MaterialIssue, MaterialIssueItem
    from models.product import Material
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    bahan = Material(code='BHN-ALR', name='Rayon Alur', material_type='raw_materials',
                     category='BAHAN BAKU', primary_uom='KG', cost_per_unit=1000, is_active=True)
    gudang = WarehouseZone(code='WH-ALR', name='Gudang Bahan Baku Uji', zone_type='storage',
                           material_type='all')
    produksi = WarehouseZone(code='PROD-ALR', name='Area Produksi Uji', zone_type='production',
                             material_type='all')
    db_session.add_all([bahan, gudang, produksi])
    db_session.commit()
    lok_gudang = WarehouseLocation(zone_id=gudang.id, location_code='ALR-WH-01', rack='R',
                                   level='L', position='P', capacity=99999, capacity_uom='KG')
    lok_produksi = WarehouseLocation(zone_id=produksi.id, location_code='ALR-SPUNLACE', rack='R',
                                     level='L', position='P', capacity=99999, capacity_uom='KG')
    db_session.add_all([lok_gudang, lok_produksi])
    db_session.commit()
    db_session.add(Inventory(material_id=bahan.id, location_id=lok_gudang.id, batch_number='B-1',
                             quantity_on_hand=1000, quantity_available=1000,
                             stock_status='available', is_active=True))
    mi = MaterialIssue(issue_number='MI-ALR-1', issue_date=date.today(), status='approved',
                       requested_by=1)
    db_session.add(mi)
    db_session.commit()
    db_session.add(MaterialIssueItem(material_issue_id=mi.id, line_number=1,
                                     material_id=bahan.id, description='Rayon Alur', uom='KG',
                                     required_quantity=300, issued_quantity=0, status='pending'))
    db_session.commit()
    return {'bahan': bahan, 'gudang': lok_gudang, 'produksi': lok_produksi, 'mi': mi}


def _stok(d, lok):
    from models.warehouse import Inventory
    return sum(float(i.quantity_on_hand or 0) for i in
               Inventory.query.filter_by(material_id=d['bahan'].id, location_id=lok.id).all())


def _kirim_barang(client, headers, d, qty=300):
    r = client.post('/api/stock-transfers', headers=headers, json={
        'from_location_id': d['gudang'].id, 'to_location_id': d['produksi'].id,
        'source_type': 'material_issue', 'source_id': d['mi'].id,
        'lines': [{'material_id': d['bahan'].id, 'item_name': 'Rayon Alur', 'uom': 'KG',
                   'quantity': qty, 'batch_number': 'B-1'}]})
    assert r.status_code == 201, r.get_json()
    tid = r.get_json()['id']
    assert client.post(f'/api/stock-transfers/{tid}/ship', headers=headers,
                       json={}).status_code == 200
    return tid


def _terima_barang(client, headers, tid, qty=None):
    d = client.get(f'/api/stock-transfers/{tid}', headers=headers).get_json()
    baris = [{'line_id': l['id'], 'quantity': qty if qty is not None else l['outstanding']}
             for l in d['lines']]
    return client.post(f'/api/stock-transfers/{tid}/receive', headers=headers,
                       json={'lines': baris})


def test_permintaan_tidak_bisa_dikeluarkan_dari_tombol_lama(client, auth_headers, dunia):
    r = client.put(f'/api/production/material-issues/{dunia["mi"].id}/issue', headers=auth_headers, json={})
    assert r.status_code == 409
    pesan = str(r.get_json())
    assert 'Kirim Barang' in pesan and 'Pemakaian Barang' in pesan
    # Stok gudang tidak boleh berkurang sedikit pun.
    assert _stok(dunia, dunia['gudang']) == pytest.approx(1000)


def test_bahan_sampai_ke_area_produksi_bukan_lenyap(client, auth_headers, dunia):
    tid = _kirim_barang(client, auth_headers, dunia)
    # Sesudah dikirim: keluar dari gudang, belum sampai produksi (di perjalanan).
    assert _stok(dunia, dunia['gudang']) == pytest.approx(700)
    assert _stok(dunia, dunia['produksi']) == 0
    jalan = client.get('/api/stock-transfers/in-transit', headers=auth_headers).get_json()
    assert jalan['total_quantity'] == pytest.approx(300)

    assert _terima_barang(client, auth_headers, tid).status_code == 200
    assert _stok(dunia, dunia['produksi']) == pytest.approx(300), 'bahan harus ada di Area Produksi'
    assert _stok(dunia, dunia['gudang']) == pytest.approx(700)


def test_penerimaan_mengisi_sudah_diserahkan_pada_permintaan(client, auth_headers, dunia):
    from models.material_issue import MaterialIssue

    tid = _kirim_barang(client, auth_headers, dunia)
    mi = db.session.get(MaterialIssue, dunia['mi'].id)
    assert float(mi.items[0].issued_quantity or 0) == 0, 'belum diterima, belum diserahkan'

    _terima_barang(client, auth_headers, tid)
    db.session.expire_all()
    mi = db.session.get(MaterialIssue, dunia['mi'].id)
    assert float(mi.items[0].issued_quantity) == pytest.approx(300)
    assert mi.items[0].status == 'issued'
    assert mi.status == 'issued'
    assert mi.items[0].warehouse_location_id == dunia['produksi'].id


def test_penerimaan_sebagian_membuat_permintaan_sebagian(client, auth_headers, dunia):
    from models.material_issue import MaterialIssue

    tid = _kirim_barang(client, auth_headers, dunia)
    _terima_barang(client, auth_headers, tid, qty=120)
    db.session.expire_all()
    mi = db.session.get(MaterialIssue, dunia['mi'].id)
    assert float(mi.items[0].issued_quantity) == pytest.approx(120)
    assert mi.status == 'partial'
    assert _stok(dunia, dunia['produksi']) == pytest.approx(120)


def test_penerimaan_diulang_tidak_menggandakan_angkanya(client, auth_headers, dunia):
    from models.material_issue import MaterialIssue

    tid = _kirim_barang(client, auth_headers, dunia)
    _terima_barang(client, auth_headers, tid, qty=100)
    _terima_barang(client, auth_headers, tid, qty=100)
    db.session.expire_all()
    mi = db.session.get(MaterialIssue, dunia['mi'].id)
    assert float(mi.items[0].issued_quantity) == pytest.approx(200), 'bukan 100 lalu 300'


def test_sisa_permintaan_memperhitungkan_yang_masih_di_jalan(client, auth_headers, dunia):
    """Dikirim tapi belum diterima: belum tercatat diserahkan, tapi juga tidak
    boleh ditawarkan lagi untuk dikirim ulang."""
    _kirim_barang(client, auth_headers, dunia, qty=300)
    sumber = [s for s in client.get('/api/stock-transfers/sources',
                                    headers=auth_headers).get_json()['sources']
              if s['source_number'] == 'MI-ALR-1']
    assert not sumber, 'seluruh 300 kg sedang di jalan, tidak ada sisa untuk dikirim lagi'


def test_terima_barang_adalah_dokumen_bernomor_sendiri(client, auth_headers, dunia):
    """Terima Barang dokumen tersendiri, bernomor NOMOR KIRIMNYA + "-1".

    Sempat diubah ke seri sendiri (TB/YY/MM/NNN) pada 2026-12-10 atas dugaan
    saya tentang Accurate; tangkapan layar Accurate milik Falmaco menunjukkan
    IT-26/12/007 dan IT-26/12/007-1, jadi dikembalikan ke bentuk berpasangan.
    """
    import re

    tid = _kirim_barang(client, auth_headers, dunia)
    _terima_barang(client, auth_headers, tid)
    d = client.get(f'/api/stock-transfers/{tid}', headers=auth_headers).get_json()
    assert re.fullmatch(r'KB/\d{2}/\d{2}/\d{3}', d['transfer_number'])
    assert d['receipts'][0]['receipt_number'] == f"{d['transfer_number']}-1"


def test_memulai_spk_tidak_lagi_memindahkan_bahan_diam_diam(client, auth_headers, dunia):
    """Blok lama di start_work_order membuat Permintaan Barang sendiri lalu
    memindahkan seluruh kebutuhan BOM tanpa gudang menyerahkan apa pun."""
    import inspect

    from routes import production

    sumber = inspect.getsource(production.start_work_order)
    assert 'fifo' not in sumber.lower()
    assert 'Transfer to production for WO' not in sumber


def test_memulai_spk_lewat_ubah_status_juga_tidak_memotong_stok(client, auth_headers, dunia,
                                                                db_session):
    """Jalur KEDUA yang terlewat waktu rantai ini dirombak: PUT .../status ke
    in_progress dengan auto_deduct memanggil `auto_deduct_materials`, yang
    memotong SELURUH kebutuhan BOM dari `Inventory.query.filter_by(
    material_id=...).first()` - baris stok mana pun yang kebetulan ketemu
    pertama, gudang mana saja, tanpa gudang menyerahkan apa pun dan tanpa
    jurnal.

    "Proses WO/SPK itu harus ngambil stok yang ada di area produksi bukan di
    gudangnya Lisa" (pemilik, 2026-12-10).
    """
    from models.document_management import Document
    from models.product import Product
    from models.production import BillOfMaterials, BOMItem, WorkOrder
    from models.work_order_bom import WorkOrderBOMItem

    produk = Product(code='PRD-AD', name='Produk Auto Deduct',
                     material_type='finished_goods', primary_uom='PCS', is_active=True)
    db_session.add(produk)
    db_session.commit()
    bom = BillOfMaterials(bom_number='BOM-AD-1', product_id=produk.id, is_active=True,
                          batch_size=1, batch_uom='PCS', created_by=1)
    db_session.add(bom)
    db_session.commit()
    db_session.add(BOMItem(bom_id=bom.id, line_number=1, material_id=dunia['bahan'].id,
                           quantity=10, uom='KG', conversion_factor=1))
    wo = WorkOrder(wo_number='WO-AD-1', product_id=produk.id, bom_id=bom.id, quantity=5,
                   uom='PCS', status='released')
    db_session.add(wo)
    db_session.commit()
    db_session.add_all([
        Document(document_number='SPK/AD/1', document_type='spk', document_data={},
                 reference_type='work_order', reference_id=wo.id, status='generated'),
        WorkOrderBOMItem(work_order_id=wo.id, line_number=1, material_id=dunia['bahan'].id,
                         item_name='Rayon Alur', item_type='material',
                         quantity_per_unit=10,
                         quantity_planned=50, uom='KG'),
    ])
    db_session.commit()

    sebelum = _stok(dunia, dunia['gudang'])
    r = client.put(f'/api/production/work-orders/{wo.id}/status', headers=auth_headers,
                   json={'status': 'in_progress', 'auto_deduct': True})
    assert r.status_code == 200, r.get_json()

    # SPK-nya tetap boleh jalan...
    db_session.refresh(wo)
    assert wo.status == 'in_progress'
    # ...tapi tidak sebutir pun stok gudang berkurang.
    assert _stok(dunia, dunia['gudang']) == sebelum
    assert _stok(dunia, dunia['produksi']) == 0

    hasil = r.get_json().get('integration_results', {}).get('material_deduction', {})
    assert hasil.get('skipped') is True
    assert 'Pemakaian Barang' in hasil.get('message', '')


def test_tombol_auto_deduct_tersendiri_juga_ditutup(client, auth_headers, dunia, db_session):
    from models.product import Product
    from models.production import WorkOrder

    produk = Product(code='PRD-AD2', name='Produk Auto Deduct 2',
                     material_type='finished_goods', primary_uom='PCS', is_active=True)
    db_session.add(produk)
    db_session.commit()
    wo = WorkOrder(wo_number='WO-AD-2', product_id=produk.id, quantity=1, uom='PCS',
                   status='released')
    db_session.add(wo)
    db_session.commit()

    sebelum = _stok(dunia, dunia['gudang'])
    r = client.post(f'/api/production/work-orders/{wo.id}/auto-deduct', headers=auth_headers)
    assert r.status_code == 409
    assert 'Pemakaian Barang' in str(r.get_json())
    assert _stok(dunia, dunia['gudang']) == sebelum
