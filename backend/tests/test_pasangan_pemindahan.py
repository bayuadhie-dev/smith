"""Dua kaki satu pemindahan harus terbaca sepasang di layar mutasi.

Pemindahan antar gudang selalu dua baris: keluar dari gudang asal, masuk ke
gudang tujuan. Di layar keduanya berdiri sendiri-sendiri dan tidak ada tanda
bahwa itu satu kejadian - itu yang bikin bingung tiga hari terakhir
(2026-12-02).

Penanda pasangannya TIDAK boleh memakai nomor dokumen: lewat Pemindahan Barang,
kaki keluar membawa nomor pemindahan sedangkan kaki masuk membawa nomor terima
barang. Yang sama cuma dokumen asalnya (reference_type + reference_id).
"""
from datetime import datetime

import pytest


@pytest.fixture
def lokasi(db_session):
    from models.warehouse import WarehouseLocation, WarehouseZone

    hasil = []
    for kode, nama in (('Z-PSG-A', 'Gudang A Pasangan'), ('Z-PSG-B', 'Gudang B Pasangan')):
        z = WarehouseZone(code=kode, name=nama, material_type='raw_materials')
        db_session.add(z)
        db_session.commit()
        lok = WarehouseLocation(zone_id=z.id, location_code=f'{kode}-01', rack='R', level='L',
                                position='P', capacity=10000, capacity_uom='kg', is_active=True)
        db_session.add(lok)
        db_session.commit()
        hasil.append(lok)
    return hasil


def _tulis(db_session, material_id, nomor, jenis, arah, qty, dari, ke, ref_id, ref_nomor):
    from models.wms_advanced import InventoryTransaction

    t = InventoryTransaction(
        transaction_number=nomor, transaction_type=jenis, direction=arah, quantity=qty,
        transaction_date=datetime(2026, 12, 2), material_id=material_id,
        from_location_id=dari, to_location_id=ke,
        reference_type='stock_transfer', reference_id=ref_id, reference_number=ref_nomor)
    db_session.add(t)
    db_session.commit()
    return t


def test_dua_kaki_membawa_penanda_yang_sama(client, auth_headers, db_session, test_material, lokasi):
    """Walau nomor dokumennya berbeda - itu memang terjadi di alur aslinya."""
    a, b = lokasi
    _tulis(db_session, test_material.id, 'TXN-PSG-1', 'transfer_out', 'out', 60, a.id, b.id, 77, 'TRF-001')
    _tulis(db_session, test_material.id, 'TXN-PSG-2', 'transfer_in', 'in', 60, a.id, b.id, 77, 'TB-009')

    r = client.get(f'/api/wms/transactions?material_id={test_material.id}&per_page=50',
                   headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    baris = r.get_json()['transactions']
    penanda = {b['transaction_number']: b['pasangan'] for b in baris}
    assert penanda['TXN-PSG-1'] == penanda['TXN-PSG-2'] is not None
    assert penanda['TXN-PSG-1'] == 'stock_transfer:77'


def test_mutasi_biasa_tidak_diberi_penanda(client, auth_headers, db_session, test_material, lokasi):
    """Penerimaan dan pemakaian berdiri sendiri - memberi tanda pasangan di situ
    malah menyesatkan."""
    a, _ = lokasi
    _tulis(db_session, test_material.id, 'TXN-PSG-3', 'stock_out', 'out', 10, a.id, None, 88, 'SJ-1')

    baris = client.get(f'/api/wms/transactions?material_id={test_material.id}&per_page=50',
                       headers=auth_headers).get_json()['transactions']

    satu = next(b for b in baris if b['transaction_number'] == 'TXN-PSG-3')
    assert satu['pasangan'] is None


def test_pemindahan_tanpa_dokumen_asal_tidak_dipaksa_berpasangan(client, auth_headers, db_session,
                                                                 test_material, lokasi):
    """Tanpa reference_id tidak ada yang bisa dipakai memastikan pasangannya -
    lebih baik tanpa tanda daripada menandai baris yang salah."""
    from models.wms_advanced import InventoryTransaction

    a, b = lokasi
    db_session.add(InventoryTransaction(
        transaction_number='TXN-PSG-4', transaction_type='transfer_out', direction='out',
        quantity=5, transaction_date=datetime(2026, 12, 2), material_id=test_material.id,
        from_location_id=a.id, to_location_id=b.id))
    db_session.commit()

    baris = client.get(f'/api/wms/transactions?material_id={test_material.id}&per_page=50',
                       headers=auth_headers).get_json()['transactions']

    satu = next(x for x in baris if x['transaction_number'] == 'TXN-PSG-4')
    assert satu['pasangan'] is None


def test_satuan_ikut_tercatat_di_mutasi(db_session, test_material, lokasi):
    """Kolom uom ada sejak awal tapi tidak satu pun pemanggil mengisinya, jadi
    SEMUA baris tersimpan tanpa satuan - di layar Qty cuma angka telanjang dan
    subtotal tidak bisa memisahkan kilogram dari pcs (2026-12-02)."""
    from models import db
    from utils.inventory_helpers import record_inventory_transaction

    a, b = lokasi
    t = record_inventory_transaction(transaction_type='transfer_out', direction='out', quantity=5,
                                     material_id=test_material.id, from_location_id=a.id,
                                     to_location_id=b.id, created_by=1)
    db.session.commit()

    assert t.uom == test_material.primary_uom
    assert t.uom, 'satuan tidak boleh kosong'


def test_satuan_barang_jadi_ikut_terbaca(db_session, test_product, lokasi):
    from models import db
    from utils.inventory_helpers import record_inventory_transaction

    a, _ = lokasi
    t = record_inventory_transaction(transaction_type='stock_in', direction='in', quantity=3,
                                     product_id=test_product.id, to_location_id=a.id, created_by=1)
    db.session.commit()

    assert t.uom == test_product.primary_uom
