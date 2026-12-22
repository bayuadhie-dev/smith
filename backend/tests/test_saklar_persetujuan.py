"""The approval switch: off means documents are approved on submission through
the normal approval code, on (or any doubt) means nothing changes."""
import json

import pytest

from models import db


@pytest.fixture
def mati(client, auth_headers):
    r = client.put('/api/approval/saklar', headers=auth_headers, json={'aktif': False, 'alasan': 'uji'})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['aktif'] is False


@pytest.fixture
def stok(db_session, test_product):
    from models.finance import Account
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone
    z = WarehouseZone(name='Gudang Saklar', code='FG-SKL', material_type='finished_goods')
    db_session.add(z)
    db_session.commit()
    lok = WarehouseLocation(zone_id=z.id, location_code='FG-SKL-01', rack='R1', level='L1', position='P1',
                            capacity=0, capacity_uom='PCS', is_active=True)
    sedia = Account(account_code='SKL-1', account_name='Persediaan', account_type='asset', normal_balance='debit', is_active=True)
    lawan = Account(account_code='SKL-2', account_name='WIP', account_type='asset', normal_balance='debit', is_active=True)
    db_session.add_all([lok, sedia, lawan])
    db_session.commit()
    inv = Inventory(product_id=test_product.id, location_id=lok.id, batch_number='011 22L 26', quantity_on_hand=0,
                    quantity_reserved=0, quantity_available=0, stock_status='quarantine', is_active=True)
    db_session.add(inv)
    db_session.commit()
    return inv, sedia, lawan


def _ajukan_penyesuaian(client, headers, stok, monkeypatch):
    inv, sedia, lawan = stok
    monkeypatch.setattr('utils.finance_helpers.resolve_account', lambda *a, **k: sedia.id)
    r = client.post('/api/wms/adjustments', headers=headers, json={
        'inventory_id': inv.id, 'physical_quantity': 100, 'unit_cost': 500, 'reason': 'other',
        'akun_penyesuaian_id': lawan.id})
    assert r.status_code == 201, r.get_json()
    return client.post(f"/api/wms/adjustments/{r.get_json()['adjustment']['id']}/submit-approval", headers=headers)


def _so(client, headers, customer, product):
    r = client.post('/api/sales/orders', headers=headers, json={
        'customer_id': customer.id, 'order_date': '2026-12-23',
        'items': [{'product_id': product.id, 'quantity': 10, 'unit_price': 1000, 'uom': 'ROL'}]})
    assert r.status_code == 201, r.get_json()
    from models.sales import SalesOrder
    db.session.expire_all()
    return r.get_json(), db.session.get(SalesOrder, r.get_json()['order_id'])


def _po(client, headers, db_session, material):
    from models.purchasing import PurchaseOrder
    from models.product import Material  # noqa: F401
    from models.purchasing import Supplier
    s = Supplier(code='SUP-SKL', company_name='Pemasok Saklar', is_active=True)
    db_session.add(s)
    db_session.commit()
    r = client.post('/api/purchasing/purchase-orders', headers=headers, json={
        'supplier_id': s.id, 'order_date': '2026-12-23', 'currency': 'IDR',
        'items': [{'material_id': material.id, 'quantity': 1, 'unit_price': 1000, 'uom': 'KG'}]})
    assert r.status_code == 201, r.get_json()
    pid = r.get_json()['po_id']
    r = client.post(f'/api/purchasing/purchase-orders/{pid}/submit-approval', headers=headers, json={})
    assert r.status_code == 200, r.get_json()
    db.session.expire_all()
    return r.get_json(), db.session.get(PurchaseOrder, pid)


def _pr(client, headers):
    r = client.post('/api/purchasing/purchase-requisitions', headers=headers, json={'department': 'IT', 'items': [
        {'item_name': 'Barang', 'quantity': 1, 'uom': 'pcs', 'estimated_unit_price': 900000000}]})
    r = client.post(f"/api/purchasing/purchase-requisitions/{r.get_json()['id']}/submit", headers=headers)
    assert r.status_code == 200, r.get_json()
    return r.get_json()['pr']


def test_bawaan_aktif_dan_semua_dokumen_menunggu(client, auth_headers, db_session, test_user, test_customer,
                                                 test_product, test_material, stok, monkeypatch):
    from utils.pr_approval import set_chain
    set_chain([{'kind': 'menyetujui', 'user_id': test_user.id}])
    assert client.get('/api/approval/saklar', headers=auth_headers).get_json() == {'aktif': True, 'riwayat': []}
    assert _so(client, auth_headers, test_customer, test_product)[1].status == 'draft'
    assert _po(client, auth_headers, db_session, test_material)[1].status == 'pending_approval'
    assert _pr(client, auth_headers)['status'] == 'submitted'
    r = _ajukan_penyesuaian(client, auth_headers, stok, monkeypatch)
    assert r.status_code == 200 and 'auto_approved' not in r.get_json()
    db_session.expire_all()
    assert float(stok[0].quantity_on_hand) == 0


