"""Saving a material without the price permission must not wipe its price."""
from flask import g

from models import db
from tests.test_izin_master_barang import _login, _user_peran


def test_price_only_changes_with_price_permission(client, app, db_session, test_material):
    from models.product import Material
    from models.purchasing import Supplier
    mid = test_material.id
    supplier = Supplier(code='SUP-HRG', company_name='Pemasok Harga', is_active=True)
    db_session.add(supplier)
    test_material.cost_per_unit = 56000
    db_session.commit()
    sid = supplier.id
    _user_peran(app, db_session, 'tanpaharga', ['materials.view', 'materials.edit'])
    _user_peran(app, db_session, 'berharga', ['materials.view', 'materials.edit', 'harga.lihat'])

    def held():
        db.session.expire_all()
        m = db.session.get(Material, mid)
        return float(m.cost_per_unit), m.supplier_id

    h = _login(client, 'tanpaharga')
    r = client.put(f'/api/materials/{mid}', headers=h, json={'cost_per_unit': 0, 'supplier_id': sid})
    assert r.status_code == 200, r.get_json()
    assert held() == (56000.0, sid)

    # The fixture keeps one app context for the whole test, so the user the price filter caches per
    # request in `g` would leak from the first user into the second. Real requests each get a new one.
    g.pop('_harga_user', None)
    h = _login(client, 'berharga')
    assert client.put(f'/api/materials/{mid}', headers=h, json={'cost_per_unit': 57500}).status_code == 200
    assert held() == (57500.0, sid)
    rows = client.get('/api/materials/?per_page=50', headers=h).get_json()['materials']
    row = next(m for m in rows if m['id'] == mid)
    assert (row['supplier'], row['cost_per_unit']) == ('Pemasok Harga', 57500.0)
