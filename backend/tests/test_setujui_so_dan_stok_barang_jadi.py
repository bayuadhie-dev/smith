"""Finished goods that already exist: approve the order, enter stock per batch,
and keep the value entered on an adjustment as the shipment cost."""
from datetime import date

import pytest

from models import db


@pytest.fixture
def gudang(db_session):
    from models.warehouse import WarehouseLocation, WarehouseZone
    z = WarehouseZone(name='Gudang Barang Jadi Uji', code='FG-UJI', material_type='finished_goods')
    db_session.add(z)
    db_session.commit()
    lok = WarehouseLocation(zone_id=z.id, location_code='FG-UJI-01', rack='R1', level='L1', position='P1',
                            capacity=0, capacity_uom='PCS', is_active=True)
    db_session.add(lok)
    db_session.commit()
    return lok


@pytest.fixture
def barang_jadi(db_session, test_product):
    test_product.material_type = 'finished_goods'
    test_product.cost = 0
    db_session.commit()
    return test_product


def _input(client, headers, produk, lok, qty, batch, ed=None):
    return client.post('/api/warehouse/stock-input', headers=headers, json={
        'reference_number': f'SI-{batch}-{qty}', 'items': [{
            'item_type': 'product', 'product_id': produk.id, 'quantity': qty,
            'location_id': lok.id, 'batch_number': batch, 'expiry_date': ed}]})


def _baris(produk):
    from models.warehouse import Inventory
    db.session.expire_all()
    return Inventory.query.filter_by(product_id=produk.id).order_by(Inventory.id).all()


