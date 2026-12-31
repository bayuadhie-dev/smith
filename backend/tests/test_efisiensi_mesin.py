"""Efficiency is reported apart from the output (owner, 2026-12-30)."""
from io import BytesIO

from models import db
from tests.test_spk_batch import HARI, get, hasil, post, siap, terbit, tutup  # noqa: F401

API = '/api/efisiensi-mesin'


def kirim(s, bid, output=1200, eid=None, ok=True, **u):
    d = {'batch_id': bid, 'tanggal': HARI, 'shift': 1, 'jam_shift': 8, 'output_mesin': output, 'downtime': [], **u}
    r = s['c'].put(f'{API}/{eid}', headers=s['h'], json=d) if eid else s['c'].post(API, headers=s['h'], json=d)
    assert not ok or r.status_code in (200, 201), r.get_json()
    return r


def daftar(s, **q):
    return s['c'].get(API, headers=s['h'], query_string={'dari': HARI, 'sampai': HARI, **q}).get_json()


def sp():
    from models.production import ShiftProduction
    db.session.expire_all()
    return [(float(x.actual_quantity), float(x.good_quantity), float(x.efficiency_rate), x.downtime_mesin, x.idle_time)
            for x in ShiftProduction.query.order_by(ShiftProduction.shift)]


def test_total_shift_hours_and_planned_downtime_does_not_reduce_them(siap):  # noqa: F811
    s, bid = siap, terbit(siap)['ids'][0]
    r = kirim(s, bid, downtime=[{'kategori': 'Terencana', 'keterangan': 'Istirahat', 'frekuensi': 1, 'menit': 60},
                                {'kategori': 'Mesin', 'keterangan': 'Seal', 'frekuensi': 2, 'menit': 40, 'no_wo': 'M-1'}])
    assert r.get_json()['efisiensi'] == 75.0                 # 1200 / (200 x 8)
    x, = daftar(s)['baris']
    assert x['downtime_menit'] == 100 and x['downtime'][1]['no_wo'] == 'M-1'
    r = kirim(s, bid, shift=2, ok=False, downtime=[{'kategori': 'Mesin', 'menit': 500}])
    assert r.status_code == 400 and 'melebihi jam shift' in r.get_json()['error']


def test_output_and_efficiency_come_in_any_order_and_share_one_shift_row(siap):  # noqa: F811
    s, bid = siap, terbit(siap)['ids'][0]
    eid = kirim(s, bid, downtime=[{'kategori': 'Mesin', 'menit': 40}]).get_json()['id']
    assert sp() == [(1200, 0, 75, 40, 0)] and get(s, f'/{bid}').get_json()['fg'] == 0       # no stock from it
    hasil(s, bid, 60)
    assert sp() == [(1200, 600, 75, 40, 0)]
    kirim(s, bid, 800, eid=eid, shift=2)                                                    # moved to another shift
    assert sp() == [(600, 600, 0, 0, 0), (800, 0, 50, 0, 0)]
    assert s['c'].delete(f'{API}/{eid}', headers=s['h']).status_code == 200
    assert sp() == [(600, 600, 0, 0, 0)]


def test_shifts_without_efficiency_are_listed_until_filled_even_after_closing(siap):  # noqa: F811
    s, bid = siap, terbit(siap)['ids'][0]
    hasil(s, bid, 104)
    assert [(x['batch_id'], x['shift']) for x in daftar(s)['belum']] == [(bid, 1)]
    tutup(s, bid)
    assert [w['batch_id'] for w in s['c'].get(f'{API}/wo', headers=s['h']).get_json()['wo']] == [bid]
    kirim(s, bid)
    d = daftar(s)
    assert d['belum'] == [] and d['baris'][0]['kapasitas'] == 200
    assert daftar(s, machine_id=999) == {'baris': [], 'belum': []}
    r = get(s, f'/{bid}').get_json()
    assert r['efisiensi'] == 75 and r['efisiensi_shift'][0]['output_mesin'] == 1200


def test_one_row_per_wo_and_shift_and_two_wos_share_the_hours(siap):  # noqa: F811
    s = siap
    a, b = terbit(s, 2000)['ids']
    kirim(s, a)
    assert kirim(s, a, ok=False).status_code == 409
    r = kirim(s, b, ok=False)
    assert r.status_code == 409 and 'Bagi jam shift' in r.get_json()['error']
    assert kirim(s, b, 400, jam_shift=4).get_json()['efisiensi'] == 50


def test_wo_with_efficiency_cannot_be_cancelled_and_output_is_required(siap):  # noqa: F811
    s, bid = siap, terbit(siap)['ids'][0]
    assert kirim(s, bid, '', ok=False).status_code == 400
    kirim(s, bid)
    assert post(s, f'/{bid}/batalkan-spk').status_code == 409


def test_excel(siap):  # noqa: F811
    from openpyxl import load_workbook
    s, bid = siap, terbit(siap)['ids'][0]
    kirim(s, bid, downtime=[{'kategori': 'Terencana', 'menit': 60}, {'kategori': 'Mesin', 'menit': 40}])
    r = s['c'].get(f'{API}/excel', headers=s['h'], query_string={'dari': HARI, 'sampai': HARI})
    wb = load_workbook(BytesIO(r.data))
    x = [c.value for c in wb['Efisiensi'][4]]
    assert x[10] == 0.75 and x[13:15] == [60, 40] and wb['Downtime'].max_row == 5
