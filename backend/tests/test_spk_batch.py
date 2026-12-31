"""SPK per batch (rancangan disetujui pemilik 2026-12-22): utils/hasil_batch.py + routes/spk_batch.py."""
from datetime import date, timedelta
from io import BytesIO

import pytest

from models import db

HARI = date.today().isoformat()
API = '/api/spk-batch'


@pytest.fixture
def siap(client, auth_headers, db_session, test_product):
    from models.finance import Account, GlobalAccountDefault
    from models.product import Material, Product
    from models.production import BillOfMaterials, BOMItem, Machine
    from models.uom import UnitOfMeasure, UoMConversion
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    kunci = {'wip_persediaan': 'BDP', 'akun_persediaan_id': 'PERS', 'beban_waste_produksi': 'WASTE',
             'beban_development': 'RND', 'akun_hpp_id': 'HPP'}
    for k, kode in kunci.items():
        a = Account(account_code=kode, account_name=kode, account_type='asset' if kode in ('BDP', 'PERS') else 'expense',
                    normal_balance='debit', is_active=True)
        db_session.add(a)
        db_session.flush()
        db_session.add(GlobalAccountDefault(transaction_key=k, account_id=a.id))
    test_product.material_type, test_product.primary_uom = 'finished_goods', 'PCK'
    kemasan = Material(code='PKG', name='Packaging', material_type='packaging_materials', category='KEMASAN',
                       primary_uom='PCS', cost_per_unit=100, is_active=True)
    isolasi = Material(code='ISO', name='Isolasi', material_type='packaging_materials', category='KEMASAN',
                       primary_uom='ROL', cost_per_unit=5000, is_active=True)
    kimia = Material(code='CHM', name='Aloe', material_type='chemical_materials', category='KIMIA',
                     primary_uom='KG', cost_per_unit=20000, is_active=True)
    kain = Product(code='KAIN', name='Kain', material_type='wip', primary_uom='KG', cost=50000, is_active=True)
    db_session.add_all([kemasan, isolasi, kimia, kain])
    db_session.flush()
    bom = BillOfMaterials(bom_number='BOM-1', product_id=test_product.id, batch_size=10, batch_uom='PCK',
                          pack_per_carton=10, is_active=True)
    db_session.add(bom)
    db_session.flush()
    db_session.add_all([
        BOMItem(bom_id=bom.id, line_number=1, material_id=kemasan.id, quantity=10, uom='PCS'),
        BOMItem(bom_id=bom.id, line_number=2, material_id=kimia.id, quantity=0.1, uom='KG'),
        BOMItem(bom_id=bom.id, line_number=3, product_id=kain.id, quantity=0.5, uom='KG')])
    lok = {}
    for kode, tipe, isi in (('AREA', 'production', 'all'), ('WH-CMW', 'storage', 'chemical_materials'),
                            ('WH-FG', 'storage', 'finished_goods')):
        z = WarehouseZone(code=kode, name=kode, zone_type=tipe, material_type=isi)
        db_session.add(z)
        db_session.flush()
        lok[kode] = WarehouseLocation(zone_id=z.id, location_code=f'{kode}-01', rack='R', level='L', position='P',
                                      capacity=99999, capacity_uom='PCS')
        db_session.add(lok[kode])
    db_session.flush()
    from datetime import datetime
    for n, (brg, l, lot, qty) in enumerate((
            ({'material_id': kemasan.id}, 'AREA', 'KMS-LAMA', 600), ({'material_id': kemasan.id}, 'AREA', 'KMS-BARU', 5000),
            ({'material_id': kemasan.id}, 'WH-CMW', 'KMS-GUDANG', 9000), ({'material_id': isolasi.id}, 'AREA', 'ISO-1', 20),
            ({'material_id': kimia.id}, 'WH-CMW', 'ALV-1', 100), ({'product_id': kain.id}, 'AREA', 'SPL-1', 500),
            ({'product_id': kain.id}, 'AREA', None, 70))):
        db_session.add(Inventory(**brg, location_id=lok[l].id, batch_number=lot, quantity_on_hand=qty,
                                 quantity_available=qty, stock_status='available', is_active=True,
                                 created_at=datetime(2026, 1, 1 + n)))
    rol, pcs = UnitOfMeasure(code='ROL', name='Rol'), UnitOfMeasure(code='PCS', name='Pcs')
    mesin = Machine(code='MC7', name='Mesin 7', machine_type='wetwipes', machine_number='7', is_active=True)
    db_session.add_all([rol, pcs, mesin])
    db_session.flush()
    db_session.add(UoMConversion(from_uom_id=rol.id, to_uom_id=pcs.id, conversion_factor=500, material_id=kemasan.id))
    db_session.commit()
    s = {'c': client, 'h': auth_headers, 'produk': test_product.id, 'mesin': mesin.id, 'kemasan': kemasan.id,
         'isolasi': isolasi.id, 'kimia': kimia.id, 'kain': kain.id, 'lok': {k: v.id for k, v in lok.items()}}
    r = put(s, '/setelan', {'toleransi': 10, 'batas_waste': 2, 'tangki': [{'nama': 'Tangki 1', 'volume': 250}]})
    assert r.status_code == 200, r.get_json()
    tangki = r.get_json()['tangki'][0]['id']
    r = put(s, '/setelan', {'produk': [{'product_id': s['produk'], 'isi_karton': 10, 'larutan_per_karton': 2.4,
                                        'tank_id': tangki, 'umur_simpan_bulan': 24,
                                        'mesin': [{'machine_id': mesin.id, 'kapasitas': 200}]}]})
    assert r.status_code == 200, r.get_json()
    return s


