"""Pengguna: account data and groups are saved in one call, and nobody locks themselves out."""
from tests.test_sembunyi_harga import _akun


def _buat(client, h, **x):
    isi = {'username': 'baru1', 'email': 'baru1@contoh.test', 'password': 'rahasia-123', 'full_name': 'Orang Baru', **x}
    return client.post('/api/settings/users', json=isi, headers=h)


def _satu(client, h, uid):
    return next(u for u in client.get('/api/settings/users', headers=h).get_json()['users'] if u['id'] == uid)


def test_data_dan_grup_disimpan_sekali(app, client, db_session, auth_headers):
    from models.user import Role, UserRole
    a, b, mati = Role(name='Grup A', is_active=True), Role(name='Grup B', is_active=True), Role(name='Grup Mati', is_active=False)
    db_session.add_all([a, b, mati])
    db_session.commit()
    uid = _buat(client, auth_headers, role_ids=[a.id], phone='0812').get_json()['user']['id']
    db_session.add(UserRole(user_id=uid, role_id=mati.id))
    db_session.commit()
    r = client.put(f'/api/settings/users/{uid}', json={'department': 'Gudang', 'role_ids': [b.id]}, headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    u = _satu(client, auth_headers, uid)
    assert u['department'] == 'Gudang' and u['phone'] == '0812' and u['is_super_admin'] is False
    assert {x['name'] for x in u['roles']} == {'Grup B', 'Grup Mati'}
    # Without role_ids the groups are left alone.
    client.put(f'/api/settings/users/{uid}', json={'position': 'Staf'}, headers=auth_headers)
    assert len(_satu(client, auth_headers, uid)['roles']) == 2


def test_nama_kembar_ditolak_dengan_pesan(client, auth_headers):
    assert _buat(client, auth_headers).status_code == 201
    r = _buat(client, auth_headers, email='lain@contoh.test')
    assert r.status_code == 409 and r.get_json()['error'] == 'Username sudah dipakai'
    r = _buat(client, auth_headers, username='baru2')
    assert r.status_code == 409 and r.get_json()['error'] == 'Email sudah dipakai'


def test_tidak_bisa_mengunci_diri_sendiri(client, auth_headers):
    saya = next(u for u in client.get('/api/settings/users', headers=auth_headers).get_json()['users'] if u['is_super_admin'])
    for x in ({'is_active': False}, {'is_super_admin': False}):
        assert client.put(f'/api/settings/users/{saya["id"]}', json=x, headers=auth_headers).status_code == 400
    assert client.put(f'/api/settings/users/{saya["id"]}', json={'is_active': True, 'phone': '1'}, headers=auth_headers).status_code == 200


def test_bukan_administrator_ditolak(app, client, db_session):
    h = _akun(app, db_session, 'biasa', ('settings.view', 'users.edit'))
    assert client.get('/api/settings/users', headers=h).status_code == 403
    assert client.put('/api/settings/users/1', json={'is_super_admin': True}, headers=h).status_code == 403
