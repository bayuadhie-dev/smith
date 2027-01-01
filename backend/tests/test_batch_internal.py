"""Received goods stay locked until QC gives the internal batch number (owner, 2026-12-31)."""
import pytest

from models import db

QC = '/api/qc-batch-status/barang-masuk'


def isi_semua(client, h):
    """Every waiting line gets a number, as QC would do."""
    baris = client.get(QC, headers=h).get_json()['baris']
    r = client.put(QC, headers=h, json={'items': [{'id': b['id'], 'batch_number': f'INT-{b["id"]}'} for b in baris]})
    assert r.status_code == 200, r.get_json()


@pytest.fixture
def g(client, auth_headers, db_session, test_material):
    from models.purchasing import Supplier
    from models.settings import SystemSetting
    from models.warehouse import WarehouseLocation, WarehouseZone
    s = Supplier(code='S-BI', company_name='Pemasok BI', is_active=True)
    db_session.add_all([s, SystemSetting(setting_key='purchasing.grn_tanpa_persetujuan', setting_category='purchasing',
                                         setting_name='x', setting_value='true', data_type='boolean')])
    lok = []
    for k, tipe in (('BI-A', 'storage'), ('BI-B', 'production')):
        z = WarehouseZone(code=k, name=k, zone_type=tipe, material_type='all')
        db_session.add(z)
        db_session.flush()
        lok.append(WarehouseLocation(zone_id=z.id, location_code=k, rack='1', level='1', position='1', capacity=9999, capacity_uom='KG'))
    db_session.add_all(lok)
    db_session.commit()
    return {'c': client, 'h': auth_headers, 'sup': s.id, 'mat': test_material.id, 'a': lok[0].id, 'b': lok[1].id}


def terima(g, *batches, qty=100):
    r = g['c'].post('/api/purchasing/grn', headers=g['h'], json={'supplier_id': g['sup'], 'items': [
        {'material_id': g['mat'], 'quantity_received': qty, 'uom': 'KG', 'location_id': g['a'], 'batch_number': b, 'unit_price': 10}
        for b in batches]})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['grn_id']


def stok(g, lok='a'):
    from models.warehouse import Inventory
    db.session.expire_all()
    return [(i.batch_number, i.supplier_batch, float(i.quantity_on_hand), i.stock_status) for i in
            Inventory.query.filter_by(material_id=g['mat'], location_id=g[lok]).filter(Inventory.quantity_on_hand > 0).order_by(Inventory.id)]


def tunggu(g, status='menunggu'):
    return g['c'].get(QC, headers=g['h'], query_string={'status': status}).get_json()['baris']


def isi(g, *pasangan):
    return g['c'].put(QC, headers=g['h'], json={'items': [{'id': i, 'batch_number': n} for i, n in pasangan]})


def pindah(g, qty):
    r = g['c'].post('/api/stock-transfers', headers=g['h'], json={
        'from_location_id': g['a'], 'to_location_id': g['b'], 'lines': [{'material_id': g['mat'], 'quantity': qty}]})
    return g['c'].post(f"/api/stock-transfers/{r.get_json()['id']}/ship", headers=g['h'], json={})


def test_locked_until_numbered_then_usable_under_the_internal_number(g):
    from models.wms_advanced import InventoryTransaction
    from utils.bom_explosion import get_current_stock
    terima(g, 'SUP-1', None)                                   # the supplier number is optional
    assert [(s[1], s[3]) for s in stok(g)] == [('SUP-1', 'quarantine'), (None, 'quarantine')]
    assert not get_current_stock(material_id=g['mat'])
    r = pindah(g, 50)
    assert r.status_code == 400 and 'nomor batch internal' in r.get_json()['error'] and len(stok(g)) == 2
    assert g['c'].get(f"/api/stock-transfers/location-stock/{g['a']}", headers=g['h']).get_json()['lines'] == []
    x, y = tunggu(g)
    assert x['batch_pemasok'] == 'SUP-1' and y['batch_pemasok'] is None
    assert isi(g, (x['id'], 'FSN-001')).status_code == 200
    assert stok(g)[0] == ('FSN-001', 'SUP-1', 100, 'available') and stok(g)[1][3] == 'quarantine'
    assert get_current_stock(material_id=g['mat']) == 100
    assert InventoryTransaction.query.filter_by(batch_number='FSN-001', direction='in').count() == 1
    assert pindah(g, 101).status_code == 400                   # the other 100 is still locked
    assert pindah(g, 60).status_code == 200
    assert [b['id'] for b in tunggu(g)] == [y['id']] and tunggu(g, 'terisi')[0]['batch_internal'] == 'FSN-001'


def test_the_same_supplier_batch_never_joins_open_stock(g):
    terima(g, 'SUP-1')
    isi_semua(g['c'], g['h'])
    terima(g, 'SUP-1', qty=30)
    assert [(s[2], s[3]) for s in stok(g)] == [(100, 'available'), (30, 'quarantine')]


def test_numbers_are_unique_checked_together_and_fixable_until_used(g):
    terima(g, 'A', 'B')
    x, y = (b['id'] for b in tunggu(g))
    assert isi(g, (x, 'N-1'), (y, 'N-1')).status_code == 409 and len(tunggu(g)) == 2     # all or none
    assert isi(g, (x, ' ')).status_code == 409 and isi(g, (x, 'MENUNGGU QC #9')).status_code == 409
    assert isi(g, (x, 'N-1'), (y, 'N-2')).status_code == 200
    assert isi(g, (x, 'N-3')).status_code == 200 and stok(g)[0][0] == 'N-3'
    assert pindah(g, 10).status_code == 200
    assert isi(g, (x, 'N-4')).status_code == 409