def get(s, u, **q):
    return s['c'].get(API + u, headers=s['h'], query_string=q)


def post(s, u, d=None):
    return s['c'].post(API + u, headers=s['h'], json=d or {})


def put(s, u, d):
    return s['c'].put(API + u, headers=s['h'], json=d)


def rencana(s, qty):
    """Room for qty more in this month's plan of the product (as forecast)."""
    from models.rencana_bulanan import MonthlyPlanItem, MonthlyPlanSource
    bulan = date.today().replace(day=1)
    i = MonthlyPlanItem.query.filter_by(bulan=bulan, product_id=s['produk']).first()
    if not i:
        i = MonthlyPlanItem(bulan=bulan, product_id=s['produk'], uom='PCK', mulai=bulan, selesai=date.today())
        i.sumber.append(MonthlyPlanSource(quantity=0))
        db.session.add(i)
    i.sumber[0].quantity = float(i.sumber[0].quantity) + qty
    db.session.commit()
    return i.id


def buat_spk(s, qty=1000, **u):
    asal = {'product_id': s['produk']} if u.get('jenis') else {'rencana_id': rencana(s, qty), 'quantity': qty}
    r = post(s, '/spk', {**asal, 'machine_id': s['mesin'], 'kode_bagian': 'EPD', 'mulai': HARI, **u})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['id']


def terbit(s, qty=1000, mode='terbit', spk=None, baris=None, **u):
    r = post(s, '', {'mode': mode, 'work_order_id': spk or buat_spk(s, qty, **u), 'baris': baris})
    assert r.status_code in (200, 201), r.get_json()
    return r.get_json()


def hasil(s, bid, karton, shift=1, nomor='711 22L 26', ok=True, **u):
    r = post(s, f'/{bid}/hasil', {'batch_number': nomor, 'tanggal': HARI, 'shift': shift, 'karton': karton, **u})
    if ok:
        assert r.status_code == 201, r.get_json()
    return r


def baris(s, kemasan=1040, kimia=10.4, kain=52, **lot):
    return [
        {'material_id': s['kemasan'], 'bom_key': f"m{s['kemasan']}", 'aktual': kemasan, 'lots': lot.get('kemasan') or
         [{'location_id': s['lok']['AREA'], 'lot': 'KMS-BARU', 'qty': kemasan}]},
        {'material_id': s['kimia'], 'bom_key': f"m{s['kimia']}", 'aktual': kimia,
         'lots': [{'location_id': s['lok']['WH-CMW'], 'lot': 'ALV-1', 'qty': kimia}]},
        {'product_id': s['kain'], 'bom_key': f"p{s['kain']}", 'aktual': kain,
         'lots': [{'location_id': s['lok']['AREA'], 'lot': 'SPL-1', 'qty': kain}]}]


