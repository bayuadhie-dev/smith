"""Menambah barang yang terlewat lewat layar koreksi penerimaan.

Sampai 2026-11-26 tidak ada jalannya: satu barang terlewat berarti gudang
membuat penerimaan KEDUA untuk isi yang sama (BPB-26/11/014 dan 014-1), dan
menurut gudang ada 8 nota lain yang mandek karena hal yang sama.

Yang dijaga: barang tambahan benar-benar menambah stok (bukan cuma baris di
dokumen), dan penerimaan yang sudah difaktur tetap tidak boleh ditambahi.
"""
from datetime import date, datetime

import pytest

from models import db


@pytest.fixture
def penerimaan(db_session):
    from models.product import Material
    from models.purchasing import GRNItem, GoodsReceivedNote, Supplier
    from models.warehouse import WarehouseLocation, WarehouseZone

    sup = Supplier(code='SUP-KRS', company_name='CAMPURAN', is_active=True)
    bahan_a = Material(code='BHN-A', name='Sticker A', material_type='packaging_materials',
                       category='BAHAN PEMBANTU', primary_uom='PCS', cost_per_unit=120, is_active=True)
    bahan_b = Material(code='BHN-B', name='Sticker B (terlewat)', material_type='packaging_materials',
                       category='BAHAN PEMBANTU', primary_uom='PCS', cost_per_unit=250, is_active=True)
    zona = WarehouseZone(code='WH-KRS', name='Gudang Koreksi', zone_type='storage', material_type='all')
    db_session.add_all([sup, bahan_a, bahan_b, zona])
    db_session.commit()
    lokasi = WarehouseLocation(zone_id=zona.id, location_code='KRS-01', rack='R', level='L',
                               position='P', capacity=999999, capacity_uom='PCS')
    db_session.add(lokasi)
    db_session.commit()

    grn = GoodsReceivedNote(grn_number='BPB-KRS-001', supplier_id=sup.id, status='pending',
                            receipt_date=datetime(2026, 11, 28))
    db_session.add(grn)
    db_session.commit()
    db_session.add(GRNItem(grn_id=grn.id, material_id=bahan_a.id, quantity_ordered=100,
                           quantity_received=100, quantity_accepted=100, uom='PCS',
                           batch_number='B-001', location_id=lokasi.id))
    db_session.commit()
    return grn, bahan_b, lokasi


def test_barang_tambahan_menambah_stok_sungguhan(client, db_session, penerimaan, auth_headers):
    from models.purchasing import GRNItem
    from models.warehouse import Inventory
    from models.wms_advanced import InventoryTransaction

    grn, bahan_b, lokasi = penerimaan

    r = client.put(f'/api/purchasing/grn/{grn.id}', headers=auth_headers, json={
        'items': [{
            'material_id': bahan_b.id, 'quantity_received': 250, 'quantity_accepted': 250,
            'uom': 'PCS', 'location_id': lokasi.id, 'batch_number': 'B-002',
            'item_name': 'Sticker B (terlewat)',
        }],
    })

    assert r.status_code == 200, r.get_json()
    baris = GRNItem.query.filter_by(grn_id=grn.id, material_id=bahan_b.id).first()
    assert baris is not None and float(baris.quantity_accepted) == 250
    stok = Inventory.query.filter_by(material_id=bahan_b.id, supplier_batch='B-002').first()
    assert stok is not None and float(stok.quantity_on_hand) == 250 and stok.stock_status == 'quarantine'
    mutasi = InventoryTransaction.query.filter_by(reference_number='BPB-KRS-001',
                                                  material_id=bahan_b.id).first()
    assert mutasi is not None and mutasi.direction == 'in'


def test_barang_tambahan_tanpa_gudang_ditolak(client, db_session, penerimaan, auth_headers):
    """Tanpa lokasi, stoknya tidak akan ke mana-mana - lebih baik ditolak
    daripada diam-diam cuma menambah baris di dokumen."""
    grn, bahan_b, _ = penerimaan

    r = client.put(f'/api/purchasing/grn/{grn.id}', headers=auth_headers, json={
        'items': [{'material_id': bahan_b.id, 'quantity_received': 10, 'uom': 'PCS'}],
    })

    assert r.status_code == 400
    assert 'gudang' in r.get_json()['error'].lower()


def test_penerimaan_yang_sudah_difaktur_bernilai_tidak_bisa_ditambahi(client, db_session, penerimaan, auth_headers):
    from models.finance import Invoice
    from models.purchasing import PurchaseOrder

    grn, bahan_b, lokasi = penerimaan
    po = PurchaseOrder(po_number='PO-KRS-001', supplier_id=grn.supplier_id, order_date=date(2026, 11, 20),
                       status='received', total_amount=0)
    db_session.add(po)
    db_session.commit()
    grn.po_id = po.id
    db_session.add(Invoice(invoice_number='PI-KRS-001', invoice_type='purchase', purchase_order_id=po.id,
                           invoice_date=date(2026, 11, 29), due_date=date(2026, 12, 29),
                           total_amount=1000, balance_due=1000, status='sent'))
    db_session.commit()

    r = client.put(f'/api/purchasing/grn/{grn.id}', headers=auth_headers, json={
        'items': [{'material_id': bahan_b.id, 'quantity_received': 10, 'uom': 'PCS',
                   'location_id': lokasi.id}],
    })

    assert r.status_code == 400
    assert 'difaktur' in r.get_json()['error'].lower()


def test_penerimaan_disetujui_dan_berfaktur_nol_tetap_bisa_ditambahi(client, db_session, penerimaan, auth_headers):
    """Keadaan sebenarnya di pabrik (2026-11-26): gerbang QC dimatikan sehingga
    setiap penerimaan lahir berstatus `approved`, dan penerimaan tanpa PO selalu
    dilengkapi faktur Rp 0. Dua hal itu dulu mengunci layar koreksi - gudang
    tidak bisa menambah barang yang terlewat sama sekali, padahal tidak ada
    nilai apa pun yang perlu dijaga kecocokannya."""
    from models.finance import Invoice
    from models.purchasing import GRNItem

    grn, bahan_b, lokasi = penerimaan
    grn.status = 'approved'
    db_session.add(Invoice(invoice_number='PI-KRS-NOL', invoice_type='purchase', grn_id=grn.id,
                           invoice_date=date(2026, 11, 29), due_date=date(2026, 12, 29),
                           total_amount=0, balance_due=0, status='paid'))
    db_session.commit()

    r = client.put(f'/api/purchasing/grn/{grn.id}', headers=auth_headers, json={
        'items': [{'material_id': bahan_b.id, 'quantity_received': 40, 'quantity_accepted': 40,
                   'uom': 'PCS', 'location_id': lokasi.id, 'batch_number': 'B-003'}],
    })

    assert r.status_code == 200, r.get_json()
    assert GRNItem.query.filter_by(grn_id=grn.id, material_id=bahan_b.id).first() is not None