def test_no_side_door_to_release_or_use_it(g):
    from models.warehouse import Inventory
    from utils.batch_internal import BatchError
    from utils.inventory_helpers import record_inventory_transaction
    terima(g, 'A')
    i = Inventory.query.filter_by(material_id=g['mat']).one()
    r = g['c'].put(f'/api/qc-batch-status/batches/{i.id}/status', headers=g['h'], json={'new_status': 'available', 'reason': 'x'})
    assert r.status_code == 409 and 'nomor batch internal' in r.get_json()['error']
    with pytest.raises(BatchError):
        record_inventory_transaction('material_issue', 'out', 1, material_id=g['mat'], batch_number=i.batch_number,
                                     from_location_id=g['a'], reference_type='material_issue')


def test_receipt_shows_the_supplier_batch_and_can_be_edited_or_deleted(g):
    gid = terima(g, 'A')
    u = f'/api/purchasing/grn/{gid}'
    baca = lambda: g['c'].get(u, headers=g['h']).get_json()['items']  # noqa: E731
    it, = baca()
    assert (it['batch_number'], it['batch_internal'], it['status_batch']) == ('A', None, 'menunggu')
    assert g['c'].put(u, headers=g['h'], json={'items': [{'id': it['id'], 'batch_number': 'A-REV'}]}).status_code == 200
    isi(g, (it['id'], 'N-1'))
    r = g['c'].put(u, headers=g['h'], json={'rebatch': [{'ids': [it['id']], 'items': [
        {'id': it['id'], 'batch_number': 'A-REV', 'quantity': 70}, {'id': None, 'batch_number': 'C', 'quantity': 30}]}]})
    assert r.status_code == 200, r.get_json()
    assert stok(g)[0][:3] == ('N-1', 'A-REV', 70) and stok(g)[1][1:] == ('C', 30, 'quarantine')
    assert [(x['batch_number'], x['batch_internal']) for x in baca()] == [('A-REV', 'N-1'), ('C', None)]


def test_deleting_the_receipt_takes_its_stock_back(g):
    gid = terima(g, 'A', 'B')
    isi(g, (tunggu(g)[0]['id'], 'N-1'))
    r = g['c'].delete(f'/api/purchasing/grn/{gid}', headers=g['h'])
    assert r.status_code == 200, r.get_json()
    assert stok(g) == [] and tunggu(g) == []


def test_a_request_says_why_visible_stock_cannot_be_approved(g):
    """Giwa, 2026-12-31: 192 pcs on screen, yet approving the request said there was no stock."""
    from models.material_issue import MaterialIssue, MaterialIssueItem
    from models.user import User
    from utils.timezone import get_local_now
    terima(g, 'SUP-9', qty=192)
    mi = MaterialIssue(issue_number='BON-1', issue_date=get_local_now(), status='pending', issue_type='production',
                       requested_by=User.query.first().id)
    db.session.add(mi)
    db.session.flush()
    db.session.add(MaterialIssueItem(material_issue_id=mi.id, line_number=1, material_id=g['mat'], description='Isolasi', required_quantity=2, uom='KG'))
    db.session.commit()
    url = f'/api/production/material-issues/{mi.id}/approve'
    r = g['c'].put(url, headers=g['h'])
    galat = str(r.get_json())
    assert r.status_code == 400 and 'siap dipakai 0 KG' in galat and '192 KG yang masih menunggu nomor batch dari QC' in galat, galat
    assert isi(g, (tunggu(g)[0]['id'], 'FSN-9')).status_code == 200
    r = g['c'].put(url, headers=g['h'])
    assert r.status_code == 200, r.get_json()


def test_items_marked_free_are_usable_at_once_and_the_rest_still_wait(g):
    """Owner, 2027-01-01: each item decides; helpers like tape do not wait for QC."""
    from models.product import Material
    r = g['c'].put(f"/api/materials/{g['mat']}", headers=g['h'], json={'wajib_batch_qc': False})
    assert r.status_code == 200, r.get_json()
    assert g['c'].get(f"/api/materials/{g['mat']}", headers=g['h']).get_json()['material']['wajib_batch_qc'] is False
    gid = terima(g, 'ISO-1')
    assert stok(g) == [('ISO-1', None, 100, 'available')] and tunggu(g) == []
    it, = g['c'].get(f'/api/purchasing/grn/{gid}', headers=g['h']).get_json()['items']
    assert (it['batch_number'], it['status_batch']) == ('ISO-1', None)
    r = g['c'].put(f'/api/purchasing/grn/{gid}', headers=g['h'], json={'items': [
        {'material_id': g['mat'], 'quantity_received': 5, 'quantity_accepted': 5, 'uom': 'KG', 'location_id': g['a'], 'batch_number': 'ISO-2'}]})
    assert r.status_code == 200, r.get_json()
    assert ('ISO-2', None, 5, 'available') in stok(g) and tunggu(g) == []
    assert pindah(g, 50).status_code == 200
    db.session.get(Material, g['mat']).wajib_batch_qc = True
    db.session.commit()
    terima(g, 'ISO-3')
    assert [b['batch_pemasok'] for b in tunggu(g)] == ['ISO-3']