def tutup(s, bid, bahan=None, ok=True, **u):
    r = post(s, f'/{bid}/tutup', {'tanggal': HARI, 'bahan': bahan if bahan is not None else baris(s), **u})
    if ok:
        assert r.status_code == 200, r.get_json()
    return r


def saldo(kode):
    from sqlalchemy import func

    from models.finance import AccountingEntry as A
    return round(float(db.session.query(func.coalesce(func.sum(A.debit_amount - A.credit_amount), 0)).filter(
        A.account_code == kode, A.status == 'posted').scalar()), 2)


def stok(lok_id=None, **f):
    from models.warehouse import Inventory
    q = Inventory.query.filter_by(is_active=True, **f)
    q = q.filter_by(location_id=lok_id) if lok_id else q
    return round(sum(float(i.quantity_available) for i in q.all()), 4)


def staging():
    from models.warehouse import WarehouseLocation
    return WarehouseLocation.query.filter_by(location_code='STG-FG-01').one().id


def to_buka(s):
    return get(s, '/transfer-order').get_json()['transfer_order']


def konfirmasi_semua(s):
    for t in to_buka(s):
        r = post(s, f"/transfer-order/{t['id']}/konfirmasi", {'fisik_karton': t['karton']})
        assert r.status_code == 200, r.get_json()


# ───────── terbit SPK ─────────
def test_ukuran_batch_dibulatkan_ke_bawah_larutan_tetap_satu_tangki(siap):
    s = siap
    d = terbit(s, 2500, mode='simulasi')
    assert d['karton_dari_tangki'] == 104                    # 250 / 2,4 = 104,17
    assert d['jumlah_spk'] == 3 and [x['karton'] for x in d['spk']] == [104, 104, 104]   # batch terakhir tetap penuh
    assert d['volume_tangki'] == 250 and d['selisih_pesanan'] == 620
    from models.batch_scheduling import ProductionBatch
    assert ProductionBatch.query.count() == 0                # simulasi tidak menyimpan apa pun

    ym = date.today().strftime('%y%m')
    spk = buat_spk(s, 2500)
    d = terbit(s, spk=spk, baris=[{}, {}, {'karton': 40}])   # PPIC mengubah batch terakhir
    assert get(s, f'/spk/{spk}').get_json()['nomor'] == f'SPK/EPD/{ym}002'
    assert [x['nomor_spk'] for x in d['spk']] == [f'WO/EPD/{ym}002-{n}' for n in (1, 2, 3)]
    assert d['spk'][2]['target'] == 400
    # sisa 20 pack masih boleh jadi WO keempat, nomornya lanjut; sesudah itu SPK-nya habis
    assert terbit(s, spk=spk)['spk'][0]['nomor_spk'] == f'WO/EPD/{ym}002-4'
    assert post(s, '', {'mode': 'terbit', 'work_order_id': spk}).status_code == 409
    assert terbit(s, 0, jenis='trial')['spk'][0]['nomor_spk'] == f'WO/EPD/{ym}003-1'
    assert terbit(s, 1000, kode_bagian='CVT')['spk'][0]['nomor_spk'] == f'WO/CVT/{ym}001-1'


def test_draft_diterbitkan_diubah_dan_dibatalkan(siap):
    s = siap
    bid = terbit(s, 1000, mode='draft')['ids'][0]
    assert hasil(s, bid, 1, ok=False).status_code == 409
    assert post(s, f'/{bid}/terbitkan').get_json()['status'] == 'terbit'
    assert put(s, f'/{bid}', {'karton': 90}).get_json()['target'] == 900
    hasil(s, bid, 10)
    assert put(s, f'/{bid}', {'karton': 80}).status_code == 409
    assert post(s, f'/{bid}/batalkan-spk').status_code == 409
    b2 = terbit(s, 1000)['ids'][0]
    assert post(s, f'/{b2}/batalkan-spk').get_json()['status'] == 'dibatalkan'