def test_setujui_so_tanpa_bom_tidak_membuat_spk(client, auth_headers, db_session, test_customer, test_product):
    from models.production import ProductionPlan, WorkOrder
    from models.sales import SalesOrder, SalesOrderItem
    so = SalesOrder(order_number='SO-SETUJU-1', customer_id=test_customer.id, order_date=date(2026, 12, 22),
                    status='draft', total_amount=0)
    db_session.add(so)
    db_session.commit()
    db_session.add(SalesOrderItem(order_id=so.id, line_number=1, product_id=test_product.id, quantity=630,
                                  uom='ROL', unit_price=1000, total_price=630000))
    db_session.commit()

    r = client.put(f'/api/sales/orders/{so.id}/confirm', headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    db_session.expire_all()
    assert db_session.get(SalesOrder, so.id).status == 'confirmed'
    assert WorkOrder.query.count() == 0 and ProductionPlan.query.count() == 0


def test_tiap_batch_punya_baris_stok_sendiri(client, auth_headers, barang_jadi, gudang):
    for qty, batch, ed in ((100, 'B-1', '2028-01-31'), (50, 'B-2', None), (25, ' B-1 ', None)):
        r = _input(client, auth_headers, barang_jadi, gudang, qty, batch, ed)
        assert r.status_code == 201, r.get_json()

    b = _baris(barang_jadi)
    assert [(x.batch_number, float(x.quantity_on_hand)) for x in b] == [('B-1', 125.0), ('B-2', 50.0)]
    assert b[0].expiry_date == date(2028, 1, 31)
    assert {x.stock_status for x in b} == {'quarantine'}


def test_tidak_menumpuk_ke_stok_yang_sudah_dirilis_qc(client, auth_headers, db_session, barang_jadi, gudang):
    _input(client, auth_headers, barang_jadi, gudang, 100, 'B-1')
    lama = _baris(barang_jadi)[0]
    lama.stock_status = 'released'
    db_session.commit()

    _input(client, auth_headers, barang_jadi, gudang, 40, 'B-1')

    assert [(x.stock_status, float(x.quantity_on_hand)) for x in _baris(barang_jadi)] == [
        ('released', 100.0), ('quarantine', 40.0)]


def test_kedaluwarsa_berbeda_pada_batch_sama_ditolak(client, auth_headers, barang_jadi, gudang):
    _input(client, auth_headers, barang_jadi, gudang, 100, 'B-1', '2028-01-31')
    r = _input(client, auth_headers, barang_jadi, gudang, 10, 'B-1', '2029-01-31')
    assert r.status_code == 400 and '31-01-2028' in r.get_json()['message']
    assert float(_baris(barang_jadi)[0].quantity_on_hand) == 100.0


def test_tanpa_nomor_batch_tetap_bisa(client, auth_headers, barang_jadi, gudang):
    for _ in range(2):
        assert _input(client, auth_headers, barang_jadi, gudang, 10, '').status_code == 201
    b = _baris(barang_jadi)
    assert len(b) == 1 and float(b[0].quantity_on_hand) == 20.0


@pytest.mark.parametrize('isian', [{'total_cost_impact': 76624538}, {'unit_cost': 50081.3974}])
def test_nilai_penyesuaian_jadi_harga_pokok_sampai_setelah_rilis_qc(db_session, test_user, barang_jadi, gudang,
                                                                    isian):
    from models.approval_workflow import ApprovalWorkflow
    from models.warehouse import Inventory
    from models.warehouse_adjustment import InventoryAdjustment
    from models.wms_advanced import InventoryTransaction
    from routes.approval_workflow import apply_workflow_side_effect
    from utils.fifo_helper import _get_inventory_unit_cost
    from utils.inventory_helpers import apply_qc_disposition_splits

    inv = Inventory(product_id=barang_jadi.id, location_id=gudang.id, batch_number='B-HIJAU', quantity_on_hand=0,
                    quantity_reserved=0, quantity_available=0, stock_status='quarantine', is_active=True)
    db_session.add(inv)
    db_session.commit()
    adj = InventoryAdjustment(adjustment_number='ADJ-UJI-1', product_id=barang_jadi.id, inventory_id=inv.id,
                              location_id=gudang.id, adjustment_type='positive', reason='system_error',
                              system_quantity=0, physical_quantity=1530, adjustment_quantity=1530,
                              batch_number='B-HIJAU', status='pending_approval', requested_by=test_user.id, **isian)
    db_session.add(adj)
    db_session.commit()
    wf = ApprovalWorkflow(transaction_type='inventory_adjustment', transaction_id=adj.id,
                          transaction_number=adj.adjustment_number, status='pending_approval',
                          current_step='approval', submitted_by=test_user.id)
    db_session.add(wf)
    db_session.commit()

    apply_workflow_side_effect(wf, 'approve', test_user.id)
    db_session.commit()

    t = InventoryTransaction.query.filter_by(reference_type='inventory_adjustment').one()
    assert float(t.unit_cost) == pytest.approx(50081.3974)
    assert float(t.total_cost) == pytest.approx(76624538, abs=1)

    apply_qc_disposition_splits(inv.id, [{'status': 'released', 'quantity': 1530}], test_user.id)
    db_session.commit()
    rilis = Inventory.query.filter_by(product_id=barang_jadi.id, stock_status='released').one()
    assert float(rilis.quantity_on_hand) == 1530
    assert _get_inventory_unit_cost(rilis) == pytest.approx(50081.3974)


def test_top_so_bisa_diisi_dan_diubah(client, auth_headers, db_session, test_customer, test_product):
    test_customer.payment_terms_days = 0
    test_product.ppn_code = 'Y'
    db_session.commit()
    r = client.post('/api/sales/orders', headers=auth_headers, json={
        'customer_id': test_customer.id, 'order_date': '2026-12-22', 'payment_terms': 'due_on_receipt',
        'items': [{'product_id': test_product.id, 'quantity': 10, 'unit_price': 1000, 'uom': 'ROL'}]})
    assert r.status_code == 201, r.get_json()
    oid = r.get_json()['order_id']
    d = client.get(f'/api/sales/orders/{oid}', headers=auth_headers).get_json()
    assert d['payment_terms'] == 'due_on_receipt' and d['customer']['payment_terms_days'] == 0
    assert d['tax_amount'] == 1100 and d['total_amount'] == 11100

    for kirim, simpan in (('net_45', 'net_45'), ('', None)):
        assert client.put(f'/api/sales/orders/{oid}', headers=auth_headers,
                          json={'payment_terms': kirim}).status_code == 200
        d = client.get(f'/api/sales/orders/{oid}', headers=auth_headers).get_json()
        assert d['payment_terms'] == simpan and d['total_amount'] == 11100
