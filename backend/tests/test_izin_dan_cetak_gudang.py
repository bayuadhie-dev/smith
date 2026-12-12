"""Dua keluhan gudang 2026-12-12.

1. "habis isi permintaan barang, saya nyoba ke pemindahan, tp koq nggak bisa
   disimpan" -> Permission denied.

   Sebabnya: ada izin bernama `warehouse.transfer`, dipegang Manager Produksi
   dan Warehouse Staff - tapi yang memeriksanya cuma layar WMS lama. Modul
   Pemindahan Barang yang baru minta `warehouse.create`, yang TIDAK dipegang
   Manager Produksi. Jadi orang yang izinnya persis bernama "transfer" tidak
   bisa memindahkan barang.

2. "untuk permintaan barang dan pemindahan barang juga nggak bisa diprint
   pak?" -> memang tidak bisa: dua modul ini tidak pernah punya cetakan sama
   sekali, padahal keduanya dokumen kertas gudang yang ditandatangani.
"""
from datetime import date

import pytest


def _izin(db_session, nama):
    from models.user import Permission

    p = Permission.query.filter_by(name=nama).first()
    if not p:
        resource, _, action = nama.partition('.')
        p = Permission(name=nama, resource=resource, action=action, is_active=True)
        db_session.add(p)
        db_session.commit()
    return p


def _akun(app, db_session, nama, izin):
    """Akun dengan peran berisi izin tertentu - BUKAN super admin."""
    from models.user import Role, RolePermission, User, UserRole

    r = Role(name=f'Peran {nama}', is_active=True)
    db_session.add(r)
    db_session.commit()
    for n in izin:
        db_session.add(RolePermission(role_id=r.id, permission_id=_izin(db_session, n).id))
    u = User(username=nama, email=f'{nama}@izin.test', full_name=nama.title(),
             password_hash=app.bcrypt.generate_password_hash('testpass123').decode('utf-8'),
             is_active=True, is_super_admin=False)
    db_session.add(u)
    db_session.commit()
    db_session.add(UserRole(user_id=u.id, role_id=r.id))
    db_session.commit()
    return u


def _login(client, nama):
    r = client.post('/api/auth/login', json={'username': nama, 'password': 'testpass123'})
    assert r.status_code == 200, r.get_json()
    return {'Authorization': f'Bearer {r.get_json()["access_token"]}'}


def _lokasi(db_session, kode):
    from models.warehouse import WarehouseLocation, WarehouseZone

    z = WarehouseZone.query.filter_by(code=kode).first()
    if not z:
        z = WarehouseZone(code=kode, name=f'Gudang {kode}', zone_type='storage',
                          material_type='raw_materials', capacity=0,
                          capacity_uom='PCS', is_active=True)
        db_session.add(z)
        db_session.commit()
    lok = WarehouseLocation.query.filter_by(location_code=f'{kode}-01').first()
    if not lok:
        lok = WarehouseLocation(zone_id=z.id, location_code=f'{kode}-01', rack='1',
                                level='1', position='1', capacity=0,
                                capacity_uom='PCS', is_active=True)
        db_session.add(lok)
        db_session.commit()
    return z, lok


def _bahan(db_session, kode):
    from models.product import Material

    m = Material(code=kode, name=f'Barang {kode}', material_type='raw_materials',
                 category='packaging', primary_uom='PCS', is_active=True)
    db_session.add(m)
    db_session.commit()
    return m


# ── Keluhan 1: izin ─────────────────────────────────────────────────────────

def test_pemegang_warehouse_transfer_bisa_menyimpan_pemindahan(client, app, db_session):
    """Manager Produksi memegang `warehouse.transfer`, bukan `warehouse.create`.

    Sebelum 2026-12-12 izin yang namanya persis "transfer" tidak bisa dipakai
    memindahkan barang - cuma layar WMS lama yang memeriksanya.
    """
    u = _akun(app, db_session, 'gudangtransfer',
              ['warehouse.view', 'warehouse.transfer', 'materials.view'])
    h = _login(client, u.username)
    _, asal = _lokasi(db_session, 'IZN-A')
    _, tujuan = _lokasi(db_session, 'IZN-B')
    bahan = _bahan(db_session, 'IZN-001')

    r = client.post('/api/stock-transfers', headers=h, json={
        'from_location_id': asal.id, 'to_location_id': tujuan.id,
        'transfer_date': date.today().isoformat(),
        'lines': [{'material_id': bahan.id, 'quantity': 5}]})
    assert r.status_code == 201, r.get_json()


