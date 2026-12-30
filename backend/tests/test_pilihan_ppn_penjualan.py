"""PPN choice on sales orders and invoices: added, included in the price, or none (Pipit, 2026-12-30)."""
import pytest

from models import db

HARGA, QTY = 100900, 450          # the case that was worked around by typing 90.900,91
TOTAL = 45405000


@pytest.fixture
def siap(client, auth_headers, db_session):
    from models.finance import Account, TaxAccountSettings
    from models.product import Product
    from models.sales import Customer
    from tests.test_void_gl import _setup_accounts
    from utils.finance_helpers import get_or_create_singleton
    _setup_accounts(db_session)
    atur = get_or_create_singleton(TaxAccountSettings, commit=False)
    if not atur.akun_ppn_keluaran_id:
        akun = Account(account_code='2-PPNK', account_name='PPN Keluaran', account_type='liability', normal_balance='credit', is_active=True)
        db_session.add(akun)
        db_session.flush()
        atur.akun_ppn_keluaran_id = akun.id
    c = Customer(code='CUST-PPN3', company_name='PT Uji Pilihan PPN', credit_limit=10**12)
    p = Product(code='FG-PPN3', name='WIPES PPN', material_type='finished_goods', primary_uom='PCS',
                is_active=True, ppn_code='Y')
    db_session.add_all([c, p])
    db_session.commit()

    class S:
        cust, prod, ppn_akun = c.id, p.id, atur.akun_ppn_keluaran_id

        @staticmethod
        def baris(**x):
            return {'product_id': p.id, 'description': 'WIPES PPN', 'quantity': QTY, 'unit_price': HARGA, 'uom': 'PCS', **x}

        @staticmethod
        def so(mode, **x):
            from models.sales import SalesOrder
            r = client.post('/api/sales/orders', headers=auth_headers, json={
                'customer_id': c.id, 'order_date': '2026-12-14', 'required_date': '2026-12-30',
                'tax_mode': mode, 'items': [S.baris(**x)]})
            assert r.status_code == 201, r.get_json()
            return SalesOrder.query.order_by(SalesOrder.id.desc()).first()

        @staticmethod
        def faktur(mode=None, baris=None, **x):
            from models.finance import Invoice
            r = client.post('/api/finance/invoices', headers=auth_headers, json={
                'invoice_type': 'sales', 'customer_id': c.id, 'invoice_date': '2026-12-14', 'due_date': '2026-12-30',
                **({'tax_mode': mode} if mode else {}), 'items': [S.baris(batch_number='B1', **(baris or {}))], **x})
            assert r.status_code == 201, r.get_json()
            return db_session.get(Invoice, r.get_json()['invoice_id'])
    return S


def _jurnal(inv):
    from models.finance import AccountingEntry
    return AccountingEntry.query.filter_by(reference_type='sales_invoice', reference_id=inv.id).all()


def _angka(d):
    return float(d.subtotal), float(d.tax_amount), float(d.total_amount)


def test_so_harga_termasuk_ppn_totalnya_tepat(client, auth_headers, siap):
    o = siap.so('include')
    assert _angka(o) == (40905405.41, 4499594.59, TOTAL)
    d = client.get(f'/api/sales/orders/{o.id}', headers=auth_headers).get_json()
    assert (d['tax_mode'], d['items'][0]['unit_price'], d['items'][0]['dpp']) == ('include', HARGA, 40905405.41)


def test_so_tanpa_ppn_mengalahkan_kode_di_master(siap):
    o = siap.so('none')
    assert _angka(o) == (TOTAL, 0, TOTAL)
    assert float(o.items[0].tax_percent) == 0


def test_so_tanpa_pilihan_tetap_seperti_dulu(siap):
    assert _angka(siap.so(None)) == (TOTAL, 4994550, 50399550)


def test_ubah_so_ke_termasuk_ppn_lalu_ongkir_ikut(client, auth_headers, siap):
    o = siap.so('exclude')
    r = client.put(f'/api/sales/orders/{o.id}', headers=auth_headers, json={
        'tax_mode': 'include', 'shipping_cost': 111000, 'shipping_ppn_code': 'Y', 'items': [siap.baris()]})
    assert r.status_code == 200, r.get_json()
    db.session.refresh(o)
    assert float(o.total_amount) == TOTAL + 111000
    assert float(o.shipping_tax_amount) == 11000


@pytest.mark.parametrize('mode,angka', [('include', (40905405.41, 4499594.59, TOTAL)), ('none', (TOTAL, 0, TOTAL)),
                                        ('exclude', (TOTAL, 4994550, 50399550))])
