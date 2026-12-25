"""One item split over several transfer lines moves exactly the sum of its lines."""
from datetime import date

from models import db
from tests.test_permintaan_barang_input import dunia  # noqa: F401
from tests.test_permintaan_setengah_jadi import kain  # noqa: F401


def test_tiga_baris_barang_sama(client, auth_headers, kain):  # noqa: F811
    from models.warehouse import Inventory
    baris = [{'product_id': kain['kain'].id, 'item_name': f'PEARL DOT ROLL {n}', 'uom': 'KG', 'quantity': q,
              'batch_number': 'BR570'} for n, q in ((1, 100), (2, 150), (3, 50))]
    r = client.post('/api/stock-transfers', headers=auth_headers, json={
        'source_type': 'manual', 'from_location_id': kain['lok'].id, 'to_location_id': kain['lam'].id,
        'transfer_date': date.today().isoformat(), 'lines': baris})
    assert r.status_code == 201, r.get_json()
    url = f"/api/stock-transfers/{r.get_json()['id']}"
    assert client.post(f'{url}/ship', headers=auth_headers, json={}).status_code == 200
    d = client.get(url, headers=auth_headers).get_json()
    assert [(x['item_name'], x['quantity']) for x in d['lines']] == [
        ('PEARL DOT ROLL 1', 100), ('PEARL DOT ROLL 2', 150), ('PEARL DOT ROLL 3', 50)]
    r = client.post(f'{url}/receive', headers=auth_headers, json={
        'lines': [{'line_id': x['id'], 'quantity': x['quantity']} for x in d['lines']]})
    assert r.status_code in (200, 201), r.get_json()
    db.session.expire_all()
    stok = {}
    for i in Inventory.query.filter_by(product_id=kain['kain'].id):
        stok.setdefault(i.location_id, []).append(float(i.quantity_on_hand))
    assert stok == {kain['lok'].id: [600], kain['lam'].id: [300]}   # one batch stays one stock row


def test_permintaan_per_roll_ikut_terpisah_di_pemindahan(client, auth_headers, kain):  # noqa: F811
    url = '/api/production/material-issues'
    r = client.post(url, headers=auth_headers, json={
        'from_zone_id': kain['zona'].id, 'to_zone_id': kain['zona_lam'].id, 'issue_date': date.today().isoformat(),
        'items': [{'product_id': kain['kain'].id, 'description': f'PEARL DOT ROLL {n}', 'required_quantity': q,
                   'uom': 'KG'} for n, q in ((1, 100.5), (2, 150), (3, 50))]})
    assert r.status_code in (200, 201), r.get_json()
    mid = (r.get_json().get('data') or r.get_json())['id']

    def sumber(abaikan=None):
        d = client.get('/api/stock-transfers/sources', headers=auth_headers,
                       query_string={'abaikan': abaikan} if abaikan else {}).get_json()
        return next((s['lines'] for s in d['sources'] if s['source_type'] == 'material_issue' and s['source_id'] == mid), [])

    def isi(lines):
        return [(x['item_name'][-1], x['quantity']) for x in lines]

    def kirim(lines):
        r = client.post('/api/stock-transfers', headers=auth_headers, json={
            'source_type': 'material_issue', 'source_id': mid, 'from_location_id': kain['lok'].id,
            'to_location_id': kain['lam'].id, 'transfer_date': date.today().isoformat(), 'lines': lines})
        assert r.status_code == 201, r.get_json()
        return r.get_json()['id']

    assert isi(sumber()) == [('1', 100.5), ('2', 150), ('3', 50)]

    tid = kirim(sumber()[2:])                                    # roll 3 leaves first
    assert isi(sumber()) == [('1', 100.5), ('2', 150)]
    assert isi(sumber(abaikan=tid)) == [('1', 100.5), ('2', 150), ('3', 50)]

    t = f'/api/stock-transfers/{tid}'
    assert client.post(f'{t}/ship', headers=auth_headers, json={}).status_code == 200
    d = client.get(t, headers=auth_headers).get_json()
    r = client.post(f'{t}/receive', headers=auth_headers, json={
        'lines': [{'line_id': x['id'], 'quantity': x['quantity']} for x in d['lines']]})
    assert r.status_code in (200, 201), r.get_json()
    assert isi(sumber()) == [('1', 100.5), ('2', 150)]           # still the same after it arrives

    r = client.post('/api/stock-transfers', headers=auth_headers, json={
        'source_type': 'material_issue', 'source_id': mid, 'from_location_id': kain['lok'].id,
        'to_location_id': kain['lam'].id, 'transfer_date': date.today().isoformat(),
        'lines': [{**x, 'quantity': 126} for x in sumber()]})
    assert r.status_code == 400                                  # 252 of the remaining 250.5
    kirim([{**sumber()[0], 'quantity': 105.5}, {**sumber()[1], 'quantity': 145}])   # weights differ, total fits
    assert sumber() == []


def test_baris_berbatch_diambil_sebelum_baris_tanpa_batch(client, auth_headers, kain):  # noqa: F811
    from models.warehouse import Inventory
    db.session.add(Inventory(product_id=kain['kain'].id, location_id=kain['lok'].id, batch_number='BR571',
                             quantity_on_hand=100, quantity_available=100, stock_status='available', is_active=True))
    db.session.commit()
    r = client.post('/api/stock-transfers', headers=auth_headers, json={
        'source_type': 'manual', 'from_location_id': kain['lok'].id, 'to_location_id': kain['lam'].id,
        'transfer_date': date.today().isoformat(),
        'lines': [{'product_id': kain['kain'].id, 'item_name': 'KAIN', 'quantity': q, 'batch_number': b}
                  for q, b in ((90, None), (900, 'BR570'))]})
    assert r.status_code == 201, r.get_json()
    url = f"/api/stock-transfers/{r.get_json()['id']}"
    r = client.post(f'{url}/ship', headers=auth_headers, json={})
    assert r.status_code == 200, r.get_json()
    d = client.get(url, headers=auth_headers).get_json()
    assert sorted((x['batch_number'], x['quantity']) for x in d['lines']) == [('BR570', 900), ('BR571', 90)]
