"""Monthly plan -> SPK -> WO (owner, 2026-12-30/31): nothing planned twice, nothing below its SPK."""
from datetime import date

import pytest

from models import db
from tests.test_spk_batch import HARI, baris, get, hasil, konfirmasi_semua, post, siap, terbit, tutup  # noqa: F401

BULAN = date.today().replace(day=1)
R = '/api/rencana-bulanan'


@pytest.fixture
def d(siap, db_session):  # noqa: F811
    from models.sales import Customer
    c = Customer(code='C1', company_name='Mahakam')
    db_session.add(c)
    db_session.commit()
    return {**siap, 'cust': c.id}


def so(d, no, qty, centang=True, status='confirmed', uom='PCK', kirim=0):
    from models.sales import SalesOrder, SalesOrderItem
    o = SalesOrder(order_number=no, customer_id=d['cust'], order_date=date.today(), required_date=date.today(),
                   status=status, untuk_produksi=centang)
    db.session.add(o)
    db.session.flush()
    db.session.add(SalesOrderItem(order_id=o.id, line_number=1, product_id=d['produk'], quantity=qty, uom=uom,
                                  unit_price=1, total_price=qty, quantity_shipped=kirim))
    db.session.commit()
    return o.id


def forecast(d, qty):
    from models.sales import ForecastHeader, ForecastLine, ForecastLineMonth
    h = ForecastHeader(period_start=BULAN, status='approved', created_by=1)
    h.lines.append(ForecastLine(product_id=d['produk'], months=[ForecastLineMonth(period=BULAN, quantity=qty)]))
    db.session.add(h)
    db.session.commit()


def rc(d, method='get', u='', **k):
    if method == 'get':
        return d['c'].get(R + u, headers=d['h'], query_string={'bulan': f'{BULAN:%Y-%m}'}).get_json()
    return getattr(d['c'], method)(R + u, headers=d['h'], json=k)


def ambil(d, so_id, qty):
    return rc(d, 'post', bulan=f'{BULAN:%Y-%m}', ambil=[{'sales_order_id': so_id, 'product_id': d['produk'], 'quantity': qty}])


def spk(d, qty, rid=None):
    return post(d, '/spk', {'rencana_id': rid or rc(d)['baris'][0]['id'], 'quantity': qty, 'machine_id': d['mesin'],
                            'kode_bagian': 'EPD', 'mulai': HARI})


def test_only_ticked_orders_are_offered_and_only_their_remainder(d):
    a, _, _ = so(d, 'SO-A', 1000), so(d, 'SO-B', 500, centang=False), so(d, 'SO-C', 500, status='draft')
    s = rc(d, u='/sumber')
    assert [(x['nomor'], x['sisa']) for x in s['so']] == [('SO-A', 1000)] and s['belum_dicentang'] == ['SO-B']
    assert not {'unit_price', 'harga', 'total_price'} & set(s['so'][0])
    assert ambil(d, a, 600).status_code == 201
    assert rc(d, u='/sumber')['so'][0]['sisa'] == 400
    assert ambil(d, a, 401).status_code == 409
    assert ambil(d, a, 400).status_code == 201
    assert rc(d, u='/sumber')['so'] == []
    # a second order of the same product joins the same row
    ambil(d, so(d, 'SO-D', 200), 200)
    b, = rc(d)['baris']
    assert b['jumlah'] == 1200 and [(x['asal'], x['quantity']) for x in b['sumber']] == [('SO-A', 1000), ('SO-D', 200)]


def test_shipped_from_stock_is_not_planned_again(d):
    a = so(d, 'SO-A', 1000, kirim=300)
    assert rc(d, u='/sumber')['so'][0]['sisa'] == 700
    ambil(d, a, 700)
    from models.sales import SalesOrderItem
    SalesOrderItem.query.one().quantity_shipped = 1000
    db.session.commit()
    assert rc(d, u='/sumber')['so'] == []


