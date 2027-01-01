"""Akses Grup, second step: impact check, own documents only, history, recorded accounts."""
from datetime import datetime

import pytest

from models import db
from tests.test_sembunyi_harga import _akun

U = '/api/akses-grup'
IZIN = ('materials.view', 'materials.create', 'materials.edit', 'sales.view', 'sales_orders.view', 'sales_orders.create', 'sales_orders.edit',
        'purchase_requests.view', 'purchase_requests.create', 'quotations.view', 'quotations.create')


@pytest.fixture
def k(app, client, db_session, auth_headers):
    from models.user import Role, User
    h = _akun(app, db_session, 'pembeli', IZIN)
    u = User.query.filter_by(username='pembeli').one()
    return {'c': client, 'h': auth_headers, 'p': h, 'uid': u.id, 'gid': Role.query.filter_by(name='Peran pembeli').one().id}


def _log(uid, metode, url, kali=1, status='success'):
    from models.settings_extended import AuditLog
    db.session.add_all(AuditLog(user_id=uid, action='x', resource_type='x', request_method=metode, request_url=f'http://x{url}?a=1',
                                status=status, timestamp=datetime.utcnow()) for _ in range(kali))
    db.session.commit()


def _hak(k, hak, mode='berlaku'):
    assert k['c'].put(f"{U}/{k['gid']}", json={'hak': hak}, headers=k['h']).status_code == 200
    assert k['c'].put(f"{U}/{k['gid']}/mode", json={'mode': mode}, headers=k['h']).status_code == 200


def _dampak(k, **isi):
    r = k['c'].post(f'{U}/dampak', json=isi, headers=k['h'])
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_moving_an_account_shows_the_daily_work_it_stops(k, db_session):
    """31 Dec 2026: one account lost its material requests by being moved to another group."""
    from models.user import Role
    lain = Role(name='Grup sempit', is_active=True)
    db_session.add(lain)
    db_session.commit()
    _log(k['uid'], 'PUT', '/api/production/material-issues/45/approve', 30)
    _log(k['uid'], 'PUT', '/api/production/material-issues/46/approve', 5, status='failed')
    d = _dampak(k, user_id=k['uid'], role_ids=[lain.id])
    assert len(d['berhenti']) == 1 and d['berhenti'][0]['kali'] == 30 and d['berhenti'][0]['pengguna'] == 'pembeli'
    assert 'Permintaan Barang' in d['berhenti'][0]['fungsi'][0]
    assert _dampak(k, user_id=k['uid'], role_ids=[lain.id, k['gid']])['berhenti'] == []
    # The matrix that ticks it keeps the work going, the one that does not stops it.
    setuju = [['warehouse/material-issues', 'setujui']]
    assert _dampak(k, grup_id=k['gid'], hak=setuju, mode='berlaku')['berhenti'] == []
    assert len(_dampak(k, grup_id=k['gid'], hak=[['sales/orders', 'lihat']], mode='berlaku')['berhenti']) == 1
    assert _dampak(k, grup_id=k['gid'], hak=[['sales/orders', 'lihat']])['berhenti'] == []      # still a draft
    assert len(_dampak(k, grup_id=k['gid'], pengguna=[])['berhenti']) == 1
    assert Role.query.get(k['gid']).akses_mode == 'lama' and not Role.query.get(k['gid']).akses   # nothing was saved


def test_impact_agrees_with_the_server(k):
    """The prediction is only worth something when the real guard answers the same."""
    from utils import akses, akses_dampak
    from models.user import Role
    hak = [['sales/orders', 'lihat'], ['purchasing/requisitions', 'buat']]
    _hak(k, hak)
    grup = [akses_dampak.isi_grup(db.session.get(Role, k['gid']))]
    for url in ('/api/sales/orders', '/api/sales/quotations', '/api/purchasing/purchase-requisitions', '/api/production/material-issues',
                '/api/sales/customers', '/api/purchasing/suppliers', '/api/finance/invoices'):
        nyata = k['c'].get(url, headers=k['p']).status_code != 403
        assert akses_dampak.boleh(grup, 'GET', url) == nyata, url


def test_no_history_is_said_out_loud(k):
    d = _dampak(k, grup_id=k['gid'], pengguna=[])
    assert d['berhenti'] == [] and d['tanpa_riwayat'] == ['pembeli']


def test_bad_input_is_refused(k):
    for isi in ({}, {'grup_id': 99999}, {'grup_id': k['gid'], 'mode': 'x'}, {'grup_id': k['gid'], 'hak': [['a', 'b']]}, {'user_id': 'x'}):
        assert k['c'].post(f'{U}/dampak', json=isi, headers=k['h']).status_code in (400, 404)
    assert k['c'].post(f'{U}/dampak', json={}, headers=k['p']).status_code == 403
    assert k['c'].get(f"{U}/{k['gid']}/riwayat", headers=k['p']).status_code == 403