def test_setelan_belum_lengkap_ditolak_dengan_pesan_jelas(siap):
    s = siap
    put(s, '/setelan', {'produk': [{'product_id': s['produk'], 'isi_karton': 10}]})
    body = {'work_order_id': buat_spk(s)}
    r = post(s, '', body)
    assert r.status_code == 400 and 'Setelan Produksi' in r.get_json()['error']
    assert post(s, '', {**body, 'karton_per_batch': 100}).get_json()['jumlah_spk'] == 1


# ───────── hasil shift ─────────
def test_efisiensi_dari_total_jam_shift_downtime_terencana_tidak_mengurangi(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 60, output_mesin=1200, jam_shift=8, downtime=[
        {'kategori': 'Terencana', 'keterangan': 'Istirahat', 'frekuensi': 1, 'menit': 60},
        {'kategori': 'Mesin', 'keterangan': 'Seal', 'frekuensi': 2, 'menit': 40, 'no_wo': 'MWO-1'}])
    d = get(s, f'/{bid}').get_json()
    assert d['isian'][0]['efisiensi'] == 75.0                # 1200 / (200 x 8)
    assert d['isian'][0]['downtime_menit'] == 100 and d['fg'] == 600
    from models.production import ShiftProduction
    sp = ShiftProduction.query.one()
    assert float(sp.efficiency_rate) == 75 and sp.idle_time == 60 and sp.downtime_mesin == 40
    r = hasil(s, bid, 1, shift=2, ok=False, downtime=[{'kategori': 'Mesin', 'menit': 500}])
    assert r.status_code == 400 and 'melebihi jam shift' in r.get_json()['error']


def test_nomor_batch_diusulkan_dan_ed_dari_umur_simpan(siap):
    s = siap
    a, b = terbit(s, 2000)['ids']
    u = get(s, f'/{a}/usulan-nomor', tanggal='2026-01-22', shift=1).get_json()
    assert u == {'batch_number': '711 22A 26', 'expiry_date': '2028-01-22'}
    hasil(s, a, 5, nomor='711 22A 26')
    assert get(s, f'/{b}/usulan-nomor', tanggal='2026-01-22', shift=1).get_json()['batch_number'] == '721 22A 26'
    assert hasil(s, b, 5, nomor='711 22A 26', ok=False).status_code == 409


def test_hasil_masuk_staging_dan_melahirkan_to(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 60)
    assert stok(staging(), product_id=s['produk'], stock_status='quarantine') == 600
    assert stok(s['lok']['WH-FG'], product_id=s['produk']) == 0
    t, = to_buka(s)
    assert t['nomor'] == f"TO-FG-{date.today():%y%m}-001" and t['karton'] == 60 and t['quantity'] == 600
    assert hasil(s, bid, 3, ok=False).status_code == 409     # shift yang sama tidak dobel


def test_gudang_kurang_minta_tambah_lalu_konfirmasi_to_yang_sama(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 60)
    t, = to_buka(s)
    r = post(s, f"/transfer-order/{t['id']}/konfirmasi", {'fisik_karton': 59})
    assert r.status_code == 400 and 'kurang 1' in r.get_json()['error']
    assert post(s, f"/transfer-order/{t['id']}/kurang", {'fisik_karton': 59}).get_json()['status'] == 'kurang'
    assert stok(s['lok']['WH-FG'], product_id=s['produk']) == 0
    assert post(s, f"/transfer-order/{t['id']}/konfirmasi", {'fisik_karton': 60}).status_code == 200
    assert stok(s['lok']['WH-FG'], product_id=s['produk'], stock_status='quarantine') == 600
    assert stok(staging(), product_id=s['produk']) == 0


