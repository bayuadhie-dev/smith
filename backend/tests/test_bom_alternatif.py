"""Alternate BOMs: one main BOM per product, named alternates chosen per work order."""
import pytest

from models import db
from tests.test_bom_save_keeps_lines import bom  # noqa: F401  (fixture)
from tests.test_permintaan_barang_input import dunia  # noqa: F401  (fixture)
from tests.test_spk_batch import get, siap, terbit  # noqa: F401  (fixture and helpers)


def _alternate(client, headers, product_id, material_id, name='Kain supplier B', remark='Dipakai saat kain utama kosong', **more):
    return client.post('/api/boms', headers=headers, json={
        'product_id': product_id, 'is_alternate': True, 'alternate_name': name, 'notes': remark, 'batch_size': 1,
        'batch_uom': 'PCK', 'items': [{'material_id': material_id, 'quantity': 9, 'uom': 'KG'}], **more})


def _get(bom_id):
    from models import BillOfMaterials
    db.session.expire_all()
    return db.session.get(BillOfMaterials, bom_id)


def test_alternate_sits_next_to_main_and_needs_name_and_remark(client, auth_headers, test_product, bom):  # noqa: F811
    main_id, material_id, _ = bom
    for wrong in ({'name': ''}, {'remark': ' '}):
        r = _alternate(client, auth_headers, test_product.id, material_id, **wrong)
        assert r.status_code == 400
    r = _alternate(client, auth_headers, test_product.id, material_id)
    assert r.status_code == 201, r.get_json()
    assert _alternate(client, auth_headers, test_product.id, material_id, name='KAIN supplier b').status_code == 400

    from models import BillOfMaterials
    alt = BillOfMaterials.query.filter_by(is_alternate=True).one()
    assert (alt.is_active, alt.notes) == (False, 'Dipakai saat kain utama kosong')
    # Every default lookup reads is_active: it must still find the main BOM only.
    assert [b.id for b in BillOfMaterials.query.filter_by(product_id=test_product.id, is_active=True)] == [main_id]
    row = next(b for b in client.get('/api/boms', headers=auth_headers).get_json()['boms'] if b['id'] == alt.id)
    assert (row['is_alternate'], row['alternate_name'], row['notes']) == (True, 'Kain supplier B', 'Dipakai saat kain utama kosong')


def test_alternate_needs_a_main_bom(client, auth_headers, test_product, test_material):
    r = _alternate(client, auth_headers, test_product.id, test_material.id)
    assert r.status_code == 400 and 'BOM utama' in r.get_json()['error']


def test_editing_alternate_makes_a_new_version_of_it_only(client, auth_headers, test_product, bom):  # noqa: F811
    from models import BillOfMaterials
    main_id, material_id, _ = bom
    _alternate(client, auth_headers, test_product.id, material_id)
    first = BillOfMaterials.query.filter_by(is_alternate=True).one().id
    assert client.put(f'/api/boms/{first}', headers=auth_headers, json={'notes': ''}).status_code == 400
    assert client.put(f'/api/boms/{first}', headers=auth_headers, json={'notes': 'Baru'}).status_code == 200
    db.session.expire_all()
    new = BillOfMaterials.query.filter_by(is_alternate=True).one()
    assert (new.id != first, new.alternate_name, new.notes, len(new.items)) == (True, 'Kain supplier B', 'Baru', 1)
    assert _get(main_id).is_active
    # The replaced version is history: saving it must not create a second main BOM.
    assert client.put(f'/api/boms/{first}', headers=auth_headers, json={'notes': 'x'}).status_code == 409


