"""Invoice uang muka (DP) penjualan - keputusan Finance 2026-12-15."""
from datetime import date

import pytest

from models import db

HARI = date.today().isoformat()


@pytest.fixture
def siap(db_session):
    from models.finance import Account, SalesAccountSettings, TaxAccountSettings
    from models.sales import Customer
    from tests.test_void_gl import _setup_accounts
    _setup_accounts(db_session)

    def akun(kode, nama, jenis, normal, **lain):
        a = Account(account_code=kode, account_name=nama, account_type=jenis, normal_balance=normal,
                    is_active=True, is_header=False, **lain)
        db_session.add(a)
        db_session.flush()
        return a
    um = {c: akun(f'UM-{c}', f'Uang Muka Penjualan {c}', 'liability', 'credit') for c in ('IDR', 'USD', 'CNY')}
    ppn = akun('PPNK-T', 'PPN Keluaran', 'liability', 'credit')
    for m in (SalesAccountSettings, TaxAccountSettings):
        m.query.delete()
    db_session.add(SalesAccountSettings(akun_uang_muka_pelanggan_id=um['IDR'].id,
                                        akun_uang_muka_pelanggan_usd_id=um['USD'].id,
                                        akun_uang_muka_pelanggan_cny_id=um['CNY'].id))
    db_session.add(TaxAccountSettings(akun_ppn_keluaran_id=ppn.id))
    c = Customer(code='CUST-DP', company_name='PT Uji Uang Muka', credit_limit=10**12)
    lain = Customer(code='CUST-DP2', company_name='PT Lain', credit_limit=10**12)
    bank_usd = akun('BANK-USD', 'Bank USD', 'asset', 'debit', is_cash_bank=True, currency='USD')
    db_session.add_all([c, lain])
    db_session.commit()
    return {'um': um, 'ppn': ppn, 'c': c, 'lain': lain, 'bank_usd': bank_usd}


@pytest.fixture
def so(db_session, siap):
    from models.product import Product
    from models.sales import SalesOrder, SalesOrderItem
    p = Product(code='FG-DP', name='HYGIENE DP', material_type='finished_goods', primary_uom='PCS',
                is_active=True, ppn_code='Y')
    db_session.add(p)
    db_session.flush()
    o = SalesOrder(order_number='SO-DP-1', customer_id=siap['c'].id, order_date=date.today(),
                   status='in_production', subtotal=261000000, total_amount=289710000)
    db_session.add(o)
    db_session.flush()
    db_session.add(SalesOrderItem(order_id=o.id, line_number=1, product_id=p.id, quantity=900000, uom='PCS',
                                  unit_price=290, tax_percent=11, tax_amount=28710000, total_price=289710000))
    db_session.commit()
    return o


def _dp(client, h, **isi):
    return client.post('/api/finance/down-payment-invoices', headers=h, json={'invoice_date': HARI, **isi})


def _faktur(client, h, siap, so=None, dp=None, harga=290, qty=900000, **lain):
    isi = {'invoice_type': 'sales', 'customer_id': siap['c'].id, 'invoice_date': HARI,
           'items': [{'description': 'Hygiene', 'quantity': qty, 'unit_price': harga, 'batch_number': 'B1',
                      **({'product_id': so.items[0].product_id} if so else {})}], **lain}
    if so:
        isi['sales_order_id'] = so.id
    if dp is not None:
        isi['down_payments'] = dp
    return client.post('/api/finance/invoices', headers=h, json=isi)


def _jurnal(inv_id, ref='sales_invoice'):
    from models.finance import AccountingEntry
    b = AccountingEntry.query.filter_by(reference_type=ref, reference_id=inv_id).all()
    assert abs(sum(float(e.debit_amount or 0) - float(e.credit_amount or 0) for e in b)) < 0.005, 'jurnal tidak seimbang'
    hasil = {}
    for e in b:
        hasil[e.account_id] = round(hasil.get(e.account_id, 0) + float(e.debit_amount or 0) - float(e.credit_amount or 0), 2)
    return hasil


def _inv(i):
    from models.finance import Invoice
    db.session.expire_all()
    return db.session.get(Invoice, i)


