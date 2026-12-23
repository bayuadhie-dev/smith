"""Saving a BOM must keep every line: fabric (a product), conversion factor and cost."""
import pytest

from models import db
from tests.test_izin_master_barang import _login, _user_peran


@pytest.fixture
def bom(db_session, test_product, test_material):
    from models import BillOfMaterials, BOMItem, Product
    fabric = Product(code='KAIN-1', name='Kain JR', primary_uom='KG', material_type='wip', is_active=True, cost=2000)
    db_session.add(fabric)
    db_session.flush()
    b = BillOfMaterials(bom_number='BOM-UJI-1', product_id=test_product.id, version='1.0', is_active=True,
                        batch_size=1, batch_uom='PCK', pack_per_carton=1, created_by=None)
    db_session.add(b)
    db_session.flush()
    db_session.add_all([
        BOMItem(bom_id=b.id, line_number=1, material_id=test_material.id, quantity=2, uom='KG', conversion_factor=1.25,
                scrap_percent=10, unit_cost=1000, lead_time_days=7),
        BOMItem(bom_id=b.id, line_number=2, product_id=fabric.id, quantity=0.5, uom='KG', unit_cost=2000),
    ])
    db_session.commit()
    return b.id, test_material.id, fabric.id


def _lines(client, headers, bom_id):
    r = client.get(f'/api/boms/{bom_id}', headers=headers)
    assert r.status_code == 200
    return sorted(r.get_json()['bom']['items'], key=lambda i: i['line_number'])


def _new_version(old_id):
    from models import BillOfMaterials
    db.session.expire_all()
    return BillOfMaterials.query.filter(BillOfMaterials.id != old_id, BillOfMaterials.is_active.is_(True)).one()


def test_open_and_save_keeps_fabric_factor_and_cost(client, auth_headers, bom):
    bom_id, material_id, fabric_id = bom
    lines = _lines(client, auth_headers, bom_id)
    assert (lines[1]['product_id'], lines[1]['product_code'], lines[0]['conversion_factor']) == (fabric_id, 'KAIN-1', 1.25)
    for line in lines:
        line.pop('lead_time_days'), line.pop('supplier_id')  # the form does not carry these
    r = client.put(f'/api/boms/{bom_id}', headers=auth_headers, json={'items': lines})
    assert r.status_code == 200, r.get_json()
    new = {(i.material_id, i.product_id): i for i in _new_version(bom_id).items}
    assert set(new) == {(material_id, None), (None, fabric_id)}
    first = new[(material_id, None)]
    assert (float(first.conversion_factor), first.lead_time_days) == (1.25, 7)
    # 2 x 1.10 x 1.25 x 1000 = 2750 of 3750
    assert first.total_cost == pytest.approx(2750)
    assert float(first.percentage) == pytest.approx(73.33)


def test_header_only_save_keeps_lines_and_empty_list_is_refused(client, auth_headers, bom):
    bom_id = bom[0]
    r = client.put(f'/api/boms/{bom_id}', headers=auth_headers, json={'items': []})
    assert r.status_code == 400
    assert client.put(f'/api/boms/{bom_id}', headers=auth_headers, json={'notes': 'x'}).status_code == 200
    assert len(_new_version(bom_id).items) == 2


@pytest.mark.parametrize('bad', [{'quantity': 1, 'uom': 'KG'}, {'quantity': 0, 'uom': 'KG', 'material_id': 1}])
def test_line_without_item_or_quantity_is_refused_and_old_version_stays(client, auth_headers, bom, bad):
    from models import BillOfMaterials
    bom_id = bom[0]
    r = client.put(f'/api/boms/{bom_id}', headers=auth_headers, json={'items': _lines(client, auth_headers, bom_id) + [bad]})
    assert r.status_code == 400 and 'Baris 3' in r.get_json()['error']
    db.session.expire_all()
    assert db.session.get(BillOfMaterials, bom_id).is_active and BillOfMaterials.query.count() == 1


def test_save_without_price_access_keeps_cost(client, app, db_session, bom):
    bom_id, material_id, _ = bom
    _user_peran(app, db_session, 'orangbom', ['bom.view', 'bom.edit'])
    h = _login(client, 'orangbom')
    lines = _lines(client, h, bom_id)
    assert 'unit_cost' not in lines[0]
    r = client.put(f'/api/boms/{bom_id}', headers=h, json={'items': [{**line, 'unit_cost': 0} for line in lines]})
    assert r.status_code == 200, r.get_json()
    assert sorted(float(i.unit_cost) for i in _new_version(bom_id).items) == [1000.0, 2000.0]


def test_create_with_fabric_and_missing_bom_answers_404(client, auth_headers, bom):
    from models import BillOfMaterials
    _, material_id, fabric_id = bom
    r = client.post('/api/boms', headers=auth_headers, json={'product_id': fabric_id, 'items': [
        {'material_id': material_id, 'quantity': 1, 'uom': 'KG'}, ]})
    assert r.status_code == 201, r.get_json()
    assert BillOfMaterials.query.filter_by(product_id=fabric_id).one().items[0].material_id == material_id
    assert client.get('/api/boms/999999', headers=auth_headers).status_code == 404
