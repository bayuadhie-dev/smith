"""
Fase 13 (fix_report_3.md, 2026-10-02): issue_materials() memotong stok bahan
baku lewat FIFO tapi tidak pernah memposting jurnal untuk pemakaian itu -
ketahuan dari uji produksi menyeluruh, sebatch besar bahan baku terpakai tanpa
jejak akuntansi sama sekali.

2026-12-10: endpoint itu TIDAK memotong stok lagi. Rantainya sekarang
Permintaan Barang -> Kirim Barang -> Terima Barang -> Pemakaian Barang, dan
jurnal Dr BDP / Cr Persediaan hidup di dokumen Pemakaian Barang - jaminannya
dijaga di tests/test_pemakaian_barang.py. Yang dijaga DI SINI adalah
penggantinya: tombol lama tidak boleh diam-diam memotong stok lagi.
"""
from datetime import date


def _setup_materials_default_accounts(db_session):
    from models.finance import Account, GlobalAccountDefault

    persediaan = Account(account_code='TEST-F13-RM', account_name='Persediaan Bahan Baku Test', account_type='asset', normal_balance='debit')
    wip = Account(account_code='TEST-F13-WIP', account_name='Persediaan WIP Test', account_type='asset', normal_balance='debit')
    db_session.add_all([persediaan, wip])
    db_session.commit()
    db_session.add(GlobalAccountDefault(transaction_key='akun_persediaan_id', account_id=persediaan.id))
    db_session.add(GlobalAccountDefault(transaction_key='wip_persediaan', account_id=wip.id))
    db_session.commit()
    return persediaan, wip


def _setup_reserved_inventory(db_session, test_material, quantity=100, unit_cost=5000):
    from models.warehouse import WarehouseZone, WarehouseLocation, Inventory

    test_material.cost_per_unit = unit_cost
    db_session.commit()

    zone = WarehouseZone(code='Z-F13-MI', name='Zone Material Issue F13', material_type='raw_materials')
    db_session.add(zone)
    db_session.commit()
    location = WarehouseLocation(
        zone_id=zone.id, location_code='LOC-F13-MI', rack='R1', level='L1', position='P1',
        capacity=10000, capacity_uom='kg',
    )
    db_session.add(location)
    db_session.commit()

    inv = Inventory(
        material_id=test_material.id, location_id=location.id,
        quantity_on_hand=quantity, quantity_available=0, quantity_reserved=quantity,
        stock_status='available',
    )
    db_session.add(inv)
    db_session.commit()
    return inv


def _make_material_issue(db_session, test_material, test_user, required=50):
    from models.material_issue import MaterialIssue, MaterialIssueItem

    mi = MaterialIssue(
        issue_number='MI-TEST-F13-001', trigger_source='manual', status='approved',
        requested_by=test_user.id,
    )
    db_session.add(mi)
    db_session.flush()
    item = MaterialIssueItem(
        material_issue_id=mi.id, line_number=1, material_id=test_material.id,
        description=test_material.name, required_quantity=required, issued_quantity=0,
        uom='KG', status='pending',
    )
    db_session.add(item)
    db_session.commit()
    return mi, item


def test_tombol_keluarkan_lama_tidak_memotong_stok_lagi(client, auth_headers, db_session,
                                                        test_material, test_user):
    """Dulu menekan ini memotong stok FIFO dari gudang penyimpanan sekaligus
    menjurnalnya. Sekarang gudang yang menyerahkan lewat Kirim Barang, dan
    produksi yang mencatat Pemakaian Barang."""
    from models.warehouse import Inventory

    _setup_materials_default_accounts(db_session)
    mi, item = _make_material_issue(db_session, test_material, test_user, required=50)
    sebelum = sum(float(i.quantity_on_hand or 0) for i in
                  Inventory.query.filter_by(material_id=test_material.id).all())

    resp = client.put(f'/api/production/material-issues/{mi.id}/issue', json={},
                      headers=auth_headers)
    assert resp.status_code == 409, resp.get_json()
    pesan = str(resp.get_json())
    assert 'Kirim Barang' in pesan and 'Pemakaian Barang' in pesan

    sesudah = sum(float(i.quantity_on_hand or 0) for i in
                  Inventory.query.filter_by(material_id=test_material.id).all())
    assert sesudah == sebelum, 'stok gudang tidak boleh berkurang dari tombol ini'

    from models.finance import AccountingEntry
    assert not AccountingEntry.query.filter_by(reference_type='material_issue',
                                               reference_id=mi.id).all()
