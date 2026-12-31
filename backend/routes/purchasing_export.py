"""Ekspor Excel rincian pembelian dan penerimaan barang.

Permintaan Finance 2026-12-01: "mau minta ekspor ke excel rincian penerimaan
barang dan rincian pembelian". Tombol Ekspor Excel yang sudah ada di kedua
halaman hanya menyalin baris yang tampil di layar - tingkat dokumen, tanpa
barangnya. Yang dibutuhkan rincian: satu baris per barang, supaya bisa
dijumlah per barang, per pemasok, atau dicocokkan dengan faktur.

Tiga berkas, masing-masing dua lembar tabel + satu lembar Info:
  - Rincian Penerimaan Barang: per baris penerimaan, lengkap dengan batch,
    gudang, dan jumlah yang ditolak.
  - Rincian Pembelian: per baris PO, lengkap dengan sisa yang belum datang
    dan yang belum difakturkan.
  - Rincian Faktur Pembelian: per baris faktur, lengkap dengan sisa tagihan
    dan tautannya ke PO maupun penerimaannya.

Penyaringnya mengikuti layar (periode, pemasok, status), jadi yang diunduh
sama dengan yang dilihat.
"""
from datetime import datetime

from flask import Blueprint, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from models import db
from models.purchasing import GoodsReceivedNote, PurchaseOrder
from utils.auth_decorators import require_permission
from utils.batch_internal import batch_tampil
from utils.excel_rapi import hari_ini, kirim, lembar, lembar_info

purchasing_export_bp = Blueprint('purchasing_export', __name__)

STATUS_GRN = {'pending': 'Menunggu', 'inspected': 'Sudah diperiksa', 'approved': 'Disetujui',
              'rejected': 'Ditolak'}
STATUS_PO = {'draft': 'Draf', 'pending_approval': 'Menunggu persetujuan', 'sent': 'Dikirim ke pemasok',
             'confirmed': 'Dikonfirmasi', 'partial': 'Diterima sebagian', 'received': 'Diterima penuh',
             'closed': 'Ditutup', 'cancelled': 'Dibatalkan'}
# Sama persis dengan label di layar Faktur Pembelian - supaya berkasnya tidak
# memakai istilah lain daripada yang dilihat Finance.
STATUS_FAKTUR = {'draft': 'Draft', 'sent': 'Posted', 'partial': 'Sebagian', 'paid': 'Lunas',
                 'overdue': 'Lewat Tempo', 'cancelled': 'Batal'}


def _tanggal(nilai):
    """Tanggal sebagai tanggal Excel, bukan teks - supaya bisa diurutkan."""
    if nilai is None:
        return ''
    return nilai.date() if isinstance(nilai, datetime) else nilai


def _angka(nilai):
    return float(nilai or 0)


def _barang(baris):
    """Kode dan nama barang, dari produk atau bahan - keduanya mungkin kosong
    pada baris jasa/biaya."""
    obj = baris.product or baris.material
    kode = obj.code if obj else ''
    nama = getattr(baris, 'item_name', None) or (obj.name if obj else '') or getattr(baris, 'description', '') or ''
    return kode, nama


def _periode():
    dari, sampai = request.args.get('date_from'), request.args.get('date_to')
    return dari or None, sampai or None


def _label_periode(dari, sampai):
    if not dari and not sampai:
        return 'Semua tanggal'
    return f"{dari or 'awal'} s/d {sampai or 'sekarang'}"


def _pengguna():
    from models.user import User
    u = db.session.get(User, get_jwt_identity())
    return (u.full_name or u.username) if u else ''


# ---------------------------------------------------------------- penerimaan

KEPALA_GRN = ['No. Penerimaan', 'Tanggal', 'No. PO', 'Pemasok', 'No. Surat Jalan',
              'No. Faktur Pemasok', 'Kode Barang', 'Nama Barang', 'Satuan',
              'Qty Dipesan', 'Qty Datang', 'Qty Diterima', 'Qty Ditolak',
              'No. Batch', 'Tgl Produksi', 'Kedaluwarsa', 'Gudang', 'Status',
              'Harga Satuan (PO)', 'Nilai Diterima', 'Mata Uang', 'Catatan']
