"""Invoice exchange date and BPB on sales invoices, their report, and the aging option (2026-12-24)."""
import io
from datetime import date, timedelta

from tests.test_invoice_dp_penjualan import _dp, _faktur, siap, so  # noqa: F401

H = date.today()


def _iso(n):
    return (H + timedelta(days=n)).isoformat()


def _buat(client, h, siap, **isi):
    """Invoice dated 60 days ago with a TOP of 30 days."""
    from models.finance import Invoice
    r = _faktur(client, h, siap, **{'qty': 10, 'harga': 1000, 'invoice_date': _iso(-60), 'due_date': _iso(-30), **isi})
    assert r.status_code == 201, r.get_json()
    return Invoice.query.order_by(Invoice.id.desc()).first()


def _isi(client, h, inv, **isi):
    return client.put(f'/api/finance/invoices/{inv.id}/tukar-faktur', headers=h, json=isi)


def _laporan(client, h, q=''):
    r = client.get(f'/api/finance/laporan-tukar-faktur?{q}', headers=h)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_isian_dan_pemeriksaannya(client, auth_headers, siap):
    inv = _buat(client, auth_headers, siap)
    assert (inv.invoice_date.isoformat(), inv.due_date.isoformat()) == (_iso(-60), _iso(-30))
    for salah in ({'customer_received_date': _iso(2)}, {'customer_received_date': _iso(-61)}, {'customer_received_date': 'x'},
                  {'bpb_date': _iso(-5)}, {'bpb_number': 'B' * 101}, {'bpb_number': 'B', 'bpb_date': _iso(2)}):
        assert _isi(client, auth_headers, inv, **salah).status_code == 400, salah
    r = _isi(client, auth_headers, inv, customer_received_date=_iso(-20), bpb_number=' BPB-7 ', bpb_date=_iso(-25))
    assert r.status_code == 200 and r.get_json() == {
        'customer_received_date': _iso(-20), 'bpb_number': 'BPB-7', 'bpb_date': _iso(-25), 'due_date_received': _iso(10)}
    d = client.get(f'/api/finance/invoices/{inv.id}', headers=auth_headers).get_json()['invoice']
    assert (d['bpb_number'], d['due_date_received'], d['due_date'][:10]) == ('BPB-7', _iso(10), _iso(-30))   # the official due date stays
    # a field that is not sent is kept; an empty one is cleared
    assert _isi(client, auth_headers, inv, customer_received_date=None).get_json()['bpb_number'] == 'BPB-7'


def test_ubah_faktur_membawa_isiannya_dan_batal_ditolak(client, auth_headers, siap, db_session):
    from models.finance import Invoice
    lama = _buat(client, auth_headers, siap)
    _isi(client, auth_headers, lama, customer_received_date=_iso(-20), bpb_number='BPB-8')
    baru = _buat(client, auth_headers, siap, qty=9, replace_invoice_id=lama.id)
    assert baru.id != lama.id and (baru.bpb_number, baru.customer_received_date.isoformat()) == ('BPB-8', _iso(-20))
    baru.status = 'cancelled'
    beli = Invoice(invoice_number='PI-TF', invoice_type='purchase', invoice_date=H, status='sent', subtotal=1, total_amount=1)
    db_session.add(beli)
    db_session.commit()
    assert _isi(client, auth_headers, baru, bpb_number='X').status_code == 400
    assert _isi(client, auth_headers, beli, bpb_number='X').status_code == 404


