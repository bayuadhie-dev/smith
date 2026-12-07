"""Masukan Giwa (GMS) 2026-12-02: daftar dan ekspor harus memuat pemasok + catatan.

"trus sama ini tambahin munculin dari catatan pinggir pemasok ya mas" (daftar
Penerimaan Barang), "sama yg ini ya" (daftar Faktur Pembelian), dan "untuk
ekspor data, munculin jg pemasok dan pelanggan termasuk catatan ya mas".

Catatan dulu hanya terbaca kalau dokumennya dibuka satu per satu, dan berkas
ekspor faktur pembelian tidak memuat pemasok sama sekali - pembacanya harus
menebak dari nomor PO.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def pemasok(db_session):
    from models.purchasing import Supplier

    s = Supplier(code='SUP-GIWA', company_name='Pemasok Uji Giwa', is_active=True)
    db_session.add(s)
    db_session.commit()
    return s


def test_daftar_penerimaan_memuat_catatan_dan_kode_pemasok(client, auth_headers, db_session,
                                                           pemasok):
    from models.purchasing import GoodsReceivedNote

    db_session.add(GoodsReceivedNote(grn_number='BPB-UJI-1', supplier_id=pemasok.id,
                                     receipt_date=date.today(), status='completed',
                                     notes='Barang basah di sudut kardus'))
    db.session.commit()

    r = client.get('/api/purchasing/grn', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    baris = next(x for x in r.get_json()['grns'] if x['grn_number'] == 'BPB-UJI-1')

    assert baris['notes'] == 'Barang basah di sudut kardus'
    assert baris['supplier_name'] == 'Pemasok Uji Giwa'
    assert baris['supplier_code'] == 'SUP-GIWA'


def test_daftar_faktur_pembelian_memuat_catatan_dan_kode_pemasok(client, auth_headers,
                                                                 db_session, pemasok):
    from models.finance import Invoice

    db_session.add(Invoice(invoice_number='PI-UJI-1', invoice_type='purchase',
                           invoice_date=date.today(), supplier_id=pemasok.id, status='draft',
                           total_amount=1000, notes='Lampiran menyusul'))
    db.session.commit()

    r = client.get('/api/purchasing/purchase-invoices', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    data = r.get_json()
    daftar = data['invoices'] if isinstance(data, dict) else data
    baris = next(x for x in daftar if x['invoice_number'] == 'PI-UJI-1')

    assert baris['notes'] == 'Lampiran menyusul'
    assert baris['supplier_code'] == 'SUP-GIWA'


def test_ekspor_faktur_pembelian_memuat_kolom_pemasok(db_session, pemasok, test_user):
    """Dulu pemasok sama sekali tidak ada di berkas ekspornya."""
    from imports.exports import EXPORTERS
    from imports.invoices import PurchaseInvoiceImport
    from models.finance import Invoice, InvoiceItem
    from models.product import Material
    from models.purchasing import PurchaseOrder

    bahan = Material(code='RM-GIWA', name='Bahan Uji Giwa', material_type='raw_materials',
                     category='fiber', primary_uom='KG', is_active=True)
    db_session.add(bahan)
    db_session.commit()
    po = PurchaseOrder(po_number='PO-GIWA-1', supplier_id=pemasok.id, order_date=date.today(),
                       status='approved', total_amount=0)
    db_session.add(po)
    db_session.commit()
    inv = Invoice(invoice_number='PI-GIWA-2', invoice_type='purchase', invoice_date=date.today(),
                  supplier_id=pemasok.id, purchase_order_id=po.id, status='draft',
                  total_amount=1000, notes='Catatan faktur')
    db_session.add(inv)
    db_session.commit()
    db_session.add(InvoiceItem(invoice_id=inv.id, line_number=1, material_id=bahan.id,
                               description='Bahan Uji Giwa', quantity=2, uom='KG',
                               unit_price=500, total_amount=1000))
    db.session.commit()

    fungsi, _ = EXPORTERS['purchase_invoice']
    baris = [b for b in fungsi(None, None) if b[0] == 'PI-GIWA-2']

    assert baris, 'fakturnya tidak ikut terekspor'
    kolom = [c.label for c in PurchaseInvoiceImport.columns]
    assert 'Pemasok' in kolom
    assert baris[0][kolom.index('Pemasok')] == 'SUP-GIWA'
    assert baris[0][kolom.index('Keterangan')] == 'Catatan faktur'
    # Jumlah nilai harus sama dengan jumlah kolomnya, kalau tidak berkasnya
    # melenceng satu kolom dan seluruh isinya salah tempat.
    assert len(baris[0]) == len(kolom)


def test_impor_menolak_pemasok_yang_tidak_cocok_dengan_po(db_session, pemasok):
    """Kolom pemasok tidak menentukan apa pun, tapi kalau diisi salah harus
    ditolak - salah tempel baris antar faktur paling sulit ketahuan sesudahnya."""
    from imports.invoices import PurchaseInvoiceImport
    from models.purchasing import PurchaseOrder, Supplier

    lain = Supplier(code='SUP-LAIN', company_name='Pemasok Lain', is_active=True)
    db_session.add(lain)
    db_session.commit()
    po = PurchaseOrder(po_number='PO-GIWA-2', supplier_id=pemasok.id, order_date=date.today(),
                       status='approved', total_amount=0)
    db_session.add(po)
    db.session.commit()

    kind = PurchaseInvoiceImport()
    rows = [(2, {'no_faktur': 'X-1', 'tanggal': date.today().isoformat(), 'no_po': 'PO-GIWA-2',
                 'pemasok': 'SUP-LAIN', 'kode_barang': 'RM-GIWA', 'qty': 1})]
    with pytest.raises(ValueError, match='tidak cocok dengan pemasok PO'):
        kind.build('X-1', rows)


# ── Tujuh tambahan ekspor pembelian (Giwa, 2026-12-07) ───────────────────────

def test_ekspor_pembelian_memuat_tujuh_tambahan(db_session, pemasok, test_user):
    """1 No. Faktur Internal, 2 Nomor GRN, 3 Nama Pemasok, 4 Nama Barang,
    5 Nilai Sebelum Pajak, 6 Nilai Setelah Pajak, 7 kode untuk baris biaya."""
    from imports.exports import EXPORTERS
    from imports.invoices import PurchaseInvoiceImport
    from models.finance import Account, Invoice, InvoiceItem
    from models.product import Material
    from models.purchasing import GoodsReceivedNote, PurchaseOrder

    bahan = Material(code='RM-G7', name='Rayon Tujuh', material_type='raw_materials',
                     category='fiber', primary_uom='KG', is_active=True)
    biaya = Account.query.filter_by(account_code='620107-U').first() or Account(
        account_code='620107-U', account_name='Biaya ATK Uji', account_type='expense',
        normal_balance='debit')
    db_session.add_all([bahan, biaya])
    db_session.commit()
    po = PurchaseOrder(po_number='PO-G7', supplier_id=pemasok.id, order_date=date.today(),
                       status='approved', total_amount=0)
    db_session.add(po)
    db_session.commit()
    db_session.add(GoodsReceivedNote(grn_number='BPB-G7', supplier_id=pemasok.id, po_id=po.id,
                                     receipt_date=date.today(), status='completed'))
    inv = Invoice(invoice_number='PI/26/12/777', invoice_type='purchase',
                  invoice_date=date.today(), supplier_id=pemasok.id, purchase_order_id=po.id,
                  status='draft', total_amount=1110)
    db_session.add(inv)
    db_session.commit()
    db_session.add_all([
        InvoiceItem(invoice_id=inv.id, line_number=1, material_id=bahan.id,
                    description='beli rayon', quantity=2, uom='KG', unit_price=500,
                    tax_amount=110, total_amount=1110),
        # Baris BIAYA: tidak menunjuk barang - kode barangnya dulu kosong.
        InvoiceItem(invoice_id=inv.id, line_number=2, account_id=biaya.id,
                    description='Fotokopi berkas', quantity=1, uom='LS', unit_price=50000,
                    tax_amount=0, total_amount=50000),
    ])
    db.session.commit()

    kolom = [c.label for c in PurchaseInvoiceImport.columns]
    fungsi, _ = EXPORTERS['purchase_invoice']
    baris = [b for b in fungsi(None, None) if b[kolom.index('No. PO')] == 'PO-G7']
    assert len(baris) == 2, 'kedua baris faktur harus ikut terekspor'

    def kol(b, label):
        return b[kolom.index(label)]

    for b in baris:
        assert len(b) == len(kolom), 'jumlah nilai harus sama dengan jumlah kolom'
        assert kol(b, 'No. Faktur Internal (PI)') == 'PI/26/12/777'
        assert kol(b, 'Nomor GRN') == 'BPB-G7'
        assert kol(b, 'Nama Pemasok') == 'Pemasok Uji Giwa'

    bahan_row = next(b for b in baris if kol(b, 'Nama Barang') == 'Rayon Tujuh')
    assert kol(bahan_row, 'Kode Barang') == 'RM-G7'
    assert kol(bahan_row, 'Nilai Sebelum Pajak') == 1000.0     # 1110 - 110
    assert kol(bahan_row, 'Nilai Setelah Pajak') == 1110.0

    # Baris biaya: kode barang jatuh ke KODE AKUN, tidak lagi kosong.
    biaya_row = next(b for b in baris if kol(b, 'Nama Barang') == 'Fotokopi berkas')
    assert kol(biaya_row, 'Kode Barang') == '620107-U'
    assert kol(biaya_row, 'Nilai Setelah Pajak') == 50000.0


def test_kolom_informasi_diabaikan_saat_impor(db_session, pemasok):
    """Enam kolom tambahan itu informasi saja - mengisinya tidak boleh membuat
    impor gagal, karena berkas hasil ekspor memang berisi semuanya."""
    from imports.invoices import PurchaseInvoiceImport

    wajib = [c.field for c in PurchaseInvoiceImport.columns if c.required]
    tambahan = {'no_faktur_internal', 'no_grn', 'nama_pemasok', 'nama_barang',
                'nilai_sebelum_pajak', 'nilai_setelah_pajak'}
    assert not (tambahan & set(wajib)), 'kolom informasi tidak boleh wajib'