ANGKA_GRN = [10, 11, 12, 13]
UANG_GRN = [19, 20]


def _baris_grn(g, it):
    kode, nama = _barang(it)
    harga = _angka(it.po_item.unit_price) if it.po_item else 0
    diterima = _angka(it.quantity_accepted)
    lokasi = it.location
    gudang = ''
    if lokasi is not None:
        zona = getattr(lokasi, 'zone', None)
        gudang = ' - '.join(x for x in (getattr(zona, 'name', None), lokasi.location_code) if x)
    return [
        g.grn_number, _tanggal(g.receipt_date),
        g.purchase_order.po_number if g.purchase_order else '',
        g.supplier.company_name if g.supplier else '',
        g.delivery_note_number or '', g.supplier_invoice_number or '',
        kode, nama, it.uom or '',
        _angka(it.quantity_ordered), _angka(it.quantity_received), diterima,
        _angka(it.quantity_rejected),
        batch_tampil(it) or '', _tanggal(it.production_date), _tanggal(it.expiry_date),
        gudang, STATUS_GRN.get(g.status, g.status or ''),
        harga, round(harga * diterima, 2),
        (g.purchase_order.currency if g.purchase_order else 'IDR') or 'IDR',
        (it.notes or g.notes or ''),
    ]


@purchasing_export_bp.route('/penerimaan-excel', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view', 'warehouse.view')
def unduh_rincian_penerimaan():
    from openpyxl import Workbook

    dari, sampai = _periode()
    q = GoodsReceivedNote.query
    if dari:
        q = q.filter(GoodsReceivedNote.receipt_date >= datetime.fromisoformat(dari))
    if sampai:
        q = q.filter(GoodsReceivedNote.receipt_date <= datetime.fromisoformat(f'{sampai}T23:59:59'))
    if request.args.get('supplier_id', type=int):
        q = q.filter(GoodsReceivedNote.supplier_id == request.args.get('supplier_id', type=int))
    if request.args.get('status'):
        q = q.filter(GoodsReceivedNote.status.in_(
            [s.strip() for s in request.args['status'].split(',') if s.strip()]))
    # Penerimaan bayangan dari faktur yang sudah dibatalkan tidak ikut -
    # aturannya sama dengan daftar di layar.
    q = q.filter(db.not_(db.and_(GoodsReceivedNote.status == 'rejected',
                                 GoodsReceivedNote.notes.like('Otomatis dari faktur pembelian%'))))
    grns = q.order_by(GoodsReceivedNote.receipt_date.desc(), GoodsReceivedNote.id.desc()).all()

    rincian, rekap = [], []
    for g in grns:
        baris_g = [_baris_grn(g, it) for it in g.items]
        rincian += baris_g
        rekap.append([
            g.grn_number, _tanggal(g.receipt_date),
            g.purchase_order.po_number if g.purchase_order else '',
            g.supplier.company_name if g.supplier else '',
            g.delivery_note_number or '', g.supplier_invoice_number or '',
            len(baris_g),
            round(sum(b[11] for b in baris_g), 2), round(sum(b[12] for b in baris_g), 2),
            round(sum(b[19] for b in baris_g), 2),
            STATUS_GRN.get(g.status, g.status or ''),
            g.received_by_user.full_name if g.received_by_user else '',
        ])

    wb = Workbook()
    wb.remove(wb.active)
    lembar(wb, 'Rincian Penerimaan', KEPALA_GRN, rincian, ANGKA_GRN, UANG_GRN)
    lembar(wb, 'Rekap per Penerimaan',
           ['No. Penerimaan', 'Tanggal', 'No. PO', 'Pemasok', 'No. Surat Jalan',
            'No. Faktur Pemasok', 'Jumlah Baris', 'Total Qty Diterima', 'Total Qty Ditolak',
            'Total Nilai Diterima', 'Status', 'Diterima Oleh'],
           rekap, [8, 9], [10])
    lembar_info(wb, 'Rincian Penerimaan Barang - PT Fengsheng Nonwoven Indonesia', [
        ('Dibuat', datetime.now().strftime('%d/%m/%Y %H:%M')),
        ('Oleh', _pengguna()),
        ('Periode', _label_periode(dari, sampai)),
        ('Jumlah penerimaan', len(grns)),
        ('Jumlah baris barang', len(rincian)),
        ('Qty Datang', 'Jumlah yang dibongkar dari kendaraan.'),
        ('Qty Diterima', 'Yang lolos pemeriksaan dan masuk stok. Qty Datang dikurangi Qty Ditolak.'),
        ('Harga Satuan (PO)', 'Diambil dari baris PO-nya. Penerimaan tanpa PO tidak punya harga, jadi kosong.'),
        ('Nilai Diterima', 'Harga satuan PO dikali Qty Diterima - angka perkiraan, bukan pengganti faktur pembelian.'),
    ])
    return kirim(wb, f'rincian-penerimaan-barang-{hari_ini()}.xlsx')


# ----------------------------------------------------------------- pembelian

KEPALA_PO = ['No. PO', 'Tanggal PO', 'Pemasok', 'Status', 'Prioritas', 'Kode Barang',
             'Nama Barang', 'Satuan', 'Qty Dipesan', 'Harga Satuan', 'Diskon',
             'PPN', 'Jumlah', 'Qty Diterima', 'Sisa Belum Datang', 'Qty Difakturkan',
             'Sisa Belum Difakturkan', 'Mata Uang', 'Kurs', 'Jumlah (Rp)',
             'Tgl Dibutuhkan', 'Catatan']
ANGKA_PO = [9, 14, 15, 16, 17]
UANG_PO = [10, 11, 12, 13, 20]


def _baris_po(po, it):
    kode, nama = _barang(it)
    qty = _angka(it.quantity)
    diterima = _angka(it.quantity_received)
    difakturkan = _angka(it.quantity_invoiced)
    jumlah = _angka(it.total_price)
    kurs = _angka(po.exchange_rate) or 1
    return [
        po.po_number, _tanggal(po.order_date),
        po.supplier.company_name if po.supplier else '',
        STATUS_PO.get(po.status, po.status or ''), po.priority or '',
        kode, nama, it.uom or '',
        qty, _angka(it.unit_price), _angka(it.discount_amount), _angka(it.tax_amount), jumlah,
        diterima, round(max(qty - diterima, 0), 2),
        difakturkan, round(max(qty - difakturkan, 0), 2),
        po.currency or 'IDR', kurs, round(jumlah * kurs, 2),
        _tanggal(it.required_date or po.required_date), it.notes or '',
    ]


@purchasing_export_bp.route('/pembelian-excel', methods=['GET'])
@jwt_required()
@require_permission('purchase_orders.view', 'purchasing.view')
def unduh_rincian_pembelian():
    from openpyxl import Workbook

    dari, sampai = _periode()
    q = PurchaseOrder.query
    if dari:
        q = q.filter(PurchaseOrder.order_date >= dari)
    if sampai:
        q = q.filter(PurchaseOrder.order_date <= sampai)
    if request.args.get('supplier_id', type=int):
        q = q.filter(PurchaseOrder.supplier_id == request.args.get('supplier_id', type=int))
    status = request.args.get('status')
    if status:
        q = q.filter(PurchaseOrder.status.in_([s.strip() for s in status.split(',') if s.strip()]))
    else:
        q = q.filter(PurchaseOrder.status != 'cancelled')
    pos = q.order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.id.desc()).all()

    rincian, rekap = [], []
    for po in pos:
        baris_po = [_baris_po(po, it) for it in sorted(po.items, key=lambda x: x.line_number or 0)]
        rincian += baris_po
        kurs = _angka(po.exchange_rate) or 1
        rekap.append([
            po.po_number, _tanggal(po.order_date),
            po.supplier.company_name if po.supplier else '',
            STATUS_PO.get(po.status, po.status or ''), len(baris_po),
            _angka(po.subtotal), _angka(po.discount_amount), _angka(po.tax_amount),
            _angka(po.total_amount), po.currency or 'IDR', kurs,
            round(_angka(po.total_amount) * kurs, 2),
            round(sum(b[15] for b in baris_po), 2),
            _tanggal(po.required_date),
        ])

    wb = Workbook()
    wb.remove(wb.active)
    lembar(wb, 'Rincian Pembelian', KEPALA_PO, rincian, ANGKA_PO, UANG_PO)
    lembar(wb, 'Rekap per PO',
           ['No. PO', 'Tanggal PO', 'Pemasok', 'Status', 'Jumlah Baris', 'Subtotal',
            'Diskon', 'PPN', 'Total', 'Mata Uang', 'Kurs', 'Total (Rp)',
            'Sisa Belum Datang (qty)', 'Tgl Dibutuhkan'],
           rekap, [13], [6, 7, 8, 9, 12])
    lembar_info(wb, 'Rincian Pembelian - PT Fengsheng Nonwoven Indonesia', [
        ('Dibuat', datetime.now().strftime('%d/%m/%Y %H:%M')),
        ('Oleh', _pengguna()),
        ('Periode', _label_periode(dari, sampai)),
        ('Jumlah PO', len(pos)),
        ('Jumlah baris barang', len(rincian)),
        ('Status', 'PO dibatalkan tidak ikut, kecuali diminta lewat penyaring status.'),
        ('Jumlah', 'Dalam mata uang PO-nya. Kolom "Jumlah (Rp)" sudah dikali kurs yang dikunci di PO.'),
        ('Sisa Belum Datang', 'Qty Dipesan dikurangi Qty Diterima. PO yang sudah ditutup tetap bisa bersisa.'),
    ])
    return kirim(wb, f'rincian-pembelian-{hari_ini()}.xlsx')