def test_laporan_sudah_belum_dan_excel(client, auth_headers, siap, so):
    from openpyxl import load_workbook
    a, b = _buat(client, auth_headers, siap), _buat(client, auth_headers, siap)
    assert _dp(client, auth_headers, sales_order_id=so.id, customer_id=siap['c'].id, percentage=50, amount=1000, tax_rate=11).status_code == 201
    _isi(client, auth_headers, a, customer_received_date=_iso(-20))
    periode = f'dari={_iso(-60)}&sampai={_iso(-60)}'
    belum, sudah = _laporan(client, auth_headers, f'status=belum&{periode}'), _laporan(client, auth_headers, f'status=sudah&{periode}')
    assert [r['invoice_number'] for r in sudah['rows']] == [a.invoice_number]
    baris = next(r for r in belum['rows'] if r['invoice_id'] == b.id)
    assert baris['days_waiting'] in (60, 61) and baris['due_date_received'] is None and a.id not in [r['invoice_id'] for r in belum['rows']]
    assert belum['summary'] == sudah['summary'] and sudah['summary']['sudah']['invoices'] == 1
    assert any(r['is_down_payment'] for r in _laporan(client, auth_headers)['rows'])
    r = client.get(f'/api/finance/laporan-tukar-faktur?status=sudah&{periode}&format=xlsx', headers=auth_headers)
    ws = load_workbook(io.BytesIO(r.data)).active
    assert (ws['A5'].value, ws['E5'].value, ws['K5'].value, ws['K6'].value) == (a.invoice_number, 'Sudah', float(a.total_amount), '=SUM(K5:K5)')
    for q in ('status=x', 'dari=x', f'dari={_iso(0)}&sampai={_iso(-1)}'):
        assert client.get(f'/api/finance/laporan-tukar-faktur?{q}', headers=auth_headers).status_code == 400


def test_umur_piutang_dari_tanggal_terima(client, auth_headers, siap):
    a, b = _buat(client, auth_headers, siap), _buat(client, auth_headers, siap)
    _isi(client, auth_headers, a, customer_received_date=_iso(-45))      # + TOP 30 = 15 days late

    def baca(q=''):
        d = client.get(f'/api/finance/reports/aging?type=receivable&as_of={_iso(0)}{q}', headers=auth_headers).get_json()
        return d, {i['invoice_id']: i for p in d['parties'] for i in p['invoices']}
    d, biasa = baca()
    assert d['basis'] == 'invoice' and biasa[a.id]['days_overdue'] == biasa[b.id]['days_overdue'] == 30
    d2, terima = baca('&basis=received')
    assert (terima[a.id]['days_overdue'], terima[a.id]['due_date']) == (15, _iso(-15))
    assert terima[b.id]['not_exchanged'] and terima[b.id]['due_date'] is None and terima[b.id]['bucket'] == 'current'
    assert d2['totals']['total'] == d['totals']['total']


def test_admin_sales_mengisi_dan_harga_tertutup_tanpa_izin(app, client, auth_headers, siap, db_session):
    from flask import g
    from openpyxl import load_workbook
    from tests.test_sembunyi_harga import _akun
    inv = _buat(client, auth_headers, siap)
    sales = _akun(app, db_session, 'sales_tf', ['invoices.view', 'invoices.create', 'harga.lihat'])
    g.pop('_harga_user', None)
    assert _isi(client, sales, inv, bpb_number='BPB-S').status_code == 200
    assert next(r for r in _laporan(client, sales)['rows'] if r['invoice_id'] == inv.id)['total_amount'] == 10000
    lihat = _akun(app, db_session, 'lihat_tf', ['invoices.view'])
    g.pop('_harga_user', None)
    assert _isi(client, lihat, inv, bpb_number='X').status_code == 403
    baris = _laporan(client, lihat)['rows']
    assert baris and all('total_amount' not in r and 'balance_amount' not in r for r in baris)
    r = client.get('/api/finance/laporan-tukar-faktur?format=xlsx', headers=lihat)
    ws = load_workbook(io.BytesIO(r.data)).active
    assert ws['A5'].value and all(c.value is None for c in ws['K'][4:] + ws['L'][4:])
    assert client.get('/api/finance/laporan-tukar-faktur', headers=_akun(app, db_session, 'gudang_tf', ['shipping.view'])).status_code == 403
