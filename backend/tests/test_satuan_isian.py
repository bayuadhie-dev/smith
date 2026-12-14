"""Satuan pada Permintaan & Pemindahan Barang mengikuti master barangnya.

Temuan UAT 2026-12-14: "satuan yang muncul di inputan harus berdasarkan
satuan yang dipilih dari master barang. Misal di master dipilih Pcs dan Roll
maka yang muncul hanya Pcs dan Roll, tidak semua."

Sebelumnya kedua formulir tidak punya pilihan satuan sama sekali, dan route-nya
menerima teks `uom` apa adanya: "2" dengan uom "ROL" tersimpan sebagai 2 dalam
satuan stok PCS. Sekarang yang dipilih disimpan terpisah (entered_*) dan jumlah
dasarnya dihitung server.
"""
from datetime import date

import pytest


@pytest.fixture
def isolasi(db_session):
    from models.product import Material, Product
    from models.uom import UnitOfMeasure, UoMConversion
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    u = {k: UnitOfMeasure(code=k, name=k, category='unit') for k in ('PCS', 'ROL', 'BOX', 'INR')}
    db_session.add_all(u.values())
    m = Material(code='ISO-SAT', name='Isolasi Satuan', material_type='raw_materials',
                 category='packaging', primary_uom='PCS', secondary_uom='ROL',
                 cost_per_unit=10, is_active=True)
    lain = Product(code='PRD-SAT', name='Produk Lain', material_type='finished_goods',
                   primary_uom='PCS', is_active=True)
    za = WarehouseZone(code='WH-SAT-A', name='Gudang Satuan A', zone_type='storage', material_type='all')
    zb = WarehouseZone(code='WH-SAT-B', name='Gudang Satuan B', zone_type='storage', material_type='all')
    db_session.add_all([m, lain, za, zb])
    db_session.commit()
    db_session.add_all([
        # milik barang ini: 1 ROL = 8000 PCS
        UoMConversion(from_uom_id=u['ROL'].id, to_uom_id=u['PCS'].id, conversion_factor=8000,
                      material_id=m.id, is_active=True),
        # konversi UMUM yang tidak pernah dipilih di master barang ini
        UoMConversion(from_uom_id=u['BOX'].id, to_uom_id=u['PCS'].id, conversion_factor=50, is_active=True),
        # milik produk LAIN
        UoMConversion(from_uom_id=u['INR'].id, to_uom_id=u['PCS'].id, conversion_factor=100,
                      product_id=lain.id, is_active=True),
    ])
    la = WarehouseLocation(zone_id=za.id, location_code='SAT-A-01', rack='R', level='L', position='P',
                           capacity=999999, capacity_uom='PCS')
    lb = WarehouseLocation(zone_id=zb.id, location_code='SAT-B-01', rack='R', level='L', position='P',
                           capacity=999999, capacity_uom='PCS')
    db_session.add_all([la, lb])
    db_session.commit()
    db_session.add(Inventory(material_id=m.id, location_id=la.id, batch_number='SAT-1',
                             quantity_on_hand=40000, quantity_available=40000,
                             stock_status='available', is_active=True))
    db_session.commit()
    return {'m': m, 'za': za, 'zb': zb, 'la': la, 'lb': lb}


def test_pilihan_satuan_hanya_dari_master_barang(client, auth_headers, isolasi):
    r = client.get(f'/api/production/material-issues/satuan?material_id={isolasi["m"].id}',
                   headers=auth_headers)
    assert r.status_code == 200
    opsi = {o['code']: o['factor'] for o in r.get_json()['options']}
    assert opsi == {'PCS': 1.0, 'ROL': 8000.0}       # bukan BOX umum, bukan INR produk lain


def _minta(client, h, g, baris):
    return client.post('/api/production/material-issues', headers=h, json={
        'from_zone_id': g['za'].id, 'issue_date': date.today().isoformat(), 'items': [baris]})


def test_permintaan_dalam_rol_tersimpan_sebagai_pcs(client, auth_headers, isolasi):
    from models.material_issue import MaterialIssueItem

    r = _minta(client, auth_headers, isolasi, {
        'material_id': isolasi['m'].id, 'description': 'Isolasi Satuan',
        'required_quantity': 2, 'entered_qty': 2, 'entered_uom': 'ROL'})
    assert r.status_code == 201, r.get_json()
    it = MaterialIssueItem.query.one()
    assert float(it.required_quantity) == 16000 and it.uom == 'PCS'
    assert float(it.entered_qty) == 2 and it.entered_uom == 'ROL'


def test_permintaan_dengan_satuan_di_luar_master_ditolak(client, auth_headers, isolasi):
    r = _minta(client, auth_headers, isolasi, {
        'material_id': isolasi['m'].id, 'required_quantity': 2, 'entered_qty': 2, 'entered_uom': 'BOX'})
    assert r.status_code == 400
    assert 'BOX' in str(r.get_json()) and 'PCS, ROL' in str(r.get_json())


