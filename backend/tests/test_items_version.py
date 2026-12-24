"""Open screens ask for this value to notice new items; the cached product list must follow it too."""


def test_version_follows_item_changes(client, auth_headers, db_session):
    from models import Material, Product

    def version():
        r = client.get('/api/master-data/items-version', headers=auth_headers)
        assert r.status_code == 200
        return r.get_json()['version']
    assert client.get('/api/master-data/items-version').status_code == 401
    seen = [version()]
    assert version() == seen[0]
    m = Material(code='MAT-VERSI', name='Bahan', material_type='raw_materials', category='Raw', primary_uom='KG', cost_per_unit=1, is_active=True)
    db_session.add(m)
    db_session.commit()
    seen.append(version())
    m.name = 'Bahan baru'
    db_session.commit()
    seen.append(version())
    p = Product(code='PRD-VERSI', name='Produk', material_type='finished_goods', primary_uom='PCS', is_active=True)
    db_session.add(p)
    db_session.commit()
    seen.append(version())
    listed = client.get('/api/products?all=true', headers=auth_headers).get_json()['products']
    assert 'PRD-VERSI' in [x['code'] for x in listed]
    db_session.delete(m)
    db_session.commit()
    seen.append(version())
    assert len(set(seen)) == 5