def test_faktur_dan_jurnalnya(siap, mode, angka):
    inv = siap.faktur(mode)
    assert _angka(inv) == angka
    j = _jurnal(inv)
    assert sum(float(e.debit_amount or 0) for e in j) == pytest.approx(angka[2])
    assert sum(float(e.credit_amount or 0) for e in j) == pytest.approx(angka[2])
    assert sum(float(e.credit_amount or 0) for e in j if e.account_id == siap.ppn_akun) == pytest.approx(angka[1])


def test_faktur_termasuk_ppn_dengan_diskon_tetap_seimbang(siap, db_session):
    from models.finance import Account
    from utils.account_config import ACCOUNT_CODES
    kode = ACCOUNT_CODES['sales_discounts']
    if not Account.query.filter_by(account_code=kode).first():
        db_session.add(Account(account_code=kode, account_name='Diskon Penjualan', account_type='revenue',
                               normal_balance='debit', is_active=True))
        db_session.commit()
    inv = siap.faktur('include', {'discount_percent': 10})
    assert float(inv.total_amount) == TOTAL * .9
    j = _jurnal(inv)
    assert sum(float(e.debit_amount or 0) for e in j) == pytest.approx(sum(float(e.credit_amount or 0) for e in j))
    assert sum(float(e.credit_amount or 0) for e in j if e.account_id == siap.ppn_akun) == pytest.approx(float(inv.tax_amount))


def test_faktur_mengikuti_pilihan_so_dan_tetap_saat_diubah(siap):
    o = siap.so('include')
    inv = siap.faktur(sales_order_id=o.id)
    assert inv.tax_mode == 'include' and float(inv.total_amount) == TOTAL
    ubah = siap.faktur(replace_invoice_id=inv.id, sales_order_id=o.id)
    assert ubah.tax_mode == 'include' and float(ubah.total_amount) == TOTAL


def test_ppn_nol_yang_diketik_tidak_diganti_tarif_master(siap):
    inv = siap.faktur('exclude', {'tax_percent': 0, 'tax_amount': 0})
    assert _angka(inv) == (TOTAL, 0, TOTAL)


def test_pilihan_tak_dikenal_ditolak(client, auth_headers, siap):
    r = client.post('/api/finance/invoices', headers=auth_headers, json={
        'invoice_type': 'sales', 'customer_id': siap.cust, 'invoice_date': '2026-12-14', 'tax_mode': 'xx',
        'items': [siap.baris(batch_number='B1')]})
    assert r.status_code == 400


def test_invoice_dp_mengikuti_so(siap):
    from utils.uang_muka_penjualan import rincian_so
    assert rincian_so(siap.so('none'))['tax_rate'] == 0
    d = rincian_so(siap.so('include'))
    assert (d['dpp'], round(d['tax_rate'], 2)) == (40905405.41, 11.0)


def _cetak(jenis, id_):
    from models.user import User
    from utils import document_generator as dg
    u = User.query.first().id
    return {'faktur': dg.generate_invoice_document, 'so': dg.generate_sales_order_document,
            'kwitansi': dg.generate_kwitansi_faktur_document}[jenis](id_, u)


def test_cetakan_tanpa_ppn_tidak_menyebut_ppn(siap):
    inv, o = siap.faktur('none', {'description': 'WIPES'}), siap.so('none')
    for dok in (_cetak('faktur', inv.id), _cetak('so', o.id), _cetak('kwitansi', inv.id)):
        assert '>PPN' not in dok.html_content, dok.document_type
        assert '45.405.000' in dok.html_content


def test_cetakan_termasuk_ppn(siap):
    f = _cetak('faktur', siap.faktur('include').id)
    assert 'PPN (termasuk)' in f.html_content and '>DPP' in f.html_content
    assert f.document_data['line_items'][0]['discount'] == 0
    s = _cetak('so', siap.so('include').id)
    assert 'PPN 11% (termasuk)' in s.html_content and 'Harga sudah termasuk PPN.' in s.html_content
    assert s.document_data['line_items'][0]['subtotal_text'] == 'Rp 45.405.000'
    assert s.document_data['total_text'] == 'Rp 45.405.000'


