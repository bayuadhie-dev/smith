"""Laporan harian produksi untuk presdir (rancangan disetujui 2026-12-30)."""
from datetime import timedelta
from io import BytesIO

import pytest

from models import db
from utils.timezone import get_local_today

API = '/api/laporan-harian-produksi'


@pytest.fixture
def siap(client, auth_headers, db_session, test_product):
    from models.product import Material, Product
    from models.production import BillOfMaterials, BOMItem, Machine
    test_product.material_type, test_product.primary_uom = 'finished_goods', 'PCK'
    bahan = lambda kode, nama, jenis, uom: Material(code=kode, name=nama, material_type=jenis, category='X',      # noqa: E731
                                                    primary_uom=uom, is_active=True)
    kemasan = bahan('PKG', 'PACKAGING WETKINS 50S', 'packaging_materials', 'PCS')
    stiker = bahan('STK', 'STICKER REMOVABLE', 'packaging_materials', 'PCS')
    plastik = bahan('PLS', 'PLASTIK PP 20X31', 'packaging_materials', 'KG')
    kimia = bahan('CHM', 'Aloe', 'chemical_materials', 'KG')
    air = bahan('AIR', 'Aquadest', 'chemical_materials', 'KG')
    kain = Product(code='KAIN', name='JR 40-76', material_type='wip', primary_uom='KG', is_active=True)
    mesin = Machine(code='MC7', name='Mesin 7', machine_type='wetwipes', machine_number='7', is_active=True)
    polos = Product(code='POLOS', name='Tanpa BOM', material_type='finished_goods', primary_uom='PCK', is_active=True)
    db_session.add_all([kemasan, stiker, plastik, kimia, air, kain, mesin, polos])
    db_session.flush()
    # 10 karton isi 24 = 240 pack
    bom = BillOfMaterials(bom_number='BOM-LH', product_id=test_product.id, batch_size=10, batch_uom='carton',
                          pack_per_carton=24, is_active=True)
    db_session.add(bom)
    db_session.flush()
    for i, (kunci, qty, uom) in enumerate((({'product_id': kain.id}, 28.8, 'KG'), ({'material_id': kemasan.id}, 240, 'PCS'),
                                           ({'material_id': stiker.id}, 240, 'PCS'), ({'material_id': plastik.id}, 2, 'KG'),
                                           ({'material_id': kimia.id}, 8, 'KG'), ({'material_id': air.id}, 40, 'KG')), 1):
        db_session.add(BOMItem(bom_id=bom.id, line_number=i, quantity=qty, uom=uom, **kunci))
    db_session.commit()
    return {'c': client, 'h': auth_headers, 'produk': test_product.id, 'polos': polos.id, 'mesin': mesin.id, 'bom': bom.id,
            'kimia': kimia.id}


def isi(s, **ubah):
    return {'tanggal': get_local_today().isoformat(), 'shift': 1, 'machine_id': s['mesin'], 'product_id': s['produk'],
            'operator': 'A', 'mtc': 'B', 'grade_a': '7500', 'grade_b': 120, 'grade_c': 30, 'setting_pack': 150,
            'konsumsi': {'kain': 927, 'ingredient': '1515', 'packaging': 7800},
            'trouble': [{'awal': '08:10', 'akhir': '08:35', 'issue': 'Sensor', 'bagian': 'Maintenance'}], **ubah}


def simpan(s, **ubah):
    return s['c'].post(API, headers=s['h'], json=isi(s, **ubah))


def test_waste_dihitung_dari_grade_a_dan_bom(siap):
    r = simpan(siap)
    assert r.status_code == 201, r.get_json()
    d = r.get_json()
    b = d['bahan']
    assert (b['kain']['kebutuhan'], b['kain']['waste'], b['kain']['persen']) == (900, 27, 3)
    assert (b['ingredient']['kebutuhan'], b['ingredient']['persen']) == (1500, 1)
    # Stiker dan plastik luar tidak ikut; setting mesin terhitung sebagai waste kemasan.
    assert (b['packaging']['kebutuhan'], b['packaging']['waste'], b['packaging']['persen']) == (7500, 300, 4)
    assert d['trouble_menit'] == 25 and d['nomor_spk'] is None


def test_tidak_menyentuh_stok_dan_jurnal(siap):
    from models.finance import AccountingEntry
    from models.production import ProductionRecord, ShiftProduction
    from models.wms_advanced import InventoryTransaction
    assert simpan(siap).status_code == 201
    assert [m.query.count() for m in (AccountingEntry, InventoryTransaction, ProductionRecord, ShiftProduction)] == [0] * 4


def test_satu_mesin_satu_produk_satu_shift(siap):
    assert simpan(siap).status_code == 201
    assert simpan(siap).status_code == 409
    assert simpan(siap, shift=2).status_code == 201
    kemarin = (get_local_today() - timedelta(days=20)).isoformat()
    assert simpan(siap, tanggal=kemarin).status_code == 201


