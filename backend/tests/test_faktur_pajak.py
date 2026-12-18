"""Nomor faktur pajak dan laporan PPN Masukan/Keluaran (Pak Giwa, 2026-12-17)."""
from datetime import date

import pytest

from tests.test_invoice_dp_penjualan import HARI, _dp, _faktur, siap, so  # noqa: F401


def _laporan(client, h, dari=HARI, sampai=HARI):
    r = client.get(f'/api/finance/laporan-ppn?dari={dari}&sampai={sampai}', headers=h)
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    return d, {g['keterangan_pajak']: g for g in d['kelompok']}


def _terakhir():
    from models.finance import Invoice
    return Invoice.query.order_by(Invoice.id.desc()).first()


def test_diisi_saat_dibuat_atau_belakangan_dan_ganda_ditolak(client, auth_headers, siap):
    r = _faktur(client, auth_headers, siap, qty=10, harga=1000, tax_rate=11,
                tax_invoice_number='04002600000000001', tax_invoice_date=HARI)
    assert r.status_code == 201, r.get_json()
    a = _terakhir()
    assert a.tax_invoice_number == '04002600000000001'
    assert _faktur(client, auth_headers, siap, qty=1, harga=1000, tax_invoice_number='04002600000000001').status_code == 400
    assert _faktur(client, auth_headers, siap, qty=1, harga=1000).status_code == 201
    b = _terakhir()
    u = f'/api/finance/invoices/{b.id}/faktur-pajak'
    assert client.put(u, headers=auth_headers, json={'tax_invoice_number': '04002600000000001'}).status_code == 400
    assert client.put(u, headers=auth_headers, json={'tax_invoice_number': '04002600000000002', 'tax_invoice_date': 'x'}).status_code == 400
    r = client.put(u, headers=auth_headers, json={'tax_invoice_number': ' 04002600000000002 ', 'tax_invoice_date': HARI})
    assert r.status_code == 200 and r.get_json()['tax_invoice_number'] == '04002600000000002'
    d = client.get(f'/api/finance/invoices/{b.id}', headers=auth_headers).get_json()['invoice']
    assert d['tax_invoice_date'] == HARI


def test_ubah_faktur_membawa_nomor_lama(client, auth_headers, siap):
    _faktur(client, auth_headers, siap, qty=10, harga=1000, tax_rate=11, tax_invoice_number='FP-1', tax_invoice_date=HARI)
    lama = _terakhir()
    r = _faktur(client, auth_headers, siap, qty=12, harga=1000, tax_rate=11, replace_invoice_id=lama.id)
    assert r.status_code == 201, r.get_json()
    baru = _terakhir()
    assert baru.id != lama.id and baru.tax_invoice_number == 'FP-1'


def test_laporan_dikelompokkan_dipecah_per_tarif_dan_diberi_keterangan(client, auth_headers, siap, so, db_session):
    from models.finance import Invoice, InvoiceItem
    r = _dp(client, auth_headers, sales_order_id=so.id, customer_id=siap['c'].id, percentage=50, amount=130500000, tax_rate=11)
    assert r.status_code == 201, r.get_json()
    dp = _terakhir()
    _faktur(client, auth_headers, siap, qty=5, harga=100, tax_rate=0)          # tanpa PPN
    beli = Invoice(invoice_number='PI-UJI', invoice_type='purchase', invoice_date=date.today(), supplier_id=None,
                   status='sent', subtotal=2000, tax_amount=121, total_amount=2121, tax_invoice_number='FPM-1',
                   tax_invoice_date=date.today(), currency='USD', exchange_rate=16000)
    db_session.add(beli)
    db_session.flush()
    db_session.add_all([InvoiceItem(invoice_id=beli.id, line_number=1, description='A', quantity=1, unit_price=1000,
                                    tax_percent=11, tax_amount=110, total_amount=1110),
                        InvoiceItem(invoice_id=beli.id, line_number=2, description='B', quantity=1, unit_price=1000,
                                    tax_percent=1.1, tax_amount=11, total_amount=1011)])
    db_session.commit()

    d, g = _laporan(client, auth_headers)
    keluar, masuk = g['PPN Keluaran'], g['PPN Masukan']
    b_dp = next(b for b in keluar['baris'] if b['nomor_transaksi'] == dp.invoice_number)
    assert (b_dp['tarif'], b_dp['dpp'], b_dp['ppn'], b_dp['status']) == (11, 130500000, 14355000, 'Belum ada faktur pajak')
    assert any(b['status'] == 'Non PPN' and b['tarif'] == 0 for b in keluar['baris'])
    assert [(b['tarif'], b['dpp'], b['ppn']) for b in masuk['baris']] == [(11, 16000000, 1760000), (1.1, 16000000, 176000)]
    assert masuk['jumlah']['ppn'] == 1936000 and d['selisih'] == keluar['jumlah']['ppn'] - 1936000
    assert all(b['total'] == round(b['dpp'] + b['ppn'], 2) for g in (keluar, masuk) for b in g['baris'])
    assert masuk['jumlah']['total'] == masuk['jumlah']['dpp'] + masuk['jumlah']['ppn']
    assert keluar['belum_bernomor'] >= 1

    dp.status = 'cancelled'
    db_session.commit()
    assert all(b['nomor_transaksi'] != dp.invoice_number for b in _laporan(client, auth_headers)[1]['PPN Keluaran']['baris'])
    assert _laporan(client, auth_headers, '2020-01-01', '2020-01-31')[0]['selisih'] == 0


