"""Ekspor Excel rincian penerimaan barang dan rincian pembelian.

Permintaan Finance 2026-12-01. Tombol Ekspor Excel yang lama hanya menyalin
baris yang tampil di layar - tingkat dokumen, tanpa barangnya. Yang dipakai
Finance justru rinciannya: per barang, lengkap dengan batch, sisa yang belum
datang, dan sisa yang belum difakturkan.

Dijaga di sini: barangnya benar-benar ikut, angkanya angka (bukan teks),
penyaring layar dihormati, dan penerimaan tanpa PO tidak menggagalkan berkas.
"""
import io
from datetime import date, datetime

import pytest

from models import db


@pytest.fixture
def pembelian(db_session, test_material):
    from models.purchasing import (GoodsReceivedNote, GRNItem, PurchaseOrder,
                                   PurchaseOrderItem, Supplier)
    from models.warehouse import WarehouseLocation, WarehouseZone

    sup = Supplier(code='SUP-EXP', company_name='PT Pemasok Ekspor', is_active=True)
    lain = Supplier(code='SUP-EXP2', company_name='PT Pemasok Lain', is_active=True)
    zona = WarehouseZone(code='Z-EXP', name='Gudang Ekspor Uji', material_type='raw_materials')
    db_session.add_all([sup, lain, zona])
    db_session.commit()
    lok = WarehouseLocation(zone_id=zona.id, location_code='EXP-01', rack='R1', level='L1',
                            position='P1', capacity=10000, capacity_uom='kg', is_active=True)
    db_session.add(lok)
    db_session.commit()

    po = PurchaseOrder(po_number='PO-EXP-001', supplier_id=sup.id, order_date=date(2026, 11, 10),
                       required_date=date(2026, 11, 20), status='partial', subtotal=10_000_000,
                       tax_amount=1_100_000, total_amount=11_100_000, currency='IDR', exchange_rate=1)
    db_session.add(po)
    db_session.commit()
    item = PurchaseOrderItem(po_id=po.id, line_number=1, material_id=test_material.id,
                             quantity=1000, uom='KG', unit_price=10_000, tax_amount=1_100_000,
                             total_price=10_000_000, quantity_received=400, quantity_invoiced=0)
    db_session.add(item)
    db_session.commit()

    grn = GoodsReceivedNote(grn_number='BPB-EXP-001', po_id=po.id, supplier_id=sup.id,
                            receipt_date=datetime(2026, 11, 15), delivery_note_number='SJ-900',
                            supplier_invoice_number='FP-123', status='approved')
    db_session.add(grn)
    db_session.commit()
    db_session.add(GRNItem(grn_id=grn.id, po_item_id=item.id, material_id=test_material.id,
                           quantity_ordered=1000, quantity_received=420, quantity_accepted=400,
                           quantity_rejected=20, uom='KG', batch_number='BAL-EXP-1',
                           expiry_date=date(2027, 11, 15), location_id=lok.id))
    db_session.commit()

    # Penerimaan tanpa PO (pemasok lain, bulan berikutnya) - harga kosong,
    # tidak boleh menggagalkan berkas.
    tanpa_po = GoodsReceivedNote(grn_number='BPB-EXP-002', supplier_id=lain.id,
                                 receipt_date=datetime(2026, 12, 1), status='pending')
    db_session.add(tanpa_po)
    db_session.commit()
    db_session.add(GRNItem(grn_id=tanpa_po.id, material_id=test_material.id, quantity_ordered=0,
                           quantity_received=50, quantity_accepted=50, uom='KG'))
    db_session.commit()
    return po, grn, tanpa_po, sup


def _buka(resp):
    from openpyxl import load_workbook
    assert resp.status_code == 200, resp.get_data()[:300]
    assert 'spreadsheetml' in resp.headers['Content-Type']
    return load_workbook(io.BytesIO(resp.data))


def _sebagai_dict(ws):
    kepala = [c.value for c in ws[1]]
    return [dict(zip(kepala, [c.value for c in baris])) for baris in ws.iter_rows(min_row=2)]