def test_baris_di_bawah_ppn_naik_menutup_celah(siap):
    from utils.default_templates import build_invoice
    from utils.template_render_engine import _tanpa_baris
    objek = build_invoice()[0]
    hasil = _tanpa_baris(objek, ['tax_amount'])

    def atas(kumpulan, path):
        return next(float(o['top']) for o in kumpulan if o.get('fieldPath') == path)
    assert len(objek) - len(hasil) == 4
    assert atas(hasil, 'total_amount') == pytest.approx(atas(objek, 'tax_amount'))
    assert atas(hasil, 'balance_due') == pytest.approx(atas(objek, 'balance_due') - 6.5)
    assert atas(hasil, 'terbilang') == atas(objek, 'terbilang')
    ttd = [(o['left'], o['top']) for o in objek if o.get('elementType') == 'line']
    assert ttd == [(o['left'], o['top']) for o in hasil if o.get('elementType') == 'line']


def test_laporan_diskon_tidak_menganggap_ppn_sebagai_diskon(client, auth_headers, siap):
    from utils.ppn_penjualan import bruto_baris_faktur
    inv = siap.faktur('include')
    assert bruto_baris_faktur(inv.items[0], inv) == float(inv.subtotal)


def test_laporan_pengiriman_menghitung_nilai_dari_so(client, auth_headers, db_session, siap):
    from datetime import date
    from models.shipping import ShippingItem, ShippingOrder
    from routes.shipping import _order_value
    o = siap.so('include')
    s = ShippingOrder(shipping_number='SHP-PPN3', sales_order_id=o.id, customer_id=siap.cust, shipping_date=date(2026, 12, 14), status='preparing')
    db_session.add(s)
    db_session.flush()
    db_session.add(ShippingItem(shipping_id=s.id, product_id=siap.prod, quantity=2, uom='PCS'))
    db_session.commit()
    assert _order_value(s) == 2 * HARGA


def test_ubah_faktur_tidak_meninggalkan_versi_batal(siap):
    from models.finance import AccountingEntry, Invoice
    from models.settings_extended import AuditLog
    inv = siap.faktur('exclude')
    nomor, lama_id = inv.invoice_number, inv.id
    baru = siap.faktur('include', replace_invoice_id=lama_id)
    baru = siap.faktur('none', replace_invoice_id=baru.id)
    semua = Invoice.query.filter(Invoice.invoice_number.like(f'{nomor}%')).all()
    assert [(i.id, i.invoice_number) for i in semua] == [(baru.id, nomor)]
    assert {e.reference_id for e in AccountingEntry.query.filter(
        AccountingEntry.reference_type.in_(['sales_invoice', 'void_sales_invoice']))} == {baru.id}
    ubahan = AuditLog.query.filter_by(resource_type='invoices', resource_id=str(baru.id), action='update').all()
    assert any('50399550' in (a.old_values or '') for a in ubahan)


def test_retur_dari_so_termasuk_ppn_hanya_membalik_dpp(client, auth_headers, db_session, siap):
    from models.finance import AccountingEntry
    from models.returns import CustomerReturn, ReturnDisposition, ReturnItem
    from routes.returns import _post_disposition_gl
    from models.finance import Account, GlobalAccountDefault
    akun = Account(account_code='4-RETUR', account_name='Retur Penjualan', account_type='revenue',
                   normal_balance='debit', is_active=True)
    db_session.add(akun)
    db_session.flush()
    db_session.add(GlobalAccountDefault(transaction_key='akun_retur_penjualan_id', account_id=akun.id))
    db_session.commit()
    o = siap.so('include')
    siap.faktur(sales_order_id=o.id)
    dibuat = client.post('/api/returns/', headers=auth_headers, json={
        'customer_id': siap.cust, 'sales_order_id': o.id, 'return_date': '2026-12-20', 'reason': 'defective', 'qc_required': False,
        'items': [{'product_id': siap.prod, 'quantity_returned': 10, 'unit_price': HARGA, 'condition_received': 'damaged'}]})
    assert dibuat.status_code in (200, 201), dibuat.get_json()
    ret = CustomerReturn.query.order_by(CustomerReturn.id.desc()).first()
    item = ReturnItem.query.filter_by(return_id=ret.id).first()
    d = ReturnDisposition(return_id=ret.id, return_item_id=item.id, quantity=10, disposition_type='waste', processed_by=1)
    db_session.add(d)
    db_session.flush()
    _post_disposition_gl(d, item, ret, 1)
    j = AccountingEntry.query.filter_by(reference_type='sales_return').all()
    assert sum(float(e.debit_amount or 0) for e in j) == pytest.approx(10 * HARGA)
    assert sum(float(e.debit_amount or 0) for e in j if e.account_id == siap.ppn_akun) == pytest.approx(99990.99, abs=.02)