def test_tanggal_faktur_pajak_menentukan_periode_dan_excel(client, auth_headers, siap):
    _faktur(client, auth_headers, siap, qty=10, harga=1000, tax_rate=11, tax_invoice_number='FP-9', tax_invoice_date='2020-02-03')
    _, g = _laporan(client, auth_headers, '2020-02-01', '2020-02-29')
    assert [b['nomor_faktur_pajak'] for b in g['PPN Keluaran']['baris']] == ['FP-9']
    assert all(b['nomor_faktur_pajak'] != 'FP-9' for b in _laporan(client, auth_headers)[1]['PPN Keluaran']['baris'])
    r = client.get('/api/finance/laporan-ppn?dari=2020-02-01&sampai=2020-02-29&format=xlsx', headers=auth_headers)
    assert r.status_code == 200 and r.data[:2] == b'PK'
    assert client.get('/api/finance/laporan-ppn?dari=2020-02-29&sampai=2020-02-01', headers=auth_headers).status_code == 400


def test_faktur_pembelian_ubah_di_tempat(client, auth_headers, db_session):
    from models.finance import Invoice
    inv = Invoice(invoice_number='PI-UJI-2', invoice_type='purchase', invoice_date=date.today(), status='sent', subtotal=1, total_amount=1)
    db_session.add(inv)
    db_session.commit()
    r = client.put(f'/api/purchasing/purchase-invoices/{inv.id}', headers=auth_headers,
                   json={'tax_invoice_number': 'FPM-77', 'tax_invoice_date': HARI})
    assert r.status_code == 200, r.get_json()
    d = client.get(f'/api/purchasing/purchase-invoices/{inv.id}', headers=auth_headers).get_json()
    assert (d.get('invoice') or d)['tax_invoice_number'] == 'FPM-77'


def test_faktur_pembelian_angkanya_dari_baris(client, auth_headers, db_session):
    """Bentuk data faktur pembelian di produksi: kepala subtotal & PPN nol,
    angka ada di baris (total baris = qty x harga - diskon + PPN)."""
    from models.finance import Invoice, InvoiceItem
    inv = Invoice(invoice_number='PI-BARIS', invoice_type='purchase', invoice_date=date.today(), status='sent',
                  subtotal=0, tax_amount=0, total_amount=54280590)
    db_session.add(inv)
    db_session.flush()
    db_session.add_all([
        InvoiceItem(invoice_id=inv.id, line_number=1, description='A', quantity=1, unit_price=51520000, discount_amount=0,
                    tax_percent=1.1, tax_amount=566720, total_amount=52086720),
        InvoiceItem(invoice_id=inv.id, line_number=2, description='B', quantity=30, unit_price=1863000, discount_amount=1000,
                    tax_percent=11, tax_amount=6147790, total_amount=62036790),
        InvoiceItem(invoice_id=inv.id, line_number=3, description='C', quantity=1, unit_price=3428505, tax_percent=0,
                    tax_amount=0, total_amount=3428505)])
    db_session.commit()
    _, g = _laporan(client, auth_headers)
    baris = [b for b in g['PPN Masukan']['baris'] if b['nomor_transaksi'] == 'PI-BARIS']
    assert [(b['tarif'], b['subtotal'], b['dpp'], b['ppn'], b['status']) for b in baris] == [
        (11, 55890000, 55889000, 6147790, 'Belum ada faktur pajak'),
        (1.1, 51520000, 51520000, 566720, 'Belum ada faktur pajak'),
        (0, 3428505, 3428505, 0, 'Non PPN')]


def test_akun_pajak_bisa_isi_nomor_dan_lihat_laporan_tanpa_ubah_faktur(app, client, auth_headers, siap, db_session):
    from flask import g
    from tests.test_sembunyi_harga import _akun
    _faktur(client, auth_headers, siap, qty=10, harga=1000, tax_rate=11)
    inv = _terakhir()
    pajak = _akun(app, db_session, 'pajak_uji', ['pajak.faktur', 'harga.lihat', 'finance.view', 'journal.create'])
    g.pop('_harga_user', None)
    r = client.put(f'/api/finance/invoices/{inv.id}/faktur-pajak', headers=pajak, json={'tax_invoice_number': 'FP-PJK', 'tax_invoice_date': HARI})
    assert r.status_code == 200, r.get_json()
    _, k = _laporan(client, pajak)
    assert any(b['nomor_faktur_pajak'] == 'FP-PJK' and b['ppn'] == 1100 for b in k['PPN Keluaran']['baris'])
    assert client.post('/api/finance/invoices', headers=pajak, json={'invoice_type': 'sales'}).status_code == 403