def test_penerimaan_memuat_barangnya_bukan_cuma_dokumennya(client, auth_headers, pembelian):
    wb = _buka(client.get('/api/purchasing/export/penerimaan-excel', headers=auth_headers))

    assert wb.sheetnames == ['Rincian Penerimaan', 'Rekap per Penerimaan', 'Info']
    baris = _sebagai_dict(wb['Rincian Penerimaan'])
    satu = next(b for b in baris if b['No. Penerimaan'] == 'BPB-EXP-001')
    assert satu['No. PO'] == 'PO-EXP-001'
    assert satu['Pemasok'] == 'PT Pemasok Ekspor'
    assert satu['No. Surat Jalan'] == 'SJ-900' and satu['No. Faktur Pemasok'] == 'FP-123'
    assert satu['Qty Datang'] == 420 and satu['Qty Diterima'] == 400 and satu['Qty Ditolak'] == 20
    assert satu['No. Batch'] == 'BAL-EXP-1'
    assert 'Gudang Ekspor Uji' in satu['Gudang']
    assert satu['Status'] == 'Disetujui'
    # Harga diambil dari baris PO-nya, nilai = harga x yang diterima.
    assert satu['Harga Satuan (PO)'] == 10_000 and satu['Nilai Diterima'] == 4_000_000


def test_penerimaan_tanpa_po_tetap_ikut(client, auth_headers, pembelian):
    wb = _buka(client.get('/api/purchasing/export/penerimaan-excel', headers=auth_headers))

    baris = _sebagai_dict(wb['Rincian Penerimaan'])
    tanpa = next(b for b in baris if b['No. Penerimaan'] == 'BPB-EXP-002')
    assert tanpa['No. PO'] in ('', None)
    assert tanpa['Harga Satuan (PO)'] == 0 and tanpa['Qty Diterima'] == 50


def test_periode_dan_pemasok_mengikuti_layar(client, auth_headers, pembelian):
    po, grn, tanpa_po, sup = pembelian

    wb = _buka(client.get('/api/purchasing/export/penerimaan-excel'
                          '?date_from=2026-11-01&date_to=2026-11-30', headers=auth_headers))
    nomor = {b['No. Penerimaan'] for b in _sebagai_dict(wb['Rincian Penerimaan'])}
    assert nomor == {'BPB-EXP-001'}

    wb = _buka(client.get(f'/api/purchasing/export/penerimaan-excel?supplier_id={sup.id}',
                          headers=auth_headers))
    nomor = {b['No. Penerimaan'] for b in _sebagai_dict(wb['Rincian Penerimaan'])}
    assert nomor == {'BPB-EXP-001'}


def test_rekap_penerimaan_menjumlah_barisnya(client, auth_headers, pembelian):
    wb = _buka(client.get('/api/purchasing/export/penerimaan-excel', headers=auth_headers))

    rekap = _sebagai_dict(wb['Rekap per Penerimaan'])
    satu = next(b for b in rekap if b['No. Penerimaan'] == 'BPB-EXP-001')
    assert satu['Jumlah Baris'] == 1
    assert satu['Total Qty Diterima'] == 400 and satu['Total Qty Ditolak'] == 20
    assert satu['Total Nilai Diterima'] == 4_000_000


def test_pembelian_memuat_sisa_yang_belum_datang(client, auth_headers, pembelian):
    wb = _buka(client.get('/api/purchasing/export/pembelian-excel', headers=auth_headers))

    assert wb.sheetnames == ['Rincian Pembelian', 'Rekap per PO', 'Info']
    baris = _sebagai_dict(wb['Rincian Pembelian'])
    satu = next(b for b in baris if b['No. PO'] == 'PO-EXP-001')
    assert satu['Status'] == 'Diterima sebagian'
    assert satu['Qty Dipesan'] == 1000 and satu['Qty Diterima'] == 400
    assert satu['Sisa Belum Datang'] == 600
    assert satu['Qty Difakturkan'] == 0 and satu['Sisa Belum Difakturkan'] == 1000
    assert satu['Harga Satuan'] == 10_000 and satu['Jumlah'] == 10_000_000
    assert satu['Mata Uang'] == 'IDR' and satu['Jumlah (Rp)'] == 10_000_000