def test_dp_30_persen_lalu_pelunasan(client, auth_headers, siap, so):
    r = _dp(client, auth_headers, sales_order_id=so.id, percent=30)
    assert r.status_code == 201, r.get_json()
    dp = _inv(r.get_json()['invoice_id'])
    assert (float(dp.subtotal), float(dp.tax_amount), float(dp.total_amount)) == (78300000, 8613000, 86913000)
    assert dp.status == 'sent' and float(dp.balance_due) == 86913000
    j = _jurnal(dp.id)
    assert j[siap['um']['IDR'].id] == -78300000 and j[siap['ppn'].id] == -8613000

    d = client.get(f"/api/finance/down-payment-invoices/available?customer_id={siap['c'].id}",
                   headers=auth_headers).get_json()['down_payments']
    assert [(x['id'], x['remaining'], x['sales_order_number']) for x in d] == [(dp.id, 78300000, 'SO-DP-1')]

    r = _faktur(client, auth_headers, siap, so, [{'dp_invoice_id': dp.id, 'amount': 78300000}])
    assert r.status_code == 201, r.get_json()
    f = _inv(r.get_json()['invoice_id'])
    assert (float(f.subtotal), float(f.down_payment_amount), float(f.tax_amount), float(f.total_amount)) == (
        261000000, 78300000, 20097000, 202797000)
    assert float(f.balance_due) == 202797000
    j = _jurnal(f.id)
    assert j[siap['um']['IDR'].id] == 78300000 and j[siap['ppn'].id] == -20097000
    assert min(j.values()) == -261000000
    # DP + pelunasan = nilai SO, dan uang mukanya habis.
    assert float(dp.total_amount) + float(f.total_amount) == float(so.total_amount)
    assert client.get(f"/api/finance/down-payment-invoices/available?customer_id={siap['c'].id}",
                      headers=auth_headers).get_json()['down_payments'] == []


def test_uang_muka_tidak_terpotong_kalau_tidak_dipilih(client, auth_headers, siap, so):
    _dp(client, auth_headers, sales_order_id=so.id, percent=30)
    f = _inv(_faktur(client, auth_headers, siap, so).get_json()['invoice_id'])
    assert float(f.total_amount) == 289710000 and float(f.down_payment_amount) == 0


def test_dipakai_sebagian_dan_sisa_ppn_habis_tanpa_selisih(client, auth_headers, siap):
    dp = _dp(client, auth_headers, customer_id=siap['c'].id, amount=1000.01, tax_rate=11).get_json()['invoice_id']
    for n in (333.33, 333.33, 333.35):
        r = _faktur(client, auth_headers, siap, None, [{'dp_invoice_id': dp, 'amount': n}], harga=5000, qty=1, tax_rate=11)
        assert r.status_code == 201, r.get_json()
    from utils.uang_muka_penjualan import sisa
    assert sisa(_inv(dp)) == (0, 0)


@pytest.mark.parametrize('jumlah,pesan', [(78300001, 'tersisa'), (0, 'lebih dari 0'), (-5, 'lebih dari 0')])
def test_jumlah_tidak_wajar_ditolak(client, auth_headers, siap, so, jumlah, pesan):
    dp = _dp(client, auth_headers, sales_order_id=so.id, percent=30).get_json()['invoice_id']
    r = _faktur(client, auth_headers, siap, so, [{'dp_invoice_id': dp, 'amount': jumlah}])
    assert r.status_code == 400 and pesan in r.get_json()['error']


def test_milik_pelanggan_lain_atau_beda_mata_uang_ditolak(client, auth_headers, siap):
    lain = _dp(client, auth_headers, customer_id=siap['lain'].id, amount=1000).get_json()['invoice_id']
    usd = _dp(client, auth_headers, customer_id=siap['c'].id, amount=100, currency='USD',
              exchange_rate=16000).get_json()['invoice_id']
    for dp, pesan in ((lain, 'pelanggan lain'), (usd, 'bermata uang USD')):
        r = _faktur(client, auth_headers, siap, None, [{'dp_invoice_id': dp, 'amount': 50}])
        assert r.status_code == 400 and pesan in r.get_json()['error']


def test_total_dp_tidak_boleh_melebihi_so(client, auth_headers, siap, so):
    assert _dp(client, auth_headers, sales_order_id=so.id, percent=60).status_code == 201
    r = _dp(client, auth_headers, sales_order_id=so.id, percent=50)
    assert r.status_code == 400 and 'melebihi' in r.get_json()['error']