# ----------------------------------------------------------- faktur pembelian

KEPALA_FAKTUR = ['No. Faktur', 'Tanggal', 'Jatuh Tempo', 'Pemasok', 'No. Faktur Pemasok',
                 'Tgl Faktur Pemasok', 'No. PO', 'No. Penerimaan', 'Status',
                 'Kode Barang', 'Nama Barang', 'Satuan', 'Qty', 'Harga Satuan', 'Diskon',
                 'PPN', 'Jumlah', 'Qty Diretur', 'No. Batch', 'Mata Uang', 'Kurs',
                 'Jumlah (Rp)', 'Catatan']
ANGKA_FAKTUR = [13, 18]
UANG_FAKTUR = [14, 15, 16, 17, 22]


def _baris_faktur(inv, it):
    obj = it.product or it.material
    kode = obj.code if obj else ''
    nama = (obj.name if obj else '') or it.description or ''
    jumlah = _angka(it.total_amount)
    kurs = _angka(inv.exchange_rate) or 1
    return [
        inv.invoice_number, _tanggal(inv.invoice_date), _tanggal(inv.due_date),
        inv.supplier.company_name if inv.supplier else '',
        inv.supplier_invoice_number or '', _tanggal(inv.supplier_invoice_date),
        inv.purchase_order.po_number if inv.purchase_order else '',
        _nomor_penerimaan(inv),
        STATUS_FAKTUR.get(inv.status, inv.status or ''),
        kode, nama, it.uom or '',
        _angka(it.quantity), _angka(it.unit_price), _angka(it.discount_amount),
        _angka(it.tax_amount), jumlah, _angka(it.quantity_returned),
        it.batch_number or '',
        inv.currency or 'IDR', kurs, round(jumlah * kurs, 2),
        it.notes or '',
    ]