def test_angkanya_angka_bukan_teks(client, auth_headers, pembelian):
    """Kalau jadi teks, Finance tidak bisa menjumlah satu kolom pun di Excel."""
    wb = _buka(client.get('/api/purchasing/export/pembelian-excel', headers=auth_headers))

    ws = wb['Rincian Pembelian']
    kepala = [c.value for c in ws[1]]
    for nama in ('Qty Dipesan', 'Harga Satuan', 'Jumlah', 'Sisa Belum Datang'):
        sel = ws.cell(row=2, column=kepala.index(nama) + 1)
        assert isinstance(sel.value, (int, float)), f'{nama} jadi {type(sel.value)}'


def test_po_dibatalkan_tidak_ikut_kecuali_diminta(client, auth_headers, pembelian, db_session):
    from models.purchasing import PurchaseOrder

    po = pembelian[0]
    batal = PurchaseOrder(po_number='PO-EXP-BATAL', supplier_id=po.supplier_id,
                          order_date=date(2026, 11, 11), status='cancelled', total_amount=0)
    db_session.add(batal)
    db_session.commit()

    wb = _buka(client.get('/api/purchasing/export/pembelian-excel', headers=auth_headers))
    assert all(b['No. PO'] != 'PO-EXP-BATAL' for b in _sebagai_dict(wb['Rekap per PO']))

    wb = _buka(client.get('/api/purchasing/export/pembelian-excel?status=cancelled',
                          headers=auth_headers))
    assert [b['No. PO'] for b in _sebagai_dict(wb['Rekap per PO'])] == ['PO-EXP-BATAL']


def test_lembar_info_menyebut_periodenya(client, auth_headers, pembelian):
    """Berkas ekspor beredar lepas dari sistem - harus bisa menjelaskan dirinya."""
    wb = _buka(client.get('/api/purchasing/export/penerimaan-excel'
                          '?date_from=2026-11-01&date_to=2026-11-30', headers=auth_headers))

    isi = {baris[0].value: baris[1].value for baris in wb['Info'].iter_rows(min_row=3) if baris[0].value}
    assert isi['Periode'] == '2026-11-01 s/d 2026-11-30'
    assert isi['Jumlah baris barang'] == 1
    assert isi['Oleh']


# ----------------------------------------------------------- faktur pembelian

@pytest.fixture
def faktur(db_session, pembelian, test_material):
    """Dua faktur: satu dari PO (sebagian dibayar), satu dari penerimaan tanpa PO."""
    from models.finance import Invoice, InvoiceItem

    po, grn, tanpa_po, sup = pembelian

    dari_po = Invoice(invoice_number='FP-EXP-001', invoice_type='purchase',
                      invoice_date=date(2026, 11, 16), due_date=date(2026, 12, 16),
                      supplier_id=sup.id, purchase_order_id=po.id, status='partial',
                      supplier_invoice_number='INV-SUP-77', supplier_invoice_date=date(2026, 11, 15),
                      currency='IDR', exchange_rate=1, subtotal=4_000_000, tax_amount=440_000,
                      total_amount=4_440_000, paid_amount=1_000_000, balance_due=3_440_000)
    db_session.add(dari_po)
    db_session.commit()
    db_session.add(InvoiceItem(invoice_id=dari_po.id, line_number=1, material_id=test_material.id,
                               description='Serat uji', quantity=400, uom='KG', unit_price=10_000,
                               tax_amount=440_000, total_amount=4_000_000, batch_number='BAL-EXP-1'))

    tanpa = Invoice(invoice_number='FP-EXP-002', invoice_type='purchase',
                    invoice_date=date(2026, 12, 2), supplier_id=tanpa_po.supplier_id,
                    grn_id=tanpa_po.id, status='draft', currency='USD', exchange_rate=16_000,
                    subtotal=100, total_amount=100, balance_due=100, on_hold=True,
                    hold_reason='Selisih harga di luar toleransi')
    db_session.add(tanpa)
    db_session.commit()
    db_session.add(InvoiceItem(invoice_id=tanpa.id, line_number=1, material_id=test_material.id,
                               description='Serat impor', quantity=50, uom='KG', unit_price=2,
                               total_amount=100))
    db_session.commit()
    return dari_po, tanpa


