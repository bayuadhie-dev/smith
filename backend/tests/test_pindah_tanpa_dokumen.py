"""Pemindahan barang antar gudang tanpa dokumen sumber.

Layar Pemindahan Barang selalu berangkat dari dokumen: Permintaan Barang,
Penerimaan Barang, atau Packing List. Barang yang sudah terlanjur duduk di satu
gudang - bahan trial di Gudang Persiapan, misalnya - tidak punya satu pun dari
ketiganya, jadi gudang tidak punya jalan memindahkannya (keluhan 2026-11-26).

Backend sebenarnya sudah menerima `source_type='manual'`; yang belum ada daftar
isi gudang asalnya. Tes ini menjaga daftar itu.

2026-12-09: aturan "barang jadi wajib lewat Packing List" DICABUT. Packing List
itu dokumen PENGIRIMAN - isinya pemeriksaan per karton (nomor karton, bobot
karton, nomor batch di karton), bukan serah terima produksi ke gudang
(dikoreksi pemilik). Aturan itu membuat relokasi barang jadi antar gudang
mustahil dilakukan, karena Packing List-nya memang tidak ada. Pemindahan hanya
menggeser stok yang sudah ada, jadi mencabutnya tidak bisa memunculkan barang
jadi dari ketiadaan.
"""
from datetime import datetime

import pytest

from models import db


@pytest.fixture
def gudang_terisi(db_session):
    from models.product import Material, Product
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    bahan = Material(code='BHN-PDH', name='Serat Uji Pindah Bebas', material_type='raw_materials',
                     category='BAHAN BAKU', primary_uom='KG', cost_per_unit=1000, is_active=True)
    jadi = Product(code='FG-PDH', name='Tisu Jadi Uji', material_type='finished_goods',
                   primary_uom='PCS', cost=10, price=20, is_active=True)
    asal = WarehouseZone(code='WH-PDH-A', name='Gudang Persiapan Uji', zone_type='storage', material_type='all')
    tujuan = WarehouseZone(code='WH-PDH-B', name='Gudang Spunlace Uji', zone_type='storage', material_type='all')
    db_session.add_all([bahan, jadi, asal, tujuan])
    db_session.commit()
    lok_a = WarehouseLocation(zone_id=asal.id, location_code='PDH-A-01', rack='R', level='L',
                              position='P', capacity=10000, capacity_uom='KG')
    lok_b = WarehouseLocation(zone_id=tujuan.id, location_code='PDH-B-01', rack='R', level='L',
                              position='P', capacity=10000, capacity_uom='KG')
    db_session.add_all([lok_a, lok_b])
    db_session.commit()
    db_session.add_all([
        Inventory(material_id=bahan.id, location_id=lok_a.id, batch_number='BAL-9',
                  quantity_on_hand=300, quantity_available=300, stock_status='available', is_active=True),
        Inventory(product_id=jadi.id, location_id=lok_a.id, batch_number='FG-9',
                  quantity_on_hand=50, quantity_available=50, stock_status='available', is_active=True),
        # Baris habis: tidak ada gunanya ditawarkan untuk dipindah.
        Inventory(material_id=bahan.id, location_id=lok_a.id, batch_number='BAL-KOSONG',
                  quantity_on_hand=0, quantity_available=0, stock_status='available', is_active=True),
    ])
    db_session.commit()
    return bahan, jadi, lok_a, lok_b


def test_isi_gudang_asal_bisa_dibaca_lengkap_dengan_batchnya(client, auth_headers, gudang_terisi):
    bahan, jadi, lok_a, _ = gudang_terisi

    r = client.get(f'/api/stock-transfers/location-stock/{lok_a.id}', headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    baris = r.get_json()['lines']
    kode = {b['item_code']: b for b in baris}
    assert 'BHN-PDH' in kode and kode['BHN-PDH']['quantity'] == 300
    assert kode['BHN-PDH']['batch_number'] == 'BAL-9'
    assert kode['BHN-PDH']['uom'] == 'KG'
    # Batch yang sudah habis tidak ikut ditawarkan.
    assert all(b['batch_number'] != 'BAL-KOSONG' for b in baris)
    # Barang jadi ikut terlihat dan ikut bisa dipindah - tidak lagi ditandai
    # "wajib lewat Packing List" (lihat catatan di kepala berkas).
    assert 'FG-PDH' in kode
    assert 'butuh_packing_list' not in kode['FG-PDH']


def test_pemindahan_tanpa_dokumen_bisa_dibuat(client, auth_headers, gudang_terisi):
    from models.stock_transfer import StockTransfer

    bahan, _, lok_a, lok_b = gudang_terisi

    r = client.post('/api/stock-transfers', headers=auth_headers, json={
        'source_type': 'manual', 'from_location_id': lok_a.id, 'to_location_id': lok_b.id,
        'notes': 'Bahan trial ke Gudang Spunlace',
        'lines': [{'material_id': bahan.id, 'item_code': 'BHN-PDH', 'item_name': 'Serat Uji Pindah Bebas',
                   'uom': 'KG', 'quantity': 120, 'batch_number': 'BAL-9'}],
    })

    assert r.status_code == 201, r.get_json()
    t = StockTransfer.query.filter_by(transfer_number=r.get_json()['transfer_number']).first()
    assert t.source_type == 'manual' and t.source_id is None
    assert t.status == 'draft'
    assert float(t.lines[0].quantity) == 120


def test_barang_jadi_boleh_dipindah_tanpa_packing_list(client, auth_headers, gudang_terisi):
    """Gudang barang jadi penuh, barangnya perlu pindah ke gudang lain. Packing
    List-nya tidak ada dan tidak seharusnya ada - itu dokumen pengiriman."""
    _, jadi, lok_a, lok_b = gudang_terisi

    r = client.post('/api/stock-transfers', headers=auth_headers, json={
        'source_type': 'manual', 'from_location_id': lok_a.id, 'to_location_id': lok_b.id,
        'lines': [{'product_id': jadi.id, 'item_name': 'Tisu Jadi Uji', 'uom': 'PCS',
                   'quantity': 10, 'batch_number': 'FG-9'}],
    })

    assert r.status_code == 201, r.get_json()