def test_forecast_that_became_an_order_counts_once(d):
    forecast(d, 1000)
    a = so(d, 'SO-A', 300)
    f, = rc(d, u='/sumber')['forecast']
    assert (f['forecast'], f['so_bulan_ini'], f['sisa']) == (1000, 300, 700)
    assert ambil(d, None, 701).status_code == 409 and ambil(d, None, 700).status_code == 201
    ambil(d, a, 300)
    assert rc(d)['baris'][0]['jumlah'] == 1000
    ambil(d, so(d, 'SO-B', 200), 200)                         # arrives later: replaces forecast, not added
    b, = rc(d)['baris']
    assert b['jumlah'] == 1000 and {x['asal']: x['quantity'] for x in b['sumber']}['Forecast'] == 500
    ambil(d, so(d, 'SO-C', 900), 900)                         # orders beat the forecast
    b, = rc(d)['baris']
    assert b['jumlah'] == 1400 and 'Forecast' not in [x['asal'] for x in b['sumber']]


def test_spk_takes_from_the_plan_and_the_plan_cannot_shrink_below_it(d):
    a = so(d, 'SO-A', 2000)
    ambil(d, a, 2000)
    b, = rc(d)['baris']
    assert spk(d, 2001).status_code == 409
    r = spk(d, 1500)
    assert r.status_code == 201 and r.get_json()['nomor'].startswith('SPK/EPD/') and r.get_json()['asal'] == ['SO-A']
    sid = r.get_json()['id']
    assert spk(d, 501).status_code == 409
    assert get(d, '/pilihan').get_json()['rencana'][0]['sisa'] == 500
    u, sumber = f"/{b['id']}", b['sumber'][0]['id']
    assert rc(d, 'put', u, sumber=[{'id': sumber, 'quantity': 1499}]).status_code == 409
    assert rc(d, 'put', u, sumber=[{'id': sumber, 'quantity': 1500}]).get_json()['sisa'] == 0
    assert rc(d, 'put', u, sumber=[{'id': sumber, 'quantity': 2001}]).status_code == 409
    assert rc(d, 'put', u, mulai='2026-01-10', selesai='2026-01-09').status_code == 400
    assert rc(d, 'delete', u).status_code == 409
    x = get(d, f'/spk/{sid}').get_json()
    assert x['sisa_wo'] == 1500 and {k['nama']: k['butuh'] for k in x['bahan']}['Packaging'] == 1500
    assert post(d, f'/spk/{sid}/batalkan').status_code == 200
    assert rc(d, 'delete', u).status_code == 200 and rc(d, u='/sumber')['so'][0]['sisa'] == 2000


def test_production_spk_without_plan_is_refused(d):
    r = post(d, '/spk', {'product_id': d['produk'], 'quantity': 10, 'machine_id': d['mesin'], 'kode_bagian': 'EPD', 'mulai': HARI})
    assert r.status_code == 400 and 'Rencana Bulanan' in r.get_json()['error']


def _tutup_wo(d, bid, nomor):
    hasil(d, bid, 104, nomor=nomor)
    konfirmasi_semua(d)
    tutup(d, bid)


def test_spk_is_done_when_its_wo_cover_it_and_are_closed(d):
    ambil(d, so(d, 'SO-A', 2080), 2080)
    sid = spk(d, 2080).get_json()['id']
    r = post(d, '', {'mode': 'terbit', 'work_order_id': sid, 'quantity': 1040})
    a, = r.get_json()['ids']
    _tutup_wo(d, a, '711 1A 26')
    x = get(d, f'/spk/{sid}').get_json()
    assert (x['status'], x['sisa_wo'], x['hasil'], x['wo_tutup']) == ('berjalan', 1040, 1040, 1)
    b, = post(d, '', {'mode': 'terbit', 'work_order_id': sid}).get_json()['ids']
    assert post(d, f'/spk/{sid}/selesai').status_code == 409 and post(d, f'/spk/{sid}/batalkan').status_code == 409
    from models.warehouse import Inventory
    for i in Inventory.query.filter(Inventory.batch_number.in_(('KMS-BARU', 'SPL-1', 'ALV-1'))):
        i.quantity_on_hand = i.quantity_available = 5000
    db.session.commit()
    _tutup_wo(d, b, '721 1A 26')
    assert get(d, f'/spk/{sid}').get_json()['status'] == 'selesai'


