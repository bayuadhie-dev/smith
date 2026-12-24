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