def test_ubah_dan_hapus(siap):
    s = siap
    rid = simpan(s).get_json()['id']
    r = s['c'].put(f'{API}/{rid}', headers=s['h'], json=isi(s, grade_a=7725))
    assert r.status_code == 200 and r.get_json()['bahan']['kain']['persen'] == 0
    lain = simpan(s, shift=2).get_json()['id']
    assert s['c'].put(f'{API}/{lain}', headers=s['h'], json=isi(s)).status_code == 409
    assert s['c'].get(f'{API}/{lain}', headers=s['h']).get_json()['shift'] == 2
    assert s['c'].delete(f'{API}/{rid}', headers=s['h']).status_code == 200
    assert s['c'].get(f'{API}/{rid}', headers=s['h']).status_code == 404


def test_laporan_lama_tidak_berubah_saat_bom_diubah(siap, db_session):
    from models.production import BillOfMaterials
    s = siap
    rid = simpan(s).get_json()['id']
    db_session.get(BillOfMaterials, s['bom']).batch_size = 20
    db_session.commit()
    assert s['c'].get(f'{API}/{rid}', headers=s['h']).get_json()['bahan']['kain']['kebutuhan'] == 900


def test_tanpa_bom_tetap_bisa_lalu_terisi_setelah_bom_ada(siap, db_session):
    from models.production import BillOfMaterials
    s = siap
    d = simpan(s, product_id=s['polos']).get_json()
    assert d['bahan']['kain'] == {'konsumsi': 927, 'satuan': 'KG', 'kebutuhan': None, 'waste': None, 'persen': None}
    db_session.get(BillOfMaterials, s['bom']).product_id = s['polos']
    db_session.commit()
    assert s['c'].get(f"{API}/{d['id']}", headers=s['h']).get_json()['bahan']['kain']['persen'] == 3


def test_ingredient_campur_kg_dan_liter_memakai_premix(siap, db_session):
    from models.production import BillOfMaterials, BOMItem
    s = siap
    BOMItem.query.filter_by(material_id=s['kimia']).one().uom = 'LTR'
    db_session.commit()
    url = f"{API}/standar?product_id={s['produk']}"
    k = s['c'].get(url, headers=s['h']).get_json()['kelompok']['ingredient']
    assert k['per_pack'] is None
    bom = db_session.get(BillOfMaterials, s['bom'])
    bom.premix_batch_size, bom.premix_batch_uom = 60, 'LTR'
    db_session.commit()
    k = s['c'].get(url, headers=s['h']).get_json()['kelompok']['ingredient']
    assert (k['satuan'], k['per_pack']) == ('LTR', 0.25)


@pytest.mark.parametrize('baris,menit', [(('23:50', '00:15'), 25), (('08:00', '08:00'), None), (('13:00', '10:00'), None),
                                         (('', '10:00'), None)])
def test_menit_trouble(siap, baris, menit):
    r = simpan(siap, trouble=[{'awal': baris[0], 'akhir': baris[1], 'issue': 'X', 'bagian': 'Gudang'}])
    assert r.status_code == (201 if menit else 400), r.get_json()
    if menit:
        assert r.get_json()['trouble_menit'] == menit


def test_isian_kosong_dan_salah_ditolak(siap):
    kosong = {'grade_a': '', 'grade_b': '', 'grade_c': '', 'setting_pack': '', 'konsumsi': {}, 'trouble': []}
    assert simpan(siap, **kosong).status_code == 400
    assert simpan(siap, grade_a=-1).status_code == 400
    assert simpan(siap, shift=4).status_code == 400
    assert simpan(siap, machine_id=None).status_code == 400
    assert simpan(siap, tanggal=(get_local_today() + timedelta(days=1)).isoformat()).status_code == 400
    assert simpan(siap, trouble=[{'awal': '08:00', 'akhir': '08:10', 'issue': 'X', 'bagian': 'Entah'}]).status_code == 400


def test_daftar_pilihan_dan_excel(siap):
    from openpyxl import load_workbook
    s = siap
    simpan(s)
    h = get_local_today().isoformat()
    d = s['c'].get(f'{API}?dari={h}', headers=s['h']).get_json()
    assert len(d['laporan']) == 1 and d['batas_waste'] == 2
    p = s['c'].get(f'{API}/pilihan', headers=s['h']).get_json()
    assert {x['id']: x['ada_bom'] for x in p['produk']}[s['polos']] is False
    r = s['c'].get(f'{API}/excel?dari={h}&sampai={h}', headers=s['h'])
    wb = load_workbook(BytesIO(r.data))
    ws = wb['Hasil dan waste']
    kepala = [c.value for c in ws[3]]
    assert ws.cell(4, kepala.index('Kain waste (%)') + 1).value == pytest.approx(0.03)
    assert wb['Trouble']['G4'].value == 25


def test_tanpa_izin_isi_ditolak(client, siap, db_session):
    r = client.post(API, json=isi(siap))
    assert r.status_code == 401
