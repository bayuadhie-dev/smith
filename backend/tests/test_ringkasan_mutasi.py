"""Kartu ringkasan di layar Transaksi Stok.

Dua angka di situ dulu menyesatkan (2026-12-02):
  - Jumlahnya menggabungkan kilogram, pcs, dan liter jadi satu bilangan.
  - Totalnya rupiah tampil seperti nilai seluruh mutasi, padahal cuma
    menjumlah baris yang kebetulan membawa harga. Keputusan Finance: mutasi
    tanpa nilai transaksi memang dibiarkan kosong - maka layarnya harus
    menyebutkan totalnya mewakili berapa baris.
"""
from datetime import datetime

import pytest


@pytest.fixture
def lokasi(db_session):
    from models.warehouse import WarehouseLocation, WarehouseZone

    z = WarehouseZone(code='Z-RGK', name='Zona Ringkasan', material_type='raw_materials')
    db_session.add(z)
    db_session.commit()
    lok = WarehouseLocation(zone_id=z.id, location_code='RGK-01', rack='R', level='L',
                            position='P', capacity=10000, capacity_uom='kg', is_active=True)
    db_session.add(lok)
    db_session.commit()
    return lok


@pytest.fixture
def mutasi(db_session, test_material, test_product, lokasi):
    """Dua satuan berbeda, dan hanya satu baris yang membawa nilai."""
    from models.wms_advanced import InventoryTransaction

    baris = [
        ('TXN-RGK-1', 'stock_in', 'in', 100, 'KG', test_material.id, None, 500000),
        ('TXN-RGK-2', 'stock_out', 'out', 40, 'KG', test_material.id, None, None),
        ('TXN-RGK-3', 'stock_in', 'in', 7, 'PCS', None, test_product.id, None),
    ]
    for nomor, jenis, arah, qty, uom, mat, prod, nilai in baris:
        db_session.add(InventoryTransaction(
            transaction_number=nomor, transaction_type=jenis, direction=arah, quantity=qty,
            uom=uom, material_id=mat, product_id=prod, to_location_id=lokasi.id,
            total_cost=nilai, transaction_date=datetime(2026, 12, 2)))
    db_session.commit()


def _ringkasan(client, headers):
    r = client.get('/api/wms/transactions/summary?start_date=2026-12-02&end_date=2026-12-02',
                   headers=headers)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_jumlah_dipisah_per_satuan(client, auth_headers, mutasi):
    d = _ringkasan(client, auth_headers)

    per = {x['uom']: x for x in d['qty_per_satuan']}
    assert per['KG']['masuk'] == 100 and per['KG']['keluar'] == 40 and per['KG']['net'] == 60
    assert per['PCS']['masuk'] == 7 and per['PCS']['net'] == 7
    # Tidak boleh ada satu angka gabungan yang mencampur KG dengan PCS.
    assert set(per) == {'KG', 'PCS'}


def test_berapa_baris_yang_benar_benar_bernilai_ikut_disebut(client, auth_headers, mutasi):
    d = _ringkasan(client, auth_headers)

    assert d['baris_total'] == 3
    assert d['baris_bernilai'] == 1
    assert d['total_amount_in'] == 500000


def test_satuan_ikut_di_rincian_per_jenis(client, auth_headers, mutasi):
    d = _ringkasan(client, auth_headers)

    assert all('uom' in x for x in d['by_type'])