def test_gudang_lebih_to_batal_produksi_koreksi_terbit_to_baru(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    rid = hasil(s, bid, 60).get_json()['id']
    t, = to_buka(s)
    assert post(s, f"/transfer-order/{t['id']}/konfirmasi", {'fisik_karton': 61}).status_code == 400
    assert post(s, f"/transfer-order/{t['id']}/batal", {'alasan': 'fisik 61', 'fisik_karton': 61}).status_code == 200
    assert get(s, '').get_json()['spk'][0]['perlu_koreksi']
    r = tutup(s, bid, ok=False)
    assert r.status_code == 409 and 'belum dikoreksi' in r.get_json()['error']
    r = put(s, f'/hasil/{rid}', {'batch_number': '711 22L 26', 'tanggal': HARI, 'shift': 1, 'karton': 61})
    assert r.status_code == 200 and r.get_json()['to'].endswith('-002')
    assert stok(staging(), product_id=s['produk']) == 610
    konfirmasi_semua(s)
    assert stok(s['lok']['WH-FG'], product_id=s['produk']) == 610
    # sudah diterima gudang: jumlahnya terkunci, tapi susulan boleh sebagai isian baru
    r = put(s, f'/hasil/{rid}', {'batch_number': '711 22L 26', 'tanggal': HARI, 'shift': 1, 'karton': 70})
    assert r.status_code == 409
    hasil(s, bid, 1)
    assert get(s, f'/{bid}').get_json()['fg'] == 620


def test_ubah_hasil_sebelum_dikonfirmasi_menyesuaikan_to_dan_nomor(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    rid = hasil(s, bid, 60).get_json()['id']
    r = put(s, f'/hasil/{rid}', {'batch_number': '712 22L 26', 'tanggal': HARI, 'shift': 2, 'karton': 50})
    assert r.status_code == 200, r.get_json()
    t, = to_buka(s)
    assert t['karton'] == 50 and t['batch_number'] == '712 22L 26' and t['nomor'].endswith('-001')
    assert stok(staging(), product_id=s['produk'], batch_number='712 22L 26') == 500
    assert post(s, f'/hasil/{rid}/batalkan', {}).status_code == 400
    assert post(s, f'/hasil/{rid}/batalkan', {'alasan': 'salah SPK'}).status_code == 200
    assert stok(staging(), product_id=s['produk']) == 0 and to_buka(s) == []


# ───────── tutup batch ─────────
def test_usulan_larutan_satu_tangki_dan_lot_terlama(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 104)
    b = {x['nama']: x for x in get(s, f'/{bid}/konsumsi').get_json()['bahan']}
    assert b['Packaging']['teoritis'] == b['Packaging']['saran'] == 1040
    assert [(x['lot'], x['qty']) for x in b['Packaging']['lots']] == [('KMS-LAMA', 600), ('KMS-BARU', 440)]
    assert b['Aloe']['teoritis'] == 10.4 and b['Aloe']['saran'] == 10.4167      # 250 / 2,4 x 10 x 0,01
    d = get(s, '/lot', material_id=s['kemasan']).get_json()
    assert d['satuan'] == [{'uom': 'PCS', 'faktor': 1.0}, {'uom': 'ROL', 'faktor': 500.0}]
    assert [x['lot'] for x in d['lots']] == ['KMS-LAMA', 'KMS-BARU']            # stok gudang tidak ikut


def test_biaya_teoritis_ke_barang_jadi_waste_ke_beban_tambahan_ke_barang_jadi(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 60)
    hasil(s, bid, 44, shift=2)
    konfirmasi_semua(s)
    bahan = baris(s, kemasan=1070, kimia=10.4, kain=50)       # waste 30 PCS; kain lebih hemat dari teoritis
    bahan.append({'material_id': s['isolasi'], 'aktual': 2,
                  'lots': [{'location_id': s['lok']['AREA'], 'lot': 'ISO-1', 'qty': 2}]})
    d = tutup(s, bid, bahan).get_json()
    fg = 1040 * 100 + 10.4 * 20000 + 50 * 50000 + 2 * 5000
    assert d['nilai_waste'] == 3000 and d['nilai_fg'] == fg
    assert saldo('BDP') == 0 and saldo('WASTE') == 3000 and saldo('PERS') == -3000
    from models.wms_advanced import InventoryTransaction as T
    masuk = T.query.filter_by(product_id=s['produk'], direction='in', to_location_id=s['lok']['WH-FG']).all()
    assert round(sum(float(t.total_cost) for t in masuk), 0) == fg
    b = {x['nama']: x for x in get(s, f'/{bid}').get_json()['bahan']}
    assert b['Packaging']['persen'] == 2.88 and b['Isolasi']['tambahan'] and b['Kain']['waste'] == -2
    assert b['Packaging']['lots'] == ['KMS-BARU']
    from models.production import WorkOrder
    assert WorkOrder.query.one().status == 'completed'


def test_lot_wajib_dan_jumlahnya_harus_pas(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 104)
    b = baris(s)
    b[0]['lots'] = []
    r = tutup(s, bid, b, ok=False)
    assert r.status_code == 400 and 'nomor lot' in r.get_json()['error']
    r = tutup(s, bid, [dict(b[0], lots=[
        {'location_id': s['lok']['AREA'], 'lot': 'KMS-LAMA', 'qty': 600}]), *b[1:]], ok=False)
    assert 'jumlah lot 600' in r.get_json()['error']
    r = tutup(s, bid, [dict(b[0], lots=[{'location_id': s['lok']['AREA'], 'lot': 'KMS-LAMA', 'qty': 1040}]), *b[1:]],
              ok=False)
    assert 'Stok lot tidak cukup' in r.get_json()['error']
    r = tutup(s, bid, b[1:], ok=False)
    assert 'Packaging' in r.get_json()['error']
    # stok gudang bahan kemas tidak boleh dipakai langsung
    r = tutup(s, bid, [dict(b[0], lots=[{'location_id': s['lok']['WH-CMW'], 'lot': 'KMS-GUDANG', 'qty': 1040}]),
                       *b[1:]], ok=False)
    assert r.status_code == 400
    assert stok(material_id=s['kemasan']) == 14600 and not get(s, f'/{bid}').get_json()['tutup']


def test_bahan_diganti_memakai_teoritis_baris_bom(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 104)
    b = baris(s)
    b[0] = {'material_id': s['isolasi'], 'bom_key': f"m{s['kemasan']}", 'aktual': 4,
            'lots': [{'location_id': s['lok']['AREA'], 'lot': 'ISO-1', 'qty': 4}]}
    tutup(s, bid, b)
    x = get(s, f'/{bid}').get_json()['bahan'][0]
    assert x['nama'] == 'Isolasi' and x['teoritis'] == 1040 and not x['tambahan']


def test_toleransi_memperingatkan_tapi_bisa_dilanjutkan(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 80)
    b = baris(s, kemasan=800, kimia=8, kain=40)
    r = tutup(s, bid, b, ok=False)
    assert r.status_code == 409 and r.get_json()['kode'] == 'toleransi'
    tutup(s, bid, b, abaikan_toleransi=True)


def test_batch_gagal_seluruhnya_waste(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 0, output_mesin=50)
    d = tutup(s, bid, baris(s, 10, 10.4, 1), abaikan_toleransi=True).get_json()
    assert d['nilai_fg'] == 0 and saldo('WASTE') == d['nilai_waste'] == 1000 + 208000 + 50000 and saldo('BDP') == 0


def test_trial_tanpa_barang_jadi_seluruhnya_development(siap):
    s = siap
    bid = terbit(s, 0, jenis='trial')['ids'][0]
    assert hasil(s, bid, 1, ok=False).status_code == 400
    hasil(s, bid, 0, output_mesin=100)
    tutup(s, bid, baris(s, 10, 1, 0)[:2])
    assert saldo('RND') == 21000 and saldo('BDP') == 0 and saldo('WASTE') == 0


def test_koreksi_membuka_batch_dan_mengembalikan_semuanya(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 104)
    tutup(s, bid)
    from models.material_usage import MaterialUsage
    u = MaterialUsage.query.one()
    r = s['c'].post(f'/api/material-usages/{u.id}/cancel', headers=s['h'], json={'reason': 'x'})
    assert r.status_code == 409                               # hanya lewat Koreksi
    assert hasil(s, bid, 1, shift=2, ok=False).status_code == 409
    assert post(s, f'/{bid}/koreksi').status_code == 400
    assert post(s, f'/{bid}/koreksi', {'alasan': 'salah timbang'}).status_code == 200
    assert stok(material_id=s['kemasan'], batch_number='KMS-BARU') == 5000
    assert saldo('PERS') == saldo('BDP') == saldo('WASTE') == 0
    d = get(s, f'/{bid}/konsumsi').get_json()['draft']
    assert d[0]['aktual'] == 1040 and d[0]['lots'][0]['lot'] == 'KMS-BARU'
    tutup(s, bid, baris(s, kemasan=1050))
    assert saldo('WASTE') == 1000


def test_koreksi_bulan_lain_ditolak(siap, db_session):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 104)
    tutup(s, bid)
    from models.spk_batch import BatchClosing
    BatchClosing.query.one().tanggal = date.today().replace(day=1) - timedelta(days=1)
    db_session.commit()
    r = post(s, f'/{bid}/koreksi', {'alasan': 'telat'})
    assert r.status_code == 409 and 'bulan yang sama' in r.get_json()['error']


def test_koreksi_setelah_terkirim_menyesuaikan_hpp(siap, db_session):
    from models.warehouse import Inventory
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 104)
    konfirmasi_semua(s)
    tutup(s, bid)
    awal = (1040 * 100 + 208000 + 52 * 50000)
    inv = Inventory.query.filter_by(product_id=s['produk'], location_id=s['lok']['WH-FG']).one()
    inv.stock_status, inv.quantity_on_hand, inv.quantity_available = 'released', 520, 520      # separuh terkirim
    db_session.commit()
    assert post(s, f'/{bid}/koreksi', {'alasan': 'kain kelebihan'}).status_code == 200
    tutup(s, bid, baris(s, kain=26))
    baru = 1040 * 100 + 208000 + 26 * 50000
    assert saldo('HPP') == round((baru - awal) / 2, 2) and saldo('BDP') == 0


