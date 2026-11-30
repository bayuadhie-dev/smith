"""Mutasi stok manual yang dicatat menyusul kejadiannya.

Gudang memegang kartu stok tulis tangan (batu bara, rayon, polyester) berisi
pemasukan dan pengeluaran sejak Oktober. Waktu kartunya dipindahkan ke sistem
2026-11-26, seluruh mutasi akan bertanggal hari pemasukan data - kartu sistem
tidak akan pernah bisa dicocokkan dengan buku gudang. Karena itu tanggal
kejadian boleh diisi.
"""
from datetime import date, datetime

import pytest

from models import db


@pytest.fixture
def stok_awal(db_session):
    from models.product import Material
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    m = Material(code='RM-KARTU', name='Serat Uji Kartu', material_type='raw_materials',
                 category='BAHAN BAKU', primary_uom='KG', cost_per_unit=20000, is_active=True)
    z = WarehouseZone(code='WH-KRT', name='Gudang Kartu', zone_type='storage', material_type='all')
    db_session.add_all([m, z])
    db_session.commit()
    lok = WarehouseLocation(zone_id=z.id, location_code='KRT-01', rack='R', level='L', position='P',
                            capacity=99999, capacity_uom='KG')
    db_session.add(lok)
    db_session.commit()
    db_session.add(Inventory(material_id=m.id, location_id=lok.id, batch_number='BAL-001',
                             quantity_on_hand=292, quantity_available=292,
                             stock_status='available', is_active=True))
    db_session.commit()
    return m, lok


def test_pengeluaran_tercatat_pada_tanggal_kejadiannya(client, auth_headers, stok_awal):
    from models.warehouse import Inventory
    from models.wms_advanced import InventoryTransaction

    bahan, lok = stok_awal

    r = client.post('/api/warehouse/movements', headers=auth_headers, json={
        'movement_type': 'stock_out', 'material_id': bahan.id, 'location_id': lok.id,
        'quantity': 18, 'batch_number': 'BAL-001', 'transaction_date': '2026-11-18',
        'reference_type': 'kartu_manual', 'reference_number': 'KARTU-GUDANG',
        'notes': 'Trial machine',
    })

    assert r.status_code in (200, 201), r.get_json()
    txn = InventoryTransaction.query.filter_by(material_id=bahan.id, direction='out').first()
    assert txn is not None
    assert txn.transaction_date.date() == date(2026, 11, 18)
    stok = Inventory.query.filter_by(material_id=bahan.id, batch_number='BAL-001').first()
    assert float(stok.quantity_on_hand) == 274


def test_tanpa_tanggal_tetap_memakai_waktu_sekarang(client, auth_headers, stok_awal):
    from models.wms_advanced import InventoryTransaction

    bahan, lok = stok_awal

    r = client.post('/api/warehouse/movements', headers=auth_headers, json={
        'movement_type': 'stock_out', 'material_id': bahan.id, 'location_id': lok.id,
        'quantity': 2, 'batch_number': 'BAL-001', 'notes': 'tanpa tanggal',
    })

    assert r.status_code in (200, 201), r.get_json()
    txn = InventoryTransaction.query.filter_by(material_id=bahan.id, direction='out').order_by(
        InventoryTransaction.id.desc()).first()
    assert txn.transaction_date.date() == datetime.now().date()


def test_tanggal_ngawur_ditolak_bukan_diam_diam_dipakai_hari_ini(client, auth_headers, stok_awal):
    bahan, lok = stok_awal

    r = client.post('/api/warehouse/movements', headers=auth_headers, json={
        'movement_type': 'stock_out', 'material_id': bahan.id, 'location_id': lok.id,
        'quantity': 1, 'batch_number': 'BAL-001', 'transaction_date': '18 November',
    })

    assert r.status_code == 400
    assert 'tanggal' in str(r.get_json()).lower()