def test_batal_dp_ditolak_selama_dipakai_lalu_boleh(client, auth_headers, siap, so):
    from utils.uang_muka_penjualan import sisa
    dp = _dp(client, auth_headers, sales_order_id=so.id, percent=30).get_json()['invoice_id']
    f = _faktur(client, auth_headers, siap, so, [{'dp_invoice_id': dp, 'amount': 78300000}]).get_json()['invoice_id']
    r = client.post(f'/api/finance/invoices/{dp}/void', headers=auth_headers, json={'reason': 'x'})
    assert r.status_code == 400 and 'sudah dipotongkan' in r.get_json()['error']
    r = client.post(f'/api/finance/invoices/{f}/void', headers=auth_headers, json={'reason': 'x'})
    assert r.status_code == 200, r.get_json()
    assert sisa(_inv(dp)) == (78300000, 8613000)
    r = client.post(f'/api/finance/invoices/{dp}/void', headers=auth_headers, json={'reason': 'x'})
    assert r.status_code == 200, r.get_json()


def test_ubah_faktur_membawa_uang_muka_dan_dp_tidak_bisa_diubah(client, auth_headers, siap, so):
    dp = _dp(client, auth_headers, sales_order_id=so.id, percent=30).get_json()['invoice_id']
    f = _faktur(client, auth_headers, siap, so, [{'dp_invoice_id': dp, 'amount': 78300000}]).get_json()['invoice_id']
    r = _faktur(client, auth_headers, siap, so, replace_invoice_id=f)
    assert r.status_code == 201, r.get_json()
    assert float(_inv(r.get_json()['invoice_id']).down_payment_amount) == 78300000
    r = _faktur(client, auth_headers, siap, so, replace_invoice_id=dp)
    assert r.status_code == 400 and 'layar Invoice DP' in r.get_json()['error']


def test_usd_akun_kurs_dan_pelunasan(client, auth_headers, siap):
    """DP kurs 16.000, faktur kurs 16.500, uang masuk di kurs 16.600."""
    r = _dp(client, auth_headers, customer_id=siap['c'].id, amount=300, currency='USD', exchange_rate=16000, tax_rate=0)
    assert r.status_code == 201, r.get_json()
    dp = r.get_json()['invoice_id']
    assert _jurnal(dp)[siap['um']['USD'].id] == -4800000
    r = _faktur(client, auth_headers, siap, None, [{'dp_invoice_id': dp, 'amount': 300}], harga=1000, qty=1,
                currency='USD', exchange_rate=16500)
    assert r.status_code == 201, r.get_json()
    f = _inv(r.get_json()['invoice_id'])
    assert (f.currency, float(f.total_amount)) == ('USD', 700)
    j = _jurnal(f.id)
    assert j[siap['um']['USD'].id] == 4800000                    # akun uang muka kembali nol
    assert max(v for v in j.values() if v != 4800000) == 11550000     # piutang 700 x 16.500
    assert min(j.values()) == -16350000                          # 300 x 16.000 + 700 x 16.500

    r = client.post('/api/finance/payments', headers=auth_headers, json={
        'payment_date': HARI, 'payment_method': 'bank_transfer', 'bank_account_id': siap['bank_usd'].id,
        'customer_id': siap['c'].id, 'allocations': [{'invoice_id': f.id, 'amount': 700}], 'amount_idr': 11620000})
    assert r.status_code == 201, r.get_json()
    j = _jurnal(r.get_json()['payment_id'], 'payment')
    assert j[siap['bank_usd'].id] == 11620000
    assert sorted(j.values()) == [-11550000, -70000, 11620000]   # piutang lunas, laba kurs 70.000


def test_laporan_penjualan_dan_ppn(client, auth_headers, siap, so):
    dp = _dp(client, auth_headers, sales_order_id=so.id, percent=30).get_json()['invoice_id']
    _faktur(client, auth_headers, siap, so, [{'dp_invoice_id': dp, 'amount': 78300000}])
    r = client.get(f'/api/finance/reports/sales-report?date_from={HARI}&date_to={HARI}', headers=auth_headers).get_json()
    assert len(r['rows']) == 1 and r['totals']['penjualan'] == 261000000
    from routes.finance import _invoice_vat_rows
    v = _invoice_vat_rows(HARI[:7])
    assert sorted(x['base_amount'] for x in v) == [78300000, 182700000]
    assert sum(x['tax_amount'] for x in v) == 28710000
    assert {x['tax_rate'] for x in v} == {11}