def test_akhir_bulan_mencatat_teoritis_dan_penutupan_hanya_selisihnya(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 60)
    r = get(s, '/akhir-bulan', tanggal=HARI).get_json()['batch']
    assert r[0]['total_fg'] == 600 and not r[0]['tersimpan'] and saldo('PERS') == 0
    assert post(s, '/akhir-bulan', {'tanggal': HARI}).get_json()['batch'][0]['tersimpan']
    assert stok(material_id=s['kemasan'], batch_number='KMS-LAMA') == 0        # 600 dari lot terlama
    assert saldo('BDP') == 0
    assert post(s, '/akhir-bulan', {'tanggal': HARI}).get_json()['batch'] == []           # tidak dobel
    hasil(s, bid, 44, shift=2)
    b = {x['nama']: x for x in get(s, f'/{bid}/konsumsi').get_json()['bahan']}
    assert b['Packaging']['sudah_dicatat'] == 600
    isi = []
    for x in baris(s, kemasan=1050):
        lalu = {f"m{s['kemasan']}": 600, f"m{s['kimia']}": 6, f"p{s['kain']}": 30}[x['bom_key']]
        x['lots'][0]['qty'] = round(x['aktual'] - lalu, 4)
        isi.append(x)
    r = tutup(s, bid, [dict(isi[0], aktual=500, lots=[]), *isi[1:]], ok=False)
    assert 'akhir bulan' in r.get_json()['error']
    tutup(s, bid, isi)
    assert saldo('WASTE') == 1000 and saldo('BDP') == 0 and saldo('PERS') == -1000
    x = {x['nama']: x for x in get(s, f'/{bid}').get_json()['bahan']}['Packaging']
    assert x['aktual'] == 1050 and x['waste'] == 10 and x['lots'] == ['KMS-LAMA', 'KMS-BARU']


