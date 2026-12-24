"""Semi-finished products (own-made fabric) can be requested and moved like materials.

Reported 2026-12-24: the pearl dot fabric never showed up in the request form,
because the form only listed the material master.
"""
from datetime import date

import pytest

from models import db
from tests.test_permintaan_barang_input import dunia  # noqa: F401

URL = '/api/production/material-issues'


@pytest.fixture
def kain(dunia, db_session):  # noqa: F811
    from models.product import Product
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone
    p = Product(code='3022001006', name='MR PEARL DOT 155 CM', material_type='wip', primary_uom='KG', is_active=True)
    z = WarehouseZone(code='WH-LAM', name='Gudang Laminasi', zone_type='storage', material_type='all')
    db_session.add_all([p, z])
    db_session.commit()
    lok = WarehouseLocation(zone_id=z.id, location_code='LAM-01', rack='R', level='L', position='P',
                            capacity=99999, capacity_uom='KG')
    db_session.add_all([lok, Inventory(product_id=p.id, location_id=dunia['lok'].id, batch_number='BR570',
                                       quantity_on_hand=900, quantity_available=900, stock_status='available',
                                       is_active=True)])
    db_session.commit()
    return {**dunia, 'kain': p, 'zona_lam': z, 'lam': lok}


def _minta(client, headers, d, **baris):
    return client.post(URL, headers=headers, json={
        'from_zone_id': d['zona'].id, 'to_zone_id': d['zona_lam'].id, 'issue_date': date.today().isoformat(),
        'items': [{'product_id': d['kain'].id, 'required_quantity': 100, 'uom': 'KG', **baris}]})


def test_muncul_di_pilihan_terpisah_dari_bahan(client, auth_headers, kain):
    d = client.get(f'{URL}/pilihan', headers=auth_headers).get_json()
    p = next(x for x in d['products'] if x['code'] == '3022001006')
    assert p['stock_available'] == 900
    assert '3022001006' not in {m['code'] for m in d['materials']}
    assert 'PRD-PMT' not in {x['code'] for x in d['products']}      # finished goods stay out


def test_minta_lalu_kirim_lalu_terima(client, auth_headers, kain):
    from models.warehouse import Inventory
    r = _minta(client, auth_headers, kain)
    assert r.status_code in (200, 201), r.get_json()
    mid = (r.get_json().get('data') or r.get_json())['id']
    d = client.get(f'{URL}/{mid}', headers=auth_headers).get_json()
    item = (d.get('data') or d.get('material_issue') or d)['items'][0]
    assert (item['product_id'], item['material_id'], item['material_code']) == (kain['kain'].id, None, '3022001006')
    assert item['opening_balance'] == 900

    src = next(s for s in client.get('/api/stock-transfers/sources', headers=auth_headers).get_json()['sources']
               if s['source_type'] == 'material_issue' and s['source_id'] == mid)
    t = client.post('/api/stock-transfers', headers=auth_headers, json={
        'source_type': 'material_issue', 'source_id': mid, 'from_location_id': kain['lok'].id,
        'to_location_id': kain['lam'].id, 'transfer_date': date.today().isoformat(), 'lines': src['lines']})
    assert t.status_code == 201, t.get_json()
    tid = t.get_json()['id']
    r = client.post(f'/api/stock-transfers/{tid}/ship', headers=auth_headers, json={})
    assert r.status_code == 200, r.get_json()
    kirim = client.get(f'/api/stock-transfers/{tid}', headers=auth_headers).get_json()
    r = client.post(f'/api/stock-transfers/{tid}/receive', headers=auth_headers, json={
        'lines': [{'line_id': x['id'], 'quantity': 100} for x in kirim['lines']]})
    assert r.status_code in (200, 201), r.get_json()
    db.session.expire_all()
    stok = {i.location_id: float(i.quantity_on_hand) for i in Inventory.query.filter_by(product_id=kain['kain'].id)}
    assert stok == {kain['lok'].id: 800, kain['lam'].id: 100}


def test_ubah_draft_tetap_menunjuk_kain(client, auth_headers, kain):
    from models.material_issue import MaterialIssueItem
    mid = _minta(client, auth_headers, kain).get_json()
    mid = (mid.get('data') or mid)['id']
    r = client.put(f'{URL}/{mid}', headers=auth_headers, json={
        'from_zone_id': kain['zona'].id, 'issue_date': date.today().isoformat(),
        'items': [{'product_id': kain['kain'].id, 'required_quantity': 50, 'uom': 'KG'}]})
    assert r.status_code == 200, r.get_json()
    it = MaterialIssueItem.query.filter_by(material_issue_id=mid).one()
    assert (it.product_id, it.material_id, float(it.required_quantity)) == (kain['kain'].id, None, 50)


def test_barang_jadi_dan_barang_kosong_ditolak(client, auth_headers, kain):
    assert _minta(client, auth_headers, kain, product_id=kain['produk'].id).status_code == 400
    assert _minta(client, auth_headers, kain, product_id=None).status_code == 400