def test_cetakan(client, auth_headers, siap, so):
    from utils.document_generator import generate_invoice_document
    from models.user import User
    uid = User.query.first().id
    dp = _inv(_dp(client, auth_headers, sales_order_id=so.id, percent=30).get_json()['invoice_id'])
    d = generate_invoice_document(dp.id, uid)
    assert 'INVOICE UANG MUKA (DP)' in d.html_content and 'Uang muka 30%' in d.html_content
    assert 'HYGIENE DP' in d.html_content
    f = _faktur(client, auth_headers, siap, so, [{'dp_invoice_id': dp.id, 'amount': 78300000}]).get_json()['invoice_id']
    d = generate_invoice_document(f, uid)
    for x in ('Rp 78.300.000', 'Rp 20.097.000', 'Rp 202.797.000', dp.invoice_number):
        assert x in d.html_content
    usd = _dp(client, auth_headers, customer_id=siap['c'].id, amount=300.5, currency='USD', exchange_rate=16000,
              tax_rate=0).get_json()['invoice_id']
    h = generate_invoice_document(usd, uid).html_content
    assert 'USD 300,50' in h and 'Rp ' not in h and 'dolar Amerika Serikat' in h


def test_akun_belum_diatur_pesannya_jelas(client, auth_headers, siap):
    from models.finance import SalesAccountSettings
    SalesAccountSettings.query.update({'akun_uang_muka_pelanggan_cny_id': None})
    db.session.commit()
    r = _dp(client, auth_headers, customer_id=siap['c'].id, amount=10, currency='CNY', exchange_rate=2200)
    assert r.status_code == 400 and 'Uang Muka Pelanggan CNY belum diatur' in r.get_json()['error']


def test_ubah_faktur_menghitung_ppn_per_baris(client, auth_headers, siap, so):
    """Layar Ubah mengirim tax_amount per baris, tanpa tax_rate dan tanpa uang muka."""
    dp = _dp(client, auth_headers, sales_order_id=so.id, percent=30).get_json()['invoice_id']
    f = _faktur(client, auth_headers, siap, so, [{'dp_invoice_id': dp, 'amount': 78300000}]).get_json()['invoice_id']
    r = client.post('/api/finance/invoices', headers=auth_headers, json={
        'invoice_type': 'sales', 'customer_id': siap['c'].id, 'sales_order_id': so.id, 'invoice_date': HARI,
        'due_date': '', 'currency': 'IDR', 'replace_invoice_id': f,
        'items': [{'product_id': so.items[0].product_id, 'description': 'Hygiene', 'quantity': 900000,
                   'unit_price': 300, 'discount_percent': 0, 'tax_percent': 11, 'tax_amount': 29700000}]})
    assert r.status_code == 201, r.get_json()
    b = _inv(r.get_json()['invoice_id'])
    assert float(b.tax_amount) == 29700000 - 8613000
    assert float(b.total_amount) == 270000000 - 78300000 + 21087000


def test_keterangan_terisi_nama_barang_dan_nomor_po(client, auth_headers, db_session, siap, so):
    from models.sales import SalesOrderCustomerPO
    db_session.add_all([SalesOrderCustomerPO(order_id=so.id, po_number=n) for n in ('PO-B', 'PO-A')])
    db_session.commit()
    dp = _inv(_dp(client, auth_headers, sales_order_id=so.id, percent=30).get_json()['invoice_id'])
    assert dp.items[0].description == 'Uang muka 30%\nHYGIENE DP\nNo. PO: PO-A, PO-B'
    sendiri = _inv(_dp(client, auth_headers, sales_order_id=so.id, percent=10,
                       description='DP tahap dua').get_json()['invoice_id'])
    assert sendiri.items[0].description == 'DP tahap dua'


def test_ubah_invoice_dp(client, auth_headers, db_session, siap, so):
    from models.finance import AccountingEntry, Invoice
    r = _dp(client, auth_headers, sales_order_id=so.id, percent=60).get_json()
    d = client.get(f"/api/finance/invoices/{r['invoice_id']}", headers=auth_headers).get_json()['invoice']
    assert d['down_payment_percent'] == 60 and d['down_payment_description'] == ''

    # 60% -> 70%: nilai lamanya tidak ikut dihitung sebagai DP yang sudah terbit.
    u = _dp(client, auth_headers, sales_order_id=so.id, percent=70, payment_terms='net_7', due_date='2026-12-30',
            replace_invoice_id=r['invoice_id'])
    assert u.status_code == 201, u.get_json()
    assert u.get_json()['invoice_number'] == r['invoice_number']
    baru = _inv(u.get_json()['invoice_id'])
    assert float(baru.subtotal) == 182700000 and baru.payment_terms == 'net_7'
    assert baru.due_date.isoformat()[:10] == '2026-12-30'
    assert Invoice.query.filter_by(is_down_payment=True).count() == 1
    # Buku besar hanya memuat nilai yang baru.
    e = AccountingEntry.query.filter_by(account_id=siap['um']['IDR'].id, status='posted').all()
    assert sum(float(x.credit_amount or 0) - float(x.debit_amount or 0) for x in e) == 182700000


