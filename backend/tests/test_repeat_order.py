"""Pengingat repeat order (Sales, 2026-12-16)."""
from datetime import date, datetime, timedelta

import pytest

from utils.timezone import get_local_today

U = '/api/sales/repeat-order'


@pytest.fixture
def so(db_session, test_customer):
    from models.sales import SalesOrder
    nomor = iter(range(1, 99))

    def _so(hari_lalu, status='confirmed', dibuat=None):
        o = SalesOrder(order_number=f'SO-RO-{next(nomor)}', customer_id=test_customer.id, status=status,
                       order_date=get_local_today() - timedelta(days=hari_lalu),
                       created_at=dibuat or datetime.utcnow() - timedelta(days=hari_lalu))
        db_session.add(o)
        db_session.commit()
        return o
    return _so


@pytest.fixture
def api(client, auth_headers, test_customer):
    class A:
        def daftar(self):
            d = client.get(U, headers=auth_headers).get_json()
            return d['pengingat'], d['belum_diatur']

        def atur(self, **isi):
            return client.put(f'/api/sales/customers/{test_customer.id}/repeat-order', headers=auth_headers, json=isi)

        def kontak(self, **isi):
            return client.post(f'/api/sales/customers/{test_customer.id}/repeat-order/kontak', headers=auth_headers, json=isi)
    return A()


def _tgl(n):
    return (get_local_today() + timedelta(days=n)).isoformat()


def test_order_terakhir_ditambah_jarak_dan_so_batal_tidak_dihitung(api, so):
    so(40)
    so(3, status='cancelled')
    assert api.daftar()[0] == [] and len(api.daftar()[1]) == 1
    assert api.atur(every_days=30).status_code == 200
    (b,), belum = api.daftar()
    assert b['jatuh_tempo'] == _tgl(-10) and b['telat_hari'] == 10 and belum == []
    assert api.atur(every_days=None).status_code == 200
    assert api.daftar()[0] == []


def test_dihubungi_menunda_lalu_order_baru_memulai_ulang(api, so):
    so(40)
    api.atur(every_days=30)
    assert api.kontak(catatan='', ingatkan_lagi=_tgl(7)).status_code == 400
    assert api.kontak(catatan='x', ingatkan_lagi=_tgl(0)).status_code == 400
    assert api.kontak(catatan='Stok masih ada, minggu depan', ingatkan_lagi=_tgl(7)).status_code == 201
    b = api.daftar()[0][0]
    assert b['jatuh_tempo'] == _tgl(7) and b['sebab'] == 'janji' and 'Stok masih ada' in b['catatan_terakhir']
    so(0, dibuat=datetime.utcnow() + timedelta(minutes=1))
    b = api.daftar()[0][0]
    assert b['jatuh_tempo'] == _tgl(30) and b['sebab'] == 'jarak'


def test_pelanggan_lama_tanpa_so_pakai_tanggal_manual(api):
    assert api.atur(every_days=60).status_code == 400
    assert api.atur(every_days=60, last_order_date=_tgl(1)).status_code == 400
    assert api.atur(every_days='abc', last_order_date=_tgl(-5)).status_code == 400
    assert api.atur(every_days=60, last_order_date=_tgl(-50)).status_code == 200
    assert api.daftar()[0][0]['jatuh_tempo'] == _tgl(10)


def test_saran_jarak_butuh_tiga_order():
    from utils.repeat_order import saran_jarak
    d = date(2026, 1, 1)
    assert saran_jarak([d, d + timedelta(30)]) is None
    assert saran_jarak([d, d, d + timedelta(30), d + timedelta(90), d + timedelta(121)]) == 31


def test_notifikasi_hanya_hari_kerja_sekali_dan_ke_sales(app, api, so, db_session, test_customer):
    from models.notification import Notification
    from models.user import User
    from tests.test_sembunyi_harga import _akun
    from utils.repeat_order import kirim_pengingat_harian
    _akun(app, db_session, 'sales_ro', ['customers.edit', 'sales_orders.create'])
    _akun(app, db_session, 'gudang_ro', ['customers.view'])
    senin = date(2026, 12, 21)
    test_customer.repeat_every_days, test_customer.repeat_last_order_date = 30, senin - timedelta(days=31)
    db_session.commit()
    assert kirim_pengingat_harian(senin - timedelta(days=1)) == 0       # jatuh tempo hari Minggu
    assert kirim_pengingat_harian(senin) == 1
    assert kirim_pengingat_harian(senin) == 0
    assert kirim_pengingat_harian(senin + timedelta(days=1)) == 0       # sudah disebut Senin
    n = Notification.query.filter(Notification.reference_type.like('repeat_order:%')).one()
    assert db_session.get(User, n.user_id).username == 'sales_ro' and test_customer.company_name in n.message