def test_short_spk_can_be_finished_and_the_rest_returns_to_the_plan(d):
    ambil(d, so(d, 'SO-A', 2080), 2080)
    sid = spk(d, 2080).get_json()['id']
    a, = post(d, '', {'mode': 'terbit', 'work_order_id': sid, 'quantity': 1040}).get_json()['ids']
    _tutup_wo(d, a, '711 1A 26')
    assert post(d, f'/spk/{sid}/selesai').get_json()['status'] == 'selesai'
    assert rc(d)['baris'][0]['sisa'] == 1040


def test_editing_an_spk(d):
    ambil(d, so(d, 'SO-A', 3000), 3000)
    sid = spk(d, 1000).get_json()['id']
    put = lambda **k: d['c'].put(f'/api/spk-batch/spk/{sid}', headers=d['h'], json=k)  # noqa: E731
    assert put(quantity=3001).status_code == 409 and put(quantity=2080).status_code == 200
    from models.work_order_bom import WorkOrderBOMItem
    assert WorkOrderBOMItem.query.filter_by(work_order_id=sid).count() == 3
    assert post(d, '', {'mode': 'terbit', 'work_order_id': sid}).get_json()['jumlah_spk'] == 2
    assert put(quantity=1040).status_code == 409
    assert put(quantity=1041, selesai=HARI).get_json()['selesai'] == HARI


def test_cancelling_an_order_leaves_the_plan_unless_an_spk_needs_it(d):
    a, b = so(d, 'SO-A', 1000), so(d, 'SO-B', 500)
    ambil(d, a, 1000)
    ambil(d, b, 500)
    sid = spk(d, 1200).get_json()['id']
    batal = lambda i: d['c'].put(f'/api/sales/orders/{i}/cancel', headers=d['h'])  # noqa: E731
    r = batal(b)
    assert r.status_code == 409 and 'rencana bulanan' in r.get_json()['error']
    d['c'].put(f'/api/spk-batch/spk/{sid}', headers=d['h'], json={'quantity': 1000})
    assert batal(b).status_code == 200
    assert rc(d)['baris'][0]['jumlah'] == 1000
    post(d, f'/spk/{sid}/batalkan')
    assert batal(a).status_code == 200 and rc(d)['baris'] == []
    assert d['c'].delete(f'/api/sales/orders/{a}', headers=d['h']).status_code == 200


def test_sales_ticks_the_order_and_cannot_untick_once_planned(d):
    a = so(d, 'SO-A', 1000, centang=False)
    put = lambda v: d['c'].put(f'/api/sales/orders/{a}', headers=d['h'], json={'untuk_produksi': v})  # noqa: E731
    assert put(True).status_code == 200
    assert d['c'].get(f'/api/sales/orders/{a}', headers=d['h']).get_json()['untuk_produksi'] is True
    assert d['c'].get('/api/sales/orders', headers=d['h']).get_json()['orders'][0]['untuk_produksi'] is True
    ambil(d, a, 100)
    assert put(False).status_code == 409


def test_order_trace_follows_the_plan(d):
    a = so(d, 'SO-A', 1000, centang=False)
    j = lambda: d['c'].get(f'/api/sales/orders/{a}/jejak-produksi', headers=d['h']).get_json()  # noqa: E731
    assert 'dicentang' in str(j())
    d['c'].put(f'/api/sales/orders/{a}', headers=d['h'], json={'untuk_produksi': True})
    ambil(d, a, 1000)
    sid = spk(d, 1000).get_json()['id']
    assert f'/app/production/spk/{sid}' in str(j()) and 'SPK/EPD/' in str(j())


def test_wo_list_names_its_spk_and_orders(d):
    ambil(d, so(d, 'SO-A', 1000), 1000)
    sid = spk(d, 1000).get_json()['id']
    post(d, '', {'mode': 'terbit', 'work_order_id': sid})
    w, = get(d, '').get_json()['spk']
    assert w['sales_order'] == 'SO-A' and w['spk'].startswith('SPK/EPD/') and w['nomor_spk'].startswith('WO/EPD/')
    assert get(d, '/spk', bulan=f'{BULAN:%Y-%m}').get_json()['spk'][0]['jumlah_wo'] == 1
