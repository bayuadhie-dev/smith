"""The add/edit product form: it saves, keeps every field, and respects permissions (Rama, 2026-12-24)."""
from tests.test_sembunyi_harga import _akun

URL = '/api/products-excel/'
ISI = {'kode_produk': ' 4010129002 ', 'nama_produk': 'TISU HIJAB 10S', 'material_type': 'finished_goods', 'primary_uom': 'PCK',
       'gramasi': 40, 'cd': 130, 'rayon': 20, 'polyester': 80, 'es': None, 'spunlace': 'Other', 'notes': '', 'version': 0,
       'is_active': True, 'wip_product_id': None}


def _produk(kode='4010129002'):
    from models.product import Product
    return Product.query.filter_by(code=kode).first()


def test_tambah_lalu_ubah(client, auth_headers, db_session, test_user):
    from models.product_excel_schema import ProductVersion
    r = client.post(URL, headers=auth_headers, json=ISI)
    assert r.status_code == 201, r.get_json()
    p = _produk()
    assert (p.name, p.primary_uom, p.material_type, float(p.gramasi), p.is_producible) == ('TISU HIJAB 10S', 'PCK', 'finished_goods', 40, True)
    assert ProductVersion.query.filter_by(product_id=p.id).one().created_by == test_user.id
    # the form sends back what it loaded
    isi = client.get(f'/api/products-new/{p.id}', headers=auth_headers).get_json()['product']
    r = client.put(URL + isi['kode_produk'], headers=auth_headers, json={**isi, 'nama_produk': 'TISU HIJAB 12S', 'gramasi': 45})
    assert r.status_code == 200, r.get_json()
    db_session.expire_all()
    p = _produk()
    assert (p.name, float(p.gramasi), p.version, p.primary_uom, r.get_json()['version_incremented']) == ('TISU HIJAB 12S', 45, 1, 'PCK', True)


def test_isian_salah_ditolak_dengan_alasan(client, auth_headers):
    assert client.post(URL, headers=auth_headers, json=ISI).status_code == 201
    r = client.post(URL, headers=auth_headers, json=ISI)
    assert r.status_code == 400 and 'TISU HIJAB 10S' in r.get_json()['error']
    assert client.post(URL, headers=auth_headers, json={**ISI, 'kode_produk': ' '}).status_code == 400
    assert client.post(URL, headers=auth_headers, json={**ISI, 'kode_produk': 'X1', 'material_type': 'lain'}).status_code == 400


def test_izin_dan_harga(app, client, auth_headers, db_session):
    from flask import g
    lihat, rnd = _akun(app, db_session, 'lihat_pr', ['products.view']), _akun(app, db_session, 'rnd_pr', ['products.create', 'products.edit'])
    for url in (URL, '/api/products-new/'):
        assert client.post(url, headers=lihat, json=ISI).status_code == 403
    g.pop('_harga_user', None)
    assert client.post(URL, headers=rnd, json={**ISI, 'price': 999}).status_code == 201
    p = _produk()
    assert float(p.price or 0) == 0
    p.price = 500
    db_session.commit()
    assert client.put(f'/api/products-new/{p.id}', headers=lihat, json={'nama_produk': 'x'}).status_code == 403
    assert client.put(URL + p.code, headers=lihat, json={'nama_produk': 'x'}).status_code == 403
    assert client.put(URL + p.code, headers=rnd, json={'nama_produk': 'BARU', 'price': 1}).status_code == 200
    db_session.expire_all()
    assert (_produk().name, float(_produk().price)) == ('BARU', 500)
