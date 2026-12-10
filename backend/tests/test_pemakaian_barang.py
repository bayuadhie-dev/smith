"""Pemakaian Barang - jurnal pemakaian bahan pindah ke dokumen ini.

Rantai bahan sejak 2026-12-10 (mengikuti Accurate, diminta pemilik):

    Permintaan Barang -> Kirim Barang -> Terima Barang -> PEMAKAIAN BARANG

Jaminan yang dipindahkan ke sini dari tes Fase 13: pemakaian bahan TIDAK BOLEH
terjadi tanpa jejak jurnal. Dulu `issue_materials()` memotong stok tanpa
memposting apa pun - sebatch besar bahan baku terpakai tanpa jejak akuntansi
sama sekali; jurnalnya ditambahkan 2026-10-02 dan sekarang hidup di dokumen
Pemakaian Barang.
"""
from datetime import date, timedelta

import pytest

from models import db


@pytest.fixture
def area(db_session):
    from models.finance import Account, GlobalAccountDefault
    from models.product import Material
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    akun = {}
    for kode, nama, jenis in (('PERS-UJI', 'Persediaan Bahan Baku', 'asset'),
                              ('WIP-UJI', 'Persediaan Barang Dalam Proses', 'asset')):
        a = Account(account_code=kode, account_name=nama, account_type=jenis,
                    normal_balance='debit', is_active=True)
        db_session.add(a)
        akun[kode] = a
    db_session.commit()
    db_session.add_all([
        GlobalAccountDefault(transaction_key='wip_persediaan', account_id=akun['WIP-UJI'].id),
        GlobalAccountDefault(transaction_key='akun_persediaan_id', account_id=akun['PERS-UJI'].id),
    ])
    bahan = Material(code='BHN-PKI', name='Rayon Pakai', material_type='raw_materials',
                     category='BAHAN BAKU', primary_uom='KG', cost_per_unit=5000, is_active=True)
    zp = WarehouseZone(code='PROD-PKI', name='Area Produksi Pakai', zone_type='production',
                       material_type='all')
    zg = WarehouseZone(code='WH-PKI', name='Gudang Pakai', zone_type='storage', material_type='all')
    db_session.add_all([bahan, zp, zg])
    db_session.commit()
    lp = WarehouseLocation(zone_id=zp.id, location_code='PKI-SPUNLACE', rack='R', level='L',
                           position='P', capacity=9999, capacity_uom='KG')
    lg = WarehouseLocation(zone_id=zg.id, location_code='PKI-WH-01', rack='R', level='L',
                           position='P', capacity=9999, capacity_uom='KG')
    db_session.add_all([lp, lg])
    db_session.commit()
    db_session.add_all([
        Inventory(material_id=bahan.id, location_id=lp.id, batch_number='P-1',
                  quantity_on_hand=500, quantity_available=500, stock_status='available',
                  is_active=True),
        Inventory(material_id=bahan.id, location_id=lg.id, batch_number='G-1',
                  quantity_on_hand=800, quantity_available=800, stock_status='available',
                  is_active=True),
    ])
    db_session.commit()
    return {'bahan': bahan, 'produksi': lp, 'gudang': lg, 'akun': akun}


def _pakai(client, headers, a, qty=100, **ubah):
    body = {'usage_date': date.today().isoformat(), 'from_location_id': a['produksi'].id,
            'items': [{'material_id': a['bahan'].id, 'quantity': qty, 'batch_number': 'P-1',
                       'uom': 'KG'}]}
    body.update(ubah)
    return client.post('/api/material-usages', headers=headers, json=body)


def _stok(a, lok):
    from models.warehouse import Inventory
    return sum(float(i.quantity_on_hand or 0) for i in
               Inventory.query.filter_by(material_id=a['bahan'].id, location_id=lok.id).all())


def _saldo(kode):
    from sqlalchemy import func

    from models.finance import AccountingEntry
    return float(db.session.query(func.coalesce(
        func.sum(AccountingEntry.debit_amount - AccountingEntry.credit_amount), 0)
    ).filter(AccountingEntry.account_code == kode,
             AccountingEntry.status == 'posted').scalar() or 0)


def test_pemakaian_memotong_stok_area_produksi_dan_menjurnalnya(client, auth_headers, area):
    r = _pakai(client, auth_headers, area, qty=100)
    assert r.status_code == 201, r.get_json()
    d = r.get_json()
    assert d['status'] == 'posted' and d['journal_number']
    assert d['total_cost'] == pytest.approx(500000)        # 100 kg x 5.000

    assert _stok(area, area['produksi']) == pytest.approx(400)
    assert _stok(area, area['gudang']) == pytest.approx(800), 'gudang penyimpanan tidak disentuh'
    assert _saldo('WIP-UJI') == pytest.approx(500000)
    assert _saldo('PERS-UJI') == pytest.approx(-500000)


def test_tidak_bisa_memakai_dari_gudang_penyimpanan(client, auth_headers, area):
    """Bahan yang belum diserahkan gudang belum boleh dipakai siapa pun."""
    r = _pakai(client, auth_headers, area, from_location_id=area['gudang'].id)
    assert r.status_code == 400
    assert 'Area Produksi' in r.get_json()['error']
    assert _stok(area, area['gudang']) == pytest.approx(800)


def test_tidak_bisa_memakai_lebih_dari_yang_ada_di_area(client, auth_headers, area):
    r = _pakai(client, auth_headers, area, qty=900)
    assert r.status_code == 400
    pesan = r.get_json()['error']
    assert 'hanya ada 500' in pesan and 'Kirim Barang' in pesan
    assert _stok(area, area['produksi']) == pytest.approx(500)