def test_make_main_swaps_and_open_work_orders_keep_their_recipe(client, auth_headers, db_session, test_product, bom):  # noqa: F811
    from models import BillOfMaterials, WorkOrder
    main_id, material_id, _ = bom
    wos = [WorkOrder(wo_number=f'WO-ALT-{s}', product_id=test_product.id, quantity=10, uom='PCK', status=s)
           for s in ('released', 'completed')]
    db_session.add_all(wos)
    db_session.commit()
    ids = [w.id for w in wos]
    _alternate(client, auth_headers, test_product.id, material_id)
    alt = BillOfMaterials.query.filter_by(is_alternate=True).one().id
    assert client.delete(f'/api/boms/{main_id}', headers=auth_headers).status_code == 409
    assert client.post(f'/api/boms/{main_id}/make-main', headers=auth_headers).status_code == 409
    r = client.post(f'/api/boms/{alt}/make-main', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    assert (_get(alt).is_active, _get(alt).is_alternate) == (True, False)
    old = _get(main_id)
    assert (old.is_active, old.is_alternate, old.alternate_name) == (False, True, 'BOM utama lama v1.0') and old.notes
    assert [db.session.get(WorkOrder, i).bom_id for i in ids] == [main_id, None]
    assert client.delete(f'/api/boms/{main_id}', headers=auth_headers).status_code == 200
    assert not _get(main_id).is_alternate


def test_work_order_uses_the_chosen_bom_and_gets_its_own_number(client, auth_headers, siap):  # noqa: F811
    from models import BillOfMaterials
    from models.batch_scheduling import ProductionBatch
    from models.work_order_bom import WorkOrderBOMItem
    from utils.hasil_batch import acuan_tutup
    s = siap
    assert _alternate(client, auth_headers, s['produk'], s['kemasan'], batch_size=10,
                      items=[{'material_id': s['kemasan'], 'quantity': 30, 'uom': 'PCS'}]).status_code == 201
    choice = get(s, '/bom', product_id=s['produk']).get_json()['bom']
    assert [(b['nama'], b['keterangan']) for b in choice] == [('BOM utama', None), ('Kain supplier B', 'Dipakai saat kain utama kosong')]
    alt = choice[1]['id']

    usual, special = terbit(s)['ids'][0], terbit(s, bom_id=alt)['ids'][0]
    again = terbit(s, bom_id=choice[0]['id'])['ids'][0]
    batch = {i: db.session.get(ProductionBatch, i) for i in (usual, special, again)}
    assert batch[usual].work_order_id == batch[again].work_order_id != batch[special].work_order_id
    assert (batch[usual].work_order.bom_id, batch[special].work_order.bom_id) == (None, alt)

    # 30 per batch of 10 packs = 3 per pack, where the main BOM says 1.
    def per_pack(i):
        return {b['material_id']: b['per_pack'] for b in acuan_tutup(batch[i])['bahan'] if b['material_id']}
    assert per_pack(special) == {s['kemasan']: 3}
    assert per_pack(usual)[s['kemasan']] == 1
    planned = WorkOrderBOMItem.query.filter_by(work_order_id=batch[special].work_order_id).one()
    assert float(planned.quantity_planned) == 3 * float(batch[special].work_order.quantity)

    # Editing the alternate afterwards leaves the issued work order on the version it was issued with.
    client.put(f'/api/boms/{alt}', headers=auth_headers, json={'items': [{'material_id': s['kemasan'], 'quantity': 50, 'uom': 'PCS'}]})
    db.session.expire_all()
    assert per_pack(special) == {s['kemasan']: 3}
    r = s['c'].post('/api/spk-batch', headers=s['h'], json={
        'mode': 'simulasi', 'product_id': s['produk'], 'machine_id': s['mesin'], 'kode_bagian': 'EPD', 'quantity': 100,
        'mulai': batch[usual].scheduled_date.isoformat(), 'bom_id': alt})
    assert r.status_code == 400 and 'tidak berlaku' in str(r.get_json())
    assert BillOfMaterials.query.filter_by(is_alternate=True).count() == 1


@pytest.mark.parametrize('size,uom,ppc,quantity,expected', [
    (1, 'PCK', 24, 240, 240), (10, 'PCK', 24, 240, 24), (1, 'carton', 24, 240, 10), (1, 'carton', 24, 241, 11),
    (45, 'carton', 108, 4860, 1), (45, 'carton', 108, 9720, 2)])
def test_batches_for_follows_batch_unit(size, uom, ppc, quantity, expected):
    from models import BillOfMaterials
    b = BillOfMaterials(batch_size=size, batch_uom=uom, pack_per_carton=ppc)
    assert b.batches_for(quantity) == pytest.approx(expected)


def test_material_requests_follow_the_work_order_bom_and_batch_size(client, auth_headers, db_session, dunia):  # noqa: F811
    """Every material request path reads the BOM chosen on the work order, scaled by its batch."""
    from models import BillOfMaterials, BOMItem, Inventory
    from models.material_issue import MaterialIssueItem
    wo, first = dunia['wo'], dunia['bahan'][0]
    alt = BillOfMaterials(bom_number='BOM-ALT-1', product_id=dunia['produk'].id, is_active=False, is_alternate=True,
                          alternate_name='B', notes='x', batch_size=2, batch_uom='PCK')
    db_session.add(alt)
    db_session.flush()
    db_session.add(BOMItem(bom_id=alt.id, line_number=1, material_id=first.id, quantity=6, uom='KG', conversion_factor=1))
    wo.bom_id = alt.id
    db_session.commit()
    base = '/api/production'                       # 6 KG per batch of 2, for 10: 30 KG
    lines = client.get(f'{base}/material-issues/bom-lines/{wo.id}', headers=auth_headers).get_json()['lines']
    assert [(b['item_code'], b['required_quantity']) for b in lines] == [('BHN-PMT-01', 30)]
    r = client.get(f'{base}/work-orders/{wo.id}/material-requirements', headers=auth_headers)
    assert r.status_code == 200 and [float(x['required_quantity']) for x in r.get_json()['requirements']] == [30]
    r = client.post(f'{base}/work-orders/{wo.id}/reserve-materials', headers=auth_headers, json={})
    assert r.status_code == 200, r.get_json()
    db_session.expire_all()
    assert float(Inventory.query.filter_by(material_id=first.id).one().quantity_available) == 270
    r = client.post(f'{base}/material-issues/from-work-order/{wo.id}', headers=auth_headers, json={})
    assert r.status_code in (200, 201), r.get_json()
    assert [float(i.required_quantity) for i in MaterialIssueItem.query.all()] == [30]