def test_mati_po_pr_dan_so_langsung_sah(client, auth_headers, db_session, test_user, test_customer, test_product,
                                        test_material, mati):
    from models.approval_workflow import ApprovalHistory, ApprovalWorkflow
    from utils.pr_approval import set_chain
    set_chain([{'kind': 'menyetujui', 'user_id': test_user.id}])
    isi, so = _so(client, auth_headers, test_customer, test_product)
    assert isi['auto_approved'] is True and so.status == 'confirmed'
    isi, po = _po(client, auth_headers, db_session, test_material)
    assert isi['data']['auto_approved'] is True and po.status == 'approved'
    assert _pr(client, auth_headers)['status'] == 'approved'

    wf = ApprovalWorkflow.query.filter_by(transaction_type='purchase_order', transaction_id=po.id).one()
    # Nobody checked it, so nobody is recorded as reviewer or approver.
    assert wf.status == 'approved' and wf.reviewer_id is None and wf.approver_id is None
    riwayat = ApprovalHistory.query.filter_by(workflow_id=wf.id, action='approve').one()
    assert riwayat.action_by == test_user.id and 'dinonaktifkan' in riwayat.notes


def test_mati_penyesuaian_mengubah_stok_dan_memposting_jurnal_sekali(client, auth_headers, db_session, stok, mati,
                                                                     monkeypatch):
    from models.finance import AccountingEntry
    from models.wms_advanced import InventoryTransaction
    r = _ajukan_penyesuaian(client, auth_headers, stok, monkeypatch)
    assert r.status_code == 200 and r.get_json()['auto_approved'] is True, r.get_json()
    db_session.expire_all()
    inv, sedia, lawan = stok
    assert float(inv.quantity_on_hand) == 100 and inv.stock_status == 'quarantine'
    assert float(InventoryTransaction.query.filter_by(reference_type='inventory_adjustment').one().unit_cost) == 500
    baris = AccountingEntry.query.filter(AccountingEntry.account_id.in_([sedia.id, lawan.id])).all()
    assert sorted((b.account_id, float(b.debit_amount), float(b.credit_amount)) for b in baris) == sorted(
        [(sedia.id, 50000.0, 0.0), (lawan.id, 0.0, 50000.0)])


def test_mati_periode_tertutup_tidak_meninggalkan_apa_pun(client, auth_headers, db_session, stok, mati, monkeypatch):
    from models.approval_workflow import ApprovalWorkflow
    monkeypatch.setattr('utils.finance_helpers.is_period_locked', lambda *a, **k: True)
    r = _ajukan_penyesuaian(client, auth_headers, stok, monkeypatch)
    assert r.status_code >= 400 and 'sudah ditutup' in r.get_json()['error']
    db_session.expire_all()
    assert float(stok[0].quantity_on_hand) == 0 and ApprovalWorkflow.query.count() == 0


def test_dokumen_yang_sudah_menunggu_tidak_ikut_sah(client, auth_headers, db_session, test_material):
    po = _po(client, auth_headers, db_session, test_material)[1]
    assert client.put('/api/approval/saklar', headers=auth_headers, json={'aktif': False}).status_code == 200
    db_session.expire_all()
    assert po.status == 'pending_approval'


def test_hanya_super_admin_dan_baris_palsu_diabaikan(client, auth_headers, db_session, test_user):
    from models.settings import SystemSetting
    from utils.saklar_persetujuan import KUNCI, persetujuan_aktif
    # A row planted through the generic settings endpoints must not count.
    db_session.add(SystemSetting(setting_key=KUNCI, setting_category='x', setting_name='x', data_type='string',
                                 setting_value=json.dumps({'aktif': False}), is_editable=True))
    db_session.commit()
    assert persetujuan_aktif() is True

    assert client.put('/api/approval/saklar', headers=auth_headers, json={'aktif': 'false'}).status_code == 400
    assert client.put('/api/approval/saklar', headers=auth_headers, json={'aktif': False}).status_code == 200
    client.post('/api/settings/system-config/update', headers=auth_headers,
                json={'updates': [{'id': KUNCI, 'value': '{"aktif": true}'}]})
    db_session.expire_all()
    assert persetujuan_aktif() is False

    test_user.is_super_admin = False
    db_session.commit()
    assert client.put('/api/approval/saklar', headers=auth_headers, json={'aktif': True}).status_code == 403
    assert persetujuan_aktif() is False
