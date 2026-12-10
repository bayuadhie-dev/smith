"""Jenis gudang (zone_type) bisa diisi dan diubah dari aplikasi.

Kolomnya ada di basis data sejak awal, tapi sampai 2026-12-10 tidak pernah
ditulis dari mana pun: POST /warehouse/zones tidak menerimanya, GET tidak
mengirimkannya, dan PUT /warehouse/zones/<id> - yang sudah dipanggil tombol
Ubah di layar Master Gudang - belum pernah dibuat (404 tanpa pesan apa pun di
layar).

Akibatnya SETIAP gudang yang dibuat orang berjenis 'storage'. Rantai bahan yang
baru (Permintaan -> Kirim -> Terima -> Pemakaian) bergantung pada gudang
berjenis 'production': kalau tidak ada satu pun, Pemakaian Barang tidak punya
tempat untuk mengambil bahan sama sekali.
"""


def _buat(client, headers, **ubah):
    body = {'code': 'GD-UJI', 'name': 'Gudang Uji', 'material_type': 'raw_materials'}
    body.update(ubah)
    return client.post('/api/warehouse/zones', headers=headers, json=body)


def _zona(client, headers, nama):
    d = client.get('/api/warehouse/zones', headers=headers).get_json()
    return next((z for z in d['zones'] if z['name'] == nama), None)


def test_gudang_bisa_dibuat_sebagai_area_produksi(client, auth_headers):
    r = _buat(client, auth_headers, code='AREA-SPUNLACE', name='Area Produksi Spunlace',
              zone_type='production')
    assert r.status_code == 201, r.get_json()

    z = _zona(client, auth_headers, 'Area Produksi Spunlace')
    assert z and z['zone_type'] == 'production'


def test_tanpa_disebut_jenisnya_tetap_gudang_penyimpanan(client, auth_headers):
    assert _buat(client, auth_headers, code='GD-BIASA', name='Gudang Biasa').status_code == 201
    assert _zona(client, auth_headers, 'Gudang Biasa')['zone_type'] == 'storage'


def test_jenis_gudang_yang_tidak_dikenal_ditolak(client, auth_headers):
    r = _buat(client, auth_headers, zone_type='gudang-rahasia')
    assert r.status_code == 400
    pesan = r.get_json()['error']
    assert 'tidak dikenal' in pesan and 'production' in pesan


def test_jenis_gudang_bisa_diubah_selama_gudangnya_kosong(client, auth_headers):
    """Tombol Ubah di Master Gudang dulu dibalas 404 - alamatnya tidak ada."""
    _buat(client, auth_headers, code='GD-UBAH', name='Gudang Ubah')
    z = _zona(client, auth_headers, 'Gudang Ubah')

    r = client.put(f'/api/warehouse/zones/{z["id"]}', headers=auth_headers,
                   json={'zone_type': 'production', 'name': 'Area Produksi EPD'})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['zone']['zone_type'] == 'production'
    assert _zona(client, auth_headers, 'Area Produksi EPD')['zone_type'] == 'production'


def test_gudang_berisi_barang_tidak_boleh_berubah_jenis(client, auth_headers, db_session):
    """Stok bahan baku yang mendadak ada di Area Produksi akan terbaca "sudah
    diserahkan ke produksi" padahal tidak ada yang menyerahkannya."""
    from models.product import Material
    from models.warehouse import Inventory, WarehouseLocation

    _buat(client, auth_headers, code='GD-ISI', name='Gudang Berisi')
    z = _zona(client, auth_headers, 'Gudang Berisi')
    lok = WarehouseLocation(zone_id=z['id'], location_code='ISI-01', rack='R', level='L',
                            position='P', capacity=100, capacity_uom='KG')
    bahan = Material(code='BHN-ISI', name='Rayon Isi', material_type='raw_materials',
                     category='BAHAN BAKU', primary_uom='KG', cost_per_unit=1, is_active=True)
    db_session.add_all([lok, bahan])
    db_session.commit()
    db_session.add(Inventory(material_id=bahan.id, location_id=lok.id, quantity_on_hand=25,
                             quantity_available=25, stock_status='available', is_active=True))
    db_session.commit()

    r = client.put(f'/api/warehouse/zones/{z["id"]}', headers=auth_headers,
                   json={'zone_type': 'production'})
    assert r.status_code == 409
    assert 'masih berisi 25 barang' in r.get_json()['error']
    assert _zona(client, auth_headers, 'Gudang Berisi')['zone_type'] == 'storage'


