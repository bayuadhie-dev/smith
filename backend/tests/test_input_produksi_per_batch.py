"""Input hasil produksi per batch (keputusan pemilik 2026-12-21).

1. Grade A masuk Gudang Barang Jadi berstatus karantina, bernomor batch produksi.
2. Job costing tenaga kerja/overhead tidak dihitung.
3. Waste per bahan = aktual - teoritis (Grade A x BOM per pack).
4. Pemakaian aktual memotong stok Area Produksi (Pemakaian Barang + jurnal BDP).
5. Grade C tidak masuk gudang; biaya batch diserap Grade A.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def siap(db_session, test_product):
    from models.batch_scheduling import ProductionBatch, ProductionRecipe
    from models.finance import Account, GlobalAccountDefault
    from models.product import Material, Product
    from models.production import BillOfMaterials, BOMItem, Machine, WorkOrder
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    akun = {}
    for kode, nama in (('PERS-PB', 'Persediaan Uji'), ('BDP-PB', 'Persediaan Barang Dalam Proses Uji')):
        a = Account(account_code=kode, account_name=nama, account_type='asset', normal_balance='debit', is_active=True)
        db_session.add(a)
        akun[kode] = a
    db_session.commit()
    db_session.add_all([GlobalAccountDefault(transaction_key='wip_persediaan', account_id=akun['BDP-PB'].id),
                        GlobalAccountDefault(transaction_key='akun_persediaan_id', account_id=akun['PERS-PB'].id)])
    kemasan = Material(code='PKG-PB', name='Packaging Uji', material_type='packaging_materials',
                       category='KEMASAN', primary_uom='PCS', cost_per_unit=100, is_active=True)
    kimia = Material(code='CHM-PB', name='Chemical Uji', material_type='chemical_materials',
                     category='KIMIA', primary_uom='KG', cost_per_unit=20000, is_active=True)
    kain = Product(code='KAIN-PB', name='Kain Gloves Uji', material_type='wip', primary_uom='KG',
                   cost=50000, is_active=True)
    db_session.add_all([kemasan, kimia, kain])
    db_session.commit()

    bom = BillOfMaterials(bom_number='BOM-PB-1', product_id=test_product.id, batch_size=1, batch_uom='PCK',
                          pack_per_carton=1, is_active=True)
    db_session.add(bom)
    db_session.commit()
    db_session.add_all([
        BOMItem(bom_id=bom.id, line_number=1, material_id=kemasan.id, quantity=1, uom='PCS'),
        BOMItem(bom_id=bom.id, line_number=2, material_id=kimia.id, quantity=0.08, uom='KG'),
        BOMItem(bom_id=bom.id, line_number=3, product_id=kain.id, quantity=0.027, uom='KG'),
    ])

    zp = WarehouseZone(code='AREA-PB', name='Area Produksi Uji', zone_type='production', material_type='all')
    zg = WarehouseZone(code='WH-PB', name='Gudang Simpan Uji', zone_type='storage', material_type='all')
    zf = WarehouseZone(code='WH-FG', name='Gudang Barang Jadi', zone_type='storage', material_type='finished_goods')
    db_session.add_all([zp, zg, zf])
    db_session.commit()
    lp = WarehouseLocation(zone_id=zp.id, location_code='AREA-PB-01', rack='R', level='L', position='P',
                           capacity=99999, capacity_uom='PCS')
    lg = WarehouseLocation(zone_id=zg.id, location_code='WH-PB-01', rack='R', level='L', position='P',
                           capacity=99999, capacity_uom='PCS')
    lf = WarehouseLocation(zone_id=zf.id, location_code='WH-FG-01', rack='R', level='L', position='P',
                           capacity=99999, capacity_uom='PCS')
    db_session.add_all([lp, lg, lf])
    db_session.commit()
    db_session.add_all([
        Inventory(material_id=kemasan.id, location_id=lp.id, quantity_on_hand=1000, quantity_available=1000,
                  stock_status='available', is_active=True),
        Inventory(material_id=kimia.id, location_id=lp.id, quantity_on_hand=50, quantity_available=50,
                  stock_status='available', is_active=True),
        Inventory(product_id=kain.id, location_id=lp.id, quantity_on_hand=20, quantity_available=20,
                  stock_status='available', is_active=True),
        # Stok di gudang penyimpanan TIDAK boleh ikut terpotong.
        Inventory(material_id=kimia.id, location_id=lg.id, quantity_on_hand=500, quantity_available=500,
                  stock_status='available', is_active=True),
    ])
    mesin = Machine(code='MC-PB', name='Mesin Uji PB', machine_type='wetwipes', status='idle',
                    machine_number='PB1', is_active=True)
    db_session.add(mesin)
    db_session.commit()
    resep = ProductionRecipe(product_id=test_product.id, machine_id=mesin.id, batch_size=1000,
                             rate_per_hour=500, is_default=True, is_active=True)
    wo = WorkOrder(wo_number='WO-PB-1', product_id=test_product.id, quantity=1000, uom='PCK',
                   status='in_progress', machine_id=mesin.id)
    db_session.add_all([resep, wo])
    db_session.commit()
    batch = ProductionBatch(batch_number='711 26H 26', work_order_id=wo.id, machine_id=mesin.id,
                            recipe_id=resep.id, scheduled_date=date.today(), shift_number=1,
                            sequence_in_shift=1, planned_qty=1000, realized_qty=0, status='approved')
    db_session.add(batch)
    db_session.commit()
    return {'wo': wo, 'batch': batch, 'kemasan': kemasan, 'kimia': kimia, 'kain': kain,
            'area': lp, 'gudang': lg, 'fg': lf, 'akun': akun, 'produk': test_product}


def _isi(client, headers, s, grade_a=100, grade_c=10, pemakaian=None, **ubah):
    if pemakaian is None:
        pemakaian = [{'material_id': s['kemasan'].id, 'aktual': 105},
                     {'material_id': s['kimia'].id, 'aktual': 8.5},
                     {'product_id': s['kain'].id, 'aktual': 2.8}]
    body = {'production_date': date.today().isoformat(), 'shift': '1', 'production_batch_id': s['batch'].id,
            'quantity_produced': grade_a + grade_c, 'quantity_good': grade_a, 'quantity_reject': grade_c,
            'waste_reason': 'seal sobek', 'pemakaian': pemakaian}
    body.update(ubah)
    return client.post(f"/api/production/work-orders/{s['wo'].id}/production-records", headers=headers, json=body)


def _stok(lok, material=None, product=None, **f):
    from models.warehouse import Inventory
    q = Inventory.query.filter_by(location_id=lok.id, **f)
    q = q.filter_by(material_id=material.id) if material else q.filter_by(product_id=product.id)
    return sum(float(i.quantity_available or 0) for i in q.all())


def _saldo(kode):
    from sqlalchemy import func

    from models.finance import AccountingEntry
    return round(float(db.session.query(func.coalesce(func.sum(AccountingEntry.debit_amount - AccountingEntry.credit_amount), 0))
                       .filter(AccountingEntry.account_code == kode, AccountingEntry.status == 'posted').scalar() or 0), 2)


def test_isian_memotong_area_produksi_dan_grade_a_masuk_karantina(client, auth_headers, db_session, siap):
    from models.production import ProductionRecord
    from models.wip_job_costing import JobCostEntry
    from models.warehouse import Inventory
    s = siap
    r = _isi(client, auth_headers, s)
    assert r.status_code == 201, r.get_json()
    hasil = r.get_json()['hasil_batch']
    assert hasil['pemakaian'] and hasil['pemakaian'].startswith('PB')

    # 4. bahan aktual keluar dari Area Produksi, gudang penyimpanan tidak tersentuh
    assert _stok(s['area'], s['kemasan']) == 895
    assert _stok(s['area'], s['kimia']) == 41.5
    assert _stok(s['area'], product=s['kain']) == 17.2
    assert _stok(s['gudang'], s['kimia']) == 500

    # 3. teoritis = Grade A x BOM per pack, waste = aktual - teoritis
    rec = ProductionRecord.query.get(r.get_json()['record_id'])
    m = {x.nama: x for x in rec.materials}
    assert float(m['Packaging Uji'].teoritis) == 100 and float(m['Packaging Uji'].waste) == 5
    assert float(m['Chemical Uji'].teoritis) == 8 and float(m['Chemical Uji'].waste) == 0.5
    assert float(m['Kain Gloves Uji'].teoritis) == 2.7 and round(float(m['Kain Gloves Uji'].waste), 4) == 0.1

    # 1 + 5. Grade A karantina bernomor batch; Grade C tidak masuk gudang mana pun
    fg = Inventory.query.filter_by(product_id=s['produk'].id, location_id=s['fg'].id).one()
    assert fg.stock_status == 'quarantine' and fg.batch_number == '711 26H 26' and float(fg.quantity_available) == 100
    assert Inventory.query.filter_by(product_id=s['produk'].id).count() == 1

    # Biaya bahan aktual seluruhnya diserap Grade A; BDP kembali nol
    biaya = 105 * 100 + 8.5 * 20000 + 2.8 * 50000
    assert float(rec.nilai_barang_jadi) == biaya
    assert _saldo('BDP-PB') == 0

    # 2. job costing tidak dihitung
    assert JobCostEntry.query.count() == 0
    db_session.refresh(s['batch'])
    assert s['batch'].status == 'in_progress'


def test_semua_bahan_bom_wajib_diisi_aktualnya(client, auth_headers, siap):
    s = siap
    r = _isi(client, auth_headers, s, pemakaian=[{'material_id': s['kemasan'].id, 'aktual': 100}])
    assert r.status_code == 400
    assert 'Chemical Uji' in r.get_json()['error']


def test_stok_area_kurang_ditolak_dan_tidak_ada_yang_tersimpan(client, auth_headers, siap):
    from models.production import ProductionRecord
    from models.warehouse import Inventory
    s = siap
    r = _isi(client, auth_headers, s, pemakaian=[{'material_id': s['kemasan'].id, 'aktual': 100},
                                                 {'material_id': s['kimia'].id, 'aktual': 60},
                                                 {'product_id': s['kain'].id, 'aktual': 2.7}])
    assert r.status_code == 400
    assert 'Kirim Barang' in r.get_json()['error'] and 'Chemical Uji' in r.get_json()['error']
    assert ProductionRecord.query.count() == 0
    assert _stok(s['area'], s['kemasan']) == 1000
    assert Inventory.query.filter_by(product_id=s['produk'].id).count() == 0


def test_tanpa_batch_ditolak(client, auth_headers, siap):
    r = _isi(client, auth_headers, siap, production_batch_id=None)
    assert r.status_code == 400


def test_biaya_isian_tanpa_grade_a_diserap_isian_berikutnya(client, auth_headers, siap):
    from models.production import ProductionRecord
    s = siap
    r1 = _isi(client, auth_headers, s, grade_a=0, grade_c=5,
              pemakaian=[{'material_id': s['kemasan'].id, 'aktual': 10}, {'material_id': s['kimia'].id, 'aktual': 0},
                         {'product_id': s['kain'].id, 'aktual': 0}])
    assert r1.status_code == 201, r1.get_json()
    assert _saldo('BDP-PB') == 1000          # 10 kemasan x 100, belum ada barang jadi
    r2 = _isi(client, auth_headers, s, shift='2')
    assert r2.status_code == 201, r2.get_json()
    rec2 = ProductionRecord.query.get(r2.get_json()['record_id'])
    assert float(rec2.nilai_barang_jadi) == 1000 + 105 * 100 + 8.5 * 20000 + 2.8 * 50000
    assert _saldo('BDP-PB') == 0


def test_membatalkan_isian_mengembalikan_bahan_dan_barang_jadi(client, auth_headers, db_session, siap):
    from models.material_usage import MaterialUsage
    from models.warehouse import Inventory
    s = siap
    rid = _isi(client, auth_headers, s).get_json()['record_id']
    assert client.post(f'/api/production/production-records/{rid}/batalkan', headers=auth_headers,
                       json={}).status_code == 400          # alasan wajib
    r = client.post(f'/api/production/production-records/{rid}/batalkan', headers=auth_headers,
                    json={'alasan': 'salah input grade A'})
    assert r.status_code == 200, r.get_json()
    assert _stok(s['area'], s['kemasan']) == 1000 and _stok(s['area'], s['kimia']) == 50
    assert _stok(s['area'], product=s['kain']) == 20
    fg = Inventory.query.filter_by(product_id=s['produk'].id, location_id=s['fg'].id).one()
    assert float(fg.quantity_available) == 0
    assert MaterialUsage.query.one().status == 'cancelled'
    assert _saldo('BDP-PB') == 0 and _saldo('PERS-PB') == 0
    lst = client.get(f"/api/production/work-orders/{s['wo'].id}/production-records", headers=auth_headers).get_json()
    assert not any(x.get('id') == rid for x in (lst.get('records') or lst.get('production_records') or []))


def test_tidak_bisa_dibatalkan_setelah_dilepas_qc(client, auth_headers, db_session, siap):
    from models.warehouse import Inventory
    s = siap
    rid = _isi(client, auth_headers, s).get_json()['record_id']
    fg = Inventory.query.filter_by(product_id=s['produk'].id, location_id=s['fg'].id).one()
    fg.stock_status = 'released'
    db_session.commit()
    r = client.post(f'/api/production/production-records/{rid}/batalkan', headers=auth_headers,
                    json={'alasan': 'coba'})
    assert r.status_code == 409


def test_acuan_input_menyebut_bom_per_pack_dan_stok_area(client, auth_headers, siap):
    s = siap
    _isi(client, auth_headers, s)
    d = client.get(f"/api/production/production-batches/{s['batch'].id}/acuan-input", headers=auth_headers).get_json()
    assert d['batch']['batch_number'] == '711 26H 26'
    bahan = {b['nama']: b for b in d['bahan']}
    assert bahan['Chemical Uji']['per_pack'] == 0.08 and bahan['Chemical Uji']['stok_area'] == 41.5
    assert bahan['Kain Gloves Uji']['product_id'] == s['kain'].id
    assert d['total_grade_a'] == 100 and len(d['isian']) == 1