def test_ubah_dp_ditolak_kalau_dibayar_atau_dipakai(client, auth_headers, db_session, siap, so):
    dp = _dp(client, auth_headers, sales_order_id=so.id, percent=30).get_json()['invoice_id']
    f = _faktur(client, auth_headers, siap, so, [{'dp_invoice_id': dp, 'amount': 78300000}]).get_json()['invoice_id']
    r = _dp(client, auth_headers, sales_order_id=so.id, percent=20, replace_invoice_id=dp)
    assert r.status_code == 400 and 'sudah dipotongkan' in r.get_json()['error']
    assert float(_inv(dp).subtotal) == 78300000 and _inv(dp).status == 'sent'
    r = _dp(client, auth_headers, sales_order_id=so.id, percent=20, replace_invoice_id=f)
    assert r.status_code == 404

    lain = _dp(client, auth_headers, customer_id=siap['lain'].id, amount=1000).get_json()['invoice_id']
    _inv(lain).paid_amount = 500
    db.session.commit()
    r = _dp(client, auth_headers, customer_id=siap['lain'].id, amount=900, replace_invoice_id=lain)
    assert r.status_code == 400 and 'sudah dibayar' in r.get_json()['error']


def test_ubah_yang_gagal_tidak_merusak_yang_lama(client, auth_headers, siap, so):
    r = _dp(client, auth_headers, sales_order_id=so.id, percent=30).get_json()
    assert _dp(client, auth_headers, sales_order_id=so.id, percent=150,
               replace_invoice_id=r['invoice_id']).status_code == 400
    lama = _inv(r['invoice_id'])
    assert lama.invoice_number == r['invoice_number'] and lama.status == 'sent'


def test_riwayat_menyebut_yang_berubah_dan_cetakan_tetap_berbaris(client, auth_headers, siap, so):
    from models.settings_extended import AuditLog
    from models.user import User
    from utils.document_generator import generate_invoice_document
    dp = _dp(client, auth_headers, sales_order_id=so.id, percent=30).get_json()['invoice_id']
    baru = _dp(client, auth_headers, sales_order_id=so.id, percent=50, replace_invoice_id=dp).get_json()['invoice_id']
    log = AuditLog.query.filter_by(resource_type='invoices', resource_id=str(baru), action='update').all()
    assert any('"subtotal": 130500000' in (x.new_values or '') and '"subtotal": 78300000' in x.old_values for x in log)
    assert not any('-V1' in (x.new_values or '') for x in log)
    h = generate_invoice_document(baru, User.query.first().id).html_content
    assert 'Uang muka 50%\nHYGIENE DP' in h and 'white-space:pre-line' in h


def test_tanpa_nomor_po_tidak_memakai_nomor_so(client, auth_headers, siap, so):
    dp = _inv(_dp(client, auth_headers, sales_order_id=so.id, percent=30).get_json()['invoice_id'])
    assert 'SO-DP-1' not in dp.items[0].description


def test_invoice_ditandatangani_yang_menyerahkan(client, auth_headers, siap, so):
    """Tagihan tidak kembali ke kita, jadi yang tanda tangan pihak penjual (Pak Giwa, 2026-12-15)."""
    from models.user import User
    from utils.document_generator import generate_invoice_document
    uid = User.query.first().id
    for i in (_dp(client, auth_headers, sales_order_id=so.id, percent=30), _faktur(client, auth_headers, siap, so)):
        h = generate_invoice_document(i.get_json()['invoice_id'], uid).html_content
        assert 'Diserahkan oleh,' in h and 'Diterima oleh' not in h


def test_cetakan_dp_hanya_nama_barang_dan_nominal(client, auth_headers, siap, so):
    """Qty, satuan, dan harga baru muncul di faktur penjualan (Yahyu & Pak Giwa, 2026-12-15)."""
    import re
    from models.user import User
    from utils.document_generator import generate_invoice_document
    uid = User.query.first().id

    def kepala(r):
        h = generate_invoice_document(r.get_json()['invoice_id'], uid).html_content
        return re.findall(r'<th [^>]*>([^<]*)</th>', h), h
    kolom, h = kepala(_dp(client, auth_headers, sales_order_id=so.id, percent=30))
    assert kolom == ['No.', 'Deskripsi', 'Jumlah'] and '78.300.000' in h
    kolom, _ = kepala(_faktur(client, auth_headers, siap, so))
    assert kolom == ['No.', 'Kode', 'Deskripsi', 'Isi/Krt', 'Karton', 'Qty', 'Satuan', 'Harga', 'Diskon', 'Jumlah']
