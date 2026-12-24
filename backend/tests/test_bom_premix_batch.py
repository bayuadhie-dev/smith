"""BOM batch size in cartons with its premix, and requirements per pack that follow the batch unit."""
from decimal import Decimal

import pytest

from tests.test_bom_save_keeps_lines import _new_version, bom  # noqa: F401  (fixture)


def test_premix_is_saved_shown_and_kept(client, auth_headers, bom):  # noqa: F811
    bom_id = bom[0]
    head = {'batch_size': 45, 'batch_uom': 'carton', 'pack_per_carton': 108}
    r = client.put(f'/api/boms/{bom_id}', headers=auth_headers, json={**head, 'premix_batch_size': '150', 'premix_batch_uom': 'LTR'})
    assert r.status_code == 200, r.get_json()
    new = _new_version(bom_id)
    shown = client.get('/api/boms', headers=auth_headers).get_json()['boms']
    row = next(b for b in shown if b['id'] == new.id)
    assert (row['batch_size'], row['batch_uom'], row['pack_per_carton'], row['premix_batch_size'], row['premix_batch_uom']) == (45, 'carton', 108, 150, 'LTR')
    detail = client.get(f'/api/boms/{new.id}', headers=auth_headers).get_json()['bom']
    assert (detail['premix_batch_size'], detail['premix_batch_uom']) == (150, 'LTR')

    # A header save that does not mention the premix keeps it; an empty one clears it.
    second = new.id
    assert client.put(f'/api/boms/{second}', headers=auth_headers, json={'notes': 'x'}).status_code == 200
    third = _new_version(second)
    assert float(third.premix_batch_size) == 150
    assert client.put(f'/api/boms/{third.id}', headers=auth_headers, json={'premix_batch_size': ''}).status_code == 200
    assert _new_version(third.id).premix_batch_size is None


@pytest.mark.parametrize('bad', [{'premix_batch_size': -1}, {'premix_batch_size': 'abc'}, {'premix_batch_size': 5, 'premix_batch_uom': 'PCS'}])
def test_bad_premix_is_refused_and_old_version_stays(client, auth_headers, db_session, bom, bad):  # noqa: F811
    from models import BillOfMaterials
    assert client.put(f'/api/boms/{bom[0]}', headers=auth_headers, json=bad).status_code == 400
    db_session.expire_all()
    assert db_session.get(BillOfMaterials, bom[0]).is_active


@pytest.mark.parametrize('size,uom,expected', [(1, 'PCK', 2), (45, 'carton', Decimal(2) / 4860), (45, 'PCK', Decimal(2) / 45)])
def test_requirement_per_pack_follows_batch_unit(db_session, bom, test_product, size, uom, expected):  # noqa: F811
    from models import BillOfMaterials
    from utils.hasil_batch import bom_per_pack
    b = db_session.get(BillOfMaterials, bom[0])
    b.batch_size, b.batch_uom, b.pack_per_carton = size, uom, 108
    b.items[0].uom = b.items[0].material.primary_uom
    db_session.commit()
    row = next(x for x in bom_per_pack(test_product.id)[1] if x['material_id'] == bom[1])
    assert float(row['per_pack']) == pytest.approx(float(expected))
