"""Proforma invoice from a sales order: billed to the order's customer, nothing posted."""
import pytest

from models import db
from tests.test_so_ppn_cetak import so  # noqa: F401


def _cetak(client, headers, o, **isi):
    return client.post(f'/api/documents/generate-proforma/{o.id}', headers=headers, json=isi)


@pytest.fixture
def pesanan(so):  # noqa: F811
    o = so(payment_terms='DP 30%, 70% 14 hari')
    o.status = 'confirmed'
    db.session.commit()
    return o


def test_proforma_penuh_tanpa_jurnal(client, auth_headers, pesanan):
    from models.document_management import Document
    from models.finance import AccountingEntry, Invoice
    sebelum = (Invoice.query.count(), AccountingEntry.query.count())
    r = _cetak(client, auth_headers, pesanan)
    assert r.status_code == 201, r.get_json()
    d = db.session.get(Document, r.get_json()['document_id'])
    assert d.document_number.startswith('PRO-')
    assert d.document_data['customer_name'] == pesanan.customer.company_name
    assert d.document_data['total_text'] == d.document_data['billed_text'] == 'Rp 289.710.000'
    assert 'PROFORMA INVOICE' in d.html_content and 'HYGIENE PPN' in d.html_content
    assert (Invoice.query.count(), AccountingEntry.query.count()) == sebelum


def test_uang_muka_sudah_termasuk_ppn_dan_nomor_tetap(client, auth_headers, pesanan):
    from models.document_management import Document
    a = _cetak(client, auth_headers, pesanan).get_json()
    b = _cetak(client, auth_headers, pesanan, percent=30).get_json()
    assert a['document_number'] == b['document_number'] and a['document_id'] == b['document_id']
    data = db.session.get(Document, b['document_id']).document_data
    assert (data['billed_label'], data['billed_text']) == ('Uang Muka 30%', 'Rp 86.913.000')
    assert data['terbilang'].startswith('Delapan puluh enam juta')


def test_mengikuti_pelanggan_so_yang_diganti(client, auth_headers, pesanan):
    from models.document_management import Document
    from models.sales import Customer
    _cetak(client, auth_headers, pesanan)
    falmaco = Customer(code='C-FAL', company_name='PT FALMACO')
    db.session.add(falmaco)
    db.session.flush()
    pesanan.customer_id = falmaco.id
    pesanan.delivery_address = 'Gudang Mahakam'
    db.session.commit()
    r = _cetak(client, auth_headers, pesanan)
    data = db.session.get(Document, r.get_json()['document_id']).document_data
    assert (data['customer_name'], data['delivery_address']) == ('PT FALMACO', 'Gudang Mahakam')


@pytest.mark.parametrize('persen', [-1, 101, 'abc'])
def test_persen_salah_ditolak(client, auth_headers, pesanan, persen):
    assert _cetak(client, auth_headers, pesanan, percent=persen).status_code == 400


def test_so_draf_ditolak(client, auth_headers, so):  # noqa: F811
    o = so()
    o.status = 'draft'
    db.session.commit()
    assert _cetak(client, auth_headers, o).status_code == 400


def test_proforma_termasuk_dokumen_berharga():
    from utils.sembunyi_harga import DOKUMEN_BERHARGA, _JALUR_DOK_BUAT
    assert 'proforma_invoice' in DOKUMEN_BERHARGA
    assert _JALUR_DOK_BUAT.match('/api/documents/generate-proforma/7')


def _daftar(client, headers):
    r = client.get('/api/documents/proformas', headers=headers)
    assert r.status_code == 200, r.get_json()
    return r.get_json()['proformas']


def test_daftar_mengikuti_invoice_dp(client, auth_headers, pesanan):
    from datetime import date
    from models.finance import Invoice
    assert _daftar(client, auth_headers) == []
    nomor = _cetak(client, auth_headers, pesanan, percent=30).get_json()['document_number']
    [p] = _daftar(client, auth_headers)
    assert (p['number'], p['percent'], p['billed_amount'], p['state']) == (nomor, 30, 86913000, 'no_invoice')
    assert (p['sales_order_id'], p['order_number']) == (pesanan.id, pesanan.order_number)
    date.fromisoformat(p['date'])

    def faktur(nomor, dp):
        inv = Invoice(invoice_number=nomor, invoice_type='sales', invoice_date=date.today(), status='sent',
                      customer_id=pesanan.customer_id, sales_order_id=pesanan.id, is_down_payment=dp,
                      total_amount=86913000, paid_amount=0)
        db.session.add(inv)
        db.session.commit()
        return inv
    faktur('INV-BIASA', False)      # an ordinary invoice does not settle a down payment proforma
    assert _daftar(client, auth_headers)[0]['state'] == 'no_invoice'
    dp = faktur('INV-DP-1', True)
    assert _daftar(client, auth_headers)[0]['state'] == 'invoiced'
    for dibayar, status in ((1000000, 'partly_paid'), (86913000, 'paid')):
        dp.paid_amount = dibayar
        db.session.commit()
        assert _daftar(client, auth_headers)[0]['state'] == status
    assert _daftar(client, auth_headers)[0]['invoice_numbers'] == ['INV-DP-1']
    dp.status = 'cancelled'
    db.session.commit()
    assert _daftar(client, auth_headers)[0]['state'] == 'no_invoice'
    pesanan.status = 'cancelled'
    db.session.commit()
    assert _daftar(client, auth_headers)[0]['state'] == 'order_cancelled'


def test_nominal_di_daftar_disaring_tanpa_izin_harga(client, auth_headers, pesanan):
    from utils.sembunyi_harga import saring
    _cetak(client, auth_headers, pesanan, percent=30)
    assert 'billed_amount' not in saring(_daftar(client, auth_headers))[0]