def test_nama_gudang_tetap_bisa_diubah_walau_berisi(client, auth_headers, db_session):
    """Yang dijaga perubahan JENISNYA, bukan penggantian nama."""
    from models.product import Material
    from models.warehouse import Inventory, WarehouseLocation

    _buat(client, auth_headers, code='GD-NAMA', name='Gudang Nama')
    z = _zona(client, auth_headers, 'Gudang Nama')
    lok = WarehouseLocation(zone_id=z['id'], location_code='NAMA-01', rack='R', level='L',
                            position='P', capacity=100, capacity_uom='KG')
    bahan = Material(code='BHN-NAMA', name='Rayon Nama', material_type='raw_materials',
                     category='BAHAN BAKU', primary_uom='KG', cost_per_unit=1, is_active=True)
    db_session.add_all([lok, bahan])
    db_session.commit()
    db_session.add(Inventory(material_id=bahan.id, location_id=lok.id, quantity_on_hand=5,
                             quantity_available=5, stock_status='available', is_active=True))
    db_session.commit()

    r = client.put(f'/api/warehouse/zones/{z["id"]}', headers=auth_headers,
                   json={'name': 'Gudang Bahan Baku 2'})
    assert r.status_code == 200, r.get_json()
    assert _zona(client, auth_headers, 'Gudang Bahan Baku 2') is not None


def test_mengubah_gudang_yang_tidak_ada(client, auth_headers):
    assert client.put('/api/warehouse/zones/999999', headers=auth_headers,
                      json={'name': 'x'}).status_code == 404


def test_area_produksi_baru_langsung_terpakai_di_pemakaian_barang(client, auth_headers,
                                                                  db_session):
    """Gudang yang dibuat sebagai Area Produksi harus langsung muncul sebagai
    pilihan di Pemakaian Barang - itu gunanya jenis gudang ini ada."""
    from models.warehouse import WarehouseLocation

    _buat(client, auth_headers, code='AREA-PACK', name='Area Produksi Packing',
          zone_type='production')
    z = _zona(client, auth_headers, 'Area Produksi Packing')
    db_session.add(WarehouseLocation(zone_id=z['id'], location_code='PACK-01', rack='R',
                                     level='L', position='P', capacity=10, capacity_uom='KG'))
    db_session.commit()

    d = client.get('/api/material-usages/pilihan', headers=auth_headers).get_json()
    assert any('Area Produksi Packing' in a['label'] for a in d['area_produksi'])


def test_kode_gudang_tidak_bisa_dikosongkan_atau_ditumpuk(client, auth_headers):
    """Kode kosong membuat gudangnya jadi baris tanpa nama di setiap pilihan;
    kode ganda membuat dua gudang tidak bisa dibedakan di laporan."""
    _buat(client, auth_headers, code='GD-A', name='Gudang A')
    _buat(client, auth_headers, code='GD-B', name='Gudang B')
    a = _zona(client, auth_headers, 'Gudang A')

    kosong = client.put(f'/api/warehouse/zones/{a["id"]}', headers=auth_headers,
                        json={'code': '  '})
    assert kosong.status_code == 400 and 'tidak boleh dikosongkan' in kosong.get_json()['error']

    ganda = client.put(f'/api/warehouse/zones/{a["id"]}', headers=auth_headers,
                       json={'code': 'GD-B'})
    assert ganda.status_code == 409 and 'sudah dipakai' in ganda.get_json()['error']
    assert _zona(client, auth_headers, 'Gudang A')['code'] == 'GD-A'