def test_tanpa_izin_apa_pun_tetap_ditolak(client, app, db_session):
    """Penjagaannya dilonggarkan untuk izin yang tepat, bukan dibuka."""
    u = _akun(app, db_session, 'gudanglihat', ['warehouse.view', 'materials.view'])
    h = _login(client, u.username)
    _, asal = _lokasi(db_session, 'IZN-C')
    _, tujuan = _lokasi(db_session, 'IZN-D')
    bahan = _bahan(db_session, 'IZN-002')

    r = client.post('/api/stock-transfers', headers=h, json={
        'from_location_id': asal.id, 'to_location_id': tujuan.id,
        'lines': [{'material_id': bahan.id, 'quantity': 5}]})
    assert r.status_code == 403


def test_pesan_penolakan_menyebut_izin_yang_kurang(client, app, db_session):
    """"Permission denied" saja membuat yang kena buntu.

    Dia tidak tahu harus minta apa ke admin, dan admin tidak tahu harus
    memberi apa - persis yang terjadi di layar gudang.
    """
    u = _akun(app, db_session, 'gudangbuntu', ['warehouse.view'])
    h = _login(client, u.username)
    _, asal = _lokasi(db_session, 'IZN-E')
    _, tujuan = _lokasi(db_session, 'IZN-F')

    r = client.post('/api/stock-transfers', headers=h, json={
        'from_location_id': asal.id, 'to_location_id': tujuan.id, 'lines': []})
    assert r.status_code == 403
    pesan = r.get_json()['error']
    assert 'warehouse.create' in pesan and 'warehouse.transfer' in pesan
    assert pesan != 'Permission denied'


# ── Keluhan 2: cetak ────────────────────────────────────────────────────────

def test_permintaan_barang_bisa_dicetak_beserta_kolom_stoknya(client, auth_headers,
                                                              db_session):
    """Kolom stok FRM-PIC-06 ikut tercetak.

    Pemilik 2026-12-11: "kolom stok harus tersimpan" - di kertasnya kolom itu
    yang dipakai gudang mencocokkan sisa, jadi percuma disimpan kalau tidak
    ikut keluar di cetakannya.
    """
    from models.document_management import Document

    za, _ = _lokasi(db_session, 'CTK-WH')
    zt, _ = _lokasi(db_session, 'CTK-PROD')
    bahan = _bahan(db_session, 'CTK-001')
    r = client.post('/api/production/material-issues', headers=auth_headers, json={
        'from_zone_id': za.id, 'to_zone_id': zt.id,
        'issue_date': date.today().isoformat(),
        'items': [{'material_id': bahan.id, 'required_quantity': 240000, 'uom': 'PCS',
                   'specification': '2 inch'}]})
    assert r.status_code == 201, r.get_json()
    mid = r.get_json()['data']['id']

    r = client.post(f'/api/documents/generate-from-material-issue/{mid}', headers=auth_headers)
    assert r.status_code == 201, r.get_json()

    doc = db_session.get(Document, r.get_json()['document_id'])
    assert doc.document_type == 'material_issue'
    baris = doc.document_data['lines'][0]
    assert baris['specification'] == '2 inch'
    assert '240.000' in baris['qty_text']          # ribuan pakai titik
    # Kolom stoknya ada, bukan sekadar nama kolom kosong.
    for kolom in ('opening_text', 'issued_text', 'closing_text'):
        assert kolom in baris
    assert doc.html_content


def test_pemindahan_barang_bisa_dicetak(client, auth_headers, db_session):
    from models.document_management import Document

    _, asal = _lokasi(db_session, 'CTK-A')
    _, tujuan = _lokasi(db_session, 'CTK-B')
    bahan = _bahan(db_session, 'CTK-002')
    r = client.post('/api/stock-transfers', headers=auth_headers, json={
        'from_location_id': asal.id, 'to_location_id': tujuan.id,
        'lines': [{'material_id': bahan.id, 'quantity': 12}]})
    assert r.status_code == 201, r.get_json()
    tid = r.get_json()['id']

    r = client.post(f'/api/documents/generate-from-stock-transfer/{tid}', headers=auth_headers)
    assert r.status_code == 201, r.get_json()

    doc = db_session.get(Document, r.get_json()['document_id'])
    assert doc.document_type == 'stock_transfer'
    assert doc.document_data['from_location'] != '-'
    assert doc.document_data['to_location'] != '-'
    baris = doc.document_data['lines'][0]
    assert '12' in baris['qty_text']
    # Belum diterima ditulis "-", bukan 0: nol berarti ditolak semua.
    assert baris['received_text'] == '-'
    assert doc.html_content


def test_dokumen_yang_tidak_ada_dijawab_404(client, auth_headers):
    """Bukan 500 - yang salah ketik nomornya perlu tahu itu tidak ada."""
    assert client.post('/api/documents/generate-from-material-issue/999999',
                       headers=auth_headers).status_code == 404
    assert client.post('/api/documents/generate-from-stock-transfer/999999',
                       headers=auth_headers).status_code == 404
