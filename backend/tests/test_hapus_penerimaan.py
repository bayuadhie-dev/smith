"""Menghapus penerimaan barang yang salah catat.

Kejadian 2026-11-26: gudang mencatat BPB-26/11/014, lalu mencatat ulang seluruh
isinya sebagai BPB-26/11/014-1 karena di layar koreksi tidak ada tombol menambah
item. Waktu yang pertama dihapus, sistem menolak dengan
"violates foreign key constraint inventory_grn_id_fkey": baris stok menyimpan
penunjuk ke penerimaan asalnya, dan baris itu masih bersisa karena batch yang
sama juga diterima lewat penerimaan satunya.

Yang dijaga tes ini: penerimaan dengan batch kembar tetap bisa dihapus, stok
yang ditarik hanya sebanyak yang datang dari penerimaan itu, dan sisanya milik
penerimaan lain tidak ikut hilang.
"""
from datetime import date, datetime

import pytest

from models import db


@pytest.fixture
def gudang(db_session):
    from models.product import Material
    from models.warehouse import WarehouseLocation, WarehouseZone

    bahan = Material(code='STK-UJI', name='STICKER UJI', material_type='packaging',
                     category='PACKAGING', primary_uom='PCS', is_active=True)
    zona = WarehouseZone(code='WH-UJI', name='Gudang Uji', zone_type='storage', material_type='all')
    db_session.add_all([bahan, zona])
    db_session.commit()
    lokasi = WarehouseLocation(zone_id=zona.id, location_code='UJI-01', rack='R', level='L',
                               position='P', capacity=999999, capacity_uom='PCS')
    db_session.add(lokasi)
    db_session.commit()
    return bahan, lokasi


def _penerimaan(nomor, bahan, lokasi, jumlah, batch, pemasok_id):
    """Satu penerimaan beserta jejaknya: baris GRN, stok, dan mutasi masuk."""
    from models.purchasing import GRNItem, GoodsReceivedNote
    from models.warehouse import Inventory
    from models.wms_advanced import InventoryTransaction

    g = GoodsReceivedNote(grn_number=nomor, supplier_id=pemasok_id, status='approved',
                          receipt_date=datetime(2026, 11, 28))
    db.session.add(g)
    db.session.commit()
    db.session.add(GRNItem(grn_id=g.id, material_id=bahan.id, quantity_ordered=jumlah,
                           quantity_received=jumlah, quantity_accepted=jumlah, uom='PCS',
                           batch_number=batch, location_id=lokasi.id))
    stok = Inventory.query.filter_by(material_id=bahan.id, location_id=lokasi.id,
                                     batch_number=batch).first()
    if stok:
        stok.quantity_on_hand = float(stok.quantity_on_hand or 0) + jumlah
        stok.quantity_available = float(stok.quantity_available or 0) + jumlah
    else:
        stok = Inventory(material_id=bahan.id, location_id=lokasi.id, batch_number=batch,
                         quantity_on_hand=jumlah, quantity_available=jumlah,
                         stock_status='available', is_active=True, grn_id=g.id)
        db.session.add(stok)
    db.session.add(InventoryTransaction(
        transaction_number=f'TXN-{nomor}', transaction_type='stock_in',
        transaction_date=datetime(2026, 11, 28), material_id=bahan.id, quantity=jumlah,
        uom='PCS', direction='in', batch_number=batch, to_location_id=lokasi.id,
        reference_type='goods_receipt', reference_number=nomor, status='completed'))
    db.session.commit()
    return g


def test_penerimaan_dengan_batch_kembar_tetap_bisa_dihapus(client, db_session, gudang, auth_headers):
    from models.purchasing import GoodsReceivedNote, Supplier
    from models.warehouse import Inventory

    bahan, lokasi = gudang
    sup = Supplier(code='SUP-KMB', company_name='CAMPURAN', is_active=True)
    db_session.add(sup)
    db_session.commit()

    batch = 'TMF/2611/0001 (26/BK-A/1955)'
    salah = _penerimaan('BPB-UJI-014', bahan, lokasi, 35500, batch, sup.id)
    _penerimaan('BPB-UJI-014-1', bahan, lokasi, 35500, batch, sup.id)

    stok = Inventory.query.filter_by(material_id=bahan.id, batch_number=batch).first()
    assert float(stok.quantity_on_hand) == 71000      # dua kali dicatat

    r = client.delete(f'/api/purchasing/grn/{salah.id}', headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    assert GoodsReceivedNote.query.filter_by(grn_number='BPB-UJI-014').first() is None
    # Yang tersisa persis milik penerimaan satunya - tidak ikut terhapus, tidak dobel.
    stok = Inventory.query.filter_by(material_id=bahan.id, batch_number=batch).first()
    assert float(stok.quantity_on_hand) == 35500
    assert GoodsReceivedNote.query.filter_by(grn_number='BPB-UJI-014-1').first() is not None


def test_stok_yang_sudah_terpakai_menahan_penghapusan(client, db_session, gudang, auth_headers):
    """Kalau barangnya sudah dipakai, riwayatnya tidak boleh dihapus - itu
    urusan retur atau penyesuaian stok, bukan menghapus jejak."""
    from models.purchasing import Supplier
    from models.warehouse import Inventory

    bahan, lokasi = gudang
    sup = Supplier(code='SUP-PKI', company_name='CAMPURAN', is_active=True)
    db_session.add(sup)
    db_session.commit()

    batch = 'TMF/2611/0002'
    g = _penerimaan('BPB-UJI-020', bahan, lokasi, 1000, batch, sup.id)
    stok = Inventory.query.filter_by(material_id=bahan.id, batch_number=batch).first()
    stok.quantity_on_hand = 400          # 600 sudah dipakai produksi
    stok.quantity_available = 400
    db_session.commit()

    r = client.delete(f'/api/purchasing/grn/{g.id}', headers=auth_headers)

    assert r.status_code == 409
    assert 'terpakai' in r.get_json()['error'].lower()
