"""Daftar sumber di layar Pemindahan Barang.

Layar itu berangkat dari dokumen: Permintaan Barang, Penerimaan Barang, atau
Packing List. Ketiganya dikirim satu endpoint, jadi satu kesalahan kecil pada
salah satu cabang membuat SELURUH layar kosong - itu yang terjadi 2026-11-26:
baris penerimaan dibaca `it.item_code`, kolom yang tidak ada, dan gudang
melihat layar tanpa satu pun pilihan.
"""
from datetime import date, datetime

import pytest

from models import db


@pytest.fixture
def penerimaan_siap_pindah(db_session):
    from models.product import Material
    from models.purchasing import GRNItem, GoodsReceivedNote, Supplier
    from models.warehouse import WarehouseLocation, WarehouseZone

    sup = Supplier(code='SUP-PND', company_name='PT Pemasok Pindah', is_active=True)
    bahan = Material(code='BHN-PND', name='Serat Uji Pindah', material_type='raw_materials',
                     category='BAHAN BAKU', primary_uom='KG', cost_per_unit=1000, is_active=True)
    zona = WarehouseZone(code='WH-PND', name='Gudang Asal Uji', zone_type='storage', material_type='all')
    db_session.add_all([sup, bahan, zona])
    db_session.commit()
    lok = WarehouseLocation(zone_id=zona.id, location_code='PND-01', rack='R', level='L', position='P',
                            capacity=10000, capacity_uom='KG')
    db_session.add(lok)
    db_session.commit()

    grn = GoodsReceivedNote(grn_number='BPB-PND-001', supplier_id=sup.id, status='approved',
                            receipt_date=datetime(2026, 11, 26))
    db_session.add(grn)
    db_session.commit()
    db_session.add(GRNItem(grn_id=grn.id, material_id=bahan.id, quantity_ordered=500,
                           quantity_received=500, quantity_accepted=500, uom='KG',
                           batch_number='BAL-PND-01', location_id=lok.id, item_name='Serat Uji Pindah'))
    db_session.commit()
    return grn, bahan


def test_penerimaan_muncul_sebagai_sumber_lengkap_dengan_kode_barangnya(client, auth_headers,
                                                                        penerimaan_siap_pindah):
    grn, bahan = penerimaan_siap_pindah

    r = client.get('/api/stock-transfers/sources', headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    sumber = r.get_json()['sources']
    punya = next((s for s in sumber if s['source_number'] == 'BPB-PND-001'), None)
    assert punya is not None, 'penerimaan yang stoknya belum dipindah harus muncul'
    baris = punya['lines'][0]
    # Kode barang diambil dari masternya - baris penerimaan tidak menyimpannya.
    assert baris['item_code'] == 'BHN-PND'
    assert baris['quantity'] == 500
    assert baris['batch_number'] == 'BAL-PND-01'


def test_satu_dokumen_bermasalah_tidak_mengosongkan_seluruh_daftar(client, auth_headers,
                                                                   penerimaan_siap_pindah, db_session):
    """Penerimaan tanpa gudang (jasa/biaya) dilewati, bukan menggagalkan daftar."""
    from models.purchasing import GRNItem, GoodsReceivedNote

    grn, bahan = penerimaan_siap_pindah
    pincang = GoodsReceivedNote(grn_number='BPB-PND-002', supplier_id=grn.supplier_id, status='approved',
                                receipt_date=datetime(2026, 11, 26))
    db_session.add(pincang)
    db_session.commit()
    db_session.add(GRNItem(grn_id=pincang.id, material_id=bahan.id, quantity_ordered=10,
                           quantity_received=10, quantity_accepted=10, uom='KG', location_id=None))
    db_session.commit()

    r = client.get('/api/stock-transfers/sources', headers=auth_headers)

    assert r.status_code == 200
    nomor = [s['source_number'] for s in r.get_json()['sources']]
    assert 'BPB-PND-001' in nomor
    assert 'BPB-PND-002' not in nomor
