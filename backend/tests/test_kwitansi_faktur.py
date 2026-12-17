"""Kwitansi penagihan dari invoice DP dan faktur penjualan (contoh Sales, 2026-12-16)."""
from tests.test_invoice_dp_penjualan import _dp, _faktur, siap, so  # noqa: F401


def _cetak(client, h, invoice_id):
    from models.document_management import Document
    r = client.post(f'/api/documents/generate-kwitansi-from-invoice/{invoice_id}', headers=h)
    return r, Document.query.order_by(Document.id.desc()).first()


def _terakhir():
    from models.finance import Invoice
    return Invoice.query.order_by(Invoice.id.desc()).first()


def test_kwitansi_dp_lalu_faktur_yang_memotongnya(client, auth_headers, siap, so):
    from models.finance import AccountingEntry
    assert client.put('/api/finance/account-preferences/sales-settings', headers=auth_headers,
                      json={'rekening_kwitansi': 'NAMA PERUSAHAAN\nA/C. 000-1111-222'}).status_code == 200
    r = _dp(client, auth_headers, sales_order_id=so.id, customer_id=siap['c'].id, percentage=50, amount=130500000, tax_rate=11)
    assert r.status_code == 201, r.get_json()
    dp = _terakhir()
    jurnal = AccountingEntry.query.count()
    r, dok = _cetak(client, auth_headers, dp.id)
    assert r.status_code == 201, r.get_json()
    for teks in ('KWITANSI', 'PT Uji Uang Muka', dp.invoice_number, 'Rp 130.500.000,00', 'Rp 14.355.000,00', 'HYGIENE DP',
                 '# Seratus Empat Puluh Empat Juta Delapan Ratus Lima Puluh Lima Ribu Rupiah #', 'A/C. 000-1111-222'):
        assert teks in dok.html_content, teks
    assert AccountingEntry.query.count() == jurnal      # mencetak bukan mencatat uang masuk

    r = _faktur(client, auth_headers, siap, so, dp=[{'dp_invoice_id': dp.id, 'amount': 130500000}])
    assert r.status_code == 201, r.get_json()
    baris = _cetak(client, auth_headers, _terakhir().id)[1].document_data['rows'][0]
    assert baris['subtotal'] == 'Rp 261.000.000,00' and baris['dpp'] == 'Rp 130.500.000,00'


def test_valas_tanpa_rekening_rupiah_dan_batal_ditolak(client, auth_headers, db_session, siap):
    from models.finance import SalesAccountSettings
    SalesAccountSettings.query.first().rekening_kwitansi = 'A/C. 000'
    r = _faktur(client, auth_headers, siap, qty=10, harga=12.5, currency='USD', exchange_rate=16000)
    assert r.status_code == 201, r.get_json()
    inv = _terakhir()
    data = _cetak(client, auth_headers, inv.id)[1].document_data
    assert data['total_text'].startswith('USD ') and data['rekening'] == '' and data['rekening_label'] == ''
    inv.status = 'cancelled'
    db_session.commit()
    assert _cetak(client, auth_headers, inv.id)[0].status_code == 400
    assert _cetak(client, auth_headers, 999999)[0].status_code == 400