def test_pemakaian_bisa_bertanggal_mundur(client, auth_headers, area):
    from models.wms_advanced import InventoryTransaction

    kemarin = date.today() - timedelta(days=1)
    r = _pakai(client, auth_headers, area, usage_date=kemarin.isoformat())
    assert r.status_code == 201, r.get_json()
    t = InventoryTransaction.query.filter_by(reference_type='material_usage').first()
    assert t.transaction_date.date() == kemarin


def test_membatalkan_mengembalikan_bahan_dan_membalik_jurnal(client, auth_headers, area):
    uid = _pakai(client, auth_headers, area, qty=100).get_json()['id']
    assert _stok(area, area['produksi']) == pytest.approx(400)

    r = client.post(f'/api/material-usages/{uid}/cancel', headers=auth_headers,
                    json={'reason': 'salah catat'})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['status'] == 'cancelled'
    assert _stok(area, area['produksi']) == pytest.approx(500)
    assert _saldo('WIP-UJI') == pytest.approx(0)
    assert _saldo('PERS-UJI') == pytest.approx(0)


def test_pembatalan_wajib_beralasan(client, auth_headers, area):
    uid = _pakai(client, auth_headers, area).get_json()['id']
    assert client.post(f'/api/material-usages/{uid}/cancel', headers=auth_headers,
                       json={}).status_code == 400


def test_bahan_berbiaya_nol_tidak_memposting_jurnal_palsu(client, auth_headers, area, db_session):
    """Mengikuti kebiasaan lama: jangan memposting jurnal Rp0."""
    from models.wms_advanced import InventoryTransaction

    area['bahan'].cost_per_unit = 0
    db_session.commit()
    InventoryTransaction.query.delete()
    db_session.commit()

    r = _pakai(client, auth_headers, area, qty=50)
    assert r.status_code == 201, r.get_json()
    assert r.get_json()['journal_number'] is None
    assert _stok(area, area['produksi']) == pytest.approx(450), 'stoknya tetap berkurang'


def test_daftar_area_produksi_menyebut_isinya(client, auth_headers, area):
    d = client.get('/api/material-usages/pilihan', headers=auth_headers).get_json()
    area_pkai = [a for a in d['area_produksi'] if 'PKI-SPUNLACE' in a['label']]
    assert area_pkai and area_pkai[0]['total_qty'] == pytest.approx(500)


def test_stok_area_bisa_dibaca_untuk_mengisi_formulir(client, auth_headers, area):
    r = client.get(f'/api/material-usages/stok/{area["produksi"].id}', headers=auth_headers)
    assert r.status_code == 200
    baris = r.get_json()['lines']
    assert baris and baris[0]['item_code'] == 'BHN-PKI'
    assert baris[0]['quantity'] == pytest.approx(500) and baris[0]['batch_number'] == 'P-1'


def test_pilihan_menyebut_spk_yang_sedang_jalan(client, auth_headers, db_session, area):
    """Formulir pemakaian harus bisa menempelkan pemakaiannya ke satu SPK.

    Tanpa SPK, biaya bahan pada WIP batch tidak pernah bertambah - jadi daftar
    SPK ikut dikirim bersama area produksinya, satu panggilan untuk satu layar.
    """
    from models.product import Product
    from models.production import WorkOrder

    produk = Product(code='PRD-PKI', name='Tisu Pakai', material_type='finished_goods',
                     primary_uom='PCS', is_active=True)
    db_session.add(produk)
    db_session.commit()
    db_session.add_all([
        WorkOrder(wo_number='WO-PKI-JALAN', product_id=produk.id, quantity=10, uom='PCS',
                  status='in_progress'),
        WorkOrder(wo_number='WO-PKI-SELESAI', product_id=produk.id, quantity=10, uom='PCS',
                  status='completed'),
    ])
    db_session.commit()

    d = client.get('/api/material-usages/pilihan', headers=auth_headers).get_json()
    nomor = [w['wo_number'] for w in d['work_orders']]
    assert 'WO-PKI-JALAN' in nomor
    # SPK yang sudah selesai tidak ditawarkan - bahannya tidak dipakai lagi.
    assert 'WO-PKI-SELESAI' not in nomor
    jalan = next(w for w in d['work_orders'] if w['wo_number'] == 'WO-PKI-JALAN')
    assert jalan['product_name'] == 'Tisu Pakai' and jalan['batches'] == []


def test_mutasi_pemakaian_berkode_gerakan_261(client, auth_headers, area):
    """Pemakaian bahan ke SPK = 261, pembatalannya 262.

    Tanpa pemetaan ini seluruh pemakaian tersimpan '999 - Lainnya' dan tidak
    bisa disaring sebagai pemakaian bahan di layar Mutasi - keluhan yang sama
    sudah pernah muncul untuk pemindahan barang (2026-12-09).
    """
    from models.wms_advanced import InventoryTransaction

    uid = _pakai(client, auth_headers, area, qty=10).get_json()['id']
    keluar = InventoryTransaction.query.filter_by(reference_type='material_usage').first()
    assert keluar.movement_type == '261'

    client.post(f'/api/material-usages/{uid}/cancel', headers=auth_headers,
                json={'reason': 'salah catat'})
    masuk = InventoryTransaction.query.filter_by(reference_type='material_usage_cancel').first()
    assert masuk.movement_type == '262'