def test_faktur_memuat_barang_dan_sisa_tagihannya(client, auth_headers, faktur):
    wb = _buka(client.get('/api/purchasing/export/faktur-pembelian-excel', headers=auth_headers))

    assert wb.sheetnames == ['Rincian Faktur', 'Rekap per Faktur', 'Info']
    baris = _sebagai_dict(wb['Rincian Faktur'])
    satu = next(b for b in baris if b['No. Faktur'] == 'FP-EXP-001')
    assert satu['No. PO'] == 'PO-EXP-001'
    assert satu['No. Penerimaan'] == 'BPB-EXP-001'
    assert satu['No. Faktur Pemasok'] == 'INV-SUP-77'
    assert satu['Status'] == 'Sebagian'
    assert satu['Qty'] == 400 and satu['Harga Satuan'] == 10_000 and satu['Jumlah'] == 4_000_000
    assert satu['No. Batch'] == 'BAL-EXP-1'

    rekap = _sebagai_dict(wb['Rekap per Faktur'])
    r = next(b for b in rekap if b['No. Faktur'] == 'FP-EXP-001')
    assert r['Total'] == 4_440_000 and r['Dibayar'] == 1_000_000 and r['Sisa Tagihan'] == 3_440_000


def test_faktur_tanpa_po_menunjuk_penerimaannya_dan_dihitung_ke_rupiah(client, auth_headers, faktur):
    wb = _buka(client.get('/api/purchasing/export/faktur-pembelian-excel', headers=auth_headers))

    baris = _sebagai_dict(wb['Rincian Faktur'])
    satu = next(b for b in baris if b['No. Faktur'] == 'FP-EXP-002')
    assert satu['No. PO'] in ('', None)
    assert satu['No. Penerimaan'] == 'BPB-EXP-002'
    assert satu['Mata Uang'] == 'USD' and satu['Kurs'] == 16_000
    assert satu['Jumlah'] == 100 and satu['Jumlah (Rp)'] == 1_600_000

    rekap = _sebagai_dict(wb['Rekap per Faktur'])
    r = next(b for b in rekap if b['No. Faktur'] == 'FP-EXP-002')
    assert r['Ditahan'] == 'Ya' and r['Alasan Ditahan'] == 'Selisih harga di luar toleransi'


def test_penyaring_faktur_mengikuti_layar(client, auth_headers, faktur):
    wb = _buka(client.get('/api/purchasing/export/faktur-pembelian-excel'
                          '?date_from=2026-11-01&date_to=2026-11-30', headers=auth_headers))
    assert [b['No. Faktur'] for b in _sebagai_dict(wb['Rekap per Faktur'])] == ['FP-EXP-001']

    wb = _buka(client.get('/api/purchasing/export/faktur-pembelian-excel?payment_status=unpaid',
                          headers=auth_headers))
    assert [b['No. Faktur'] for b in _sebagai_dict(wb['Rekap per Faktur'])] == ['FP-EXP-002']


def test_faktur_batal_tidak_ikut(client, auth_headers, faktur, db_session):
    dari_po, _ = faktur
    dari_po.status = 'cancelled'
    db_session.commit()

    wb = _buka(client.get('/api/purchasing/export/faktur-pembelian-excel', headers=auth_headers))
    assert all(b['No. Faktur'] != 'FP-EXP-001' for b in _sebagai_dict(wb['Rekap per Faktur']))