def _nomor_penerimaan(inv):
    """Faktur bisa menunjuk penerimaan langsung (pembelian tanpa PO) atau lewat
    PO-nya. Yang kedua bisa lebih dari satu, jadi digabung dengan koma."""
    if inv.grn_id:
        g = db.session.get(GoodsReceivedNote, inv.grn_id)
        return g.grn_number if g else ''
    if inv.purchase_order_id:
        nomor = [g.grn_number for g in GoodsReceivedNote.query.filter_by(
            po_id=inv.purchase_order_id).order_by(GoodsReceivedNote.receipt_date).all()]
        return ', '.join(nomor)
    return ''


@purchasing_export_bp.route('/faktur-pembelian-excel', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def unduh_rincian_faktur_pembelian():
    from openpyxl import Workbook

    from models.finance import Invoice

    dari, sampai = _periode()
    q = Invoice.query.filter(Invoice.invoice_type == 'purchase')
    if dari:
        q = q.filter(Invoice.invoice_date >= dari)
    if sampai:
        q = q.filter(Invoice.invoice_date <= sampai)
    if request.args.get('supplier_id', type=int):
        q = q.filter(Invoice.supplier_id == request.args.get('supplier_id', type=int))
    if request.args.get('po_id', type=int):
        q = q.filter(Invoice.purchase_order_id == request.args.get('po_id', type=int))
    status = request.args.get('status')
    if status:
        q = q.filter(Invoice.status.in_([s.strip() for s in status.split(',') if s.strip()]))
    else:
        q = q.filter(Invoice.status != 'cancelled')
    # Penyaring lama dari layar: belum bayar = masih draft atau sudah posted.
    bayar = request.args.get('payment_status')
    if bayar == 'unpaid':
        q = q.filter(Invoice.status.in_(['draft', 'sent']))
    elif bayar in ('partial', 'paid', 'overdue'):
        q = q.filter(Invoice.status == bayar)
    faktur = q.order_by(Invoice.invoice_date.desc(), Invoice.id.desc()).all()

    rincian, rekap = [], []
    for inv in faktur:
        baris = [_baris_faktur(inv, it) for it in sorted(inv.items, key=lambda x: x.line_number or 0)]
        rincian += baris
        kurs = _angka(inv.exchange_rate) or 1
        rekap.append([
            inv.invoice_number, _tanggal(inv.invoice_date), _tanggal(inv.due_date),
            inv.supplier.company_name if inv.supplier else '',
            inv.supplier_invoice_number or '',
            inv.purchase_order.po_number if inv.purchase_order else '',
            _nomor_penerimaan(inv),
            STATUS_FAKTUR.get(inv.status, inv.status or ''), len(baris),
            _angka(inv.subtotal), _angka(inv.discount_amount), _angka(inv.tax_amount),
            _angka(inv.pph_amount), _angka(inv.shipping_amount), _angka(inv.other_charges),
            _angka(inv.total_amount), _angka(inv.paid_amount), _angka(inv.credit_applied),
            _angka(inv.balance_due),
            inv.currency or 'IDR', kurs, round(_angka(inv.total_amount) * kurs, 2),
            'Ya' if inv.on_hold else '', inv.hold_reason or '',
        ])

    wb = Workbook()
    wb.remove(wb.active)
    lembar(wb, 'Rincian Faktur', KEPALA_FAKTUR, rincian, ANGKA_FAKTUR, UANG_FAKTUR)
    lembar(wb, 'Rekap per Faktur',
           ['No. Faktur', 'Tanggal', 'Jatuh Tempo', 'Pemasok', 'No. Faktur Pemasok', 'No. PO',
            'No. Penerimaan', 'Status', 'Jumlah Baris', 'Subtotal', 'Diskon', 'PPN', 'PPh',
            'Ongkos Kirim', 'Biaya Lain', 'Total', 'Dibayar', 'Kredit Dipakai', 'Sisa Tagihan',
            'Mata Uang', 'Kurs', 'Total (Rp)', 'Ditahan', 'Alasan Ditahan'],
           rekap, [], [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 22])
    lembar_info(wb, 'Rincian Faktur Pembelian - PT Fengsheng Nonwoven Indonesia', [
        ('Dibuat', datetime.now().strftime('%d/%m/%Y %H:%M')),
        ('Oleh', _pengguna()),
        ('Periode', _label_periode(dari, sampai)),
        ('Jumlah faktur', len(faktur)),
        ('Jumlah baris barang', len(rincian)),
        ('Status', 'Faktur batal tidak ikut, kecuali diminta lewat penyaring status. '
                   '"Posted" berarti jurnalnya sudah masuk buku besar.'),
        ('Sisa Tagihan', 'Total dikurangi yang sudah dibayar dan kredit yang dipakai (retur, uang muka).'),
        ('No. Penerimaan', 'Penerimaan yang menjadi dasar faktur ini. Lewat PO bisa lebih dari satu.'),
        ('Ditahan', 'Faktur yang selisih harganya di luar batas toleransi: jurnalnya sengaja belum diposting.'),
    ])
    return kirim(wb, f'rincian-faktur-pembelian-{hari_ini()}.xlsx')
