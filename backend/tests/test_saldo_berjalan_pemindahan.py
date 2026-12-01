"""Pemindahan antar gudang ditulis dua baris, dan tidak menggeser saldo.

Gudang melihat rayon "Saldo Berjalan (item ini, semua lokasi) 2.168,7" padahal
stoknya 2.368,7 (2026-11-30). Sebabnya pemindahan antar gudang tercatat sebagai
SATU baris bertanda keluar: saldo berjalan menghitungnya sebagai barang hilang,
padahal barangnya cuma pindah rak.

Dua baris itu tetap wajib - stok per gudang hanya benar kalau asal berkurang dan
tujuan bertambah. Sejak 2026-12-01 saldo berjalan dihitung PER GUDANG, jadi
kedua kaki itu masuk ke kartu yang berbeda: asal berkurang, tujuan bertambah -
persis seperti kartu tulis tangan gudang.
"""
import pytest

from models import db


@pytest.fixture
def dua_gudang(db_session):
    from models.product import Material
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    bahan = Material(code='BHN-SLD', name='Serat Uji Saldo', material_type='raw_materials',
                     category='BAHAN BAKU', primary_uom='KG', cost_per_unit=1000, is_active=True)
    za = WarehouseZone(code='WH-SLD-A', name='Gudang A Uji', zone_type='storage', material_type='all')
    zb = WarehouseZone(code='WH-SLD-B', name='Gudang B Uji', zone_type='storage', material_type='all')
    db_session.add_all([bahan, za, zb])
    db_session.commit()
    la = WarehouseLocation(zone_id=za.id, location_code='SLD-A-01', rack='R', level='L', position='P',
                           capacity=10000, capacity_uom='KG')
    lb = WarehouseLocation(zone_id=zb.id, location_code='SLD-B-01', rack='R', level='L', position='P',
                           capacity=10000, capacity_uom='KG')
    db_session.add_all([la, lb])
    db_session.commit()
    db_session.add(Inventory(material_id=bahan.id, location_id=la.id, batch_number='BAL-1',
                             quantity_on_hand=1000, quantity_available=1000,
                             stock_status='available', is_active=True))
    db_session.commit()
    return bahan, la, lb


def test_pemindahan_menulis_dua_baris_dan_saldo_berjalan_tetap(client, auth_headers, dua_gudang):
    from routes.wms_advanced import get_running_balances
    from models.wms_advanced import InventoryTransaction

    bahan, la, lb = dua_gudang

    r = client.post('/api/warehouse/movements', headers=auth_headers, json={
        'movement_type': 'transfer', 'material_id': bahan.id,
        'from_location_id': la.id, 'to_location_id': lb.id,
        'quantity': 260, 'batch_number': 'BAL-1', 'notes': 'Pindah ke gudang B',
    })

    assert r.status_code in (200, 201), r.get_json()
    baris = InventoryTransaction.query.filter_by(material_id=bahan.id).order_by(InventoryTransaction.id).all()
    assert [b.transaction_type for b in baris] == ['transfer_out', 'transfer_in']
    assert [b.direction for b in baris] == ['out', 'in']

    saldo = get_running_balances([b.id for b in baris])
    # Kartu gudang asal berkurang, kartu gudang tujuan bertambah.
    assert saldo[baris[0].id] == (-260, la.id)     # relatif terhadap riwayat tes ini saja
    assert saldo[baris[1].id] == (260, lb.id)

    from models.warehouse import Inventory
    asal = Inventory.query.filter_by(material_id=bahan.id, location_id=la.id).first()
    tujuan = Inventory.query.filter_by(material_id=bahan.id, location_id=lb.id).first()
    assert float(asal.quantity_on_hand) == 740
    assert float(tujuan.quantity_on_hand) == 260


def test_pemakaian_sesudah_pindah_mengurangi_saldo_sekali_saja(client, auth_headers, dua_gudang):
    """Rangkaian seperti bahan trial: pindah gudang lalu dipakai. Yang berkurang
    hanya yang dipakai - bukan dihitung dua kali."""
    from routes.wms_advanced import get_running_balances
    from models.wms_advanced import InventoryTransaction
    from utils.inventory_helpers import record_inventory_transaction

    bahan, la, lb = dua_gudang
    client.post('/api/warehouse/movements', headers=auth_headers, json={
        'movement_type': 'transfer', 'material_id': bahan.id,
        'from_location_id': la.id, 'to_location_id': lb.id,
        'quantity': 260, 'batch_number': 'BAL-1',
    })
    record_inventory_transaction(transaction_type='stock_out', direction='out', quantity=260,
                                 material_id=bahan.id, from_location_id=lb.id,
                                 batch_number='BAL-1', reference_type='pemakaian_trial',
                                 notes='Trial', created_by=1)
    db.session.commit()

    baris = InventoryTransaction.query.filter_by(material_id=bahan.id).order_by(InventoryTransaction.id).all()
    saldo = get_running_balances([b.id for b in baris])
    # Kartu gudang tujuan: masuk 260 lalu dipakai 260, jadi habis - bukan minus
    # 260 seperti kalau pemakaiannya terhitung dua kali.
    assert saldo[baris[-1].id] == (0, lb.id)