def test_without_lihat_only_your_own_documents(k, db_session, test_user):
    from models.purchasing import PurchaseRequisition
    from models.sales import Customer, Quotation, SalesOrder
    kini = datetime.utcnow()
    c = Customer(code='C-S', company_name='Pelanggan S')
    db_session.add(c)
    db_session.flush()
    punya = {}
    for i, uid in enumerate((k['uid'], test_user.id)):
        so = SalesOrder(order_number=f'SO-{i}', customer_id=c.id, order_date=kini, required_date=kini, created_by=uid)
        q = Quotation(quote_number=f'Q-{i}', customer_id=c.id, quote_date=kini, valid_until=kini, prepared_by=uid)
        pr = PurchaseRequisition(pr_number=f'PR-{i}', requested_by=uid, request_date=kini.date(), required_date=kini.date())
        db_session.add_all([so, q, pr])
        db_session.flush()
        punya[i] = (so.id, q.id, pr.id)
    db_session.commit()
    daftar = (('/api/sales/orders', 'orders', 'sales/orders'), ('/api/sales/quotations', 'quotations', 'sales/quotations'),
              ('/api/purchasing/purchase-requisitions', 'requisitions', 'purchasing/requisitions'))

    def lihat(i):
        url, kunci, _s = daftar[i]
        r = k['c'].get(url, headers=k['p'])
        assert r.status_code == 200, r.get_json()
        return {x['id'] for x in r.get_json()[kunci]}, [k['c'].get(f'{url}/{punya[j][i]}', headers=k['p']).status_code for j in (0, 1)]

    for hak, semua in (('buat', False), (None, True)):
        _hak(k, [[s, h] for _u, _k, s in daftar for h in (['buat'] if hak else ['buat', 'lihat'])])
        for i in range(3):
            ada, kode = lihat(i)
            assert ada == ({punya[0][i], punya[1][i]} if semua else {punya[0][i]}), (daftar[i], ada)
            assert kode == ([200, 200] if semua else [200, 403]), (daftar[i], kode)
    # Whoever approves sees everybody's.
    _hak(k, [['purchasing/requisitions', 'buat'], ['purchasing/requisitions', 'setujui']])
    assert len(lihat(2)[0]) == 2
    # The old permissions are not narrowed.
    k['c'].put(f"{U}/{k['gid']}/mode", json={'mode': 'lama'}, headers=k['h'])
    assert len(lihat(0)[0]) == 2


def test_history_keeps_every_version_with_its_author(k, test_user, db_session):
    _hak(k, [['sales/orders', 'lihat']])
    k['c'].put(f"{U}/{k['gid']}", json={'hak': [['sales/orders', 'buat']]}, headers=k['h'])
    k['c'].put(f"{U}/{k['gid']}", json={'hak': [['sales/orders', 'buat']]}, headers=k['h'])      # nothing changed, no version
    k['c'].put(f"/api/settings/users/{k['uid']}", json={'role_ids': []}, headers=k['h'])
    r = k['c'].get(f"{U}/{k['gid']}/riwayat", headers=k['h']).get_json()['riwayat']
    assert len(r) == 5 and r[-1]['awal'] and r[-1]['jumlah_hak'] == 0
    assert r[0]['keluar'] == ['pembeli'] and r[0]['oleh'] == 'Test User'
    assert r[1]['ditambah'] == [['sales/orders', 'buat']] and r[1]['dicabut'] == [['sales/orders', 'lihat']]
    assert r[2]['lain'] == ['Pemakaian: lama > berlaku'] and r[3]['hak'] == [['sales/orders', 'lihat']]
    # An account that is not recorded leaves the version but not its name.
    test_user.catat_aktivitas = False
    db_session.commit()
    k['c'].put(f"{U}/{k['gid']}", json={'hak': [['sales/orders', 'ubah']]}, headers=k['h'])
    assert k['c'].get(f"{U}/{k['gid']}/riwayat", headers=k['h']).get_json()['riwayat'][0]['oleh'] is None


def test_only_the_marked_account_is_not_recorded(k, test_user, db_session):
    from models.settings_extended import AuditLog
    n = lambda: AuditLog.query.filter_by(user_id=test_user.id).count()      # noqa: E731
    k['c'].get('/api/sales/orders', headers=k['h'])
    assert n() == 1                                 # a super admin is recorded like anyone else
    test_user.catat_aktivitas = False
    db_session.commit()
    awal = n()
    k['c'].get('/api/sales/orders', headers=k['h'])
    k['c'].put('/api/sales/orders/999999/confirm', json={}, headers=k['h'])
    assert n() == awal
    u = next(x for x in k['c'].get('/api/settings/users', headers=k['h']).get_json()['users'] if x['id'] == test_user.id)
    assert u['catat_aktivitas'] is False
