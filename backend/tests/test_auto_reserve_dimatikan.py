"""Auto-reserve dimatikan - tidak ada dokumen lahir sendiri, stok tidak terkunci.

Pemilik 2026-12-12: "saya bikin batch yg dari SO, tapi itu hanya test, nah auto
reserve materialnya approved semua."

Yang bermasalah bukan pemesanan stoknya, melainkan dokumennya. Permintaan lahir
berstatus 'approved' dengan `approved_date` terisi tapi `approved_by` KOSONG -
dokumen yang mengaku disetujui padahal tidak ada yang menyetujui. Sejak
pemisahan tugas dipasang 2026-12-11, itu satu-satunya jalur yang masih bisa
melahirkan dokumen tersetujui tanpa manusia.

Ditutup di fungsinya, bukan di tujuh titik pemanggilnya - satu yang terlewat
berarti stok tetap bisa terkunci diam-diam. Tes ini menjaga kedua pintunya.
"""
from datetime import date

import pytest


def _bahan(db_session, kode, nama='Bahan uji'):
    from models.product import Material

    m = Material(code=kode, name=nama, material_type='raw_materials',
                 category='packaging', primary_uom='PCS', is_active=True)
    db_session.add(m)
    db_session.commit()
    return m


def _stok(db_session, bahan, jumlah):
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    z = WarehouseZone.query.filter_by(code='AR-WH').first()
    if not z:
        z = WarehouseZone(code='AR-WH', name='Gudang auto-reserve', zone_type='storage',
                          material_type='raw_materials', capacity=0,
                          capacity_uom='PCS', is_active=True)
        db_session.add(z)
        db_session.commit()
    lok = WarehouseLocation.query.filter_by(location_code='AR-WH-01').first()
    if not lok:
        lok = WarehouseLocation(zone_id=z.id, location_code='AR-WH-01', rack='1',
                                level='1', position='1', capacity=0,
                                capacity_uom='PCS', is_active=True)
        db_session.add(lok)
        db_session.commit()
    inv = Inventory(material_id=bahan.id, location_id=lok.id, quantity_on_hand=jumlah,
                    quantity_available=jumlah, quantity_reserved=0,
                    min_stock_level=0, max_stock_level=0)
    db_session.add(inv)
    db_session.commit()
    return inv


# ── Dua pintunya ────────────────────────────────────────────────────────────

def test_antrian_auto_reserve_tidak_membuat_apa_pun(db_session):
    from models.material_issue import MaterialIssue
    from utils.auto_reserve import process_auto_reserve_queue

    sebelum = MaterialIssue.query.count()
    hasil = process_auto_reserve_queue()

    assert hasil['disabled'] is True
    assert hasil['processed'] == 0 and hasil['created'] == []
    assert MaterialIssue.query.count() == sebelum


def test_pembuat_dokumennya_memulangkan_kosong(db_session):
    from models.material_issue import MaterialIssue
    from utils.auto_reserve import _create_auto_reserve_issue

    sebelum = MaterialIssue.query.count()
    assert _create_auto_reserve_issue([], requested_by=1) is None
    assert MaterialIssue.query.count() == sebelum


def test_badan_lamanya_tetap_ada_untuk_dihidupkan_lagi():
    """Disimpan utuh supaya bisa dinyalakan tanpa menggali riwayat git.

    Dan yang lama harus memanggil pembuat yang LAMA juga - kalau menunjuk
    versi matinya, menghidupkannya kembali tidak akan membuat apa pun dan
    diamnya sulit dilacak.
    """
    import inspect

    from utils import auto_reserve

    assert hasattr(auto_reserve, '_process_auto_reserve_queue_lama')
    assert hasattr(auto_reserve, '_create_auto_reserve_issue_lama')
    sumber = inspect.getsource(auto_reserve._process_auto_reserve_queue_lama)
    assert '_create_auto_reserve_issue_lama(' in sumber
    assert 'mi = _create_auto_reserve_issue(' not in sumber


# ── Lewat HTTP: menyetujui batch tidak lagi mengunci stok ───────────────────

def test_menyetujui_batch_tidak_mengunci_stok(client, auth_headers, db_session,
                                              test_product):
    """Keluhan aslinya: satu batch PERCOBAAN mengunci stok nyata.

    SPK tetap terbit - yang hilang cuma staging otomatisnya.
    """
    from models.batch_scheduling import ProductionBatch, ProductionRecipe
    from models.material_issue import MaterialIssue
    from models.production import BillOfMaterials, BOMItem, Machine, WorkOrder

    bahan = _bahan(db_session, 'AR-001')
    inv = _stok(db_session, bahan, 1000)

    mesin = Machine(code='MC-AR', name='Mesin auto-reserve', machine_type='test',
                    status='active')
    db_session.add(mesin)
    db_session.commit()
    wo = WorkOrder(wo_number='WO-AR-001', product_id=test_product.id, quantity=100,
                   uom='PCS', status='released', machine_id=mesin.id)
    db_session.add(wo)
    db_session.commit()

    bom = BillOfMaterials(bom_number='BOM-AR-001', product_id=test_product.id,
                          version='1.0', batch_size=100, batch_uom='PCS',
                          bom_level='finished_goods', is_active=True)
    db_session.add(bom)
    db_session.commit()
    db_session.add(BOMItem(bom_id=bom.id, line_number=1, material_id=bahan.id,
                           quantity=2, uom='PCS'))
    resep = ProductionRecipe(product_id=test_product.id, machine_id=mesin.id,
                             batch_size=100, rate_per_hour=10, is_default=True,
                             is_active=True)
    db_session.add(resep)
    db_session.commit()

    batch = ProductionBatch(batch_number='AR-BATCH-001', work_order_id=wo.id,
                            machine_id=mesin.id, recipe_id=resep.id,
                            scheduled_date=date.today(), shift_number=1,
                            sequence_in_shift=1, planned_qty=100, status='draft')
    db_session.add(batch)
    db_session.commit()

    sebelum = MaterialIssue.query.count()
    r = client.post('/api/batch-scheduling/batches/approve', headers=auth_headers,
                    json={'batch_ids': [batch.id]})
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert not d['errors'], d['errors']
    assert len(d['approved']) == 1

    # SPK tetap terbit.
    assert d['approved'][0]['spk_document_id']
    # Tapi tidak ada Permintaan yang lahir, dan alasannya disebut.
    assert d['approved'][0]['staging_material_issue_id'] is None
    assert 'dimatikan' in (d['approved'][0]['staging_skipped_reason'] or '').lower()
    assert MaterialIssue.query.count() == sebelum

    db_session.refresh(batch)
    assert batch.status == 'approved'
    db_session.refresh(inv)
    assert float(inv.quantity_reserved) == 0
    assert float(inv.quantity_available) == 1000


def test_tidak_ada_dokumen_tersetujui_tanpa_penyetuju(client, auth_headers, db_session):
    """Penjagaan yang sebenarnya: sejak SoD dipasang, 'approved' harus berarti
    ada orang yang menyetujui.

    Auto-reserve satu-satunya jalur yang masih melanggar itu - `approved_date`
    terisi, `approved_by` kosong.
    """
    from models.material_issue import MaterialIssue
    from utils.auto_reserve import process_auto_reserve_queue

    process_auto_reserve_queue()
    nakal = (MaterialIssue.query
             .filter(MaterialIssue.status.in_(('approved', 'partial', 'issued')),
                     MaterialIssue.approved_by.is_(None))
             .all())
    assert not nakal, [m.issue_number for m in nakal]