def test_nama_barang_yang_diubah_ikut_tersimpan(client, auth_headers, isolasi):
    from models.material_issue import MaterialIssueItem

    r = _minta(client, auth_headers, isolasi, {
        'material_id': isolasi['m'].id, 'description': 'Isolasi bening 2" untuk lakban karton',
        'required_quantity': 5, 'uom': 'PCS'})
    assert r.status_code == 201, r.get_json()
    assert MaterialIssueItem.query.one().description == 'Isolasi bening 2" untuk lakban karton'


def _pindah(client, h, g, **baris):
    l = {'material_id': g['m'].id, 'item_name': 'Isolasi Satuan', 'quantity': 1, 'batch_number': 'SAT-1'}
    l.update(baris)
    return client.post('/api/stock-transfers', headers=h, json={
        'from_location_id': g['la'].id, 'to_location_id': g['lb'].id, 'source_type': 'manual', 'lines': [l]})


def test_pemindahan_dalam_rol_memindah_stok_dalam_pcs(client, auth_headers, isolasi):
    from models.warehouse import Inventory

    r = _pindah(client, auth_headers, isolasi, quantity=2, entered_qty=2, entered_uom='ROL',
                item_name='Isolasi bening (diubah)')
    assert r.status_code == 201, r.get_json()
    l = r.get_json()['lines'][0]
    assert l['quantity'] == 16000 and l['uom'] == 'PCS'
    assert l['entered_qty'] == 2 and l['entered_uom'] == 'ROL'
    assert l['item_name'] == 'Isolasi bening (diubah)'

    assert client.post(f'/api/stock-transfers/{r.get_json()["id"]}/ship', headers=auth_headers,
                       json={}).status_code == 200
    sisa = Inventory.query.filter_by(material_id=isolasi['m'].id, location_id=isolasi['la'].id).one()
    assert float(sisa.quantity_on_hand) == 24000


def test_pemindahan_dengan_satuan_di_luar_master_ditolak(client, auth_headers, isolasi):
    r = _pindah(client, auth_headers, isolasi, quantity=1, entered_qty=1, entered_uom='INR')
    assert r.status_code == 400
    assert 'INR' in r.get_json()['error']


def test_cetakan_menyebut_satuan_yang_diisi(client, auth_headers, isolasi):
    from utils.document_generator import _qty_isian

    assert _qty_isian(16000, 'PCS', 2, 'ROL') == '2 ROL (16.000 PCS)'
    assert _qty_isian(500, 'PCS', None, None) == '500 PCS'


def test_cetakan_tidak_memakai_nama_akun_yang_menekan_tombol(client, auth_headers, isolasi, test_user):
    """Keluhan pemilik 2026-12-14: semua cetakan pemindahan & permintaan bernama
    dia, karena akun admin yang menekan Kirim/Terima. Kolom tanda tangan diisi
    tangan oleh orang yang sungguh mengirim dan menerima."""
    from models.document_management import Document
    from models.user import User

    u = User.query.get(test_user.id)
    u.full_name = 'Nama Akun Penekan Tombol'
    from models import db
    db.session.commit()

    r = _pindah(client, auth_headers, isolasi, quantity=10)
    tid = r.get_json()['id']
    assert client.post(f'/api/stock-transfers/{tid}/ship', headers=auth_headers, json={}).status_code == 200
    assert client.post(f'/api/documents/generate-from-stock-transfer/{tid}', headers=auth_headers).status_code in (200, 201)
    html = Document.query.filter_by(document_type='stock_transfer').order_by(Document.id.desc()).first().html_content
    assert 'Nama Akun Penekan Tombol' not in html
    assert 'Gudang' in html          # antar-gudang: pengirim & penerima sama-sama Gudang

    from utils.document_generator import generate_stock_transfer_document  # noqa: F401
    from models.warehouse import WarehouseZone
    zb = WarehouseZone.query.get(isolasi['zb'].id)
    zb.zone_type = 'production'
    db.session.commit()
    r = _pindah(client, auth_headers, isolasi, quantity=5)
    client.post(f'/api/documents/generate-from-stock-transfer/{r.get_json()["id"]}', headers=auth_headers)
    html = Document.query.filter_by(document_type='stock_transfer').order_by(Document.id.desc()).first().html_content
    assert 'Produksi' in html         # ke Area Produksi: yang menerima Produksi

    m = _minta(client, auth_headers, isolasi, {'material_id': isolasi['m'].id, 'required_quantity': 5, 'uom': 'PCS'})
    mid = m.get_json()['data']['id']
    assert client.post(f'/api/documents/generate-from-material-issue/{mid}', headers=auth_headers).status_code in (200, 201)
    html = Document.query.filter_by(document_type='material_issue').order_by(Document.id.desc()).first().html_content
    assert 'Nama Akun Penekan Tombol' not in html