def test_simpan_sementara_tidak_memotong_stok(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 104)
    assert put(s, f'/{bid}/konsumsi', {'bahan': baris(s)}).status_code == 200
    assert get(s, f'/{bid}/konsumsi').get_json()['draft'][0]['aktual'] == 1040
    assert stok(material_id=s['kemasan']) == 14600


# ───────── QC ─────────
def test_release_hanya_setelah_tutup_dan_semua_to_dikonfirmasi(siap):
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 60)
    assert get(s, '/release').get_json()['batch'] == []       # masih di staging
    konfirmasi_semua(s)
    hasil(s, bid, 44, shift=2)
    b, = get(s, '/release').get_json()['batch']
    assert 'belum ditutup' in b['alasan_tolak'] and 'TO-FG' in b['alasan_tolak']

    def lepas(status='released'):
        return s['c'].put(f"/api/qc-batch-status/batches/{b['inventory_id']}/status", headers=s['h'],
                          json={'new_status': status, 'reason': 'uji'})
    assert lepas().status_code == 409
    r = s['c'].post('/api/quality/inventory-disposition', headers=s['h'], json={
        'inventory_id': b['inventory_id'], 'splits': [{'status': 'released', 'quantity': 600}], 'notes': 'x'})
    assert r.status_code == 400 and 'belum bisa direlease' in r.get_json()['error']
    tutup(s, bid)
    assert lepas().status_code == 409                         # TO shift 2 belum
    konfirmasi_semua(s)
    assert lepas().status_code == 200
    assert get(s, '/release').get_json()['batch'] == []


