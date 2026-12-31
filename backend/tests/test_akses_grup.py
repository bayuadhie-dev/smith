"""Akses Grup: the matrix per submenu decides, the old permissions decide until then."""
import pytest

from tests.test_sembunyi_harga import _akun, _izin

LAMA = ('sales.view', 'sales_orders.view', 'sales_orders.create', 'customers.view', 'customers.edit', 'purchasing.view', 'suppliers.view')


@pytest.fixture
def grup(app, db_session):
    """An account whose group still runs on the old permissions."""
    from models.user import Role, User
    kepala = _akun(app, db_session, 'penjual', LAMA)
    role = Role.query.filter_by(name='Peran penjual').one()
    return {'h': kepala, 'id': role.id, 'user': User.query.filter_by(username='penjual').one().id}


def _simpan(client, auth_headers, gid, hak, mode='berlaku'):
    r = client.put(f'/api/akses-grup/{gid}', json={'hak': hak}, headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    r = client.put(f'/api/akses-grup/{gid}/mode', json={'mode': mode}, headers=auth_headers)
    assert r.status_code == 200, r.get_json()


def test_hanya_super_admin(client, grup):
    for m, u in (('get', ''), ('get', '/katalog'), ('post', ''), ('put', f'/{grup["id"]}'), ('put', f'/{grup["id"]}/mode'),
                 ('get', f'/{grup["id"]}/uji'), ('delete', f'/{grup["id"]}')):
        assert getattr(client, m)(f'/api/akses-grup{u}', json={}, headers=grup['h']).status_code == 403


def test_centang_menentukan_menu_dan_server(client, auth_headers, grup):
    assert client.get('/api/purchasing/suppliers', headers=grup['h']).status_code == 200
    _simpan(client, auth_headers, grup['id'], [['sales/customers', 'lihat']])
    # Purchasing was open under the old permissions and is now closed on the server too.
    r = client.get('/api/purchasing/suppliers', headers=grup['h'])
    assert r.status_code == 403 and 'Akses Grup' in r.get_json()['error']
    assert client.get('/api/sales/customers', headers=grup['h']).status_code == 200
    # Looking does not include creating.
    assert client.post('/api/sales/customers', json={}, headers=grup['h']).status_code == 403
    izin = client.get('/api/auth/permissions', headers=grup['h']).get_json()
    assert izin['menu']['/app/sales/customers'] is True
    assert izin['menu']['/app/purchasing/orders'] is False
    assert 'customers.edit' not in izin['permissions'] and 'purchasing.view' not in izin['permissions']


def test_kembali_ke_hak_lama_utuh(client, auth_headers, grup):
    for p in LAMA:
        assert p in client.get('/api/auth/permissions', headers=grup['h']).get_json()['permissions']
    _simpan(client, auth_headers, grup['id'], [['sales/customers', 'lihat']])
    client.put(f'/api/akses-grup/{grup["id"]}/mode', json={'mode': 'lama'}, headers=auth_headers)
    r = client.get('/api/auth/permissions', headers=grup['h']).get_json()
    assert set(r['permissions']) == set(LAMA) and r['menu'] is None
    assert client.get('/api/purchasing/suppliers', headers=grup['h']).status_code == 200


def test_data_pendukung_tetap_terbaca(client, auth_headers, grup):
    # The order form needs the supplier list although the Suppliers menu is not ticked.
    _simpan(client, auth_headers, grup['id'], [['purchasing/orders', 'buat']])
    assert client.get('/api/purchasing/suppliers', headers=grup['h']).status_code == 200
    assert client.post('/api/purchasing/suppliers', json={}, headers=grup['h']).status_code == 403


def test_uji_coba_mencatat_tanpa_menolak(client, auth_headers, grup):
    _simpan(client, auth_headers, grup['id'], [['sales/customers', 'lihat']], mode='uji')
    assert client.get('/api/purchasing/suppliers', headers=grup['h']).status_code == 200
    assert client.get('/api/sales/customers', headers=grup['h']).status_code == 200
    c = client.get(f'/api/akses-grup/{grup["id"]}/uji', headers=auth_headers).get_json()['catatan']
    assert len(c) == 1 and any('Pemasok' in f for f in c[0]['fungsi']), c
    # Ticking the right clears it from the list.
    client.put(f'/api/akses-grup/{grup["id"]}', json={'hak': [['purchasing/suppliers', 'lihat']]}, headers=auth_headers)
    assert client.get(f'/api/akses-grup/{grup["id"]}/uji', headers=auth_headers).get_json()['catatan'] == []


def test_grup_lain_yang_belum_berlaku_menahan_hak_lama(client, auth_headers, db_session, grup):
    from models.user import Role, UserRole
    lain = Role(name='Kosong', is_active=True)
    db_session.add(lain)
    db_session.commit()
    db_session.add(UserRole(user_id=grup['user'], role_id=lain.id))
    db_session.commit()
    _simpan(client, auth_headers, grup['id'], [['sales/customers', 'lihat']])
    assert client.get('/api/auth/permissions', headers=grup['h']).get_json()['menu'] is None


def test_isian_salah_ditolak(client, auth_headers, grup):
    u = f'/api/akses-grup/{grup["id"]}'
    for isi in ({'hak': [['tidak/ada', 'lihat']]}, {'hak': [['sales/customers', 'terbang']]}, {'hak': 5}, {'nama': ' '},
                {'jam_mulai': '07:00', 'jam_selesai': ''}, {'jam_mulai': '25:00', 'jam_selesai': '26:00'}, {'pengguna': [999999]}):
        assert client.put(u, json=isi, headers=auth_headers).status_code == 400, isi
    assert client.put(u + '/mode', json={'mode': 'berlaku'}, headers=auth_headers).status_code == 400   # nothing ticked yet


def test_grup_baru_anggota_dan_jam(client, auth_headers, grup, monkeypatch):
    from datetime import datetime
    client.put(f'/api/akses-grup/{grup["id"]}', json={'pengguna': []}, headers=auth_headers)
    r = client.post('/api/akses-grup', json={'nama': 'Sales Malam', 'pengguna': [grup['user']], 'hak': [['sales/customers', 'lihat']],
                                             'jam_mulai': '19:00', 'jam_selesai': '07:00'}, headers=auth_headers)
    assert r.status_code == 201 and r.get_json()['mode'] == 'berlaku', r.get_json()
    gid = r.get_json()['id']
    for jam, kode in ((23, 200), (3, 200), (12, 403)):
        monkeypatch.setattr('utils.timezone.get_local_now', lambda j=jam: datetime(2026, 12, 31, j, 0))
        assert client.get('/api/sales/customers', headers=grup['h']).status_code == kode, jam
    assert client.delete(f'/api/akses-grup/{gid}', headers=auth_headers).status_code == 400
    # The old role screen may not overwrite rights that come from the matrix.
    assert client.put(f'/api/settings/roles/{gid}', json={'permissions': []}, headers=auth_headers).status_code == 409


def test_lihat_tidak_pernah_menambah_izin_lain(app, db_session):
    from utils import akses
    semua = {(x['kunci'], 'lihat') for x in akses.katalog()}
    assert [i for i in akses.izin_dari_hak(semua) if not i.endswith('.view')] == []


def test_isi_awal_dari_hak_lama(client, auth_headers, grup):
    hak = client.get(f'/api/akses-grup/{grup["id"]}/hak-sekarang', headers=auth_headers).get_json()['hak']
    assert ['sales/customers', 'lihat'] in hak and ['sales/orders', 'buat'] in hak
    assert ['sales/customers', 'hapus'] not in hak and not [h for h in hak if h[0].startswith('hr/')]


# --- holes found in the audit of 2026-12-31 ----------------------------------

def test_tanpa_login_ditolak(client):
    for m, u in (('get', '/api/products-new/export'), ('get', '/api/products-new/dashboard'), ('get', '/api/products-new/analytics'),
                 ('post', '/api/cache/clear'), ('post', '/api/health/whatsapp/reconnect')):
        assert getattr(client, m)(u).status_code == 401, u


def test_login_saja_tidak_cukup(app, client, db_session):
    h = _akun(app, db_session, 'polos', ['reports.view'])
    for m, u in (('put', '/api/sales/customers/1'), ('delete', '/api/sales/customers/1'), ('put', '/api/production/machines/1'),
                 ('post', '/api/products-new/import/excel'), ('post', '/api/cache/clear'), ('get', '/api/products-new/export'),
                 ('get', '/api/attachments?entity_type=payment&entity_id=1'), ('get', '/api/attachments?entity_type=lain&entity_id=1')):
        assert getattr(client, m)(u, json={}, headers=h).status_code == 403, u


def test_lampiran_hanya_dihapus_pengunggah_atau_pengubah(app, client, db_session):
    from models.record_attachment import RecordAttachment
    from models.user import User
    a = _akun(app, db_session, 'pembeli', ['purchasing.view'])
    b = _akun(app, db_session, 'pengintip', ['purchasing.view'])
    row = RecordAttachment(entity_type='purchase_order', entity_id=1, filename='a.pdf', stored_name='tidak-ada-berkas.pdf',
                           uploaded_by=User.query.filter_by(username='pembeli').one().id)
    db_session.add(row)
    db_session.commit()
    assert client.get('/api/attachments?entity_type=purchase_order&entity_id=1', headers=b).status_code == 200
    assert client.delete(f'/api/attachments/{row.id}', headers=b).status_code == 403
    assert client.delete(f'/api/attachments/{row.id}', headers=a).status_code == 200


def test_izin_lama_disimpan_dan_dikembalikan(db_session):
    from models.user import Role, RolePermission
    from utils import akses
    r = Role(name='Bolak-balik', is_active=True)
    db_session.add(r)
    db_session.flush()
    db_session.add(RolePermission(role_id=r.id, permission_id=_izin(db_session, 'sales.view').id))
    db_session.commit()
    akses.simpan_hak(r, {('sales/customers', 'lihat')})
    akses.ganti_mode(r, 'berlaku')
    assert r.izin_lama == ['sales.view']
    akses.ganti_mode(r, 'uji')
    db_session.commit()
    assert [rp.permission.name for rp in r.permissions] == ['sales.view'] and r.izin_lama is None


def test_rancangan_meeting_tidak_mengubah_hak_siapa_pun(client, db_session, grup):
    import json
    from pathlib import Path

    from models.user import Role
    from scripts.isi_akses_grup import rancang
    from utils import akses
    rencana = json.loads((Path(__file__).parents[1] / 'scripts/akses_meeting_2026_12_31.json').read_text())
    for nama in {d for r in rencana.values() for d in r['dari']}:
        db_session.add(Role(name=nama, is_active=True))
    db_session.commit()
    hasil = {r if isinstance(r, str) else r.name: h for r, h in rancang(rencana)}
    assert ('sales/orders', 'buat') in hasil['Peran penjual']
    umum = {x['kunci'] for x in akses.katalog() if not x['syarat']}      # open to everyone today
    assert {t for t in hasil['Purchasing Staff'] if t[0] not in umum} == {
        (k, 'lihat') for k in rencana['Purchasing Staff']['lihat_saja'] if k not in umum}
    assert ('purchasing/down-payments', 'proses') in hasil['Operational']
    assert ('purchasing/requisitions', 'setujui') in hasil['Operational']      # Operational approves PR
    for r in Role.query:
        akses.simpan_hak(r, hasil.get(r.name, set()))
    db_session.commit()
    izin = client.get('/api/auth/permissions', headers=grup['h']).get_json()
    assert izin['menu'] is None and set(izin['permissions']) == set(LAMA)