# ───────── laporan & jalur lama ─────────
def test_laporan_dan_excel(siap):
    from openpyxl import load_workbook
    s = siap
    bid = terbit(s)['ids'][0]
    hasil(s, bid, 104, output_mesin=1100)
    tutup(s, bid, baris(s, kemasan=1092))
    q = {'dari': HARI, 'sampai': HARI}
    r, = get(s, '/laporan', **q).get_json()['spk']
    assert r['capaian'] == 100 and r['waste_tertinggi'] == {'nama': 'Packaging', 'persen': 5.0, 'lewat': True}
    wb = load_workbook(BytesIO(get(s, '/laporan/excel', **q).data))
    isi = list(wb['Rincian Bahan'].iter_rows(min_row=4, values_only=True))
    assert isi[0][6:9] == (1040, 1092, 52) and isi[0][5] == 'KMS-BARU'
    assert 'Nilai waste' in [c.value for c in wb['Ringkasan WO'][3]]


def test_excel_tanpa_rupiah_untuk_yang_tidak_boleh_lihat_harga(siap, monkeypatch):
    from openpyxl import load_workbook
    s = siap
    monkeypatch.setattr('utils.sembunyi_harga.boleh_lihat_harga', lambda u: False)
    wb = load_workbook(BytesIO(get(s, '/laporan/excel', dari=HARI, sampai=HARI).data))
    assert not any('Nilai' in str(c.value) for ws in wb for c in ws[3])


def test_jalur_lama_menolak_spk_per_batch(siap):
    s = siap
    d = terbit(s)
    bid = d['ids'][0]
    wo = get(s, f'/{bid}').get_json()['work_order_id']
    c, h = s['c'], s['h']
    assert c.post(f'/api/production/work-orders/{wo}/production-records', headers=h, json={}).status_code == 409
    assert c.put(f'/api/production/work-orders/{wo}/complete', headers=h, json={}).status_code == 409
    assert c.delete(f'/api/production/work-orders/{wo}', headers=h).status_code == 409
    assert c.put(f'/api/production/batches/{bid}/close', headers=h, json={}).status_code == 409
    assert c.get('/api/batch-scheduling/batches', headers=h).get_json()['batches'] == []
    r = c.post('/api/material-usages', headers=h, json={
        'from_location_id': s['lok']['AREA'], 'work_order_id': wo, 'items': [{'material_id': s['kemasan'], 'quantity': 5}]})
    assert r.status_code == 400 and 'BOM' in r.get_json()['error']
