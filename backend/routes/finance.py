from flask import Blueprint, request, jsonify, abort, send_file, current_app
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import HTTPException
from flask_jwt_extended import jwt_required, get_jwt_identity
from models import db, Invoice, InvoiceItem, Payment, AccountingEntry, CostCenter, Account
from models.sales import Customer
from models.settings import CompanyProfile
from utils.i18n import success_response, error_response, get_message
from utils import generate_number, generate_number_v2
from datetime import datetime, timedelta, date
from decimal import Decimal
from sqlalchemy import func, extract
from utils.timezone import get_local_now, get_local_today
from utils.auth_decorators import require_permission
from utils.tax_helpers import resolve_item_tax_percent
from utils.cron_auth import require_cron_secret
import os
import io
import openpyxl

finance_bp = Blueprint('finance', __name__)

from utils.invoice_errors import InvoiceInputError


def _has_full_finance_access(perm):
    """True for super admin / users holding the broad finance permission; users with only
    invoices.* (sales team) are limited to sales invoices."""
    from models import User
    from utils.auth_decorators import _get_user_permissions
    user = db.session.get(User, get_jwt_identity())
    return bool(user and (getattr(user, 'is_super_admin', False) or perm in _get_user_permissions(user)))


@finance_bp.route('/invoices', methods=['GET'])
@jwt_required()
@require_permission('finance.view', 'invoices.view')
def get_invoices():
    """
    Get all invoices with pagination
    ---
    tags:
      - Finance
    summary: Get all invoices
    description: Retrieve all invoices with pagination and optional filtering
    security:
      - BearerAuth: []
    parameters:
      - in: query
        name: page
        type: integer
        default: 1
        description: Page number
      - in: query
        name: per_page
        type: integer
        default: 50
        description: Items per page
      - in: query
        name: type
        type: string
        description: Filter by invoice type
    responses:
      200:
        description: Invoices retrieved successfully
        schema:
          type: object
          properties:
            invoices:
              type: array
              items:
                type: object
                properties:
                  id:
                    type: integer
                  invoice_number:
                    type: string
                  invoice_type:
                    type: string
                  invoice_date:
                    type: string
                    format: date-time
                  total_amount:
                    type: number
                  paid_amount:
                    type: number
                  balance_due:
                    type: number
                  status:
                    type: string
            total:
              type: integer
      401:
        description: Unauthorized
      500:
        description: Server error
    """
    try:
        page = request.args.get('page', 1, type=int)
        per_page = min(request.args.get('per_page', 50, type=int), 1000)
        invoice_type = request.args.get('type')
        
        query = Invoice.query
        if not _has_full_finance_access('finance.view'):
            invoice_type = 'sales'
        if invoice_type:
            query = query.filter_by(invoice_type=invoice_type)
        
        if request.args.get('status') != 'cancelled' and request.args.get('include_cancelled') not in ('1', 'true'):
            query = query.filter(Invoice.status != 'cancelled')
        invoices = query.order_by(Invoice.invoice_date.desc()).paginate(page=page, per_page=per_page)
        journaled = {(t, i) for t, i in db.session.query(AccountingEntry.reference_type, AccountingEntry.reference_id).filter(
            AccountingEntry.reference_type.in_(['sales_invoice', 'purchase_invoice']),
            AccountingEntry.reference_id.in_([i.id for i in invoices.items]),
            AccountingEntry.status == 'posted').distinct()}

        return jsonify({
            'invoices': [{
                'id': i.id,
                'invoice_number': i.invoice_number,
                'invoice_type': i.invoice_type,
                'invoice_date': i.invoice_date.isoformat(),
                'total_amount': float(i.total_amount),
                'paid_amount': float(i.paid_amount),
                'balance_due': float(i.balance_due),
                'due_date': i.due_date.isoformat() if i.due_date else None,
                'currency': i.currency or 'IDR',
                'is_down_payment': bool(i.is_down_payment),
                'customer_name': i.customer.company_name if i.customer else None,
                'supplier_name': i.supplier.company_name if i.supplier else None,
                'status': i.status,
                # A journaled invoice can only be cancelled, so the list hides Delete for it.
                'journaled': bool(i.posted_at) or (f'{i.invoice_type}_invoice', i.id) in journaled,
                'on_hold': bool(getattr(i, 'on_hold', False)),
            } for i in invoices.items],
            'total': invoices.total
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def _rincian_uang_muka(invoice):
    from utils import uang_muka_penjualan as um
    if invoice.invoice_type != 'sales':
        return {}
    if invoice.is_down_payment:
        persen = um.persen_dari_so(invoice)
        uraian = invoice.items[0].description if invoice.items else ''
        return {'down_payment_remaining': um.sisa(invoice)[0] if invoice.status != 'cancelled' else 0,
                'down_payment_percent': persen,
                # Kosong = keterangannya otomatis, jadi ikut berubah kalau DP-nya diubah.
                'down_payment_description': '' if uraian == um.uraian_otomatis(invoice.sales_order, persen or 0) else uraian,
                'used_in': [{'invoice_id': u.invoice_id, 'invoice_number': u.invoice.invoice_number,
                             'amount': float(u.amount)} for u in um.dipakai_di(invoice.id)]}
    return {'down_payments': [{'dp_invoice_id': u.dp_invoice_id, 'invoice_number': u.dp_invoice.invoice_number,
                               'amount': float(u.amount), 'tax_amount': float(u.tax_amount or 0)}
                              for u in um.pemakaian(invoice.id)]}


@finance_bp.route('/down-payment-invoices', methods=['POST'])
@jwt_required()
@require_permission('finance.create', 'invoices.create')
def create_down_payment_invoice():
    """Terbitkan invoice uang muka (DP) pelanggan beserta jurnalnya."""
    from utils import uang_muka_penjualan as um
    try:
        data = request.get_json() or {}
        if data.get('replace_invoice_id'):
            inv = um.ubah_invoice_dp(db.session.get(Invoice, data['replace_invoice_id']), data, get_jwt_identity())
            kata = 'diubah'
        else:
            inv = um.buat_invoice_dp(data, get_jwt_identity())
            kata = 'terbit'
        db.session.commit()
        return jsonify({'message': f'Invoice DP {inv.invoice_number} {kata}', 'invoice_id': inv.id,
                        'invoice_number': inv.invoice_number, 'total_amount': float(inv.total_amount)}), 201
    except InvoiceInputError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), e.status
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/down-payment-invoices/available', methods=['GET'])
@jwt_required()
@require_permission('finance.view', 'invoices.view')
def available_down_payments():
    """Uang muka pelanggan yang masih bersisa, untuk dipilih di faktur penjualan."""
    from utils import uang_muka_penjualan as um
    customer_id = request.args.get('customer_id', type=int)
    if not customer_id:
        return jsonify({'error': 'customer_id wajib diisi'}), 400
    return jsonify({'down_payments': um.tersedia(customer_id)}), 200


@finance_bp.route('/down-payment-invoices/basis', methods=['GET'])
@jwt_required()
@require_permission('finance.view', 'invoices.view')
def down_payment_basis():
    """Nilai SO sebagai dasar DP dan kurs berjalan mata uang yang dipilih."""
    from models.sales import SalesOrder
    from utils import uang_muka_penjualan as um
    hasil = {'sales_order': None, 'exchange_rate': 1.0}
    if request.args.get('sales_order_id', type=int):
        so = db.session.get(SalesOrder, request.args.get('sales_order_id', type=int))
        if not so:
            return jsonify({'error': 'Sales Order tidak ditemukan'}), 404
        hasil['sales_order'] = um.rincian_so(so, request.args.get('kecuali', type=int))
    ccy = (request.args.get('currency') or 'IDR').upper()
    if ccy != 'IDR':
        from utils.exchange_rates import get_current_rate
        hasil['exchange_rate'] = get_current_rate(f'{ccy}_IDR') if ccy in um.MATA_UANG else None
    return jsonify(hasil), 200


@finance_bp.route('/invoices/<int:id>/faktur-pajak', methods=['PUT'])
@jwt_required()
@require_permission('pajak.faktur', 'finance.edit', 'accounting.edit', 'ar.edit', 'ap.edit')
def isi_faktur_pajak(id):
    """Isi atau ubah nomor & tanggal faktur pajak setelah fakturnya jadi.
    Tidak menyentuh jurnal, jadi boleh walau faktur sudah dibayar."""
    from utils import faktur_pajak
    inv = db.session.get(Invoice, id)
    if not inv or inv.invoice_type not in faktur_pajak.KETERANGAN:
        return jsonify({'error': 'Faktur tidak ditemukan'}), 404
    if inv.status == 'cancelled':
        return jsonify({'error': 'Faktur ini sudah dibatalkan'}), 400
    try:
        faktur_pajak.terapkan(inv, request.get_json() or {})
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    db.session.commit()
    return jsonify({'tax_invoice_number': inv.tax_invoice_number,
                    'tax_invoice_date': inv.tax_invoice_date.isoformat() if inv.tax_invoice_date else None}), 200


@finance_bp.route('/invoices/<int:id>/tukar-faktur', methods=['PUT'])
@jwt_required()
@require_permission('invoices.create', 'finance.edit', 'accounting.edit', 'ar.edit')
def isi_tukar_faktur(id):
    """Date the customer received the documents, and the BPB number and date.
    No journal is touched, so it is allowed on a paid invoice too."""
    from utils import tukar_faktur
    inv = db.session.get(Invoice, id)
    if not inv or inv.invoice_type != 'sales':
        return jsonify({'error': 'Faktur tidak ditemukan'}), 404
    if inv.status == 'cancelled':
        return jsonify({'error': 'Faktur ini sudah dibatalkan'}), 400
    try:
        tukar_faktur.terapkan(inv, request.get_json() or {})
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    db.session.commit()
    return jsonify(tukar_faktur.ringkas(inv)), 200


@finance_bp.route('/laporan-tukar-faktur', methods=['GET'])
@jwt_required()
@require_permission('finance.view', 'invoices.view')
def laporan_tukar_faktur():
    from utils import tukar_faktur
    status = request.args.get('status') or 'semua'
    if status not in ('semua', 'belum', 'sudah'):
        return jsonify({'error': 'Status tidak dikenal'}), 400
    try:
        dari, sampai = (datetime.strptime(v, '%Y-%m-%d').date() if v else None
                        for v in (request.args.get('dari'), request.args.get('sampai')))
    except ValueError:
        return jsonify({'error': 'Tanggal tidak terbaca'}), 400
    if dari and sampai and sampai < dari:
        return jsonify({'error': 'Tanggal akhir sebelum tanggal awal'}), 400
    data = tukar_faktur.laporan(status, dari, sampai)
    if request.args.get('format') == 'xlsx':
        from flask import send_file
        from models import User
        from utils.sembunyi_harga import boleh_lihat_harga, saring
        if not boleh_lihat_harga(db.session.get(User, int(get_jwt_identity()))):
            data = saring(data)     # the JSON filter does not reach a file
        periode = f"{dari or 'awal'} s/d {sampai or 'sekarang'}"
        nama = {'semua': 'semua invoice', 'belum': 'belum tukar faktur', 'sudah': 'sudah tukar faktur'}[status]
        return send_file(tukar_faktur.excel(data, f'Tanggal invoice {periode}, {nama}. Nilai dalam Rupiah.'), as_attachment=True,
                         download_name=f'tukar-faktur-{status}.xlsx',
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    return jsonify(data), 200


@finance_bp.route('/laporan-ppn', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def laporan_ppn():
    from utils import faktur_pajak
    try:
        dari = datetime.strptime(request.args.get('dari', ''), '%Y-%m-%d').date()
        sampai = datetime.strptime(request.args.get('sampai', ''), '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'error': 'Pilih tanggal awal dan akhir'}), 400
    if sampai < dari:
        return jsonify({'error': 'Tanggal akhir sebelum tanggal awal'}), 400
    if (sampai - dari).days > 731:
        return jsonify({'error': 'Periode paling panjang dua tahun'}), 400
    data = faktur_pajak.laporan_ppn(dari, sampai)
    if request.args.get('format') == 'xlsx':
        from flask import send_file
        return send_file(faktur_pajak.excel_laporan_ppn(data), as_attachment=True,
                         download_name=f'laporan-ppn-{dari}-{sampai}.xlsx',
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    return jsonify(data), 200


@finance_bp.route('/invoices/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('finance.view', 'invoices.view')
def get_invoice(id):
    """
    Get single invoice by ID with items
    ---
    tags:
      - Finance
    summary: Get invoice by ID
    description: Retrieve a specific invoice with items and related data
    security:
      - BearerAuth: []
    parameters:
      - in: path
        name: id
        required: true
        type: integer
        description: Invoice ID
    responses:
      200:
        description: Invoice retrieved successfully
        schema:
          type: object
          properties:
            invoice:
              type: object
              properties:
                id:
                  type: integer
                invoice_number:
                  type: string
                invoice_type:
                  type: string
                invoice_date:
                  type: string
                  format: date-time
                due_date:
                  type: string
                  format: date-time
                total_amount:
                  type: number
                paid_amount:
                  type: number
                balance_due:
                  type: number
                status:
                  type: string
                items:
                  type: array
                  items:
                    type: object
      401:
        description: Unauthorized
      404:
        description: Invoice not found
      500:
        description: Server error
    """
    try:
        invoice = db.session.get(Invoice, id) or abort(404)
        if invoice.invoice_type != 'sales' and not _has_full_finance_access('finance.view'):
            abort(404)
        
        from utils import tukar_faktur
        # Get invoice items
        items = InvoiceItem.query.filter_by(invoice_id=id).order_by(InvoiceItem.line_number).all()
        
        # Get work order number if production_cost type
        work_order_number = None
        if invoice.work_order_id:
            from models.production import WorkOrder
            wo = db.session.get(WorkOrder, invoice.work_order_id)
            if wo:
                work_order_number = wo.wo_number
        
        return jsonify({
            'invoice': {
                'id': invoice.id,
                'invoice_number': invoice.invoice_number,
                'invoice_type': invoice.invoice_type,
                'invoice_date': invoice.invoice_date.isoformat() if invoice.invoice_date else None,
                'due_date': invoice.due_date.isoformat() if invoice.due_date else None,
                'customer_id': invoice.customer_id,
                'supplier_id': invoice.supplier_id,
                'work_order_id': invoice.work_order_id,
                'work_order_number': work_order_number,
                'subtotal': float(invoice.subtotal) if invoice.subtotal else 0,
                'tax_amount': float(invoice.tax_amount) if invoice.tax_amount else 0,
                'discount_amount': float(invoice.discount_amount) if invoice.discount_amount else 0,
                'total_amount': float(invoice.total_amount) if invoice.total_amount else 0,
                'paid_amount': float(invoice.paid_amount) if invoice.paid_amount else 0,
                'balance_due': float(invoice.balance_due) if invoice.balance_due else 0,
                'status': invoice.status,
                'notes': invoice.notes,
                'payment_terms': invoice.payment_terms,
                'sales_order_id': invoice.sales_order_id,
                'customer_name': invoice.customer.company_name if invoice.customer else None,
                'currency': invoice.currency or 'IDR',
                'exchange_rate': float(invoice.exchange_rate or 1),
                'is_down_payment': bool(invoice.is_down_payment),
                'tax_mode': invoice.tax_mode or 'exclude',
                'down_payment_amount': float(invoice.down_payment_amount or 0),
                'tax_invoice_number': invoice.tax_invoice_number,
                'tax_invoice_date': invoice.tax_invoice_date.isoformat() if invoice.tax_invoice_date else None,
                **tukar_faktur.ringkas(invoice),
                **_rincian_uang_muka(invoice),
                'items': [{
                    'id': item.id,
                    'line_number': item.line_number,
                    'description': item.description,
                    'product_id': item.product_id,
                    'uom': item.uom,
                    'batch_number': item.batch_number,
                    'quantity': float(item.quantity) if item.quantity else 0,
                    'unit_price': float(item.unit_price) if item.unit_price else 0,
                    'amount': float(item.total_amount) if item.total_amount else 0,
                    'discount_percent': float(item.discount_percent) if item.discount_percent else 0,
                    'tax_amount': float(item.tax_amount) if item.tax_amount else 0
                } for item in items]
            }
        }), 200
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@finance_bp.route('/invoices/<int:id>', methods=['DELETE'])
@jwt_required()
@require_permission('finance.delete')
def delete_invoice(id):
    """Delete an invoice (AP or AR). Following Accurate Online's rule: an
    invoice can only be deleted if it has no recorded payment yet - once
    paid_amount > 0, the invoice is locked and payments must be deleted
    first (or, per Accurate's model, corrected via a return/retur)."""
    try:
        invoice = db.session.get(Invoice, id) or abort(404)

        if float(invoice.paid_amount or 0) > 0:
            return jsonify({
                'error': f"Faktur '{invoice.invoice_number}' sudah memiliki pembayaran "
                         f"(Rp{float(invoice.paid_amount):,.0f}) dan tidak dapat dihapus. "
                         f"Hapus pembayaran terkait terlebih dahulu."
            }), 400

        # Faktur yang jurnalnya sudah masuk buku besar TIDAK boleh dihapus
        # begitu saja: barisnya di AccountingEntry tidak ikut terhapus, jadi
        # Piutang/Hutang di GL tetap seolah fakturnya masih berlaku. Yang benar
        # adalah Batalkan (void), yang memposting jurnal pembalik. Penjagaan ini
        # ditambahkan 2026-12-02 - sebelumnya endpoint ini menghapus apa saja.
        jenis = 'sales_invoice' if invoice.invoice_type == 'sales' else 'purchase_invoice'
        sudah_dijurnal = AccountingEntry.query.filter(
            AccountingEntry.reference_type == jenis,
            AccountingEntry.reference_id == invoice.id,
            AccountingEntry.status == 'posted').count()
        if sudah_dijurnal or invoice.posted_at:
            return jsonify({
                'error': f"Faktur '{invoice.invoice_number}' jurnalnya sudah masuk buku besar, "
                         f"jadi tidak bisa dihapus. Pakai Batalkan (void) - jurnalnya dibalik "
                         f"supaya buku besar tetap seimbang, dan fakturnya tetap tercatat "
                         f"sebagai dibatalkan.",
                'gunakan': 'void',
            }), 400

        db.session.delete(invoice)
        db.session.commit()
        return jsonify({'message': 'Invoice deleted successfully'}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# DJP-provided "Faktur Keluaran" Excel-to-XML converter template. Copied
# verbatim from https://www.pajak.go.id (Coretax > Template XML dan
# Converter Excel ke XML), sample rows cleared - the reference sheets
# (Trx Type/Trx Detail/Trx Doc/AddInfo) are DJP's own lookup tables and
# must ship untouched for their converter tool to recognize the file.
EFAKTUR_TEMPLATE_PATH = os.path.join(os.path.dirname(__file__), '..', 'templates', 'efaktur_faktur_keluaran_template.xlsx')


@finance_bp.route('/invoices/efaktur-export', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def export_efaktur_keluaran():
    """Export sales invoices in a date range into DJP's official 'Faktur
    Keluaran' Excel template (Coretax Excel-to-XML converter input format).
    User runs DJP's own free converter on the downloaded file to get the
    XML for manual upload to Coretax - we don't call any tax API directly,
    since no self-service API access to Coretax exists yet.

    TransactionType/TransactionDetail default to '01'/'01' (ordinary
    domestic delivery to a non-VAT-collector buyer) - the most common case -
    left editable in the exported file since only Finance knows which rows
    need a different classification (export, government buyer, VAT-exempt,
    etc)."""
    try:
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')
        if not start_date or not end_date:
            return jsonify({'error': 'start_date dan end_date wajib diisi (format YYYY-MM-DD)'}), 400

        query = Invoice.query.filter(
            Invoice.invoice_type == 'sales',
            Invoice.invoice_date >= start_date,
            Invoice.invoice_date <= end_date,
            Invoice.status != 'cancelled',
        ).order_by(Invoice.invoice_date, Invoice.invoice_number)
        invoices = query.all()

        company = CompanyProfile.query.first()
        company_npwp = ((company.tax_id if company else None) or '').strip()
        if not company_npwp.replace('.', '').replace('-', '').isdigit():
            return jsonify({'error': 'NPWP perusahaan belum diisi / tidak valid. Isi di Pengaturan > Profil Perusahaan sebelum ekspor e-Faktur.'}), 400

        wb = openpyxl.load_workbook(EFAKTUR_TEMPLATE_PATH)
        ws = wb['DATA']
        ws.cell(row=1, column=2, value=company_npwp)

        row_idx = 4
        npwp_warnings = []
        for inv in invoices:
            customer = db.session.get(Customer, inv.customer_id) if inv.customer_id else None
            raw_npwp = ((customer.tax_id if customer else None) or '').strip()
            cleaned = raw_npwp.replace('.', '').replace('-', '').replace(' ', '')
            valid = cleaned.isdigit() and len(cleaned) in (15, 16)
            if not raw_npwp:
                npwp_warnings.append(f'{inv.invoice_number}:kosong')
            elif not valid:
                npwp_warnings.append(f'{inv.invoice_number}:format-salah')
            buyer_npwp = cleaned if valid else raw_npwp
            ws.cell(row=row_idx, column=1, value='01')   # TransactionType: domestic delivery
            ws.cell(row=row_idx, column=2, value='01')   # TransactionDetail: to non-VAT-collector
            ws.cell(row=row_idx, column=5, value=inv.invoice_number)
            ws.cell(row=row_idx, column=6, value=inv.invoice_date)
            ws.cell(row=row_idx, column=8, value=buyer_npwp)
            ws.cell(row=row_idx, column=9, value=customer.company_name if customer else '')
            ws.cell(row=row_idx, column=10, value=(customer.billing_address if customer else '') or '')
            # DPP = subtotal setelah diskon dan uang muka (PPN dihitung dari nilai ini).
            ws.cell(row=row_idx, column=11, value=round(inv.dpp * _kurs_jual(inv), 2))
            ws.cell(row=row_idx, column=12, value=round(float(inv.tax_amount or 0) * _kurs_jual(inv), 2))
            ws.cell(row=row_idx, column=13, value=0)
            row_idx += 1

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)

        filename = f"efaktur_keluaran_{start_date}_{end_date}.xlsx"
        response = send_file(
            buf,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename,
        )
        if npwp_warnings:
            response.headers['X-Npwp-Warnings'] = ','.join(npwp_warnings[:20])
            response.headers['X-Npwp-Warning-Count'] = str(len(npwp_warnings))
        return response

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/invoices/efaktur-retur-export', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def export_efaktur_retur():
    """Daftar Nota Retur (retur penjualan) untuk periode tertentu, diambil dari jurnal retur
    di buku besar. Format DJP untuk Nota Retur berbeda dari Faktur Keluaran dan tidak kami
    punyai, jadi ini lembar acuan untuk input Nota Retur di Coretax (DPP dan PPN retur per
    faktur asal)."""
    try:
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')
        if not start_date or not end_date:
            return jsonify({'error': 'start_date dan end_date wajib diisi (format YYYY-MM-DD)'}), 400

        from models.returns import CustomerReturn
        entries = AccountingEntry.query.filter(
            AccountingEntry.reference_type == 'sales_return',
            AccountingEntry.status == 'posted',
            AccountingEntry.entry_date >= start_date,
            AccountingEntry.entry_date <= end_date,
        ).all()
        per_return = {}
        for e in entries:
            row = per_return.setdefault(e.reference_id, {'dpp': 0.0, 'ppn': 0.0})
            desc = e.description or ''
            if desc.startswith('Retur Penjualan'):
                row['dpp'] += float(e.debit_amount or 0)
            elif desc.startswith('Koreksi PPN Keluaran'):
                row['ppn'] += float(e.debit_amount or 0)

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'Nota Retur'
        ws.append(['Nomor Retur', 'Tanggal Retur', 'Faktur Asal', 'NPWP Pembeli', 'Nama Pembeli', 'DPP Retur', 'PPN Retur'])
        for ret_id, amounts in sorted(per_return.items()):
            ret = db.session.get(CustomerReturn, ret_id)
            if not ret:
                continue
            customer = db.session.get(Customer, ret.customer_id) if ret.customer_id else None
            invoice = Invoice.query.filter_by(sales_order_id=ret.sales_order_id, invoice_type='sales', is_down_payment=False).order_by(Invoice.id.desc()).first() if ret.sales_order_id else None
            ws.append([ret.return_number, ret.return_date, invoice.invoice_number if invoice else '',
                       (customer.tax_id if customer else '') or '', customer.company_name if customer else '',
                       round(amounts['dpp'], 2), round(amounts['ppn'], 2)])

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(buf, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                         as_attachment=True, download_name=f'nota_retur_{start_date}_{end_date}.xlsx')
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/invoices', methods=['POST'])
@jwt_required()
@require_permission('finance.create', 'invoices.create')
def create_invoice():
    try:
        if not _has_full_finance_access('finance.create') and (request.get_json() or {}).get('invoice_type', 'sales') != 'sales':
            return jsonify({'error': 'Anda hanya boleh membuat faktur penjualan'}), 403
        result = create_invoice_core(request.get_json(), get_jwt_identity(), commit=True)
        return jsonify(result), 201
    except InvoiceInputError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), e.status
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


def _void_for_replacement(replace_id, data, user_id):
    """Siapkan penggantian faktur penjualan: balik jurnalnya, lepas surat jalannya,
    beri akhiran -V pada yang lama, lalu kembalikan nomor yang dipakai ulang."""
    from models.finance import CreditMemoApplication

    old = db.session.get(Invoice, replace_id)
    if not old or old.invoice_type != 'sales':
        raise InvoiceInputError('Faktur yang akan diubah tidak ditemukan', 404)
    if Payment.query.filter_by(invoice_id=old.id).first():
        raise InvoiceInputError('Faktur ini sudah punya pembayaran. Batalkan pembayarannya dulu sebelum mengubah faktur.')
    if CreditMemoApplication.query.filter_by(invoice_id=old.id).first():
        raise InvoiceInputError('Faktur ini sudah punya nota kredit. Batalkan nota kreditnya dulu sebelum mengubah faktur.')

    err = _void_invoice_core(old, user_id, 'Diubah menjadi transaksi baru')
    if err:
        raise InvoiceInputError(err[0], err[1])
    db.session.flush()

    # Surat jalan dilepas supaya faktur pengganti boleh memakainya lagi.
    from models.shipping import ShippingOrder
    for so_ship in ShippingOrder.query.filter_by(invoice_id=old.id).all():
        so_ship.invoice_id = None

    nomor = old.invoice_number
    n = Invoice.query.filter(Invoice.invoice_number.like(f'{nomor}-V%')).count() + 1
    old.invoice_number = f'{nomor}-V{n}'
    db.session.flush()
    return nomor


def create_invoice_core(data, user_id, commit=True):
    """Buat faktur penjualan/umum + jurnal GL. commit=False dipakai Pusat Impor (savepoint dipegang pemanggil).
    Kesalahan input -> InvoiceInputError.

    `replace_invoice_id` = alur "Ubah faktur": faktur lama dibalik jurnalnya lalu
    diberi akhiran -V1, dan faktur penggantinya memakai nomor aslinya. Pola yang
    sama dipakai faktur pembelian (routes/purchase_invoice.py) dan pembayaran -
    dokumen yang sudah terposting tidak ditimpa diam-diam, jejaknya tetap ada.
    """

    from utils import ppn_penjualan, uang_muka_penjualan as um

    replace_id = data.get('replace_invoice_id')
    if replace_id:
        lama = db.session.get(Invoice, replace_id)
        if lama is not None and lama.invoice_type == 'sales':
            if lama.is_down_payment:
                raise InvoiceInputError('Ini invoice DP. Ubah lewat layar Invoice DP, bukan faktur penjualan.')
            # Layar Ubah tidak mengirim uang muka dan kursnya; tanpa ini satu kali
            # mengubah faktur akan menghilangkan potongan uang mukanya diam-diam.
            if 'down_payments' not in data:
                data['down_payments'] = [{'dp_invoice_id': u.dp_invoice_id, 'amount': float(u.amount)}
                                         for u in um.pemakaian(lama.id)]
            if not data.get('tax_mode'):
                data['tax_mode'] = lama.tax_mode
            if not data.get('currency'):
                data['currency'] = lama.currency
            if data['currency'] == lama.currency and not data.get('exchange_rate'):
                data['exchange_rate'] = float(lama.exchange_rate or 1)
            if 'discount_amount' not in data:
                data['discount_amount'] = float(lama.discount_amount or 0)
            # The edit screen does not send delivery notes either; without this the
            # replacement loses its link and the shipment looks uninvoiced again.
            if 'shipping_order_ids' not in data and 'shipping_order_id' not in data:
                from models.shipping import ShippingOrder
                data['shipping_order_ids'] = [
                    s.id for s in ShippingOrder.query.filter_by(invoice_id=lama.id)
                    if s.customer_id == data.get('customer_id') and s.sales_order_id == data.get('sales_order_id')]
        if lama is not None:
            semula, batas_log = um.potret_faktur(lama), um.log_terakhir()
        invoice_number = _void_for_replacement(replace_id, data, user_id)
    else:
        invoice_number = generate_number_v2('invoice', 'INV', Invoice, 'invoice_number')
    faktur_lama = db.session.get(Invoice, replace_id) if replace_id else None

    invoice_date_parsed = datetime.fromisoformat(data['invoice_date'])

    from utils.finance_helpers import is_period_locked
    invoice_transaction_type = 'sales_invoice' if data.get('invoice_type') == 'sales' else 'purchase_invoice'
    if is_period_locked(invoice_date_parsed.date() if hasattr(invoice_date_parsed, 'date') else invoice_date_parsed,
                         transaction_type=invoice_transaction_type):
        raise InvoiceInputError(f'Periode {invoice_date_parsed.strftime("%Y-%m")} sudah ditutup (period-close). Tidak bisa membuat transaksi baru di periode ini.')

    invoice = Invoice(
        invoice_number=invoice_number,
        invoice_type=data['invoice_type'],
        invoice_date=invoice_date_parsed,
        due_date=datetime.fromisoformat(data['due_date']) if data.get('due_date') else None,
        customer_id=data.get('customer_id'),
        supplier_id=data.get('supplier_id'),
        sales_order_id=data.get('sales_order_id'),
        created_by=user_id
    )
    kurs = 1.0
    if data['invoice_type'] == 'sales':
        invoice.currency, kurs = um.mata_uang_dan_kurs(data)
        invoice.exchange_rate = kurs
        so_mode = None
        if data.get('sales_order_id') and not replace_id:
            from models.sales import SalesOrder
            pesanan = db.session.get(SalesOrder, data['sales_order_id'])
            so_mode = pesanan.tax_mode if pesanan else None
        try:
            invoice.tax_mode = ppn_penjualan.baca_mode(data.get('tax_mode'), so_mode)
        except ValueError as e:
            raise InvoiceInputError(str(e))
    mode = invoice.tax_mode

    db.session.add(invoice)
    db.session.flush()
    from utils import faktur_pajak, tukar_faktur
    tukar_faktur.bawa(invoice, faktur_lama)
    try:
        faktur_pajak.terapkan(invoice, data, lama=faktur_lama)
    except ValueError as e:
        raise InvoiceInputError(str(e))
    
    # Faktur penjualan yang tidak bersandar pada Sales Order maupun Surat Jalan tidak
    # punya jejak batch dari dokumen lain, jadi batas ketelusurannya diambil di sini:
    # nomor batch wajib diisi per baris barang (permintaan Finance 2026-11-17).
    tanpa_rujukan = (data.get('invoice_type') == 'sales'
                     and not data.get('sales_order_id')
                     and not (data.get('shipping_order_ids') or data.get('shipping_order_id')))
    if tanpa_rujukan:
        for item_data in data.get('items', []):
            if item_data.get('product_id') and not (item_data.get('batch_number') or '').strip():
                raise InvoiceInputError('Faktur tanpa Sales Order dan Surat Jalan wajib mencantumkan nomor batch di tiap baris barang')

    subtotal = 0
    discount_amount = data.get('discount_amount', 0)
    tax_rate = data.get('tax_rate', 0)
    items_tax_amount = 0
    any_item_ppn_resolved = mode in (ppn_penjualan.NONE, ppn_penjualan.INCLUDE)
    rincian_baris = []      # (gross, discount) before PPN per line, for the journal

    for idx, item_data in enumerate(data.get('items', []), 1):
        if item_data.get('discount_tiers'):
            from routes.sales import _parse_discount_tiers
            try:
                item_data['discount_percent'], _ = _parse_discount_tiers(item_data['discount_tiers'])
            except ValueError as e:
                raise InvoiceInputError(str(e))
        kotor = item_data['quantity'] * item_data['unit_price']
        tarif_baris = item_data.get('tax_percent')
        if mode == ppn_penjualan.INCLUDE and tarif_baris is None:
            tarif_baris = (resolve_item_tax_percent(0, product_id=item_data.get('product_id'))
                           or float(tax_rate or 0) or ppn_penjualan.TARIF_UMUM)
        line_total, line_discount, line_net, ppn_baris = ppn_penjualan.pecah(
            kotor, item_data.get('discount_percent', 0), tarif_baris, mode)
        rincian_baris.append((line_total, line_discount))

        explicit_item_tax = item_data.get('tax_amount', 0)
        if mode in (ppn_penjualan.NONE, ppn_penjualan.INCLUDE):
            explicit_item_tax = ppn_baris
        item_tax = explicit_item_tax
        if explicit_item_tax:
            # PPN yang dikirim per baris ikut dihitung. Dulu hanya disimpan di
            # barisnya sedangkan kepala faktur memakai tax_rate, jadi faktur yang
            # diubah lewat layar Ubah kehilangan PPN-nya (2026-12-15).
            any_item_ppn_resolved = True
        # A rate typed on the line is final, 0% included; before 2026-12-30 a typed
        # 0% was replaced by the product's own rate and PPN came back on the print.
        if (not explicit_item_tax and tarif_baris is not None and invoice.invoice_type == 'sales'
                and mode != ppn_penjualan.NONE):
            item_tax = ppn_baris
            any_item_ppn_resolved = True
        elif not explicit_item_tax and item_data.get('product_id') and mode != ppn_penjualan.NONE:
            # No manual tax_amount given for this line - derive the rate from
            # the product's own ppn_code (Y/A/B/L = 11%/1.1%/1.2%/12%) instead
            # of silently leaving it at 0 or applying one flat rate to every
            # item regardless of its real PPN classification.
            item_rate = resolve_item_tax_percent(0, product_id=item_data['product_id'])
            if item_rate:
                item_tax = line_net * (item_rate / 100)
                any_item_ppn_resolved = True

        item = InvoiceItem(
            invoice_id=invoice.id,
            line_number=idx,
            product_id=item_data.get('product_id'),
            description=item_data['description'],
            quantity=item_data['quantity'],
            uom=item_data.get('uom'),
            batch_number=(item_data.get('batch_number') or '').strip() or None,
            material_id=item_data.get('material_id'),
            unit_price=item_data['unit_price'],
            discount_percent=item_data.get('discount_percent', 0),
            total_amount=line_net,
            tax_amount=item_tax
        )
        db.session.add(item)
        subtotal += line_net
        items_tax_amount += item_tax

    # Total tax: prefer the sum of real per-item PPN (derived from each
    # item's own ppn_code) whenever at least one line resolved one -
    # otherwise fall back to the old flat header-level tax_rate, for
    # invoices with no product-linked items to derive a rate from (e.g.
    # the manual free-text Invoice form, which has no product selector).
    if any_item_ppn_resolved:
        tax_amount = items_tax_amount
    else:
        taxable_amount = subtotal - discount_amount
        tax_amount = taxable_amount * (tax_rate / 100) if tax_rate else 0
    
    # Uang muka yang dipilih memotong DPP, dan PPN-nya yang sudah difakturkan di
    # invoice DP ikut dikurangkan - sisanya yang ditagih di faktur ini.
    uang_muka, rincian_um = 0.0, []
    if data.get('down_payments') and invoice.invoice_type == 'sales':
        uang_muka, ppn_um, rincian_um = um.pakai(invoice, data['down_payments'], user_id)
        if uang_muka > float(subtotal) - float(discount_amount or 0) + 0.005:
            raise InvoiceInputError('Uang muka yang dipakai melebihi nilai faktur')
        tax_amount = round(float(tax_amount) - ppn_um, 2)
        if tax_amount < -1:
            raise InvoiceInputError('PPN uang muka lebih besar daripada PPN faktur ini. Periksa tarif PPN-nya.')
        tax_amount = max(tax_amount, 0)
    invoice.down_payment_amount = uang_muka

    invoice.subtotal = subtotal
    invoice.discount_amount = discount_amount
    # tax_rate is not a field on Invoice model — used only for calculation
    invoice.tax_amount = tax_amount
    invoice.total_amount = subtotal - discount_amount - uang_muka + tax_amount
    invoice.balance_due = invoice.total_amount
    if uang_muka and float(invoice.total_amount) <= 0.005:
        invoice.status = 'paid'     # seluruhnya sudah ditagih lewat invoice DP
    invoice.payment_terms = data.get('payment_terms')
    invoice.notes = data.get('notes')
    db.session.flush()

    # Link Shipping Order(s) (Surat Jalan) this invoice was billed from.
    # Pola Accurate Online: Surat Jalan dibuat dulu dari SO, lalu
    # "dilanjutkan" jadi Faktur Penjualan (bisa 1 SJ -> 1 invoice, atau
    # beberapa SJ digabung jadi 1 invoice). Di sini invoice_id di
    # ShippingOrder diisi supaya rantai SO -> WO -> SJ -> Invoice bisa
    # ditelusuri (lihat E2E_TRACKING_READINESS_REPORT.md Gap 2).
    shipping_order_ids = data.get('shipping_order_ids') or (
        [data['shipping_order_id']] if data.get('shipping_order_id') else []
    )
    if shipping_order_ids and invoice.invoice_type == 'sales':
        from models.shipping import ShippingOrder
        shipping_orders = ShippingOrder.query.filter(
            ShippingOrder.id.in_(shipping_order_ids)
        ).all()
        for so_shipment in shipping_orders:
            if invoice.sales_order_id and so_shipment.sales_order_id and \
                    so_shipment.sales_order_id != invoice.sales_order_id:
                raise InvoiceInputError(f'Shipping order {so_shipment.shipping_number} bukan dari sales order yang sama dengan invoice ini')
            if so_shipment.invoice_id:
                raise InvoiceInputError(f'Shipping order {so_shipment.shipping_number} sudah terhubung ke invoice lain')
            so_shipment.invoice_id = invoice.id
        db.session.flush()

    # GL posting: only for sales invoices (invoice_type == 'sales').
    # Purchase-side invoices go through routes/purchase_invoice.py's own
    # dedicated create_purchase_invoice(), which already posts to GL.
    deposit_applied = 0
    if invoice.invoice_type == 'sales' and invoice.customer_id:
        from models.finance import SalesAccountSettings
        from models.approval_workflow import PendingJournalEntry
        from utils.finance_helpers import (
            post_pending_journal, resolve_account, get_or_create_singleton,
            apply_customer_deposit,
        )

        journal_lines = []

        # Debit: Piutang Usaha (accounts receivable) for the full invoice
        # amount. Resolved per-customer via resolve_accounts_receivable()
        # (Customer.akun_piutang_id override, falls back to the global
        # 'accounts_receivable' GlobalAccountDefault) - matches Accurate's
        # actual pattern (confirmed via web search 2026-08-17: piutang
        # usaha is set per-customer, same as accounts payable is set
        # per-supplier).
        from utils.finance_helpers import resolve_accounts_receivable
        try:
            ar_account_id = resolve_accounts_receivable(invoice.customer_id)
        except ValueError as e:
            raise InvoiceInputError(str(e))

        journal_lines.append({
            'account_id': ar_account_id,
            'debit': float(invoice.total_amount),
            'credit': 0,
            'description': f'Piutang - {invoice_number}',
        })

        # Credit: Penjualan (revenue) at GROSS (pre-discount) per line
        # item's resolved akun_penjualan_id, with discount posted
        # separately (debit) to the dedicated Diskon Penjualan account
        # (4-1200) instead of being silently netted into the revenue
        # line (2026-10-22 fix - the account already existed in
        # account_config.py's ACCOUNT_CODES['sales_discounts'] mapping
        # and on the chart of accounts, but nothing ever posted to it,
        # so Laporan Penjualan's Diskon column had nothing in the GL to
        # tie out to). Net effect on the journal balance is unchanged;
        # this only makes the discount visible as its own line.
        total_line_discount = 0.0
        for item_data, (line_total, line_discount) in zip(data.get('items', []), rincian_baris):
            product_id = item_data.get('product_id')
            total_line_discount += line_discount
            sales_account_id = resolve_account('akun_penjualan_id', product_id=product_id)
            journal_lines.append({
                'account_id': sales_account_id,
                'debit': 0,
                'credit': float(line_total),
                'description': item_data.get('description') or f'Penjualan - {invoice_number}',
            })
        if total_line_discount > 0.01:
            from utils.account_config import ACCOUNT_CODES
            discount_account = Account.query.filter_by(account_code=ACCOUNT_CODES['sales_discounts']).first()
            if discount_account:
                journal_lines.append({
                    'account_id': discount_account.id,
                    'debit': float(total_line_discount),
                    'credit': 0,
                    'description': f'Diskon Penjualan - {invoice_number}',
                })

        akun_um = um.akun_uang_muka(invoice.currency) if rincian_um else None
        for dpp_um, kurs_um, nomor_um in rincian_um:
            journal_lines.append({
                'account_id': akun_um,
                'debit': round(dpp_um * kurs_um, 2) if kurs != 1 else dpp_um,
                'credit': 0,
                'description': f'Pemakaian uang muka {nomor_um} - {invoice_number}',
                'uang_muka': dpp_um,
            })

        # Balance the journal against tax/discount deltas if subtotal of
        # credit lines doesn't already equal total_amount (tax_amount is
        # added on top of item lines, so route it to PPN Keluaran if set,
        # otherwise fold it into the last sales line to keep balance).
        credit_sum = sum(l['credit'] for l in journal_lines)
        debit_sum = sum(l.get('uang_muka', l['debit']) for l in journal_lines)
        imbalance = round(debit_sum - credit_sum, 2)
        if abs(imbalance) > 0.01:
            from models.finance import TaxAccountSettings
            tax_settings = get_or_create_singleton(TaxAccountSettings, commit=commit)
            if tax_settings.akun_ppn_keluaran_id and tax_amount and abs(imbalance - float(tax_amount)) < 0.01:
                journal_lines.append({
                    'account_id': tax_settings.akun_ppn_keluaran_id,
                    'debit': 0,
                    'credit': float(tax_amount),
                    'description': f'PPN Keluaran - {invoice_number}',
                })
            else:
                # Fallback: fold any remaining imbalance into the last line
                for line in reversed(journal_lines):
                    if line['credit'] > 0:
                        line['credit'] += imbalance
                        break

        if kurs != 1:
            from models.finance import TaxAccountSettings
            um.ke_rupiah(journal_lines, kurs, rincian_um, akun_um,
                         get_or_create_singleton(TaxAccountSettings, commit=False).akun_ppn_keluaran_id)
        journal_lines = [{k: v for k, v in l.items() if k != 'uang_muka'}
                         for l in journal_lines if l['debit'] or l['credit']]

        pending = PendingJournalEntry(
            workflow_id=None,
            entry_date=invoice.invoice_date.date() if hasattr(invoice.invoice_date, 'date') else invoice.invoice_date,
            description=f'Sales Invoice {invoice_number}',
            reference=invoice_number,
            lines=journal_lines,
            total_debit=sum(l['debit'] for l in journal_lines),
            total_credit=sum(l['credit'] for l in journal_lines),
            created_by=user_id,
        )
        db.session.add(pending)
        db.session.flush()
        post_pending_journal(pending.id, posted_by_user_id=user_id, reference_type='sales_invoice', reference_id=invoice.id)

        # Auto-apply any available customer deposit balance, then post
        # the reversal journal (deposit liability -> piutang) for
        # whatever amount was actually applied.
        # Saldo lama ini dalam Rupiah dan tidak dipakai di faktur valas.
        deposit_applied = apply_customer_deposit(invoice) if invoice.currency == 'IDR' else 0
        if deposit_applied > 0:
            sales_settings = get_or_create_singleton(SalesAccountSettings, commit=commit)
            if sales_settings.akun_uang_muka_pelanggan_id:
                reversal_lines = [
                    {
                        'account_id': sales_settings.akun_uang_muka_pelanggan_id,
                        'debit': float(deposit_applied),
                        'credit': 0,
                        'description': f'Pemakaian uang muka - {invoice_number}',
                    },
                    {
                        'account_id': ar_account_id,
                        'debit': 0,
                        'credit': float(deposit_applied),
                        'description': f'Pemakaian uang muka - {invoice_number}',
                    },
                ]
                reversal_pending = PendingJournalEntry(
                    workflow_id=None,
                    entry_date=invoice.invoice_date.date() if hasattr(invoice.invoice_date, 'date') else invoice.invoice_date,
                    description=f'Pemakaian Uang Muka - {invoice_number}',
                    reference=invoice_number,
                    lines=reversal_lines,
                    total_debit=deposit_applied,
                    total_credit=deposit_applied,
                    created_by=user_id,
                )
                db.session.add(reversal_pending)
                db.session.flush()
                post_pending_journal(reversal_pending.id, posted_by_user_id=user_id, reference_type='customer_deposit_usage', reference_id=invoice.id)

    if faktur_lama is not None and invoice.invoice_type == 'sales':
        db.session.flush()
        um.buang_versi_lama(faktur_lama, invoice, semula, batas_log, user_id)

    if commit:
        db.session.commit()
    return {
        'message': 'Invoice created',
        'invoice_id': invoice.id,
        'invoice_number': invoice_number,
        'deposit_applied': deposit_applied,
    }

@finance_bp.route('/payments', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_payments():
    """List Payment rows (2026-10-22: extended for the separate Penerimaan/
    Pembayaran list pages) - supports ?type=receipt|payment and
    ?date_from/date_to, and returns the Kas/Bank account + party name +
    notes needed for those pages' No Transaksi/Tanggal/Kas-Bank/
    Keterangan/Nilai columns, not just the bare fields the old shape had."""
    try:
        query = Payment.query
        payment_type = request.args.get('type')
        if payment_type in ('receipt', 'payment'):
            query = query.filter(Payment.payment_type == payment_type)
        source = request.args.get('source')
        if source == 'invoice':
            query = query.filter(db.or_(Payment.invoice_id.isnot(None), Payment.allocations.any()))
        elif source == 'kas':
            query = query.filter(Payment.invoice_id.is_(None), ~Payment.allocations.any())
        if request.args.get('bank_account_id', type=int):
            query = query.filter(Payment.bank_account_id == request.args.get('bank_account_id', type=int))
        date_from = request.args.get('date_from')
        date_to = request.args.get('date_to')
        if date_from:
            query = query.filter(Payment.payment_date >= date_from)
        if date_to:
            query = query.filter(Payment.payment_date <= date_to)

        if request.args.get('include_cancelled') not in ('1', 'true'):
            query = query.filter(Payment.status != 'cancelled')

        # Berapa yang TERSARING KELUAR oleh periodenya. Tanpa angka ini, sebuah
        # pembayaran yang tanggalnya di luar periode hilang tanpa jejak dan
        # terbaca seperti tidak pernah dicatat - PP/26/11/007 bertanggal 24 Des
        # tidak muncul sama sekali di daftar (Giwa, 2026-12-02).
        di_luar_periode = 0
        if date_from or date_to:
            tanpa_tanggal = Payment.query
            if payment_type in ('receipt', 'payment'):
                tanpa_tanggal = tanpa_tanggal.filter(Payment.payment_type == payment_type)
            if source == 'invoice':
                tanpa_tanggal = tanpa_tanggal.filter(db.or_(Payment.invoice_id.isnot(None),
                                                            Payment.allocations.any()))
            elif source == 'kas':
                tanpa_tanggal = tanpa_tanggal.filter(Payment.invoice_id.is_(None),
                                                     ~Payment.allocations.any())
            if request.args.get('bank_account_id', type=int):
                tanpa_tanggal = tanpa_tanggal.filter(
                    Payment.bank_account_id == request.args.get('bank_account_id', type=int))
            if request.args.get('include_cancelled') not in ('1', 'true'):
                tanpa_tanggal = tanpa_tanggal.filter(Payment.status != 'cancelled')
            di_luar_periode = tanpa_tanggal.count() - query.count()

        payments = query.order_by(Payment.payment_date.desc(), Payment.id.desc()).all()

        def party_name(p):
            if p.customer_id and p.customer:
                return p.customer.company_name
            if p.supplier_id and p.supplier:
                return p.supplier.company_name
            return p.paid_to or None

        # Payment has no `bank_account` relationship on the model - look
        # the referenced Account rows up in one batch instead of adding one
        # (avoids a migration/model change for a read-only list page).
        bank_account_ids = {p.bank_account_id for p in payments if p.bank_account_id}
        bank_accounts_by_id = {
            a.id: a for a in Account.query.filter(Account.id.in_(bank_account_ids)).all()
        } if bank_account_ids else {}

        return jsonify({
            'payments': [{
                'id': p.id,
                'payment_number': p.payment_number,
                'payment_type': p.payment_type,
                'payment_date': p.payment_date.isoformat(),
                'amount': float(p.amount),
                # Mata uang tidak pernah ikut dikirim, jadi transaksi USD
                # tampil seolah rupiah padahal datanya sudah USD - "muncul mata
                # uangnya masih Rp. Tp secara transaksi sudah USD"
                # (Giwa, 2026-12-07). Nilai rupiahnya ikut supaya dua-duanya
                # bisa ditampilkan berdampingan.
                'currency': (p.currency or 'IDR').upper(),
                # Kurs hanya berarti untuk transaksi non-rupiah; untuk rupiah
                # kolomnya memang berisi 1 dan menampilkannya cuma membingungkan.
                'exchange_rate': (float(p.exchange_rate)
                                  if p.exchange_rate and (p.currency or 'IDR').upper() != 'IDR'
                                  else None),
                'amount_idr': round(float(p.amount) * float(p.exchange_rate or 1), 2),
                'payment_method': p.payment_method,
                'bank_account': {
                    'code': bank_accounts_by_id[p.bank_account_id].account_code,
                    'name': bank_accounts_by_id[p.bank_account_id].account_name,
                } if p.bank_account_id in bank_accounts_by_id else None,
                'party_name': party_name(p),
                'invoice_numbers': [a.invoice.invoice_number for a in p.allocations if a.invoice]
                                   or ([p.invoice.invoice_number] if p.invoice else []),
                'account_lines': len(p.lines),
                'paid_to': p.paid_to,
                'notes': p.notes,
                'reference_number': p.reference_number,
                'status': p.status,
            } for p in payments],
            'di_luar_periode': di_luar_periode,
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@finance_bp.route('/payments/next-number', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def payment_next_number():
    from utils.helpers import peek_number
    if request.args.get('kind') == 'ap':   # Pembayaran Pembelian (utang): PP/26/11/001, terpisah dari Kas/Bank (PAY-)
        return jsonify({'next_number': peek_number('PP', Payment, 'payment_number', style='slashed')}), 200
    prefix = 'RCP' if request.args.get('type') == 'receipt' else 'PAY'
    return jsonify({'next_number': peek_number(prefix, Payment, 'payment_number')}), 200



def _record_payment_edit_history(old_payment, new_payment, old_snapshot, data, user_id):
    """Ubah = void + buat ulang. Riwayat dipindah ke transaksi baru supaya yang terlihat satu transaksi dengan riwayat perubahan."""
    import json
    from models.settings_extended import AuditLog
    new_pd = new_payment.payment_date
    new_snapshot = {
        'Tanggal': new_pd.date().isoformat() if hasattr(new_pd, 'date') else str(new_pd),
        'Jumlah': float(new_payment.amount or 0), 'Metode': new_payment.payment_method,
        'No. Referensi': new_payment.reference_number, 'Kas/Bank': new_payment.bank_account_id,
        'Dibayarkan kepada': new_payment.paid_to, 'Catatan': new_payment.notes,
        'Pihak': new_payment.customer_id or new_payment.supplier_id,
        'Faktur': sorted(f"{a['invoice_id']}:{float(Decimal(str(a['amount'])))}" for a in (data.get('allocations') or [])),
    }
    old_v, new_v = {}, {}
    for k, v in old_snapshot.items():
        if new_snapshot.get(k) != v:
            old_v[k] = v
            new_v[k] = new_snapshot.get(k)
    def _pretty(k, v):
        if k == 'Kas/Bank' and v:
            acc = db.session.get(Account, v)
            return f'{acc.account_code} - {acc.account_name}' if acc else v
        if k == 'Faktur' and isinstance(v, list):
            out = []
            for item in v:
                iid, amt = item.split(':')
                inv = db.session.get(Invoice, int(iid))
                out.append(f"{inv.invoice_number if inv else iid}: {float(amt):,.0f}")
            return ', '.join(out) or '-'
        if k == 'Pihak' and v:
            from models.sales import Customer
            from models.purchasing import Supplier
            c = db.session.get(Customer, v) if new_payment.customer_id else db.session.get(Supplier, v)
            return (getattr(c, 'company_name', None) or getattr(c, 'name', None) or v) if c else v
        return v
    old_v = {k: _pretty(k, v) for k, v in old_v.items()}
    new_v = {k: _pretty(k, v) for k, v in new_v.items()}
    AuditLog.query.filter_by(resource_type='payments', resource_id=str(old_payment.id)).update({'resource_id': str(new_payment.id)})
    from models.record_attachment import RecordAttachment
    RecordAttachment.query.filter_by(entity_type='payment', entity_id=old_payment.id).update({'entity_id': new_payment.id})
    db.session.add(AuditLog(
        user_id=user_id, action='update', resource_type='payments', resource_id=str(new_payment.id),
        old_values=json.dumps(old_v, default=str), new_values=json.dumps(new_v, default=str),
        request_method='POST', request_url=request.url, status='success', timestamp=datetime.utcnow(),
    ))
    db.session.flush()


def _line_party_name(line):
    if not line.party_type or not line.party_id:
        return None
    from models.purchasing import Supplier
    from models.sales import Customer
    p = db.session.get(Supplier if line.party_type == 'supplier' else Customer, line.party_id)
    return p.company_name if p else None


def _void_payment_core(payment, user_id, reason):
    """Shared by void_payment() and the edit ("Ubah") flow. Returns
    (error_response, status) when it refuses, else None. Does not commit."""
    if payment.status == 'cancelled':
        return jsonify({'error': 'Payment sudah dalam status cancelled'}), 400

    from models.finance import BankStatementLine
    matched_entry_ids = [e.id for e in AccountingEntry.query.filter_by(
        reference_type='payment', reference_id=payment.id, status='posted',
    ).with_entities(AccountingEntry.id).all()]
    if matched_entry_ids and BankStatementLine.query.filter(
        BankStatementLine.matched_accounting_entry_id.in_(matched_entry_ids)
    ).first():
        return jsonify({
            'error': 'Payment ini sudah dicocokkan (matched) di Rekonsiliasi '
                     'Bank. Batalkan pencocokannya dulu di halaman Bank '
                     'Reconciliation sebelum bisa void payment ini.'
        }), 400

    from utils.finance_helpers import is_period_locked, reverse_accounting_entries, resolve_payment_sap_bucket
    if is_period_locked(payment.payment_date, transaction_type='payment', sap_bucket=resolve_payment_sap_bucket(payment)):
        return jsonify({
            'error': f'Periode {payment.payment_date.strftime("%Y-%m")} sudah '
                     'ditutup (period-close). Tidak bisa void payment di periode ini.'
        }), 400

    reverse_accounting_entries(
        reference_type='payment',
        reference_id=payment.id,
        entry_date=get_local_now().date(),
        user_id=user_id,
        description=f'Void payment {payment.payment_number}' + (f' - {reason}' if reason else ''),
    )

    allocs = [(a.invoice_id, float(a.amount)) for a in payment.allocations]
    if not allocs and payment.invoice_id:
        allocs = [(payment.invoice_id, float(payment.amount or 0))]
    for inv_id, amt in allocs:
        invoice = db.session.get(Invoice, inv_id)
        if invoice:
            invoice.paid_amount = max(0, float(invoice.paid_amount or 0) - amt)
            credit = float(getattr(invoice, 'credit_applied', 0) or 0)
            invoice.balance_due = max(0.0, float(invoice.total_amount or 0) - invoice.paid_amount - credit)
            if invoice.status != 'cancelled':
                if invoice.paid_amount <= 0 and credit <= 0:
                    invoice.status = 'sent' if invoice.invoice_type == 'sales' else 'draft'
                elif invoice.balance_due > 0:
                    invoice.status = 'partial'
                else:
                    invoice.status = 'paid'

    payment.status = 'cancelled'
    payment.voided_by = user_id
    payment.voided_at = get_local_now()
    payment.void_reason = reason
    return None


@finance_bp.route('/payments', methods=['POST'])
@jwt_required()
@require_permission('finance.create')
def create_payment():
    return create_payment_core(request.get_json(), get_jwt_identity())


def create_payment_core(data, user_id, commit=True):
    """Record a payment. Three shapes (2026-10-24):
    - allocations=[{invoice_id, amount}, ...]: one Penerimaan Piutang /
      Pembayaran Hutang settling several invoices (legacy single
      invoice_id + amount is normalized into one allocation).
    - lines=[{account_id, amount, description}, ...]: standalone Kas/Bank
      transaction split over several accounts (legacy contra_account_id +
      amount is normalized into one line).
    Total amount is always derived server-side from the allocations/lines."""
    try:
        allocations_in = data.get('allocations') or (
            [{'invoice_id': data['invoice_id'], 'amount': data['amount']}] if data.get('invoice_id') else []
        )
        lines_in = data.get('lines') or (
            [{'account_id': data['contra_account_id'], 'amount': data['amount'], 'description': data.get('notes')}]
            if data.get('contra_account_id') and not allocations_in else []
        )
        if allocations_in and lines_in:
            return jsonify({'error': 'Pilih salah satu: alokasi ke invoice ATAU akun lawan, tidak boleh keduanya'}), 400
        # Selisih pada pembayaran faktur (pembulatan, uang muka, diskon...): tiap baris ke satu akun.
        # Nilai positif menambah kas keluar/masuk di atas total faktur, negatif menguranginya (diskon).
        adjustments_in = data.get('adjustments') or []
        if adjustments_in and not allocations_in:
            return jsonify({'error': 'Selisih hanya bisa dipakai bersama faktur yang dilunasi'}), 400
        if not allocations_in and not lines_in:
            return jsonify({'error': 'Minimal satu invoice atau satu akun lawan wajib diisi'}), 400
        if not data.get('bank_account_id'):
            return jsonify({'error': 'bank_account_id is required'}), 400

        items = allocations_in or lines_in
        # Seperti Accurate Online: nilai tiap baris (alokasi faktur maupun akun lawan) boleh negatif, tidak boleh 0.
        # Alokasi negatif membalik sebagian pelunasan faktur yang sudah dibayar (mis. pengembalian kelebihan).
        if any(Decimal(str(i.get('amount') or 0)) == 0 for i in items):
            return jsonify({'error': 'Setiap baris tidak boleh bernilai 0'}), 400
        if any(Decimal(str(i.get('amount') or 0)) == 0 for i in adjustments_in):
            return jsonify({'error': 'Setiap baris selisih tidak boleh bernilai 0'}), 400
        total_amount = sum((Decimal(str(i['amount'])) for i in items + adjustments_in), Decimal('0'))
        if data.get('amount') is not None and abs(Decimal(str(data['amount'])) - total_amount) > Decimal('0.01'):
            return jsonify({'error': f'Nilai total (Rp{float(data["amount"]):,.2f}) tidak sama dengan jumlah rincian (Rp{float(total_amount):,.2f})'}), 400

        bank_account = db.session.get(Account, data['bank_account_id'])
        if not bank_account or not bank_account.is_cash_bank or bank_account.is_header:
            return jsonify({'error': 'bank_account_id must reference a Kas/Bank account'}), 400

        # Akun kontrol piutang/hutang hanya boleh berubah lewat faktur (agar
        # daftar piutang/hutang selalu sinkron dengan buku besar).
        from utils.coa_roles import CoaRoles
        _roles = CoaRoles()
        for l in lines_in + adjustments_in:
            acc = db.session.get(Account, l.get('account_id')) if l.get('account_id') else None
            if not acc:
                return jsonify({'error': 'Akun pada rincian tidak ditemukan'}), 400
            if acc.is_header:
                return jsonify({'error': f'Akun {acc.account_code} adalah akun induk (header), pilih akun detail'}), 400
            if _roles.is_control(acc):
                return jsonify({'error': f'Akun {acc.account_code} - {acc.account_name} adalah akun kontrol Piutang/Hutang. '
                                         'Gunakan form Penerimaan Penjualan / Pembayaran Pembelian dengan memilih faktur.'}), 400

        # Edit ("Ubah") = void the old payment and create a replacement in one
        # transaction; amounts the old one holds count as available balance.
        replace_id = data.get('replace_payment_id')
        old_payment = db.session.get(Payment, replace_id) if replace_id else None
        if replace_id and not old_payment:
            return jsonify({'error': 'Payment yang akan diubah tidak ditemukan'}), 404
        released = {}
        if old_payment:
            for a in old_payment.allocations:
                released[a.invoice_id] = released.get(a.invoice_id, Decimal('0')) + Decimal(str(a.amount))

        manual_number = (data.get('payment_number') or '').strip()
        keep_number = old_payment.payment_number if old_payment else None
        if manual_number and manual_number != keep_number and Payment.query.filter_by(payment_number=manual_number).first():
            return jsonify({'error': f'Nomor bukti {manual_number} sudah dipakai'}), 400

        # Resolve invoices; all must share direction and party.
        invoices = []
        if allocations_in:
            invoice_ids = [a['invoice_id'] for a in allocations_in]
            if len(set(invoice_ids)) != len(invoice_ids):
                return jsonify({'error': 'Invoice yang sama tidak boleh dipilih dua kali'}), 400
            for a in allocations_in:
                inv = db.session.query(Invoice).filter_by(id=a['invoice_id']).with_for_update().first()
                if not inv:
                    return jsonify({'error': f'Invoice id {a["invoice_id"]} tidak ditemukan'}), 404
                if inv.status == 'cancelled':
                    return jsonify({'error': f'Invoice {inv.invoice_number} sudah dibatalkan'}), 400
                balance = Decimal(str(inv.balance_due or 0)) + released.get(inv.id, Decimal('0'))
                already_paid = Decimal(str(inv.paid_amount or 0)) - released.get(inv.id, Decimal('0'))
                amount_in = Decimal(str(a['amount']))
                if amount_in > balance + Decimal('0.01'):
                    return jsonify({
                        'error': f'Jumlah untuk {inv.invoice_number} (Rp{float(a["amount"]):,.2f}) melebihi sisa tagihan (Rp{float(balance):,.2f})'
                    }), 400
                if amount_in < 0 and -amount_in > max(already_paid, Decimal('0')) + Decimal('0.01'):
                    return jsonify({
                        'error': f'Jumlah negatif untuk {inv.invoice_number} (Rp{float(amount_in):,.2f}) melebihi yang sudah dibayar (Rp{float(max(already_paid, Decimal("0"))):,.2f})'
                    }), 400
                invoices.append(inv)
            if len({i.invoice_type for i in invoices}) > 1:
                return jsonify({'error': 'Invoice penjualan dan pembelian tidak boleh dicampur dalam satu pembayaran'}), 400
            if len({(i.customer_id, i.supplier_id) for i in invoices}) > 1:
                return jsonify({'error': 'Semua invoice dalam satu pembayaran harus milik customer/supplier yang sama'}), 400
            foreign_currencies = {(i.currency or 'IDR') for i in invoices if (i.currency or 'IDR') != 'IDR'}
            if foreign_currencies and (len(foreign_currencies) > 1 or any((i.currency or 'IDR') == 'IDR' for i in invoices)):
                return jsonify({'error': 'Invoice valas hanya boleh dibayar bersama invoice bermata uang yang sama (tidak boleh dicampur dengan Rupiah atau valas lain)'}), 400

        customer_id = data.get('customer_id') or (invoices[0].customer_id if invoices else None)
        supplier_id = data.get('supplier_id') or (invoices[0].supplier_id if invoices else None)
        if invoices:
            payment_type = 'receipt' if invoices[0].invoice_type == 'sales' else 'payment'
        else:
            payment_type = data.get('payment_type') or 'payment'

        from utils.finance_helpers import is_period_locked
        payment_date_parsed = datetime.fromisoformat(data['payment_date'])
        payment_bucket = 'D' if customer_id is not None else ('K' if supplier_id is not None else None)
        if is_period_locked(payment_date_parsed.date() if hasattr(payment_date_parsed, 'date') else payment_date_parsed,
                             transaction_type='payment', sap_bucket=payment_bucket):
            return jsonify({'error': f'Periode {payment_date_parsed.strftime("%Y-%m")} sudah ditutup (period-close). Tidak bisa mencatat pembayaran di periode ini.'}), 400

        old_snapshot = None
        if old_payment:
            old_snapshot = {
                'Tanggal': old_payment.payment_date.date().isoformat() if hasattr(old_payment.payment_date, 'date') else str(old_payment.payment_date),
                'Jumlah': float(old_payment.amount or 0), 'Metode': old_payment.payment_method,
                'No. Referensi': old_payment.reference_number, 'Kas/Bank': old_payment.bank_account_id,
                'Dibayarkan kepada': old_payment.paid_to, 'Catatan': old_payment.notes,
                'Pihak': old_payment.customer_id or old_payment.supplier_id,
                'Faktur': sorted(f'{al.invoice_id}:{float(al.amount)}' for al in old_payment.allocations),
            }
        if old_payment:
            err = _void_payment_core(old_payment, user_id, f'Diubah menjadi transaksi baru')
            if err:
                return err
            db.session.flush()
            # Transaksi pengganti mempertahankan nomor bukti lama; yang di-void diberi akhiran -V<n> agar nomor tetap unik.
            if not manual_number or manual_number == keep_number:
                manual_number = keep_number
                n = Payment.query.filter(Payment.payment_number.like(f'{keep_number}-V%')).count() + 1
                old_payment.payment_number = f'{keep_number}-V{n}'
                db.session.flush()
            for inv in invoices:
                db.session.refresh(inv)

        # RCP- for Penerimaan, PAY- for Pembayaran (separate number series).
        # Periodenya mengikuti TANGGAL pembayaran, bukan bulan berjalan: dulu
        # pembayaran yang dibackdate ke bulan lalu tetap bernomor bulan ini
        # (masukan Giwa, 2026-12-02).
        if not manual_number and invoices and payment_type == 'payment':
            payment_number = generate_number('PP', Payment, 'payment_number', style='slashed',
                                             tanggal=payment_date_parsed)   # Pembayaran Pembelian (utang)
        else:
            payment_number = manual_number or generate_number(
                'RCP' if payment_type == 'receipt' else 'PAY', Payment, 'payment_number',
                tanggal=payment_date_parsed)

        bank_acc = db.session.get(Account, data.get('bank_account_id')) if data.get('bank_account_id') else None
        bank_ccy = ((bank_acc.currency if bank_acc else None) or 'IDR').upper()
        fx_rate = None
        if bank_ccy != 'IDR':
            if invoices:
                if any((i.currency or 'IDR').upper() != bank_ccy for i in invoices):
                    db.session.rollback()
                    return jsonify({'error': f'Akun kas/bank {bank_acc.account_code} bermata uang {bank_ccy}; faktur yang dibayar harus bermata uang {bank_ccy} juga'}), 400
            else:
                try:
                    fx_rate = float(data.get('exchange_rate') or 0)
                except (TypeError, ValueError):
                    fx_rate = 0
                if not fx_rate:
                    from utils.exchange_rates import get_current_rate
                    fx_rate = get_current_rate(f'{bank_ccy}_IDR') or 0
                if fx_rate <= 0:
                    db.session.rollback()
                    return jsonify({'error': f'Kurs {bank_ccy} ke IDR belum tersedia. Isi kurs pada transaksi.'}), 400

        payment = Payment(
            payment_number=payment_number,
            payment_date=payment_date_parsed,
            payment_type=payment_type,
            invoice_id=invoices[0].id if len(invoices) == 1 else None,
            customer_id=customer_id,
            supplier_id=supplier_id,
            payment_method=data['payment_method'],
            amount=total_amount,
            reference_number=data.get('reference_number'),
            bank_account_id=data['bank_account_id'],
            contra_account_id=lines_in[0]['account_id'] if len(lines_in) == 1 else None,
            paid_to=((data.get('paid_to') or '').strip()[:200] or None) if lines_in else None,
            notes=data.get('notes'),
            received_by=user_id
        )
        if invoices and (invoices[0].currency or 'IDR') != 'IDR':
            payment.currency = invoices[0].currency
        if fx_rate:
            payment.currency = bank_ccy
            payment.exchange_rate = fx_rate
        db.session.add(payment)
        db.session.flush()

        if old_payment and old_snapshot is not None:
            _record_payment_edit_history(old_payment, payment, old_snapshot, data, user_id)
            from utils.finance_helpers import purge_cancelled_payment
            from models.record_attachment import RecordAttachment
            RecordAttachment.query.filter_by(entity_type='payment', entity_id=old_payment.id).update({'entity_id': payment.id})
            purge_cancelled_payment(old_payment)   # pembayaran lama hasil Ubah tidak disimpan; perubahannya ada di Riwayat

        from utils.finance_helpers import (
            resolve_accounts_receivable, resolve_accounts_payable, post_pending_journal, fx_difference_line
        )
        from models.approval_workflow import PendingJournalEntry
        from models.finance import PaymentAllocation, PaymentLine

        total = float(total_amount)
        is_receipt = payment_type == 'receipt'
        lines = []
        ap_idr_total = 0.0
        adj_idr_total = 0.0   # baris selisih faktur valas, dalam Rupiah
        kurs_faktur = 1.0
        if invoices:
            for inv, a in zip(invoices, allocations_in):
                amt = float(Decimal(str(a['amount'])))
                db.session.add(PaymentAllocation(payment_id=payment.id, invoice_id=inv.id, amount=amt))
                inv.paid_amount = float(inv.paid_amount or 0) + amt
                inv.balance_due = float(inv.balance_due or 0) - amt
                if inv.balance_due <= 0.005:
                    inv.balance_due = 0
                    inv.status = 'paid'
                elif inv.paid_amount > 0.005:
                    inv.status = 'partial'
                else:
                    inv.paid_amount = 0
                    inv.status = 'sent' if inv.invoice_type == 'sales' else 'draft'
                if inv.invoice_type == 'sales':
                    # Piutang valas dibukukan dalam Rupiah dengan kurs faktur, sama seperti hutang valas.
                    ar_idr = round(amt * float(inv.exchange_rate or 1), 2) if (inv.currency or 'IDR') != 'IDR' else amt
                    ap_idr_total += ar_idr
                    lines.append({'account_id': resolve_accounts_receivable(inv.customer_id), 'debit': -ar_idr if ar_idr < 0 else 0, 'credit': ar_idr if ar_idr > 0 else 0,
                                  'description': f'Pelunasan piutang - {inv.invoice_number}' if amt > 0 else f'Pembalikan pelunasan piutang - {inv.invoice_number}'})
                else:
                    # Hutang valas dibukukan dalam Rupiah dengan kurs saat faktur; amt ada dalam mata uang faktur.
                    ap_idr = round(amt * float(inv.exchange_rate or 1), 2) if (inv.currency or 'IDR') != 'IDR' else amt
                    ap_idr_total += ap_idr
                    lines.append({'account_id': resolve_accounts_payable(inv.supplier_id), 'debit': ap_idr if ap_idr > 0 else 0, 'credit': -ap_idr if ap_idr < 0 else 0,
                                  'description': f'Pelunasan hutang - {inv.invoice_number}' if ap_idr > 0 else f'Pembalikan pelunasan hutang - {inv.invoice_number}'})
            memo = f'Payment {payment.payment_number} - ' + ', '.join(i.invoice_number for i in invoices)
            # Faktur valas: baris selisih diketik dalam mata uang faktur. Pemakaian uang
            # muka dinilai dengan kurs saat uang mukanya dibayar (terlama dulu), baris
            # lain dengan kurs faktur; bedanya ke Selisih Kurs (Pak Giwa, 2026-12-18).
            from utils.uang_muka_lainnya import akun_uang_muka, antrean_pihak, pakai
            fx_inv = (invoices[0].currency or 'IDR').upper() != 'IDR'
            alloc_sum = sum(float(Decimal(str(a['amount']))) for a in allocations_in)
            kurs_faktur = (ap_idr_total / alloc_sum) if fx_inv and abs(alloc_sum) > 0.005 else 1.0
            antrean_um = {}
            for l in adjustments_in:
                amt = float(Decimal(str(l['amount'])))
                ptype, pid = None, None
                if l.get('party_type') in ('supplier', 'customer') and l.get('party_id'):
                    ptype, pid = l['party_type'], int(l['party_id'])
                elif supplier_id or customer_id:
                    ptype, pid = ('supplier', supplier_id) if supplier_id else ('customer', customer_id)
                nilai = amt
                if fx_inv:
                    acc_adj = db.session.get(Account, l['account_id'])
                    if amt < 0 and ptype and akun_uang_muka(acc_adj):
                        kunci = (ptype, pid, acc_adj.id)
                        if kunci not in antrean_um:   # dibaca sebelum baris ini ditambahkan
                            antrean_um[kunci] = antrean_pihak(ptype, pid, acc_adj.id, invoices[0].currency)
                        idr, _ = pakai(antrean_um[kunci], -amt, kurs_faktur)
                        nilai = -idr
                    else:
                        nilai = round(amt * kurs_faktur, 2)
                    adj_idr_total += nilai
                db.session.add(PaymentLine(payment_id=payment.id, account_id=l['account_id'], amount=amt, description=l.get('description'),
                                           party_type=ptype, party_id=pid))
                if is_receipt:
                    dr, cr = (0, nilai) if nilai > 0 else (-nilai, 0)
                else:
                    dr, cr = (nilai, 0) if nilai > 0 else (0, -nilai)
                lines.append({'account_id': l['account_id'], 'debit': dr, 'credit': cr,
                              'description': l.get('description') or f'Selisih pembayaran - {payment.payment_number}'})
        else:
            idr_signed_sum = 0.0
            for l in lines_in:
                amt = float(Decimal(str(l['amount'])))
                desc = l.get('description') or payment.notes or f'{"Penerimaan" if is_receipt else "Pembayaran"} - {payment.payment_number}'
                ptype, pid, pname = None, None, None
                if l.get('party_type') in ('supplier', 'customer') and l.get('party_id'):
                    from models.purchasing import Supplier
                    from models.sales import Customer
                    party = db.session.get(Supplier if l['party_type'] == 'supplier' else Customer, int(l['party_id']))
                    if not party:
                        db.session.rollback()
                        return jsonify({'error': 'Pemasok/pelanggan pada rincian akun tidak ditemukan'}), 400
                    ptype, pid, pname = l['party_type'], party.id, party.company_name
                    desc = f'{desc} - {pname}'
                db.session.add(PaymentLine(payment_id=payment.id, account_id=l['account_id'], amount=amt, description=l.get('description'),
                                           party_type=ptype, party_id=pid))
                if is_receipt:
                    dr, cr = (0, amt) if amt > 0 else (-amt, 0)
                else:
                    dr, cr = (amt, 0) if amt > 0 else (0, -amt)
                if fx_rate:
                    dr, cr = round(dr * fx_rate, 2), round(cr * fx_rate, 2)
                    idr_signed_sum += round(amt * fx_rate, 2)
                lines.append({'account_id': l['account_id'], 'debit': dr, 'credit': cr, 'description': desc})
            if fx_rate:
                total = idr_signed_sum
            memo = payment.notes or f'Payment {payment.payment_number}'

        if invoices and payment.currency != 'IDR':
            # Valas: kas keluar = Rupiah yang benar-benar dibayar (amount_idr); default = nilai hutang
            # (tanpa selisih). Beda keduanya masuk Laba/Rugi Selisih Kurs.
            ap_idr_total = round(ap_idr_total, 2)
            tunai_valas = float(total_amount)   # uang yang benar-benar bergerak, mata uang faktur
            if data.get('amount_idr') is not None and abs(tunai_valas) > 0.005:
                if float(data['amount_idr']) == 0 or (float(data['amount_idr']) > 0) != (tunai_valas > 0):
                    db.session.rollback()
                    return jsonify({'error': 'amount_idr tidak boleh 0 dan harus searah dengan nilai hutang'}), 400
                total = round(float(data['amount_idr']), 2)
            elif not adjustments_in:
                total = ap_idr_total
            else:
                total = round(tunai_valas * kurs_faktur, 2)
            # Yang melunasi = kas + potongan (baris selisih negatif menambah pelunasan).
            setara = round(total - adj_idr_total, 2)
            # Penerimaan: uang masuk lebih besar dari piutang = laba, kebalikan dari pembayaran.
            fx_line = (fx_difference_line(ap_idr_total, setara, f'Selisih kurs penerimaan - {payment.payment_number}')
                       if is_receipt else
                       fx_difference_line(setara, ap_idr_total, f'Selisih kurs pelunasan - {payment.payment_number}'))
            if fx_line:
                lines.append(fx_line)
        elif data.get('amount_idr') is not None:
            db.session.rollback()
            return jsonify({'error': 'amount_idr hanya untuk pembayaran invoice valas'}), 400

        bank_in = is_receipt if total >= 0 else not is_receipt   # total bersih negatif membalik arah kas/bank
        if abs(total) > 0.005:   # total bersih 0 (baris plus/minus saling meniadakan): tidak ada pergerakan kas, jurnal hanya antar akun rincian
            lines.append({
                'account_id': data['bank_account_id'],
                'debit': abs(total) if bank_in else 0,
                'credit': 0 if bank_in else abs(total),
                'description': f'{"Penerimaan" if is_receipt else "Pembayaran"} - {payment.payment_number}',
            })

        journal_total = round(sum(l['debit'] for l in lines), 2)
        pending = PendingJournalEntry(
            workflow_id=None,
            entry_date=payment.payment_date,
            description=memo,
            reference=payment.payment_number,
            lines=lines,
            total_debit=journal_total,
            total_credit=journal_total,
            created_by=user_id,
        )
        db.session.add(pending)
        db.session.flush()
        post_pending_journal(pending.id, posted_by_user_id=user_id, reference_type='payment', reference_id=payment.id)

        if commit:
            db.session.commit()
        else:
            db.session.flush()      # dry run (import preview): the caller rolls everything back
        return jsonify({'message': 'Payment recorded', 'payment_id': payment.id, 'payment_number': payment.payment_number}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


def _void_invoice_core(invoice, user_id, reason):
    """Void faktur (jurnal dibalik, jumlah tagih PO dikembalikan, GRN otomatis dibatalkan). Mengembalikan (pesan_error, status) atau None.
    Tidak melakukan commit. Dipakai route void dan alur "Ubah faktur pembelian"."""
    if invoice.status == 'cancelled':
        return ('Invoice sudah dalam status cancelled', 400)

    if float(invoice.paid_amount or 0) > 0:
        return ('Invoice ini sudah punya pembayaran. Void Payment-nya '
                     'terlebih dahulu lewat /api/finance/payments/<id>/void '
                     'sebelum bisa void invoice ini.', 400)

    from utils.finance_helpers import is_period_locked, reverse_accounting_entries

    invoice_transaction_type = 'sales_invoice' if invoice.invoice_type == 'sales' else 'purchase_invoice'
    if is_period_locked(invoice.invoice_date, transaction_type=invoice_transaction_type):
        return (f'Periode {invoice.invoice_date.strftime("%Y-%m")} sudah '
                     'ditutup (period-close). Tidak bisa void invoice di periode ini.', 400)



    if invoice.invoice_type == 'sales':
        from utils import uang_muka_penjualan as um
        dipakai = um.dipakai_di(invoice.id)
        if dipakai:
            nomor = ', '.join(sorted({u.invoice.invoice_number for u in dipakai}))
            return (f'Invoice DP ini sudah dipotongkan di faktur {nomor}. Batalkan faktur itu dulu.', 400)
        # Uang muka yang dipakai faktur ini kembali tersedia.
        for u in um.pemakaian(invoice.id):
            db.session.delete(u)
        db.session.flush()

    reverse_accounting_entries(
        reference_type=invoice_transaction_type,
        reference_id=invoice.id,
        entry_date=get_local_now().date(),
        user_id=user_id,
        description=f'Void invoice {invoice.invoice_number}' + (f' - {reason}' if reason else ''),
    )

    # Faktur pembelian: kembalikan qty yang sudah ditagih pada baris PO,
    # supaya baris itu bisa ditagih ulang dan 3-way match tidak terkunci
    # oleh faktur yang sudah dibatalkan.
    if invoice.invoice_type == 'purchase':
        # Selisih kurs faktur yang sempat dipindah ke nilai penerimaan GRN dicabut lagi.
        from utils import kurs_faktur_pembelian
        kurs_faktur_pembelian.terapkan_ke_stok(invoice, -1)
        from models import PurchaseOrderItem
        for it in invoice.items:
            if it.po_item_id:
                poi = db.session.get(PurchaseOrderItem, it.po_item_id)
                if poi:
                    poi.quantity_invoiced = max(0.0, float(poi.quantity_invoiced or 0) - float(it.quantity or 0))

    if invoice.invoice_type == 'purchase' and invoice.purchase_order_id:
        # GRN otomatis (jasa/biaya) dari faktur ini ikut dibatalkan supaya jumlah diterima PO kembali.
        from models.purchasing import GoodsReceivedNote
        from routes.purchasing import _sync_po_received
        auto = GoodsReceivedNote.query.filter(GoodsReceivedNote.po_id == invoice.purchase_order_id,
                                              GoodsReceivedNote.notes == f'Otomatis dari faktur pembelian {invoice.invoice_number}').all()
        for g in auto:
            g.status = 'rejected'
        db.session.flush()
        if auto:
            _sync_po_received(invoice.purchase_order_id)

    invoice.status = 'cancelled'
    invoice.balance_due = 0
    invoice.voided_by = user_id
    invoice.voided_at = get_local_now()
    invoice.void_reason = reason

    return None


@finance_bp.route('/invoices/<int:id>/void', methods=['POST'])
@jwt_required()
@require_permission('finance.create', 'invoices.create')
def void_invoice(id):
    """Void Sales Invoice atau Purchase Invoice (Fase 3 audit fix, 2026-09-30).

    Sebelumnya tidak ada endpoint void sama sekali untuk Invoice - satu-
    satunya cara "membatalkan" invoice adalah mengubah status langsung di
    DB, tanpa jurnal pembalik, sehingga Piutang/Hutang di GL tetap seolah
    invoice itu masih berlaku.

    Aturan:
    - Hanya invoice berstatus valid (bukan sudah 'cancelled') yang bisa
      di-void.
    - Invoice yang sudah punya Payment (paid_amount > 0) ditolak - Payment-
      nya harus di-void dulu lewat /payments/<id>/void.
    - Periode terkunci (is_period_locked) menolak void.
    - Jurnal pembalik dibuat lewat reverse_accounting_entries() terhadap
      reference_type 'sales_invoice' (dibuat routes/finance.py::create_invoice)
      atau 'purchase_invoice' (dibuat routes/purchase_invoice.py::create_purchase_invoice).
    """
    try:
        user_id = get_jwt_identity()
        invoice = db.session.get(Invoice, id)
        if not invoice:
            return jsonify({'error': 'Invoice tidak ditemukan'}), 404

        data = request.get_json(silent=True) or {}
        number = invoice.invoice_number
        # Sales may cancel the sales invoices they issue. Theirs stays on record with its reversing
        # journal and reason, so Finance can see it; only Finance's own cancellation purges the invoice.
        from utils.auth_decorators import has_permission
        by_finance = has_permission('finance.create')
        if not by_finance:
            if invoice.invoice_type != 'sales':
                return jsonify({'error': 'Faktur pembelian hanya bisa dibatalkan oleh Finance'}), 403
            if not str(data.get('reason') or '').strip():
                return jsonify({'error': 'Alasan pembatalan wajib diisi'}), 400
        err = _void_invoice_core(invoice, user_id, data.get('reason'))
        if err:
            return jsonify({'error': err[0]}), err[1]

        from utils.finance_helpers import purge_cancelled_invoice
        from models.purchasing import GoodsReceivedNote, GRNItem
        auto_grns = GoodsReceivedNote.query.filter(GoodsReceivedNote.notes == f'Otomatis dari faktur pembelian {number}',
                                                   GoodsReceivedNote.status == 'rejected').all()
        purged = by_finance and purge_cancelled_invoice(invoice)   # transaksi yang dibatalkan tidak disimpan
        if purged:
            for g in auto_grns:
                GRNItem.query.filter_by(grn_id=g.id).delete()
                db.session.delete(g)
        db.session.commit()
        return jsonify({'message': f'Invoice {number} berhasil dibatalkan' + (' dan dihapus' if purged else ''), 'deleted': purged}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/payments/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_payment_detail(id):
    """Single-payment detail view (fix_report_3.md Fase 20, 2026-10-05).

    Never existed before - GET /payments only ever returned the flat list
    shape, and the frontend route /finance/payments/:id was wired to
    PaymentForm, which ignores its own :id param entirely and always
    renders a blank "Record Payment" create form. Found while screenshotting
    the Payment for the WETKINS BABY BLUE E2E chain for the verification
    report - a real dead end, not a gap that happened to not need a
    screenshot. Added this detail endpoint + PaymentDetail.tsx so the route
    actually shows something when given an id."""
    try:
        payment = db.session.get(Payment, id)
        if not payment:
            return jsonify({'error': 'Payment tidak ditemukan'}), 404

        bank_account = db.session.get(Account, payment.bank_account_id) if payment.bank_account_id else None

        gl_entries = AccountingEntry.query.filter_by(
            reference_type='payment', reference_id=payment.id
        ).all()

        return jsonify({
            'id': payment.id,
            'payment_number': payment.payment_number,
            'payment_type': payment.payment_type,
            'payment_date': payment.payment_date.isoformat() if payment.payment_date else None,
            'amount': float(payment.amount or 0),
            'currency': payment.currency,
            'payment_method': payment.payment_method,
            'reference_number': payment.reference_number,
            'status': payment.status,
            'paid_to': payment.paid_to,
            'notes': payment.notes,
            'invoice_id': payment.invoice_id,
            'invoice_number': payment.invoice.invoice_number if payment.invoice else None,
            'invoice_total_amount': float(payment.invoice.total_amount) if payment.invoice and payment.invoice.total_amount is not None else None,
            'invoice_status': payment.invoice.status if payment.invoice else None,
            'customer_id': payment.customer_id,
            'customer_name': payment.customer.company_name if payment.customer else None,
            'supplier_id': payment.supplier_id,
            'supplier_name': payment.supplier.company_name if payment.supplier else None,
            'bank_account_id': payment.bank_account_id,
            'bank_account_name': bank_account.account_name if bank_account else None,
            'bank_account_code': bank_account.account_code if bank_account else None,
            'received_by_name': payment.received_by_user.full_name if payment.received_by_user else None,
            'created_at': payment.created_at.isoformat() if payment.created_at else None,
            'voided_by': payment.voided_by,
            'voided_at': payment.voided_at.isoformat() if payment.voided_at else None,
            'void_reason': payment.void_reason,
            'allocations': [{
                'invoice_id': a.invoice_id,
                'invoice_number': a.invoice.invoice_number if a.invoice else None,
                'invoice_total_amount': float(a.invoice.total_amount) if a.invoice and a.invoice.total_amount is not None else None,
                'amount': float(a.amount),
            } for a in payment.allocations],
            'lines': [{
                'account_id': l.account_id,
                'account_code': (db.session.get(Account, l.account_id).account_code if db.session.get(Account, l.account_id) else None),
                'account_name': (db.session.get(Account, l.account_id).account_name if db.session.get(Account, l.account_id) else None),
                'amount': float(l.amount),
                'description': l.description,
                'party_type': l.party_type,
                'party_id': l.party_id,
                'party_name': _line_party_name(l),
            } for l in payment.lines],
            'gl_entries': [{
                'id': e.id,
                'entry_number': e.entry_number,
                'account_code': e.account.account_code if e.account else None,
                'account_name': e.account.account_name if e.account else None,
                'debit_amount': float(e.debit_amount or 0),
                'credit_amount': float(e.credit_amount or 0),
                'description': e.description,
            } for e in gl_entries],
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/advances-summary', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def advances_summary():
    """Rekap uang muka lainnya per pemasok/pelanggan: baris pembayaran/penerimaan pada akun bernama uang muka/panjar/deposit
    yang punya nama pihak. Sisa = jumlah baris (nilai negatif = sudah diselesaikan/dikurangi). Sisa != 0 berarti masih menggantung."""
    from models.finance import PaymentLine
    import re
    rx = re.compile(r'uang\s*muka|panjar|deposit', re.I)
    rows = db.session.query(PaymentLine, Payment, Account).join(Payment, Payment.id == PaymentLine.payment_id) \
        .join(Account, Account.id == PaymentLine.account_id) \
        .filter(Payment.status != 'cancelled', PaymentLine.party_id.isnot(None)).all()
    # Mata uang masuk ke kunci kelompok, dan tiap nilai dibawa dua kali: dalam
    # mata uang transaksinya DAN dalam rupiah. Dulu PaymentLine.amount
    # dijumlahkan apa adanya, jadi uang muka USD dan rupiah ke pihak yang sama
    # menyatu dan total_outstanding menjumlahkan dua mata uang jadi satu angka
    # yang tidak berarti apa-apa (Giwa, 2026-12-07: "di laporan sisa uang muka
    # munculnya USD, klo bisa muncul rupiah sama USDnya ya").
    groups = {}
    for l, p, a in rows:
        if not rx.search(a.account_name or ''):
            continue
        mata_uang = (p.currency or 'IDR').upper()
        kurs = float(p.exchange_rate) if p.exchange_rate else 1.0
        k = (l.party_type, l.party_id, a.id, mata_uang)
        g = groups.setdefault(k, {'party_type': l.party_type, 'party_id': l.party_id, 'party_name': _line_party_name(l),
                                  'account_id': a.id, 'account_code': a.account_code, 'account_name': a.account_name,
                                  'direction': 'dibayar' if p.payment_type == 'payment' else 'diterima',
                                  'currency': mata_uang, 'exchange_rate': None if mata_uang == 'IDR' else kurs,
                                  'given': 0.0, 'settled': 0.0,
                                  'given_idr': 0.0, 'settled_idr': 0.0,
                                  'last_date': None, 'entries': [], '_baris': []})
        g['_baris'].append((l, p))
        amt = float(l.amount)
        amt_idr = amt * kurs
        if amt > 0:
            g['given'] += amt
            g['given_idr'] += amt_idr
        else:
            g['settled'] += -amt
            g['settled_idr'] += -amt_idr
        d = (p.payment_date.date() if hasattr(p.payment_date, 'date') else p.payment_date).isoformat() if p.payment_date else None
        if d and (not g['last_date'] or d > g['last_date']): g['last_date'] = d
        g['entries'].append({'line_id': l.id, 'payment_id': p.id, 'payment_number': p.payment_number, 'date': d,
                             'amount': amt, 'amount_idr': round(amt_idr, 2), 'currency': mata_uang,
                             'description': l.description})
    from utils.uang_muka_lainnya import susun_antrean
    out = []
    for g in groups.values():
        g['outstanding'] = round(g['given'] - g['settled'], 2)
        g['outstanding_idr'] = round(g['given_idr'] - g['settled_idr'], 2)
        # Sisa per nomor PAY: pemakaian diambil dari uang muka terlama. Untuk valas,
        # sisa Rupiah mengikuti kurs tiap uang muka, bukan kurs pembayaran pemakainya.
        antrean = susun_antrean(g.pop('_baris'))
        sisa_baris = {e['line_id']: e['sisa'] for e in antrean}
        for e in g['entries']:
            if e['amount'] > 0:
                e['sisa'] = sisa_baris.get(e['line_id'], 0.0)
        g['terbuka'] = [{'payment_number': e['payment_number'], 'date': e['date'], 'sisa': e['sisa'], 'rate': e['rate']}
                        for e in antrean if e['sisa'] > 0.005]
        if g['currency'] != 'IDR':
            g['outstanding_idr'] = round(sum(e['sisa'] * (e['rate'] or 0) for e in antrean), 2)
        g['status'] = 'lunas' if abs(g['outstanding']) < 0.005 else 'menggantung'
        out.append(g)
    out.sort(key=lambda x: (x['status'] != 'menggantung', -abs(x['outstanding_idr'])))
    # Total hanya dalam rupiah - satu-satunya penjumlahan yang berarti kalau
    # mata uangnya campur. Rinciannya tetap per mata uang.
    per_mata_uang = {}
    for x in out:
        per_mata_uang[x['currency']] = round(per_mata_uang.get(x['currency'], 0.0) + x['outstanding'], 2)
    return jsonify({
        'advances': out,
        'total_outstanding_idr': round(sum(x['outstanding_idr'] for x in out), 2),
        'total_per_mata_uang': per_mata_uang,
        # Nama lama dipertahankan supaya layar lama tidak kosong; isinya
        # sekarang nilai rupiah, bukan campuran mata uang.
        'total_outstanding': round(sum(x['outstanding_idr'] for x in out), 2),
    }), 200


@finance_bp.route('/payments/<int:id>/void', methods=['POST'])
@jwt_required()
@require_permission('finance.create')
def void_payment(id):
    """Void Payment (Fase 3 audit fix, 2026-09-30).

    Aturan:
    - Payment yang sudah 'cancelled' tidak bisa di-void lagi.
    - Payment yang sudah dicocokkan (matched) di Rekonsiliasi Bank ditolak -
      keputusan pemilik (2026-09-30): void tidak boleh otomatis membatalkan
      pencocokan, user harus unmatch dulu secara manual di halaman Bank
      Reconciliation.
    - Periode terkunci (is_period_locked) menolak void.
    - Jurnal pembalik dibuat lewat reverse_accounting_entries() terhadap
      reference_type 'payment' (dibuat create_payment() di atas), lalu
      Invoice.paid_amount/balance_due/status dikoreksi kembali.
    """
    try:
        user_id = get_jwt_identity()
        payment = db.session.get(Payment, id)
        if not payment:
            return jsonify({'error': 'Payment tidak ditemukan'}), 404
        data = request.get_json(silent=True) or {}
        err = _void_payment_core(payment, user_id, data.get('reason'))
        if err:
            return err
        number = payment.payment_number
        from utils.finance_helpers import purge_cancelled_payment
        purged = purge_cancelled_payment(payment)   # transaksi yang dibatalkan tidak disimpan
        db.session.commit()
        return jsonify({'message': f'Payment {number} berhasil dibatalkan' + (' dan dihapus' if purged else ''), 'deleted': purged}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/invoices/unpaid', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_unpaid_invoices():
    """List unpaid/partially-paid invoices for a given customer or supplier -
    used by the Payment form's invoice picker (a payment must reference a
    real invoice, per Bayu's decision 2026-08-18)."""
    try:
        customer_id = request.args.get('customer_id', type=int)
        supplier_id = request.args.get('supplier_id', type=int)

        if not customer_id and not supplier_id:
            return jsonify({'error': 'customer_id or supplier_id is required'}), 400

        query = Invoice.query.filter(Invoice.balance_due > 0)
        if customer_id:
            query = query.filter(Invoice.customer_id == customer_id, Invoice.invoice_type == 'sales')
        if supplier_id:
            query = query.filter(Invoice.supplier_id == supplier_id, Invoice.invoice_type == 'purchase')

        invoices = query.order_by(Invoice.due_date.asc()).all()

        return jsonify({
            'invoices': [{
                'id': i.id,
                'invoice_number': i.invoice_number,
                'invoice_date': i.invoice_date.isoformat() if i.invoice_date else None,
                'due_date': i.due_date.isoformat() if i.due_date else None,
                'total_amount': float(i.total_amount),
                'paid_amount': float(i.paid_amount),
                'balance_due': float(i.balance_due),
                'currency': i.currency or 'IDR',
                'status': i.status
            } for i in invoices]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ============ ACCOUNTS RECEIVABLE / PAYABLE ============
def _open_invoices_response(kind):
    """Daftar faktur yang belum lunas (piutang = 'sales', utang = 'purchase').
    Faktur draft dan batal tidak dihitung: belum menjadi tagihan sah."""
    from models.purchasing import Supplier
    page = request.args.get('page', 1, type=int)
    per_page = min(request.args.get('per_page', 50, type=int), 1000)
    search = (request.args.get('search') or '').strip()
    status = request.args.get('status') or ''
    today = get_local_now().date()
    week = today + timedelta(days=7)

    live = [Invoice.invoice_type == kind, Invoice.status.notin_(['draft', 'cancelled'])]
    open_ = live + [Invoice.balance_due > 0]
    party = Customer if kind == 'sales' else Supplier
    party_fk = Invoice.customer_id if kind == 'sales' else Invoice.supplier_id

    q = Invoice.query.outerjoin(party, party.id == party_fk).filter(*open_)
    if search:
        like = f'%{search}%'
        q = q.filter(db.or_(Invoice.invoice_number.ilike(like), party.company_name.ilike(like)))
    if status == 'overdue':
        q = q.filter(Invoice.due_date < today)
    elif status == 'partial':
        q = q.filter(Invoice.paid_amount > 0)
    elif status == 'outstanding':
        q = q.filter(Invoice.paid_amount <= 0)
    page_q = q.order_by(Invoice.due_date.asc().nullslast(), Invoice.id.asc()).paginate(page=page, per_page=per_page, error_out=False)

    def agg(*conds):
        return db.session.query(func.count(Invoice.id), func.coalesce(func.sum(Invoice.balance_due), 0)).filter(*open_, *conds).one()
    if kind == 'sales':
        # Faktur valas dijumlahkan dalam Rupiah.
        def agg(*conds):
            return db.session.query(func.count(Invoice.id), func.coalesce(func.sum(
                Invoice.balance_due * func.coalesce(Invoice.exchange_rate, 1)), 0)).filter(*open_, *conds).one()
    all_n, all_sum = agg()
    over_n, over_sum = agg(Invoice.due_date < today)
    week_n, week_sum = agg(Invoice.due_date >= today, Invoice.due_date <= week)
    billed, paid = db.session.query(func.coalesce(func.sum(Invoice.total_amount), 0), func.coalesce(func.sum(Invoice.paid_amount), 0)).filter(*live).one()

    name_key = 'customer_name' if kind == 'sales' else 'supplier_name'
    rows = []
    for i in page_q.items:
        p = i.customer if kind == 'sales' else i.supplier
        rows.append({
            'id': i.id, 'invoice_number': i.invoice_number,
            name_key: p.company_name if p else '-',
            'invoice_date': i.invoice_date.isoformat(),
            'due_date': i.due_date.isoformat() if i.due_date else None,
            'total_amount': float(i.total_amount or 0), 'paid_amount': float(i.paid_amount or 0),
            'balance_due': float(i.balance_due or 0),
            'currency': i.currency or 'IDR', 'is_down_payment': bool(i.is_down_payment),
            'days_overdue': (today - i.due_date).days if i.due_date and today > i.due_date else 0,
            'status': i.status,
        })
    total_key = 'total_outstanding' if kind == 'sales' else 'total_payable'
    return jsonify({
        'receivables' if kind == 'sales' else 'payables': rows,
        'total': page_q.total, 'pages': page_q.pages,
        total_key: float(all_sum),
        'summary': {
            'open_count': int(all_n), 'open_amount': float(all_sum),
            'overdue_count': int(over_n), 'overdue_amount': float(over_sum),
            'due_week_count': int(week_n), 'due_week_amount': float(week_sum),
            'paid_percent': round(float(paid) / float(billed) * 100, 1) if billed else None,
        },
    }), 200


@finance_bp.route('/accounts-receivable', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_accounts_receivable():
    try:
        return _open_invoices_response('sales')
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/accounts-payable', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_accounts_payable():
    try:
        return _open_invoices_response('purchase')
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

# ============ GENERAL LEDGER ============
@finance_bp.route('/general-ledger', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_general_ledger():
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)
        account_id = request.args.get('account_id')
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')
        
        # The GL is a balance check: cancelled transactions must not appear. A void leaves the original journal
        # posted plus a reversing 'void_*' journal (they net to zero), so hide both sides and anything not posted.
        # include_voided=1 shows them again (audit).
        query = AccountingEntry.query.filter(AccountingEntry.status == 'posted')
        if request.args.get('include_voided') != '1':
            voided = {}
            for rt, rid in db.session.query(AccountingEntry.reference_type, AccountingEntry.reference_id).filter(
                    AccountingEntry.reference_type.like('void\\_%', escape='\\'), AccountingEntry.reference_id.isnot(None)).distinct():
                voided.setdefault(rt[5:], set()).add(rid)
            query = query.filter(~AccountingEntry.reference_type.like('void\\_%', escape='\\') | AccountingEntry.reference_type.is_(None))
            for orig_type, ids in voided.items():
                query = query.filter(db.not_(db.and_(AccountingEntry.reference_type == orig_type, AccountingEntry.reference_id.in_(ids))))

        if account_id:
            selected = db.session.get(Account, int(account_id)) if str(account_id).isdigit() else None
            if selected is not None and selected.is_header:
                # Akun induk: tampilkan semua jurnal akun turunannya (lewat induk-anak maupun awalan kode).
                ids, frontier = {selected.id}, [selected.id]
                while frontier:
                    children = Account.query.filter(Account.parent_id.in_(frontier)).all()
                    frontier = [c.id for c in children if c.id not in ids]
                    ids.update(frontier)
                prefix_ids = [a.id for a in Account.query.filter(
                    Account.account_code.like(selected.account_code + '%'), Account.account_code != selected.account_code).all()]
                ids.update(prefix_ids)
                query = query.filter(AccountingEntry.account_id.in_(ids))
            else:
                query = query.filter_by(account_id=account_id)
        if start_date:
            query = query.filter(AccountingEntry.entry_date >= datetime.fromisoformat(start_date))
        if end_date:
            query = query.filter(AccountingEntry.entry_date <= datetime.fromisoformat(end_date))
        
        # search filters by description or reference_number - the frontend's
        # filters.search field was always sent to the API but never actually
        # applied here (silent no-op bug), fixed alongside the other bugs below.
        search = request.args.get('search')
        if search:
            query = query.filter(
                db.or_(
                    AccountingEntry.description.ilike(f'%{search}%'),
                    AccountingEntry.reference_number.ilike(f'%{search}%'),
                )
            )

        # Sorting happens in SQL, not in the browser: this list is paginated
        # server-side, so sorting only the 20 rows on screen would be worse than
        # no sorting at all - the first row would not be the real first row.
        sort_by = (request.args.get('sort_by') or 'entry_date').strip()
        sort_dir = (request.args.get('sort_dir') or 'desc').strip().lower()
        sortable = {
            'entry_date': AccountingEntry.entry_date,
            'entry_number': AccountingEntry.entry_number,
            'account_code': AccountingEntry.account_code,
            'account_name': AccountingEntry.account_name,
            'description': AccountingEntry.description,
            'debit_amount': AccountingEntry.debit_amount,
            'credit_amount': AccountingEntry.credit_amount,
            'reference_number': AccountingEntry.reference_number,
        }
        column = sortable.get(sort_by, AccountingEntry.entry_date)
        ordered = column.asc() if sort_dir == 'asc' else column.desc()
        # id as tie-breaker keeps paging stable when many rows share a value
        # (one journal posts several lines with the same date and number).
        entries = query.order_by(ordered, AccountingEntry.id.desc()).paginate(page=page, per_page=per_page, error_out=False)
        from routes.finance_reports import _doc_url

        return jsonify({
            'entries': [{
                'id': e.id,
                'document_url': None if e.reference_type == 'manual_journal' else _doc_url(e.reference_type, e.reference_id),
                'entry_date': e.entry_date.isoformat(),
                # BUG FIX 2026-08-17: Account's real columns are account_code/
                # account_name, not code/name - getattr's default silently
                # masked this as 'N/A' for every single row instead of erroring.
                'account_code': e.account.account_code if e.account else 'N/A',
                'account_name': e.account.account_name if e.account else 'N/A',
                'description': e.description,
                'debit_amount': float(e.debit_amount) if e.debit_amount else 0,
                'credit_amount': float(e.credit_amount) if e.credit_amount else 0,
                'reference_number': e.reference_number,
                # reference_type added so the frontend can build a
                # getReferenceLink()-style link back to the source
                # transaction, and to distinguish manual entries
                # (reference_type is null) from automatic ones (payroll_period,
                # expense, fixed_asset, etc.) for edit/delete permission.
                'reference_type': e.reference_type,
                'entry_number': e.entry_number,
                'created_by': getattr(e.posted_by_user, 'username', 'N/A') if e.posted_by_user else 'N/A'
            } for e in entries.items],
            'total': entries.total,
            'pages': entries.pages
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def create_manual_journal_core(entry_date, description, reference, lines, user_id):
    """Validate and post a manual journal (Jurnal Umum) WITHOUT committing. lines: [{account_id, debit, credit,
    description}]. Raises ValueError with a user-facing message. Returns (entry_number_base, entries)."""
    from models.approval_workflow import PendingJournalEntry
    from utils.finance_helpers import post_pending_journal, is_period_locked

    if not entry_date or not description:
        raise ValueError('entry_date dan description wajib diisi')
    if len(lines) < 2:
        raise ValueError('Jurnal butuh minimal 2 baris (debit dan kredit) yang seimbang')
    if is_period_locked(entry_date, transaction_type='journal_entry'):
        raise ValueError(f'Periode {entry_date.strftime("%Y-%m")} sudah ditutup (period-close). Tidak bisa membuat jurnal manual di periode ini.')
    total_debit = sum(float(l.get('debit', 0) or 0) for l in lines)
    total_credit = sum(float(l.get('credit', 0) or 0) for l in lines)
    if round(total_debit, 2) != round(total_credit, 2):
        raise ValueError(f'Jurnal tidak balance: debit={total_debit}, kredit={total_credit}')
    if total_debit == 0:
        raise ValueError('Total debit/kredit tidak boleh 0')

    from models.approval_workflow import PendingJournalEntry
    pending = PendingJournalEntry(
        workflow_id=None, entry_date=entry_date, description=description, reference=reference,
        lines=lines, total_debit=total_debit, total_credit=total_credit, created_by=user_id,
    )
    db.session.add(pending)
    db.session.flush()
    # reference_type stays 'manual_journal' so PUT/DELETE can tell manual journals from automatic ones.
    entries = post_pending_journal(pending.id, posted_by_user_id=user_id, reference_type='manual_journal', reference_id=pending.id)
    return (entries[0].entry_number.rsplit('-', 1)[0] if entries else None), entries


@finance_bp.route('/general-ledger', methods=['POST'])
@jwt_required()
@require_permission('journal.create')
def create_manual_journal_entry():
    """Create a manual journal entry (Jurnal Umum), matching Accurate's own
    distinction between manually-recorded journals and ones auto-generated
    from other transactions (Payroll, Expense, Purchasing, etc via
    post_pending_journal()). Manual entries have reference_type=None; this
    is what later lets edit/delete distinguish "safe to edit" from "must be
    corrected via its source transaction instead" (see PUT/DELETE below).

    Accepts 2+ balanced lines rather than a single debit-or-credit amount -
    a real journal entry is never just one leg.
    """
    try:
        data = request.get_json() or {}
        user_id = get_jwt_identity()
        entry_date_str = data.get('entry_date')
        if entry_date_str:
            entry_date_parsed = datetime.strptime(entry_date_str, '%Y-%m-%d').date()
        else:
            entry_date_parsed = None
        number, created_entries = create_manual_journal_core(
            entry_date_parsed, data.get('description'), data.get('reference_number'), data.get('lines', []), user_id)

        db.session.commit()
        return jsonify({
            'message': 'Jurnal manual berhasil dibuat',
            'entry_number': number,
            'entries_created': len(created_entries),
        }), 201

    except ValueError as ve:
        db.session.rollback()
        return jsonify({'error': str(ve)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/general-ledger/<int:id>', methods=['PUT'])
@jwt_required()
@require_permission('journal.create')
def update_manual_journal_entry(id):
    """Edit a manual journal (date, description, reference, lines). Same rules as delete: only reference_type
    'manual_journal'; closed periods (old OR new date) are rejected. The journal keeps its number: the old lines
    are replaced by freshly validated ones in one transaction."""
    try:
        from utils.finance_helpers import is_period_locked
        from models.approval_workflow import PendingJournalEntry
        entry = AccountingEntry.query.get_or_404(id)
        if entry.reference_type != 'manual_journal':
            return jsonify({'error': f'Jurnal ini dibuat otomatis dari transaksi {entry.reference_type or "lain"}. Koreksi dari transaksi sumbernya.'}), 400
        if is_period_locked(entry.entry_date, transaction_type='journal_entry'):
            return jsonify({'error': f'Periode {entry.entry_date.strftime("%Y-%m")} sudah ditutup (period-close). Jurnal ini tidak bisa diubah.'}), 400
        data = request.get_json() or {}
        try:
            new_date = datetime.strptime(data.get('entry_date') or '', '%Y-%m-%d').date()
        except ValueError:
            return jsonify({'error': 'entry_date wajib diisi (YYYY-MM-DD)'}), 400

        base = entry.entry_number.rsplit('-', 1)[0]
        # Baris jurnal ini dikunci dulu. Dua orang yang menyimpan jurnal yang
        # sama hampir bersamaan - atau satu orang yang menekan Simpan dua kali -
        # dulu sama-sama menghapus baris lama lalu sama-sama menomori ulang ke
        # nomor yang sama, dan yang kalah berhenti dengan tumpahan pesan Postgres
        # "duplicate key ... ix_accounting_entries_entry_number" (dilaporkan
        # Finance 2026-11-30). Dengan kunci ini yang kedua menunggu, lalu melihat
        # keadaan terbaru.
        old = (AccountingEntry.query
               .filter(AccountingEntry.entry_number.like(f'{base}-%'),
                       AccountingEntry.reference_type == 'manual_journal')
               .with_for_update()
               .all())
        if not old:
            return jsonify({'error': 'Jurnal ini sudah berubah atau dihapus di tempat lain. '
                                     'Muat ulang halamannya dulu.'}), 409
        old_pending_ids = {e.reference_id for e in old if e.reference_id}
        for e in old:
            db.session.delete(e)
        db.session.flush()

        # Pastikan nomornya benar-benar bebas sebelum dipakai ulang; kalau masih
        # ada yang tersisa, ada perubahan lain yang menyelip.
        tersisa = AccountingEntry.query.filter(AccountingEntry.entry_number.like(f'{base}-%')).count()
        if tersisa:
            db.session.rollback()
            return jsonify({'error': 'Jurnal ini sedang diubah dari tempat lain. '
                                     'Muat ulang halamannya, lalu ulangi perubahannya.'}), 409

        new_base, created = create_manual_journal_core(new_date, data.get('description'), data.get('reference_number'),
                                                       data.get('lines', []), get_jwt_identity())
        for e in created:
            e.entry_number = f"{base}-{e.entry_number.rsplit('-', 1)[1]}"
        for pid in old_pending_ids:
            p = db.session.get(PendingJournalEntry, pid)
            if p:
                db.session.delete(p)
        db.session.commit()
        return jsonify({'message': 'Jurnal manual diperbarui', 'entry_number': base, 'entries': len(created)}), 200
    except ValueError as ve:
        db.session.rollback()
        return jsonify({'error': str(ve)}), 400
    except HTTPException:
        # get_or_404 dan kawan-kawannya memang melempar HTTPException. Tanpa baris
        # ini, "jurnalnya tidak ada" ikut tertangkap penangkap umum di bawah dan
        # berubah jadi 500 berisi pesan mentah - persis jenis layar yang bikin
        # orang Finance mengira sistemnya rusak.
        db.session.rollback()
        raise
    except IntegrityError:
        # Nomor jurnal bentrok - hampir selalu karena jurnal yang sama disimpan
        # dua kali hampir bersamaan. Yang dilihat orang sekarang kalimat, bukan
        # tumpahan SQL.
        db.session.rollback()
        current_app.logger.exception('Bentrok nomor jurnal saat menyimpan perubahan')
        return jsonify({'error': 'Jurnal ini baru saja diubah dari tempat lain, jadi perubahan Anda '
                                 'tidak jadi disimpan. Muat ulang halamannya, periksa isinya, lalu '
                                 'ulangi kalau masih perlu.'}), 409
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception('Gagal menyimpan perubahan jurnal manual')
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/general-ledger/<int:id>', methods=['DELETE'])
@jwt_required()
@require_permission('finance.delete')
def delete_manual_journal_entry(id):
    """Delete a manual journal entry group (all AccountingEntry rows sharing
    the same entry_number base). Only allowed for reference_type=='manual_journal'
    - entries generated from Payroll/Expense/Purchasing/etc must be reversed
    or corrected from their SOURCE transaction, matching Accurate's own rule
    ("Tidak dapat menghapus Jurnal dari Transaksi" - deleting from the
    Journal list directly is blocked for anything not entered there
    originally).
    """
    try:
        entry = AccountingEntry.query.get_or_404(id)

        if entry.reference_type != 'manual_journal':
            return jsonify({
                'error': f'Jurnal ini dibuat otomatis dari transaksi {entry.reference_type or "lain"} '
                         f'dan tidak bisa dihapus langsung dari Buku Besar. '
                         f'Batalkan/koreksi dari transaksi sumbernya.'
            }), 400

        from utils.finance_helpers import is_period_locked
        if is_period_locked(entry.entry_date, transaction_type='journal_entry'):
            return jsonify({'error': f'Periode {entry.entry_date.strftime("%Y-%m")} sudah ditutup (period-close). Tidak bisa menghapus jurnal di periode ini.'}), 400

        # Delete every row from the same journal group (all lines share the
        # same base entry_number before the "-NN" line suffix), not just
        # the one row the user clicked - a half-deleted journal would leave
        # the ledger unbalanced.
        base_number = entry.entry_number.rsplit('-', 1)[0]
        group_entries = AccountingEntry.query.filter(
            AccountingEntry.entry_number.like(f'{base_number}-%'),
            AccountingEntry.reference_type == 'manual_journal',
        ).all()

        deleted_count = len(group_entries)
        for e in group_entries:
            db.session.delete(e)

        db.session.commit()
        return jsonify({'message': f'Jurnal manual dihapus ({deleted_count} baris)'}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============ CHART OF ACCOUNTS ============
@finance_bp.route('/accounts/names', methods=['GET'])
@jwt_required()
@require_permission('finance.view', 'products.view', 'materials.view')
def get_account_names():
    """Account codes and names only, no balances, for the account pickers.

    The item screens are open to roles without finance access. They must still
    see which account an item uses (R&D saw nine empty boxes, 2026-12-23), but
    not balances or the company's bank accounts.
    """
    from utils.auth_decorators import has_permission
    query = Account.query.filter_by(is_active=True)
    if not has_permission('finance.view'):
        query = query.filter(Account.is_cash_bank.isnot(True))
    return jsonify({'accounts': [{
        'id': a.id, 'code': a.account_code, 'name': a.account_name,
        'account_type': a.account_type, 'parent_id': a.parent_id, 'is_header': bool(a.is_header),
    } for a in query.order_by(Account.account_code)]}), 200


@finance_bp.route('/accounts', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_basic_chart_of_accounts():
    try:
        from models.finance import Account, AccountingEntry
        from sqlalchemy import func

        # Get all active accounts
        accounts = Account.query.filter_by(is_active=True).order_by(Account.account_code).all()

        # BUG FIX 2026-08-17: Account has no `balance` column - `a.balance`
        # always threw AttributeError, caught by the broad except and turned
        # into an opaque 500. Same root cause as get_chart_of_accounts()'s
        # earlier a.balance bug (fixed 2026-08-15/16) - this is a SEPARATE
        # endpoint (GET /accounts vs GET /accounting/chart-of-accounts) that
        # never got the same fix. Computing real-time balances the same way
        # here for consistency, one query instead of N+1 per account.
        balances = dict(
            db.session.query(
                AccountingEntry.account_id,
                func.sum(AccountingEntry.debit_amount - AccountingEntry.credit_amount)
            ).group_by(AccountingEntry.account_id).all()
        )

        return jsonify({
            'accounts': [{
                'id': a.id,
                'code': a.account_code,
                'name': a.account_name,
                'account_type': a.account_type,
                'parent_id': a.parent_id,
                'balance': float(balances.get(a.id, 0) or 0),
                'is_header': a.is_header if hasattr(a, 'is_header') else False
            } for a in accounts]
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ============ CASH & BANK MANAGEMENT ============
@finance_bp.route('/cash-bank', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_cash_bank():
    """Get cash/bank accounts with real-time balances.

    Fixed 3 stacked bugs (2026-09-10): (1) filtered by
    `Account.account_type.in_(['cash', 'bank'])` - account_type is only ever
    'asset'/'liability'/'equity'/'revenue'/'expense' per the model, so this
    NEVER matched a single row; the real marker is `is_cash_bank` (used
    correctly elsewhere, e.g. Payment's bank-account picker). (2) read
    `a.balance` - Account has NO such column at all, so this endpoint 500'd
    on every single call. (3) frontend (CashBankManagement.tsx) read
    `.account_name`/`.account_code` while this always returned `.name`/`.code`
    - fixed on the frontend side to match."""
    try:
        from models.finance import Account, AccountingEntry
        from sqlalchemy import func

        cash_accounts = Account.query.filter(
            Account.is_cash_bank == True,
            Account.is_active == True
        ).all()

        balance_rows = (
            db.session.query(
                AccountingEntry.account_id,
                func.coalesce(func.sum(AccountingEntry.debit_amount), 0).label('total_debit'),
                func.coalesce(func.sum(AccountingEntry.credit_amount), 0).label('total_credit'),
            )
            .filter(AccountingEntry.account_id.in_([a.id for a in cash_accounts]))
            .group_by(AccountingEntry.account_id)
            .all()
        ) if cash_accounts else []
        balances_by_account = {row.account_id: float(row.total_debit) - float(row.total_credit) for row in balance_rows}

        result_accounts = [{
            'id': a.id,
            'code': a.account_code,
            'name': a.account_name,
            'account_type': a.account_type,
            'balance': balances_by_account.get(a.id, 0.0)
        } for a in cash_accounts]

        total_cash = sum(acc['balance'] for acc in result_accounts)

        return jsonify({
            'cash_accounts': result_accounts,
            'total_cash': total_cash
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ============ BUDGETING & FORECASTING ============
@finance_bp.route('/budgets', methods=['POST'])
@jwt_required()
@require_permission('finance.create')
def create_budget():
    try:
        from models.finance import Budget, BudgetLine

        data = request.get_json() or {}
        user_id = get_jwt_identity()

        required = ['budget_name', 'budget_year', 'budget_period', 'start_date', 'end_date']
        missing = [f for f in required if not data.get(f)]
        if missing:
            return jsonify({'error': f'Missing required fields: {missing}'}), 400

        budget = Budget(
            budget_name=data['budget_name'],
            budget_year=data['budget_year'],
            budget_period=data['budget_period'],
            start_date=datetime.strptime(data['start_date'], '%Y-%m-%d').date(),
            end_date=datetime.strptime(data['end_date'], '%Y-%m-%d').date(),
            status=data.get('status', 'draft'),
            department=data.get('department'),
            category=data.get('category'),
            description=data.get('description'),
            created_by=user_id,
        )
        db.session.add(budget)
        db.session.flush()

        total_budget = 0
        for line_data in data.get('lines', []):
            if not line_data.get('account_id'):
                db.session.rollback()
                return jsonify({'error': 'Each budget line requires an account_id'}), 400

            line = BudgetLine(
                budget_id=budget.id,
                account_id=line_data['account_id'],
                category=line_data.get('category', ''),
                budget_amount=line_data.get('budget_amount', 0),
                notes=line_data.get('notes'),
            )
            db.session.add(line)
            total_budget += float(line_data.get('budget_amount', 0))

        budget.total_budget = total_budget
        db.session.commit()

        return jsonify({'message': 'Budget created', 'budget_id': budget.id}), 201

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============ FIXED ASSETS - retired 2026-09-17, consolidated into
# models.asset_management.Asset (see routes/asset_management.py's create_asset
# 'post_journal' option and new /dispose endpoint for the equivalent GL
# posting). Use GET/POST /api/assets instead of the old /fixed-assets. ============

# ============ TAX MANAGEMENT ============
@finance_bp.route('/tax-management', methods=['POST'])
@jwt_required()
@require_permission('finance.create')
def create_tax_transaction():
    try:
        from models.finance import TaxTransaction

        data = request.get_json() or {}

        required = ['transaction_date', 'transaction_type', 'tax_type', 'tax_rate', 'base_amount']
        missing = [f for f in required if not data.get(f)]
        if missing:
            return jsonify({'error': f'Missing required fields: {missing}'}), 400

        transaction_date = datetime.strptime(data['transaction_date'], '%Y-%m-%d').date()
        reporting_period = data.get('reporting_period') or f"{transaction_date.year}-{transaction_date.month:02d}"

        tax_amount = data.get('tax_amount')
        if tax_amount is None:
            tax_amount = float(data['base_amount']) * (float(data['tax_rate']) / 100)

        transaction_number = generate_number('TAX', TaxTransaction, 'transaction_number')

        tax_tx = TaxTransaction(
            transaction_number=transaction_number,
            transaction_date=transaction_date,
            transaction_type=data['transaction_type'],
            tax_type=data['tax_type'],
            tax_rate=data['tax_rate'],
            base_amount=data['base_amount'],
            tax_amount=tax_amount,
            reference_type=data.get('reference_type'),
            reference_id=data.get('reference_id'),
            reference_number=data.get('reference_number'),
            tax_invoice_number=data.get('tax_invoice_number'),
            reporting_period=reporting_period,
            status=data.get('status', 'recorded'),
        )
        db.session.add(tax_tx)
        db.session.commit()

        return jsonify({'message': 'Tax transaction recorded', 'transaction_id': tax_tx.id}), 201

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/tax-management/<int:id>', methods=['DELETE'])
@jwt_required()
@require_permission('finance.delete')
def delete_tax_transaction(id):
    """Delete a tax transaction. Following Accurate Online's rule: only
    'draft' status transactions can be deleted directly - once reported
    (status='reported') or paid, correction must go through a replacement
    document (Faktur Pajak Pengganti), not deletion, per DJP regulation
    PER-03/PJ/2022."""
    try:
        from models.finance import TaxTransaction
        tx = TaxTransaction.query.get_or_404(id)

        if tx.status != 'draft':
            return jsonify({
                'error': f"Transaksi pajak berstatus '{tx.status}' tidak dapat dihapus. "
                         f"Transaksi yang sudah dilaporkan/dibayar harus dikoreksi melalui "
                         f"Faktur Pajak Pengganti, bukan dihapus."
            }), 400

        db.session.delete(tx)
        db.session.commit()
        return jsonify({'message': 'Tax transaction deleted successfully'}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


def _tax_type_label(transaction_type, tax_type):
    """Label yang dipahami halaman Tax Management (badge warna per jenis)."""
    if transaction_type == 'vat_out':
        return 'VAT Output'
    if transaction_type == 'vat_in':
        return 'VAT Input'
    if transaction_type == 'income_tax':
        return 'Income Tax'
    if 'PPh' in (tax_type or ''):
        return 'Withholding Tax'
    return tax_type or transaction_type


def bruto_baris_faktur(item, inv):
    from utils import ppn_penjualan
    return ppn_penjualan.bruto_baris_faktur(item, inv)


def _kurs_jual(inv):
    """Pengali ke Rupiah untuk faktur penjualan valas."""
    return float(inv.exchange_rate or 1) if inv.invoice_type == 'sales' and (inv.currency or 'IDR') != 'IDR' else 1.0


def _invoice_vat_rows(period):
    """PPN yang berasal dari faktur pada periode 'YYYY-MM' (keluaran dari faktur
    penjualan, masukan dari faktur pembelian), supaya halaman Pajak sama dengan
    buku besar tanpa harus mengetik ulang. Faktur yang sudah dicatat manual di
    TaxTransaction (reference_type='invoice') tidak dihitung dua kali."""
    from models.finance import TaxTransaction
    y, m = int(period[:4]), int(period[5:7])
    start = date(y, m, 1)
    end = date(y + (m == 12), (m % 12) + 1, 1) - timedelta(days=1)
    linked = {r[0] for r in db.session.query(TaxTransaction.reference_id).filter(TaxTransaction.reference_type == 'invoice').all()}
    rows = []
    invs = Invoice.query.filter(
        Invoice.invoice_type.in_(['sales', 'purchase']),
        Invoice.status != 'cancelled',
        Invoice.tax_amount > 0,
        Invoice.invoice_date >= start, Invoice.invoice_date <= end,
    ).order_by(Invoice.invoice_date.desc()).all()
    for inv in invs:
        if inv.id in linked:
            continue
        rows.append({
            'id': -inv.id,
            'transaction_number': inv.invoice_number,
            'transaction_date': inv.invoice_date.isoformat() if inv.invoice_date else None,
            'transaction_type': 'vat_out' if inv.invoice_type == 'sales' else 'vat_in',
            'tax_type': 'PPN',
            'type': 'VAT Output' if inv.invoice_type == 'sales' else 'VAT Input',
            'description': f"{'Faktur penjualan' if inv.invoice_type == 'sales' else 'Faktur pembelian'} {inv.invoice_number}",
            'base_amount': inv.dpp * _kurs_jual(inv),
            'tax_rate': round(float(inv.tax_amount or 0) / inv.dpp * 100, 2) if inv.dpp else 0,
            'tax_amount': float(inv.tax_amount or 0) * _kurs_jual(inv),
            'status': 'auto',
            'source': 'invoice',
        })
    return rows


@finance_bp.route('/tax-management', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_tax_management():
    try:
        from models.finance import TaxTransaction
        
        current_month = get_local_now().month
        current_year = get_local_now().year
        reporting_period = f"{current_year}-{current_month:02d}"
        
        # Get tax transactions for current period
        tax_transactions = TaxTransaction.query.filter_by(
            reporting_period=reporting_period
        ).order_by(TaxTransaction.transaction_date.desc()).all()
        
        # Calculate tax summary
        auto_rows = _invoice_vat_rows(reporting_period)
        vat_out = sum(float(t.tax_amount) for t in tax_transactions if t.transaction_type == 'vat_out') + \
            sum(r['tax_amount'] for r in auto_rows if r['transaction_type'] == 'vat_out')
        vat_in = sum(float(t.tax_amount) for t in tax_transactions if t.transaction_type == 'vat_in') + \
            sum(r['tax_amount'] for r in auto_rows if r['transaction_type'] == 'vat_in')
        income_tax = sum(float(t.tax_amount) for t in tax_transactions if t.transaction_type == 'income_tax')
        
        tax_summary = {
            'vat_payable': vat_out,
            'vat_receivable': vat_in,
            'net_vat': vat_out - vat_in,
            'income_tax': income_tax,
            'withholding_tax': sum(float(t.tax_amount) for t in tax_transactions if 'PPh' in t.tax_type),
            'total_tax_liability': vat_out - vat_in + income_tax
        }
        
        return jsonify({
            'tax_summary': tax_summary,
            'tax_transactions': [{
                'id': t.id,
                'transaction_number': t.transaction_number,
                'transaction_date': t.transaction_date.isoformat() if t.transaction_date else None,
                'transaction_type': t.transaction_type,
                'tax_type': t.tax_type,
                'type': _tax_type_label(t.transaction_type, t.tax_type),
                'description': t.reference_number or t.tax_invoice_number or t.transaction_number,
                'tax_rate': float(t.tax_rate or 0),
                'base_amount': float(t.base_amount),
                'tax_amount': float(t.tax_amount),
                'status': t.status,
                'source': 'manual'
            } for t in tax_transactions] + auto_rows,
            'period': f"{current_month}/{current_year}"
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/tax-management/report', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def export_tax_report():
    """Excel export of the Tax Management summary + transaction list for a
    given period - the 'Tax Report' button on that page used to just show
    an alert('will be implemented soon'), this makes it real."""
    try:
        from models.finance import TaxTransaction

        period = request.args.get('period')
        if not period:
            now = get_local_now()
            period = f"{now.year}-{now.month:02d}"

        tax_transactions = TaxTransaction.query.filter_by(
            reporting_period=period
        ).order_by(TaxTransaction.transaction_date.asc()).all()

        auto_rows = _invoice_vat_rows(period)
        vat_out = sum(float(t.tax_amount) for t in tax_transactions if t.transaction_type == 'vat_out') + \
            sum(r['tax_amount'] for r in auto_rows if r['transaction_type'] == 'vat_out')
        vat_in = sum(float(t.tax_amount) for t in tax_transactions if t.transaction_type == 'vat_in') + \
            sum(r['tax_amount'] for r in auto_rows if r['transaction_type'] == 'vat_in')
        income_tax = sum(float(t.tax_amount) for t in tax_transactions if t.transaction_type == 'income_tax')
        withholding_tax = sum(float(t.tax_amount) for t in tax_transactions if 'PPh' in (t.tax_type or ''))

        wb = openpyxl.Workbook()
        ws_summary = wb.active
        ws_summary.title = 'Ringkasan'
        ws_summary.append(['Laporan Pajak', period])
        ws_summary.append([])
        ws_summary.append(['VAT Payable', vat_out])
        ws_summary.append(['VAT Receivable', vat_in])
        ws_summary.append(['Net VAT', vat_out - vat_in])
        ws_summary.append(['Income Tax', income_tax])
        ws_summary.append(['Withholding Tax', withholding_tax])
        ws_summary.append(['Total Tax Liability', vat_out - vat_in + income_tax])
        for col in ('A', 'B'):
            ws_summary.column_dimensions[col].width = 22

        ws_tx = wb.create_sheet('Transaksi')
        ws_tx.append(['No. Transaksi', 'Tanggal', 'Tipe Transaksi', 'Jenis Pajak', 'Dasar Pengenaan', 'Jumlah Pajak', 'Status'])
        for t in tax_transactions:
            ws_tx.append([
                t.transaction_number,
                t.transaction_date.isoformat() if t.transaction_date else '',
                t.transaction_type,
                t.tax_type,
                float(t.base_amount or 0),
                float(t.tax_amount or 0),
                t.status,
            ])
        for r in auto_rows:
            ws_tx.append([r['transaction_number'], r['transaction_date'] or '', r['transaction_type'], r['tax_type'],
                          r['base_amount'], r['tax_amount'], 'dari faktur'])
        for col, w in zip('ABCDEFG', (18, 14, 16, 16, 16, 14, 12)):
            ws_tx.column_dimensions[col].width = w

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(
            buf,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=f"tax_report_{period}.xlsx",
        )
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============ CONSOLIDATION ============
@finance_bp.route('/consolidation', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_consolidation():
    try:
        from models.finance import ConsolidationEntity
        
        # Get all active consolidation entities
        entities = ConsolidationEntity.query.filter_by(is_active=True).all()
        
        # Calculate consolidated totals (simplified - would need actual financial data per entity)
        consolidated = {
            'total_revenue': 0,
            'total_expenses': 0,
            'total_net_income': 0,
            'total_assets': 0,
            'total_liabilities': 0,
            'total_equity': 0
        }
        
        return jsonify({
            'entities': [{
                'id': e.id,
                'entity_code': e.entity_code,
                'entity_name': e.entity_name,
                'entity_type': e.entity_type,
                'ownership_percentage': float(e.ownership_percentage) if e.ownership_percentage else None,
                'currency': e.currency,
                'is_active': e.is_active
            } for e in entities],
            'consolidated': consolidated,
            'entity_count': len(entities)
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ============ FINANCIAL REPORTS ============

def _account_balance_in_range(account, date_from=None, date_to=None):
    """Balance of ONE account restricted to posted entries in [date_from,
    date_to] (either bound optional), in the account's own normal_balance
    convention. Shared building block for both get_income_statement() and
    get_balance_sheet() - see classify_account()'s docstring for why this
    unification exists."""
    q = AccountingEntry.query.filter_by(account_id=account.id, status='posted')
    if date_from:
        q = q.filter(AccountingEntry.entry_date >= date_from)
    if date_to:
        q = q.filter(AccountingEntry.entry_date <= date_to)
    debit = sum(float(e.debit_amount or 0) for e in q)
    credit = sum(float(e.credit_amount or 0) for e in q)
    return (debit - credit) if account.normal_balance == 'debit' else (credit - debit)


def _classified_accounts(bucket):
    """All active accounts whose classify_account() result matches `bucket`
    ('asset'/'liability'/'equity'/'revenue'/'expense')."""
    from utils.finance_helpers import classify_account
    return [a for a in Account.query.filter(Account.is_active == True).all() if classify_account(a) == bucket]


def _classified_balance_in_range(bucket, date_from=None, date_to=None):
    """Sum of _account_balance_in_range() across every active account in
    `bucket`. Used for current/prior-year revenue and expense totals in
    both get_balance_sheet() and (indirectly, via the same classification)
    get_income_statement()."""
    return sum(_account_balance_in_range(a, date_from, date_to) for a in _classified_accounts(bucket))


@finance_bp.route('/reports/income-statement', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_income_statement():
    try:
        # Free period selection (2026-10-22, per user request: "periode ada
        # opsi per tanggal/minggu/bulan/tahun") - date_from/date_to take
        # priority when given (frontend computes the actual range for
        # whichever granularity the user picked: a single day, an ISO
        # week, a calendar month, or a custom range); `year` alone is kept
        # as a backward-compatible fallback for any other caller still
        # using the old year-only contract (defaults to the current year's
        # Jan 1 - Dec 31 if neither is given).
        date_from_str = request.args.get('date_from')
        date_to_str = request.args.get('date_to')
        if date_from_str and date_to_str:
            date_from = datetime.strptime(date_from_str, '%Y-%m-%d').date()
            date_to = datetime.strptime(date_to_str, '%Y-%m-%d').date()
            year = date_to.year  # only used for the response label below
        else:
            year = request.args.get('year', get_local_now().year, type=int)
            date_from = date(year, 1, 1)
            date_to = date(year, 12, 31)

        # Calculate from actual accounting entries
        # Calculate income statement from actual data
        try:
            from models.finance import Account

            def year_balance(account):
                """Account.balance scoped to [date_from, date_to] - the
                shared @property on Account sums ALL posted entries
                regardless of date, which made the year dropdown on this
                report a no-op. Entries are summed per the account's own
                normal_balance convention, same as Account.balance itself.
                Name kept as year_balance for minimal diff even though it
                now covers an arbitrary period, not just a calendar year.
                """
                entries = AccountingEntry.query.filter(
                    AccountingEntry.account_code == account.account_code,
                    AccountingEntry.status == 'posted',
                    AccountingEntry.entry_date >= date_from,
                    AccountingEntry.entry_date <= date_to,
                ).all()
                debit_total = sum(float(e.debit_amount or 0) for e in entries)
                credit_total = sum(float(e.credit_amount or 0) for e in entries)
                return debit_total - credit_total if account.normal_balance == 'debit' else credit_total - debit_total

            # Revenue/expense account lists now come from classify_account()
            # (utils/finance_helpers.py) - the same function get_balance_sheet()
            # uses - instead of hand-maintained prefix filters. See
            # classify_account()'s docstring for the 3 real production bugs
            # this class of prefix drift caused (fix_report_3.md).
            revenue_accounts = _classified_accounts('revenue')
            expense_accounts = _classified_accounts('expense')

            # Chart of accounts convention (confirmed 2026-09-19): 5-xxxx = HPP/COGS
            # (5-1100 bahan baku, 5-1200 tenaga kerja, 5-1300 overhead),
            # 8-1000/8-2000 = selling/admin, 9-xxxx = other.
            #
            # 6-xxxx was previously lumped wholesale into "selling expenses"
            # alongside 8-1xxx (2026-10-22 fix, found while investigating why
            # Laporan Penjualan's BPP didn't include labor/utility/overhead
            # costs a manufacturer would expect in COGS). The chart of
            # accounts actually has a SPECIFIC set of 6-xxxx accounts whose
            # names are unambiguously manufacturing cost, not selling cost:
            # 6-1000 Beban Bahan Baku, 6-2000 Beban Tenaga Kerja, 6-3000/
            # 6-3100/6-3200 Overhead/Overhead Pabrik/Perlengkapan Pabrik,
            # 6-4000 Beban Utilitas - these were being counted as "Selling
            # Expenses" below Gross Profit instead of inside COGS, overstating
            # Gross Profit and overstating Selling Expenses by the same
            # amount (net income was still correct, only the subtotals above
            # it were wrong). The remaining 6-xxxx accounts (6-3300 Beban
            # Operasional, 6-5000 Beban Sewa, 6-6000 Beban Penyusutan, 6-7000
            # Selisih Persediaan) are genuinely ambiguous without a business
            # decision on which cost center they belong to - left as selling
            # expense for now, NOT reclassified blindly.
            #
            # 7-xxxx (Beban Gaji, incl. factory floor wages per the user) is
            # a SEPARATE, harder gap: it's one single account for ALL
            # payroll (factory + office mixed together) with no per-employee
            # production/non-production split to divide it by - left as
            # administrative expense until that classification exists
            # (would need Employee/Department tagging, a business decision,
            # not a safe code-only fix).
            from utils.coa_roles import CoaRoles
            roles = CoaRoles()
            by_bucket = {}
            for a in expense_accounts:
                by_bucket.setdefault(roles.expense_bucket(a), []).append(a)
            direct_materials = sum(year_balance(a) for a in by_bucket.get('direct_materials', []))
            direct_labor = sum(year_balance(a) for a in by_bucket.get('direct_labor', []))
            manufacturing_overhead = sum(year_balance(a) for a in by_bucket.get('overhead', []))
            cogs_other = sum(year_balance(a) for a in by_bucket.get('cogs_other', []))
            total_cogs = direct_materials + direct_labor + manufacturing_overhead + cogs_other

            cogs_account_objs = [a for k in ('direct_materials', 'direct_labor', 'overhead', 'cogs_other') for a in by_bucket.get(k, [])]
            selling_accounts = by_bucket.get('selling', [])
            admin_accounts = by_bucket.get('admin', [])
            selling_expenses = sum(year_balance(a) for a in selling_accounts)
            administrative_expenses = sum(year_balance(a) for a in admin_accounts)
            total_operating_expenses = selling_expenses + administrative_expenses

            other_accounts = by_bucket.get('interest', []) + by_bucket.get('other', [])
            interest_expense = sum(year_balance(a) for a in by_bucket.get('interest', []))
            other_other = sum(year_balance(a) for a in by_bucket.get('other', []))
            total_other_expenses = interest_expense + other_other

            # 4-1200 Diskon Penjualan broken out as its own line (2026-10-22,
            # alongside the invoice-posting fix that finally puts real
            # postings on this account instead of netting discount silently
            # into sales_revenue) - previously fell into the generic
            # other_revenue bucket with 4-1100/4-9000, which both hid it from
            # view and double-counted it against sales_revenue (sales_revenue
            # was already net-of-discount before, so bucketing the discount
            # separately too would have subtracted it twice).
            sales_revenue = sum(year_balance(a) for a in revenue_accounts if roles.sales_revenue(a))
            sales_discounts = sum(year_balance(a) for a in revenue_accounts if roles.sales_discount(a))
            other_revenue_accounts = [a for a in revenue_accounts if not roles.sales_revenue(a) and not roles.sales_discount(a)]
            other_revenue = sum(year_balance(a) for a in other_revenue_accounts)
            # sales_discounts' balance is negative in 4-1200's own credit-normal
            # convention (it's debited, a contra-revenue account), so adding it
            # directly here nets it out of total_revenue correctly.
            total_revenue = sales_revenue + sales_discounts + other_revenue

            # Per-account breakdown (2026-10-22, per user request: "harusnya
            # sesuai dengan CoA untuk setiap itemnya") - the totals above
            # collapse everything into a handful of generic labels (Direct
            # Materials, Selling Expenses, etc). Real accountants expect to
            # see each actual Chart of Accounts line (code + name + its own
            # balance) under the matching section, not just the rolled-up
            # category total. Zero-balance accounts are omitted so the
            # report doesn't list the company's entire unused CoA every
            # time; sorted by account_code to match the CoA's own ordering.
            def account_list(accounts, *, exclude_codes=()):
                out = []
                for a in accounts:
                    if a.account_code in exclude_codes:
                        continue
                    bal = year_balance(a)
                    if abs(bal) < 0.01:
                        continue
                    out.append({'code': a.account_code, 'name': a.account_name, 'balance': bal})
                return sorted(out, key=lambda r: r['code'])

            revenue_account_list = account_list(revenue_accounts)
            cogs_account_list = account_list(cogs_account_objs)
            selling_account_list = account_list(selling_accounts)
            admin_account_list = account_list(admin_accounts)
            other_account_list = account_list(other_accounts)

            gross_profit = total_revenue - total_cogs
            operating_income = gross_profit - total_operating_expenses
            net_income_before_tax = operating_income - total_other_expenses
            income_tax = 0  # no tax-accrual posting exists yet in this system
            net_income = net_income_before_tax - income_tax
            total_expenses = total_cogs + total_operating_expenses + total_other_expenses + income_tax

            income_statement = {
                'revenue': {
                    'sales_revenue': sales_revenue,
                    'sales_discounts': sales_discounts,
                    'other_income': other_revenue,
                    'total_revenue': total_revenue,
                    'accounts': revenue_account_list,
                },
                'cost_of_sales': {
                    'direct_materials': direct_materials + cogs_other,
                    'direct_labor': direct_labor,
                    'manufacturing_overhead': manufacturing_overhead,
                    'total_cogs': total_cogs,
                    'accounts': cogs_account_list,
                },
                'gross_profit': gross_profit,
                'operating_expenses': {
                    'selling_expenses': selling_expenses,
                    'administrative_expenses': administrative_expenses,
                    'total_operating_expenses': total_operating_expenses,
                    'selling_accounts': selling_account_list,
                    'admin_accounts': admin_account_list,
                },
                'operating_income': operating_income,
                'other_expenses': {
                    'interest_expense': interest_expense,
                    'depreciation': 0,
                    'total_other_expenses': total_other_expenses,
                    'accounts': other_account_list,
                },
                'net_income_before_tax': net_income_before_tax,
                'income_tax': income_tax,
                'net_income': net_income,
                # kept for any other caller still reading the old flat shape
                'expenses': {
                    'cost_of_goods_sold': total_cogs,
                    'operating_expenses': total_operating_expenses,
                    'other_expenses': total_other_expenses,
                    'total_expenses': total_expenses
                }
            }
        except ImportError:
            # Fallback calculation
            total_revenue = db.session.query(func.sum(Invoice.total_amount)).filter(
                Invoice.invoice_type == 'sales',
                Invoice.status != 'cancelled'
            ).scalar() or 0
            
            from utils.helpers import get_setting_value
            exp_rate = float(get_setting_value('finance.fallback_expense_ratio', 77.0)) / 100.0
            total_expenses = float(total_revenue) * exp_rate if total_revenue else 0
            
            cogs_rate = float(get_setting_value('finance.fallback_cogs_ratio', 60.0)) / 100.0
            opex_rate = float(get_setting_value('finance.fallback_opex_ratio', 35.0)) / 100.0
            other_rate = max(0.0, 1.0 - cogs_rate - opex_rate)
            
            income_statement = {
                'revenue': {
                    'sales_revenue': float(total_revenue),
                    'other_revenue': 0,
                    'total_revenue': float(total_revenue)
                },
                'expenses': {
                    'cost_of_goods_sold': total_expenses * cogs_rate,
                    'operating_expenses': total_expenses * opex_rate,
                    'other_expenses': total_expenses * other_rate,
                    'total_expenses': total_expenses
                },
                'net_income': float(total_revenue) - total_expenses
            }
        
        return jsonify({
            'income_statement': income_statement,
            'period': {'date_from': date_from.isoformat(), 'date_to': date_to.isoformat(), 'label': f"{date_from.isoformat()} – {date_to.isoformat()}"},
            'message': 'Income statement will be calculated from your accounting entries. Please record transactions first.'
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


def _credit_memo_dict(memo, detail=False):
    data = {
        'id': memo.id, 'memo_number': memo.memo_number, 'customer_id': memo.customer_id,
        'customer_name': memo.customer.company_name if memo.customer else None,
        'memo_date': memo.memo_date.isoformat() if memo.memo_date else None,
        'amount': float(memo.amount or 0), 'amount_applied': float(memo.amount_applied or 0),
        'amount_refunded': float(memo.amount_refunded or 0), 'balance': round(memo.balance, 2), 'status': memo.status,
        'source_type': memo.source_type, 'source_id': memo.source_id, 'notes': memo.notes,
    }
    if detail:
        data['applications'] = [{
            'id': a.id, 'kind': a.kind, 'amount': float(a.amount or 0),
            'applied_date': a.applied_date.isoformat() if a.applied_date else None,
            'invoice_number': a.invoice.invoice_number if a.invoice else None,
            'reversed': a.reversed_at is not None,
        } for a in memo.applications]
        open_invoices = Invoice.query.filter(
            Invoice.invoice_type == 'sales', Invoice.customer_id == memo.customer_id,
            Invoice.status.notin_(['cancelled', 'paid']), Invoice.balance_due > 0,
        ).order_by(Invoice.invoice_date).all()
        data['open_invoices'] = [{'id': i.id, 'invoice_number': i.invoice_number, 'balance_due': float(i.balance_due or 0)} for i in open_invoices]
    return data


@finance_bp.route('/credit-memos', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def list_credit_memos():
    from models.finance import CreditMemo
    query = CreditMemo.query
    if request.args.get('customer_id'):
        query = query.filter(CreditMemo.customer_id == int(request.args['customer_id']))
    memos = query.order_by(CreditMemo.id.desc()).all()
    status = request.args.get('status')
    if status:
        memos = [m for m in memos if m.status == status]
    return jsonify({'credit_memos': [_credit_memo_dict(m) for m in memos],
                    'open_balance': round(sum(m.balance for m in memos if m.status == 'open'), 2)}), 200


@finance_bp.route('/credit-memos/<int:memo_id>', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_credit_memo(memo_id):
    from models.finance import CreditMemo
    memo = db.session.get(CreditMemo, memo_id)
    if not memo:
        return jsonify({'error': 'Nota kredit tidak ditemukan'}), 404
    return jsonify(_credit_memo_dict(memo, detail=True)), 200


@finance_bp.route('/credit-memos/<int:memo_id>/apply', methods=['POST'])
@jwt_required()
@require_permission('finance.edit')
def apply_credit_memo(memo_id):
    """Pakai nota kredit untuk mengurangi sisa tagihan satu faktur penjualan."""
    from models.finance import CreditMemo
    from utils.finance_helpers import apply_credit_memo_to_invoice
    try:
        memo = db.session.query(CreditMemo).filter_by(id=memo_id).with_for_update().first()
        if not memo:
            return jsonify({'error': 'Nota kredit tidak ditemukan'}), 404
        data = request.get_json() or {}
        invoice = db.session.query(Invoice).filter_by(id=data.get('invoice_id')).with_for_update().first()
        if not invoice:
            return jsonify({'error': 'Faktur tidak ditemukan'}), 404
        apply_credit_memo_to_invoice(memo, invoice, data.get('amount'), get_jwt_identity(), date.today())
        db.session.commit()
        return jsonify({'message': 'Nota kredit diterapkan ke faktur', 'credit_memo': _credit_memo_dict(memo, detail=True)}), 200
    except ValueError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/credit-memos/applications/<int:application_id>/undo', methods=['POST'])
@jwt_required()
@require_permission('finance.edit')
def undo_credit_memo_application_route(application_id):
    """Batalkan satu pemakaian (ke faktur) atau pengembalian dana nota kredit."""
    from models.finance import CreditMemo, CreditMemoApplication
    from utils.finance_helpers import undo_credit_memo_application
    try:
        application = db.session.get(CreditMemoApplication, application_id)
        if not application:
            return jsonify({'error': 'Transaksi nota kredit tidak ditemukan'}), 404
        db.session.query(CreditMemo).filter_by(id=application.memo_id).with_for_update().first()
        undo_credit_memo_application(application, get_jwt_identity())
        db.session.commit()
        return jsonify({'message': 'Dibatalkan', 'credit_memo': _credit_memo_dict(application.memo, detail=True)}), 200
    except ValueError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/credit-memos/<int:memo_id>/refund', methods=['POST'])
@jwt_required()
@require_permission('finance.edit')
def refund_credit_memo_route(memo_id):
    """Kembalikan nota kredit ke customer secara tunai/transfer (Dr Piutang / Cr Kas-Bank)."""
    from models.finance import CreditMemo
    from utils.finance_helpers import refund_credit_memo
    try:
        memo = db.session.query(CreditMemo).filter_by(id=memo_id).with_for_update().first()
        if not memo:
            return jsonify({'error': 'Nota kredit tidak ditemukan'}), 404
        data = request.get_json() or {}
        refund_date = datetime.fromisoformat(data['refund_date']).date() if data.get('refund_date') else date.today()
        refund_credit_memo(memo, data.get('bank_account_id'), data.get('amount'), get_jwt_identity(), refund_date)
        db.session.commit()
        return jsonify({'message': 'Pengembalian dana dicatat', 'credit_memo': _credit_memo_dict(memo, detail=True)}), 200
    except ValueError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


AGING_BUCKETS = [('current', 'Belum jatuh tempo'), ('d1_30', '1-30 hari'), ('d31_60', '31-60 hari'),
                 ('d61_90', '61-90 hari'), ('d90_plus', '> 90 hari')]


@finance_bp.route('/reports/aging', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_aging_report():
    """Umur piutang (type=receivable) / hutang (type=payable) per pihak, dalam Rupiah, sampai
    tanggal as_of. Total dibandingkan dengan saldo akun kontrol di buku besar."""
    try:
        kind = request.args.get('type', 'receivable')
        if kind not in ('receivable', 'payable'):
            return jsonify({'error': "type harus 'receivable' atau 'payable'"}), 400
        as_of = datetime.fromisoformat(request.args['as_of']).date() if request.args.get('as_of') else date.today()
        inv_type = 'sales' if kind == 'receivable' else 'purchase'
        # basis=received: due date = date the customer received the documents + TOP.
        # An invoice not exchanged yet has no such due date, so it is never overdue.
        from utils.tukar_faktur import jatuh_tempo_terima
        basis_terima = kind == 'receivable' and request.args.get('basis') == 'received'

        invoices = Invoice.query.filter(
            Invoice.invoice_type == inv_type,
            Invoice.status.notin_(['cancelled', 'paid']),
            Invoice.invoice_date <= as_of,
        ).order_by(Invoice.invoice_date).all()

        parties = {}
        totals = {k: 0.0 for k, _ in AGING_BUCKETS}
        for inv in invoices:
            balance = float(inv.balance_due or 0)
            if balance <= 0.005:
                continue
            rate = float(inv.exchange_rate or 1) if (inv.currency or 'IDR') != 'IDR' else 1.0
            balance_idr = round(balance * rate, 2)
            due = inv.due_date.date() if hasattr(inv.due_date, 'date') else inv.due_date
            ref = due or (inv.invoice_date.date() if hasattr(inv.invoice_date, 'date') else inv.invoice_date)
            not_exchanged = False
            if basis_terima:
                not_exchanged = not inv.customer_received_date or inv.customer_received_date > as_of
                ref = None if not_exchanged else jatuh_tempo_terima(inv)
            days = (as_of - ref).days if ref else 0
            bucket = 'current' if days <= 0 else 'd1_30' if days <= 30 else 'd31_60' if days <= 60 else 'd61_90' if days <= 90 else 'd90_plus'
            if kind == 'receivable':
                party = db.session.get(Customer, inv.customer_id) if inv.customer_id else None
                party_id, party_name = inv.customer_id, party.company_name if party else '(tanpa customer)'
            else:
                from models.purchasing import Supplier
                party = db.session.get(Supplier, inv.supplier_id) if inv.supplier_id else None
                party_id, party_name = inv.supplier_id, party.company_name if party else '(tanpa supplier)'
            row = parties.setdefault(party_id, {'party_id': party_id, 'party_name': party_name, 'total': 0.0,
                                                'buckets': {k: 0.0 for k, _ in AGING_BUCKETS}, 'invoices': []})
            row['buckets'][bucket] += balance_idr
            row['total'] += balance_idr
            totals[bucket] += balance_idr
            row['invoices'].append({'invoice_id': inv.id, 'invoice_number': inv.invoice_number, 'due_date': ref.isoformat() if ref else None,
                                    'not_exchanged': not_exchanged, 'days_overdue': max(days, 0), 'bucket': bucket, 'currency': inv.currency or 'IDR',
                                    'balance': balance, 'balance_idr': balance_idr})

        total = round(sum(totals.values()), 2)
        from utils.coa_roles import CoaRoles
        _roles = CoaRoles()
        _pred = _roles.receivable_control if kind == 'receivable' else _roles.payable_control
        control_codes = [a.account_code for a in Account.query.all() if _pred(a)]
        entries = AccountingEntry.query.filter(AccountingEntry.account_code.in_(control_codes), AccountingEntry.status == 'posted',
                                               AccountingEntry.entry_date <= as_of).all()
        gl = sum(float(e.debit_amount or 0) - float(e.credit_amount or 0) for e in entries)
        if kind == 'payable':
            gl = -gl
        credit_memo_balance = 0.0
        if kind == 'receivable':
            from models.finance import CreditMemo
            credit_memo_balance = sum(m.balance for m in CreditMemo.query.filter(CreditMemo.memo_date <= as_of).all())
        return jsonify({
            'credit_memo_balance': round(credit_memo_balance, 2),
            'type': kind, 'as_of': as_of.isoformat(), 'basis': 'received' if basis_terima else 'invoice',
            'buckets': [{'key': k, 'label': l} for k, l in AGING_BUCKETS],
            'parties': sorted(parties.values(), key=lambda r: -r['total']),
            'totals': {**{k: round(v, 2) for k, v in totals.items()}, 'total': total},
            'gl_control_balance': round(gl, 2), 'difference': round(total - gl, 2),
            'unexplained_difference': round(total - gl - credit_memo_balance, 2),
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/reports/sales-report', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_sales_report():
    """Laporan Penjualan: a standalone sales register (per general
    accounting convention - revenue-side detail: who bought what, when, for
    how much, net of discount) for a free date range (2026-10-22). Does NOT
    embed or re-derive the Income Statement here - that's its own report
    (get_income_statement()) on its own page; this endpoint only reads the
    same underlying GL postings so the two independently agree, without
    one being rendered inside the other.
      - Penjualan: gross (quantity * unit_price) per invoice line, summed
        from InvoiceItem - same figure create_invoice's GL posting credits
        to 4-1000 Pendapatan Penjualan.
      - Diskon: gross minus InvoiceItem.total_amount (net) - same figure
        posted to 4-1200 Diskon Penjualan (see create_invoice's 2026-10-22
        fix for why this used to read Rp0 from an unrelated header field).
      - BPP: summed from the COGS journal shipping.py posts per shipment
        (reference_type='sales_delivery'), traced back to each invoice via
        its linked ShippingOrder rows.

    Per-invoice BPP is best-effort: an invoice whose shipment predates the
    2026-10-22 cost-basis fixes (Accurate sync balanceUnitCost, buffer_stock
    WO-cost) may show Rp0 for lines whose stock-in event never carried a
    cost - that's a data-completeness gap in the underlying InventoryTransaction
    history, not a bug in this endpoint.
    """
    try:
        from models.shipping import ShippingOrder
        from datetime import datetime as dt, timedelta

        date_from_str = request.args.get('date_from')
        date_to_str = request.args.get('date_to')
        if date_from_str:
            date_from = dt.strptime(date_from_str, '%Y-%m-%d').date()
        else:
            today = get_local_now().date()
            date_from = today.replace(day=1)
        if date_to_str:
            date_to = dt.strptime(date_to_str, '%Y-%m-%d').date()
        else:
            date_to = get_local_now().date()

        # Match create_invoice()'s own GL-posting condition exactly
        # (invoice_type=='sales' + has a customer, no status gate at all -
        # 'status' here is a payment-tracking field, default 'draft' at
        # creation, not a document-draft/unconfirmed flag - the GL entry is
        # posted unconditionally at invoice creation). Excluding
        # status=='draft' here (an earlier version of this endpoint did)
        # undercounted real posted revenue by exactly the sum of invoices
        # still sitting in 'draft' payment status - caught via this
        # endpoint's own rekonsiliasi block disagreeing with the GL by
        # Rp2.270.000 on first test (2026-10-22). Only 'cancelled' is
        # excluded, matching the one status invoice cancellation actually
        # reverses the journal for (see invoice.status = 'cancelled' call site).
        invoices = Invoice.query.filter(
            Invoice.invoice_type == 'sales',
            Invoice.customer_id.isnot(None),
            Invoice.status != 'cancelled',
            Invoice.is_down_payment.is_(False),     # uang muka bukan penjualan
            Invoice.invoice_date >= date_from,
            Invoice.invoice_date <= date_to,
        ).order_by(Invoice.invoice_date.asc()).all()

        rows = []
        total_penjualan = total_diskon = total_bpp = 0.0

        for inv in invoices:
            # Derive gross/diskon from InvoiceItem lines (2026-10-22 fix) -
            # invoice.discount_amount is a SEPARATE header-level field only
            # populated when a caller explicitly passes discount_amount in
            # the request; it has nothing to do with each item's own
            # discount_percent, which is what create_invoice's GL posting
            # actually sums into the 4-1200 Diskon Penjualan entry. Reading
            # discount_amount here silently showed Rp0 diskon for every
            # invoice created via per-item discount_percent (the normal
            # path), while 'penjualan' (subtotal + discount_amount) was
            # actually the NET amount mislabeled as gross - caught because
            # the rekonsiliasi block's GL-balance total didn't match the
            # row total by exactly the missing discount.
            penjualan = sum(bruto_baris_faktur(item, inv) for item in inv.items) * _kurs_jual(inv)
            diskon = penjualan - float(inv.subtotal or 0) * _kurs_jual(inv)
            diskon_percent = round((diskon / penjualan) * 100, 2) if penjualan else 0.0

            shipping_order_ids = [so.id for so in ShippingOrder.query.filter_by(invoice_id=inv.id).all()]
            if not shipping_order_ids and inv.sales_order_id:
                # Fallback (2026-10-22): a shipment created before
                # create_invoice() was ever passed shipping_order_ids (or
                # whose link was otherwise never set) still has its
                # sales_order_id - pick up any shipment for the SAME sales
                # order that no OTHER invoice has already claimed, so its
                # real HPP isn't silently excluded from this invoice's BPP.
                # Caught live: a Rp97.183.346 HPP posting never showed up
                # anywhere in this report because its ShippingOrder.invoice_id
                # was NULL even though the invoice for that sale existed.
                shipping_order_ids = [
                    so.id for so in ShippingOrder.query.filter_by(
                        sales_order_id=inv.sales_order_id, invoice_id=None
                    ).all()
                ]
            bpp = 0.0
            if shipping_order_ids:
                bpp = db.session.query(func.sum(AccountingEntry.debit_amount)).filter(
                    AccountingEntry.reference_type == 'sales_delivery',
                    AccountingEntry.reference_id.in_(shipping_order_ids),
                    AccountingEntry.account_code.like('5-1%'),
                    AccountingEntry.status == 'posted',
                ).scalar() or 0.0
                bpp = float(bpp)

            laba_kotor = penjualan - diskon - bpp
            total_penjualan += penjualan
            total_diskon += diskon
            total_bpp += bpp

            # Packaging context (isi/karton, satuan, jumlah) - from the
            # invoice's first/primary line item and its product's
            # ProductPackaging master data (packs_per_karton), for
            # management review ("berapa kerton, isi berapa dalam 1
            # karton, satuannya apa"). Multi-item invoices only show the
            # first line's packaging here - the per-product view
            # (sales-report-by-product) is the source of truth per product.
            primary_item = inv.items[0] if inv.items else None
            product_name = None
            packs_per_karton = None
            if primary_item and primary_item.product:
                product_name = primary_item.product.name
                if primary_item.product.packaging:
                    packs_per_karton = primary_item.product.packaging.packs_per_karton

            rows.append({
                'invoice_id': inv.id,
                'invoice_number': inv.invoice_number,
                'invoice_date': inv.invoice_date.isoformat() if inv.invoice_date else None,
                'customer_name': inv.customer.company_name if inv.customer else None,
                'product_name': product_name,
                'satuan': primary_item.uom if primary_item else None,
                'jumlah': float(primary_item.quantity) if primary_item else None,
                'packs_per_karton': packs_per_karton,
                'penjualan': round(penjualan, 2),
                'diskon_percent': diskon_percent,
                'diskon': round(diskon, 2),
                'bpp': round(bpp, 2),
                'laba_kotor': round(laba_kotor, 2),
            })

        return jsonify({
            'period': {'date_from': date_from.isoformat(), 'date_to': date_to.isoformat()},
            'rows': rows,
            'totals': {
                'penjualan': round(total_penjualan, 2),
                'diskon': round(total_diskon, 2),
                'bpp': round(total_bpp, 2),
                'laba_kotor': round(total_penjualan - total_diskon - total_bpp, 2),
            },
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/reports/sales-report-by-product', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_sales_report_by_product():
    """Per-product view of the same Laporan Penjualan (2026-10-22) - same
    Penjualan/Diskon/BPP/Laba Kotor columns as get_sales_report(), grouped
    by product instead of by invoice, for management to see which specific
    products are actually profitable.

    Penjualan/Diskon come from InvoiceItem (gross = quantity * unit_price,
    diskon = gross - total_amount, since total_amount is stored net of the
    line's own discount_percent). BPP comes directly from
    InventoryTransaction.total_cost for 'out' movements referencing a sales
    shipment - more reliable here than re-deriving from AccountingEntry
    (which has no product_id to group by), and already the exact cost
    shipping.py used when it posted the HPP journal for that same line.
    """
    try:
        from models.wms_advanced import InventoryTransaction
        from datetime import datetime as dt

        date_from_str = request.args.get('date_from')
        date_to_str = request.args.get('date_to')
        if date_from_str:
            date_from = dt.strptime(date_from_str, '%Y-%m-%d').date()
        else:
            today = get_local_now().date()
            date_from = today.replace(day=1)
        if date_to_str:
            date_to = dt.strptime(date_to_str, '%Y-%m-%d').date()
        else:
            date_to = get_local_now().date()

        items = db.session.query(InvoiceItem, Invoice).join(
            Invoice, InvoiceItem.invoice_id == Invoice.id
        ).filter(
            Invoice.invoice_type == 'sales',
            Invoice.customer_id.isnot(None),
            Invoice.status != 'cancelled',
            Invoice.invoice_date >= date_from,
            Invoice.invoice_date <= date_to,
            InvoiceItem.product_id.isnot(None),
        ).all()

        by_product = {}
        for item, inv in items:
            pid = item.product_id
            gross = bruto_baris_faktur(item, inv) * _kurs_jual(inv)
            net = float(item.total_amount or 0) * _kurs_jual(inv)
            diskon = gross - net
            slot = by_product.setdefault(pid, {
                'product_id': pid,
                'product_name': item.product.name if item.product else item.description,
                'penjualan': 0.0, 'diskon': 0.0, 'qty_terjual': 0.0,
            })
            slot['penjualan'] += gross
            slot['diskon'] += diskon
            slot['qty_terjual'] += float(item.quantity)

        bpp_rows = db.session.query(
            InventoryTransaction.product_id,
            func.sum(InventoryTransaction.total_cost)
        ).filter(
            InventoryTransaction.direction == 'out',
            InventoryTransaction.reference_type.in_(['sales_order', 'sales_delivery']),
            InventoryTransaction.transaction_date >= date_from,
            InventoryTransaction.transaction_date <= date_to,
            InventoryTransaction.product_id.isnot(None),
        ).group_by(InventoryTransaction.product_id).all()
        bpp_by_product = {pid: float(total or 0) for pid, total in bpp_rows}

        rows = []
        for pid, slot in by_product.items():
            bpp = bpp_by_product.get(pid, 0.0)
            rows.append({
                'product_id': pid,
                'product_name': slot['product_name'],
                'qty_terjual': round(slot['qty_terjual'], 3),
                'penjualan': round(slot['penjualan'], 2),
                'diskon': round(slot['diskon'], 2),
                'bpp': round(bpp, 2),
                'laba_kotor': round(slot['penjualan'] - slot['diskon'] - bpp, 2),
            })
        rows.sort(key=lambda r: r['penjualan'], reverse=True)

        totals = {
            'penjualan': round(sum(r['penjualan'] for r in rows), 2),
            'diskon': round(sum(r['diskon'] for r in rows), 2),
            'bpp': round(sum(r['bpp'] for r in rows), 2),
            'laba_kotor': round(sum(r['laba_kotor'] for r in rows), 2),
        }

        return jsonify({
            'period': {'date_from': date_from.isoformat(), 'date_to': date_to.isoformat()},
            'rows': rows,
            'totals': totals,
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/reports/balance-sheet', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_balance_sheet():
    try:
        as_of_date = request.args.get('date') or request.args.get('as_of_date') or get_local_now().date().isoformat()

        # Real balance-sheet calculation from posted accounting entries, per
        # this system's actual chart of accounts convention (confirmed
        # 2026-09-19): 1-1xxx current assets, 1-2xxx fixed assets, 2-1xxx
        # current liabilities, 2-2xxx long-term liabilities, 3-xxxx equity.
        # Previously this endpoint returned an all-zero hardcoded object
        # with a "not implemented yet" TODO - the page never showed real
        # numbers regardless of how much real GL activity existed.
        from models.finance import Account, AccountingEntry

        # Saldo per akun diambil hanya dari jurnal posted bertanggal <= as_of_date,
        # supaya neraca di tanggal lampau konsisten dengan laba yang juga
        # difilter sampai tanggal yang sama (sebelumnya saldo = seluruh waktu,
        # sehingga neraca tanggal lama tidak seimbang bila ada transaksi
        # sesudahnya).
        try:
            _asof = datetime.strptime(as_of_date, '%Y-%m-%d').date()
        except ValueError:
            _asof = get_local_now().date()
            as_of_date = _asof.isoformat()
        _net = {
            code: float(d or 0) - float(c or 0)
            for code, d, c in db.session.query(
                AccountingEntry.account_code,
                db.func.sum(AccountingEntry.debit_amount),
                db.func.sum(AccountingEntry.credit_amount),
            ).filter(AccountingEntry.status == 'posted', AccountingEntry.entry_date <= _asof)
             .group_by(AccountingEntry.account_code).all()
        }
        _accounts = {a.account_code: a for a in Account.query.all()}

        def _signed(code):
            acc = _accounts.get(code)
            if not acc:
                return 0.0
            v = _net.get(code, 0.0)
            return v if acc.normal_balance == 'debit' else -v

        def code_balance(code):
            return _signed(code)

        def prefix_balance(prefix, exclude=()):
            return sum(_signed(a.account_code) for a in _accounts.values()
                       if a.is_active and a.account_code.startswith(prefix) and a.account_code not in exclude)

        # Fase 6 audit fix (fix_report_2.md, 2026-10-01): current_year_earnings
        # (ditambahkan Fase 1 fix_report.md) sebelumnya dihitung dari
        # prefix_balance('4-'/'5-'/'6-') yang TIDAK difilter tanggal sama
        # sekali (Account.balance menjumlahkan SEMUA AccountingEntry posted
        # sepanjang masa) - laba tahun-tahun sebelumnya ikut tercampur ke
        # laba tahun berjalan. Keputusan pemilik (dikonfirmasi 2026-10-01,
        # sebelum kode ini ditulis): perusahaan BELUM punya praktik jurnal
        # penutupan tahunan manual ke akun 3-3000 - akun 4/5/6-xxxx terus
        # terakumulasi sejak awal pemakaian sistem, tidak pernah di-nol-kan.
        # Jadi laba tahun-tahun sebelumnya DIHITUNG REAL-TIME dari data
        # historis (bukan dari jurnal penutupan sungguhan yang tidak ada)
        # dan dimasukkan ke retained_earnings setiap kali laporan dibuka.
        # (date-ranged revenue/expense sums now come from the shared
        # _classified_balance_in_range() module-level helper, below)

        from utils.coa_roles import CoaRoles
        roles = CoaRoles()
        _active = [a for a in _accounts.values() if a.is_active]

        def asset_sum(pred):
            return sum(_net.get(a.account_code, 0.0) for a in _active if a.account_type == 'asset' and pred(a))

        def credit_sum(account_type, pred):
            return sum(-_net.get(a.account_code, 0.0) for a in _active if a.account_type == account_type and pred(a))

        # Assets use raw debit-credit so contra accounts (cadangan piutang, akumulasi penyusutan)
        # naturally reduce the total; liabilities/equity use credit-debit.
        cash = asset_sum(roles.cash)
        accounts_receivable = asset_sum(roles.receivable)
        inventory = asset_sum(roles.inventory)
        prepaid_expenses = asset_sum(roles.prepaid)
        total_current_assets = cash + accounts_receivable + inventory + prepaid_expenses

        property_plant_equipment = asset_sum(roles.fixed_cost)
        accumulated_depreciation = asset_sum(roles.accumulated_depreciation)  # negatif (saldo kredit)
        net_fixed_assets = property_plant_equipment + accumulated_depreciation
        total_assets = total_current_assets + net_fixed_assets

        accounts_payable = credit_sum('liability', roles.payable)
        short_term_debt = credit_sum('liability', roles.short_term_debt)
        long_term_debt = credit_sum('liability', roles.long_term_debt)
        # Everything else owed (accrued, taxes, GR/IR, salaries, advances...) is a current liability.
        accrued_liabilities = credit_sum(
            'liability', lambda a: not (roles.payable(a) or roles.short_term_debt(a) or roles.long_term_debt(a)))
        total_current_liabilities = accounts_payable + accrued_liabilities + short_term_debt

        total_long_term_liabilities = long_term_debt
        total_liabilities = total_current_liabilities + total_long_term_liabilities

        # Fase 1 fix (audit 29 Sept 2026): equity sebelumnya cuma membaca
        # 3-1000/3-2000/3-3000 dan tidak pernah memasukkan laba/rugi tahun
        # berjalan (akun 4-xxxx pendapatan dikurangi 5-xxxx/6-xxxx beban),
        # jadi neraca selisih persis sebesar net income begitu ada transaksi
        # pendapatan/beban yang belum diposting manual ke akun equity.
        #
        # Fase 6 fix (fix_report_2.md, 2026-10-01): direvisi supaya
        # current_year_earnings HANYA laba/rugi tahun berjalan (1 Jan
        # tahun as_of_date sampai as_of_date) - laba tahun-tahun sebelumnya
        # dihitung terpisah dan digabung ke retained_earnings, bukan ikut
        # current_year_earnings. Keputusan pemilik (2026-10-01): perusahaan
        # belum punya praktik jurnal penutupan tahunan manual ke 3-3000,
        # jadi laba tahun-tahun sebelumnya dihitung real-time dari data
        # historis setiap laporan dibuka, bukan dari saldo 3-3000 yang
        # sudah "ditutup" (karena memang belum pernah ditutup).
        try:
            as_of_date_parsed = datetime.strptime(as_of_date, '%Y-%m-%d').date()
        except ValueError:
            as_of_date_parsed = get_local_now().date()
        current_year_start = as_of_date_parsed.replace(month=1, day=1)
        day_before_current_year = current_year_start - timedelta(days=1)

        # Fase 1/6 follow-up fix (2026-10-01, found via real production
        # testing after server came back online): chart of accounts has a
        # 3rd expense prefix '7-xxxx' (confirmed: '7-1000' Beban Gaji,
        # payroll expense, deliberately kept separate from '6-xxxx' Beban
        # Operasional per owner confirmation 2026-10-01) that the original
        # 4/5/6 pattern never anticipated - expense was understated by the
        # full payroll amount, overstating current_year_earnings by the
        # same amount and throwing off the whole balance sheet. Neither the
        # Fase 1 nor Fase 6 pytest tests caught this because they only used
        # synthetic test accounts matching the assumed 4/5/6 pattern, never
        # exercised against the real production chart of accounts.
        # fix_report_3.md: replaced the hand-maintained '4-'/'5-'/'6-'/'7-'
        # prefix sum (which silently missed '8-'/'9-' expense accounts -
        # this repo's own CoA has '9-1000' Beban Bunga - causing
        # current_year_earnings here to silently disagree with
        # get_income_statement()'s net_income for any company posting to
        # an 8-/9- expense account) with _classified_balance_in_range(),
        # driven by the SAME classify_account() both reports now share.
        current_year_revenue = _classified_balance_in_range('revenue', date_from=current_year_start, date_to=as_of_date_parsed)
        current_year_expense = _classified_balance_in_range('expense', date_from=current_year_start, date_to=as_of_date_parsed)
        current_year_earnings = current_year_revenue - current_year_expense

        prior_years_revenue = _classified_balance_in_range('revenue', date_to=day_before_current_year)
        prior_years_expense = _classified_balance_in_range('expense', date_to=day_before_current_year)
        prior_years_net_income = prior_years_revenue - prior_years_expense

        # Modal = every equity account that is not Laba Ditahan / Laba Tahun Berjalan.
        common_stock = credit_sum('equity', lambda a: not a.is_header and not roles.retained(a))
        retained_earnings = credit_sum('equity', lambda a: not a.is_header and roles.retained(a)) + prior_years_net_income
        total_equity = common_stock + retained_earnings + current_year_earnings

        # fix_report_3.md: unclassified_accounts - active asset/liability/
        # equity accounts with a non-zero balance that none of the literal
        # code/prefix buckets above actually sum. This is how the '7-1000'
        # and '2-1210' production bugs (fix_report_2.md Fase 11) would have
        # shown up immediately instead of silently throwing off the Neraca -
        # any FUTURE account in the same situation now surfaces here instead
        # of waiting for someone to notice an imbalance. revenue/expense
        # accounts are intentionally excluded (they already flow into
        # current_year_earnings/retained_earnings above via classify_account,
        # not individually listed on the Neraca).
        unclassified_accounts = []
        for acc in _active:
            if acc.account_type != 'asset' or acc.is_header or roles.asset_classified(acc):
                continue
            balance = _net.get(acc.account_code, 0.0)
            if abs(balance) > 0.01:
                unclassified_accounts.append({
                    'account_code': acc.account_code,
                    'account_name': acc.account_name,
                    'account_type': 'asset',
                    'balance': balance,
                })

        total_liabilities_equity = total_liabilities + total_equity
        imbalance = total_assets - total_liabilities_equity
        is_balanced = abs(imbalance) < 0.01

        warnings = []
        if not is_balanced:
            warnings.append(f'Neraca tidak seimbang: selisih Rp{imbalance:,.2f} (aset - liabilitas - ekuitas).')
        for ua in unclassified_accounts:
            warnings.append(
                f"Akun {ua['account_code']} ({ua['account_name']}) bersaldo Rp{ua['balance']:,.2f} "
                f"tidak termasuk kategori manapun di Neraca - kemungkinan kode akun di luar "
                f"konvensi yang sudah ditangani."
            )

        account_detail = {'assets': [], 'liabilities': [], 'equity': []}
        for acc in sorted(_active, key=lambda x: x.account_code):
            if acc.is_header or abs(_net.get(acc.account_code, 0.0)) <= 0.005:
                continue
            bucket = {'asset': 'assets', 'liability': 'liabilities', 'equity': 'equity'}.get(acc.account_type)
            if bucket:
                raw = _net.get(acc.account_code, 0.0)
                account_detail[bucket].append({'code': acc.account_code, 'name': acc.account_name,
                                               'balance': raw if bucket == 'assets' else -raw})

        balance_sheet = {
            'assets': {
                'current_assets': {
                    'cash': cash,
                    'accounts_receivable': accounts_receivable,
                    'inventory': inventory,
                    'prepaid_expenses': prepaid_expenses,
                    'total_current_assets': total_current_assets
                },
                'fixed_assets': {
                    'property_plant_equipment': property_plant_equipment,
                    'accumulated_depreciation': accumulated_depreciation,
                    'net_fixed_assets': net_fixed_assets
                },
                'total_assets': total_assets
            },
            'liabilities': {
                'current_liabilities': {
                    'accounts_payable': accounts_payable,
                    'accrued_liabilities': accrued_liabilities,
                    'short_term_debt': short_term_debt,
                    'total_current_liabilities': total_current_liabilities
                },
                'long_term_liabilities': {
                    'long_term_debt': long_term_debt,
                    'total_long_term_liabilities': total_long_term_liabilities
                },
                'total_liabilities': total_liabilities
            },
            'equity': {
                'common_stock': common_stock,
                'retained_earnings': retained_earnings,
                'current_year_earnings': current_year_earnings,
                'total_equity': total_equity
            },
            'account_detail': account_detail,
            'total_liabilities_equity': total_liabilities + total_equity,
            # fix_report_3.md: new fields, additive - existing keys above
            # are all untouched so old callers/tests keep working.
            'unclassified_accounts': unclassified_accounts,
            'is_balanced': is_balanced,
            'imbalance': imbalance,
            'warnings': warnings,
        }

        return jsonify({
            'balance_sheet': balance_sheet,
            'as_of_date': as_of_date,
            'message': 'Dihitung dari posting GL riil sampai dengan tanggal laporan (jurnal posted bertanggal <= tanggal) - bukan estimasi.'
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@finance_bp.route('/reports/cash-flow', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_cash_flow_report():
    try:
        from datetime import date as date_cls
        from utils.finance_helpers import get_real_cash_flow, get_cash_balance_as_of

        # Periode bebas (2026-11-26, permintaan Finance: "pilihan periodenya
        # hanya tahun ya? minta tambahin bulannya"). `year` tetap diterima untuk
        # pemanggil lama; kalau date_from/date_to diisi, itu yang dipakai.
        from datetime import timedelta as _td
        dari_str = request.args.get('date_from')
        sampai_str = request.args.get('date_to')
        if dari_str and sampai_str:
            try:
                start_date = datetime.strptime(dari_str, '%Y-%m-%d').date()
                end_date = datetime.strptime(sampai_str, '%Y-%m-%d').date()
            except ValueError:
                return jsonify({'error': 'Tanggal periode harus format YYYY-MM-DD'}), 400
            if end_date < start_date:
                return jsonify({'error': 'Tanggal akhir tidak boleh sebelum tanggal awal'}), 400
            year = end_date.year
        else:
            year = request.args.get('year', get_local_now().year, type=int)
            start_date = date_cls(year, 1, 1)
            end_date = date_cls(year, 12, 31)

        real = get_real_cash_flow(start_date, end_date)
        # Kas awal = saldo sehari sebelum periode mulai, bukan selalu akhir tahun
        # lalu - kalau tidak, laporan bulan Maret akan mengaku kas awalnya saldo
        # 31 Desember dan selisihnya lari ke mana-mana.
        beginning_cash = get_cash_balance_as_of(start_date - _td(days=1))
        ending_cash = beginning_cash + real['net_cash_flow']

        cash_flow = {
            'operating_activities': {
                'cash_in': real['operating']['in'],
                'cash_out': real['operating']['out'],
                'net_cash_from_operations': real['operating']['net']
            },
            'investing_activities': {
                'net_cash_from_investing': real['investing']['net']
            },
            'financing_activities': {
                'net_cash_from_financing': real['financing']['net']
            },
            'net_change_in_cash': real['net_cash_flow'],
            'beginning_cash': beginning_cash,
            'ending_cash': ending_cash
        }

        return jsonify({
            'cash_flow': cash_flow,
            'period': (f"Year {year}" if (start_date.month, start_date.day) == (1, 1)
                       and (end_date.month, end_date.day) == (12, 31)
                       else f"{start_date.isoformat()} s/d {end_date.isoformat()}"),
            'date_from': start_date.isoformat(),
            'date_to': end_date.isoformat(),
            'message': 'Dihitung dari posting GL riil (Kas/Bank) - bukan estimasi. Investing/financing akan terisi begitu ada transaksi aset tetap/pinjaman yang benar-benar posting ke GL.'
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@finance_bp.route('/cost-centers', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_cost_centers():
    try:
        centers = CostCenter.query.filter_by(is_active=True).all()
        return jsonify({
            'cost_centers': [{
                'id': c.id,
                'code': c.code,
                'name': c.name
            } for c in centers]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ===============================
# DASHBOARD ENDPOINTS
# ===============================

@finance_bp.route('/dashboard/kpis', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_dashboard_kpis():
    """Get finance dashboard KPIs.

    Bug fixed 2026-10-07 (found via a user-requested dashboard audit):
    total_expenses and cash_balance used to be fabricated as fixed ratios
    of total_revenue (expenses = revenue*0.76, cash = revenue*0.36) -
    NOT computed from any real expense/GL/bank data, despite this system
    already having real Chart-of-Accounts-based expense totals (see
    get_income_statement()'s _classified_balance_in_range() a few
    hundred lines above) and a real Kas/Bank ledger balance
    (utils.finance_helpers.get_cash_balance_as_of()). This made
    profit_margin always compute to exactly 24.0% whenever any revenue
    existed (100% - the hardcoded 76% expense ratio) regardless of
    actual financial performance - a dead giveaway once noticed. Now
    reuses those same real calculations instead of guessing.
    """
    try:
        from utils.finance_helpers import get_cash_balance_as_of

        # Pendapatan dan beban sama-sama dari buku besar (klasifikasi yang sama
        # dengan Laba Rugi), supaya laba dashboard = laba bersih Laba Rugi.
        # Sebelumnya pendapatan = SUM(total faktur) - ikut menghitung PPN
        # keluaran dan membuang faktur draft yang sudah terjurnal - lalu
        # dikurangi beban tanpa PPN.
        total_revenue = _classified_balance_in_range('revenue')
        total_expenses = _classified_balance_in_range('expense')

        accounts_receivable = float(db.session.query(func.sum(Invoice.balance_due * func.coalesce(Invoice.exchange_rate, 1))).filter(
            Invoice.invoice_type == 'sales',
            Invoice.balance_due > 0,
            Invoice.status != 'cancelled'
        ).scalar() or 0)

        accounts_payable = float(db.session.query(func.sum(Invoice.balance_due)).filter(
            Invoice.invoice_type == 'purchase',
            Invoice.balance_due > 0,
            Invoice.status != 'cancelled'
        ).scalar() or 0)

        net_profit = total_revenue - total_expenses
        profit_margin = (net_profit / total_revenue * 100) if total_revenue > 0 else 0
        cash_balance = get_cash_balance_as_of(get_local_now().date())
        working_capital = cash_balance + accounts_receivable - accounts_payable

        kpis = {
            'total_revenue': total_revenue,
            'total_expenses': total_expenses,
            'net_profit': net_profit,
            'profit_margin': profit_margin,
            'cash_balance': cash_balance,
            'accounts_receivable': accounts_receivable,
            'accounts_payable': accounts_payable,
            'working_capital': working_capital
        }

        return jsonify({'kpis': kpis}), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@finance_bp.route('/dashboard/cash-flow', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_dashboard_cash_flow():
    """Get cash flow data for dashboard - computed from real GL postings
    against Kas/Bank accounts, month by month. Previously estimated cash_out
    as a fixed 80-82% of cash_in (or fabricated entirely when no Payment rows
    existed) - now both cash_in and cash_out are real."""
    try:
        from datetime import timedelta
        from utils.finance_helpers import get_real_cash_flow

        cash_flow = []
        current_date = get_local_now()

        for i in range(6):
            month_start = (current_date.replace(day=1) - timedelta(days=i * 30)).replace(day=1)
            next_month = (month_start + timedelta(days=32)).replace(day=1)
            month_end = next_month - timedelta(days=1)
            month_name = month_start.strftime('%b')

            real = get_real_cash_flow(month_start.date(), month_end.date())

            cash_flow.insert(0, {
                'month': month_name,
                'cash_in': real['cash_in'],
                'cash_out': real['cash_out'],
                'net_cash_flow': real['net_cash_flow']
            })

        return jsonify({'cash_flow': cash_flow}), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@finance_bp.route('/dashboard/expenses', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_dashboard_expenses():
    """Get expense breakdown for dashboard - real per-category totals from
    the Chart of Accounts/AccountingEntry, same categorization convention
    as get_income_statement() (5-1xxx COGS split by materials/labor/
    overhead, 6-/8-1 selling, 7-/8-2 admin, 9- other). Previously this
    split a single fabricated expense_base (itself derived from purchase
    invoices or 80% of total payments) into fixed percentages
    (36.8%/29.5%/15.8%/8.9%/5.5%/3.5%) that never reflected the real books
    at all."""
    try:
        expense_accounts = _classified_accounts('expense')

        # Same COGS/selling/admin split as get_income_statement() (2026-10-22
        # fix applied here too for consistency): 5-1210/5-1220 (Upah Borongan
        # / Tunjangan Karyawan Langsung) count as labor, and the
        # unambiguously-manufacturing 6-xxxx accounts count as overhead, not
        # selling expense.
        from utils.coa_roles import CoaRoles
        roles = CoaRoles()
        bal = {}
        for a in expense_accounts:
            k = roles.expense_bucket(a)
            bal[k] = bal.get(k, 0.0) + _account_balance_in_range(a)
        materials = bal.get('direct_materials', 0.0) + bal.get('cogs_other', 0.0)
        labor = bal.get('direct_labor', 0.0)
        manufacturing = bal.get('overhead', 0.0)
        selling = bal.get('selling', 0.0)
        admin = bal.get('admin', 0.0)
        others = bal.get('interest', 0.0) + bal.get('other', 0.0)

        categories = [
            ('Raw Materials', materials),
            ('Labor Costs', labor),
            ('Manufacturing', manufacturing),
            ('Marketing & Sales', selling),
            ('Administration', admin),
            ('Others', others),
        ]
        total = sum(amount for _, amount in categories)

        if total > 0:
            expenses = [
                {'category': cat, 'amount': amount, 'percentage': round(amount / total * 100, 1)}
                for cat, amount in categories if amount != 0
            ]
        else:
            expenses = []

        return jsonify({'expenses': expenses}), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@finance_bp.route('/dashboard/revenue', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_dashboard_revenue():
    """Get revenue data for dashboard - real month-by-month revenue/expenses/
    profit for the last 6 months, computed from actual sales Invoices and
    real GL expense postings. Previously spread a single fabricated
    average across 6 fixed month labels (Jul-Dec regardless of the actual
    current month) with an invented +8%/month growth curve and a
    repeating +/-5% variance pattern, then applied the same hardcoded 77%
    expense ratio bug as the old /dashboard/kpis."""
    try:
        from datetime import timedelta

        revenue = []
        today = get_local_now().date()

        for i in range(5, -1, -1):
            # Aritmetika bulan yang benar (sebelumnya mundur i*30 hari, yang
            # bisa melewati Februari dari awal Maret).
            m_index = today.year * 12 + (today.month - 1) - i
            month_start = date(m_index // 12, m_index % 12 + 1, 1)
            n_index = m_index + 1
            month_end = date(n_index // 12, n_index % 12 + 1, 1) - timedelta(days=1)
            month_name = month_start.strftime('%b')

            # Pendapatan & beban sama-sama dari buku besar (klasifikasi yang
            # sama dengan Laba Rugi) - bukan total faktur yang ikut menghitung
            # PPN dan membuang faktur draft yang sudah terjurnal.
            monthly_revenue = _classified_balance_in_range('revenue', date_from=month_start, date_to=month_end)
            monthly_expenses = _classified_balance_in_range('expense', date_from=month_start, date_to=month_end)
            monthly_profit = monthly_revenue - monthly_expenses

            revenue.append({
                'month': month_name,
                'revenue': monthly_revenue,
                'profit': monthly_profit,
                'expenses': monthly_expenses
            })

        return jsonify({'revenue': revenue}), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ===============================
# ADDITIONAL FINANCE ENDPOINTS
# ===============================

@finance_bp.route('/chart-of-accounts', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_chart_of_accounts():
    """Get chart of accounts, with real-time balance per account computed
    from AccountingEntry (there is no cached balance column on Account -
    balance = SUM(debit) - SUM(credit) for debit-normal accounts, or the
    inverse for credit-normal accounts, per standard accounting convention).
    """
    try:
        from sqlalchemy import func

        accounts = Account.query.order_by(Account.account_code).all()

        balance_rows = (
            db.session.query(
                AccountingEntry.account_id,
                func.coalesce(func.sum(AccountingEntry.debit_amount), 0).label('total_debit'),
                func.coalesce(func.sum(AccountingEntry.credit_amount), 0).label('total_credit'),
            )
            .filter(AccountingEntry.status == 'posted')
            .group_by(AccountingEntry.account_id)
            .all()
        )
        balances_by_account = {row.account_id: (float(row.total_debit), float(row.total_credit)) for row in balance_rows}

        accounts_by_id = {a.id: a for a in accounts}

        result = []
        for a in accounts:
            total_debit, total_credit = balances_by_account.get(a.id, (0.0, 0.0))
            if a.normal_balance == 'debit':
                balance = total_debit - total_credit
            else:
                balance = total_credit - total_debit

            parent = accounts_by_id.get(a.parent_id) if a.parent_id else None

            result.append({
                'id': a.id,
                'code': a.account_code,
                'name': a.account_name,
                'type': a.account_type,
                'normal_balance': a.normal_balance,
                'balance': balance,
                'is_header': a.is_header,
                'is_cash_bank': a.is_cash_bank,
                'currency': a.currency or 'IDR',
                'bank_name': a.bank_name,
                'account_number': a.account_number,
                'account_holder': a.account_holder,
                'level': a.level,
                'is_active': a.is_active,
                'description': a.description,
                'parent_id': a.parent_id,
                'parent_code': parent.account_code if parent else None,
                'parent_name': parent.account_name if parent else None,
            })

        return jsonify({'accounts': result}), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500

TYPE_LEAD_DIGIT = {'asset': '1', 'liability': '2', 'equity': '3', 'revenue': '4', 'expense': '6'}


@finance_bp.route('/chart-of-accounts/next-code', methods=['GET'])
@jwt_required()
@require_permission('accounting.view')
def next_account_code():
    """Suggest the next free account code. Accurate chart only: a detail account under header 1002 gets
    100201, 100202, ...; a new header gets the next free 4-digit code in its type's range."""
    from utils.coa_roles import is_accurate_coa
    if not is_accurate_coa():
        return jsonify({'code': None, 'message': 'Penomoran otomatis hanya untuk Chart of Accounts format Accurate; isi kode manual.'}), 200
    parent_code = (request.args.get('parent_code') or '').strip()
    acc_type = (request.args.get('type') or '').strip().lower()
    if parent_code:
        parent = Account.query.filter_by(account_code=parent_code).first()
        if not parent:
            return jsonify({'error': f"Akun induk '{parent_code}' tidak ditemukan"}), 404
        width = len(parent_code) + 2
        used = [int(c[0][len(parent_code):]) for c in db.session.query(Account.account_code).filter(
            Account.account_code.like(parent_code + '%')).all()
            if len(c[0]) == width and c[0][len(parent_code):].isdigit()]
        nxt = (max(used) + 1) if used else 1
        if nxt > 99:
            return jsonify({'error': f'Kode di bawah {parent_code} sudah penuh (maks 99 akun)'}), 400
        return jsonify({'code': f'{parent_code}{nxt:02d}', 'parent_type': parent.account_type}), 200
    digit = TYPE_LEAD_DIGIT.get(acc_type)
    if not digit:
        return jsonify({'code': None, 'message': 'Pilih jenis akun dulu'}), 200
    used = [int(c[0]) for c in db.session.query(Account.account_code).filter(Account.account_code.like(digit + '%')).all()
            if len(c[0]) == 4 and c[0].isdigit()]
    nxt = (max(used) + 1) if used else int(digit) * 1000
    if nxt >= (int(digit) + 1) * 1000:
        return jsonify({'error': f'Kode 4 digit berawalan {digit} sudah penuh'}), 400
    return jsonify({'code': str(nxt)}), 200


@finance_bp.route('/chart-of-accounts', methods=['POST'])
@jwt_required()
@require_permission('accounting.create')
def create_account():
    """Create a new account"""
    try:
        data = request.get_json() or {}
        missing = [f for f in ('code', 'name', 'type') if not data.get(f)]
        if missing:
            return jsonify({'error': f"Field wajib belum diisi: {', '.join(missing)}"}), 400
        if data['type'].lower() not in ('asset', 'liability', 'equity', 'revenue', 'expense'):
            return jsonify({'error': "type harus salah satu dari: asset, liability, equity, revenue, expense"}), 400

        # Check if account code already exists
        if Account.query.filter_by(account_code=data['code']).first():
            return jsonify({'error': f"Account code '{data['code']}' already exists"}), 400
            
        parent_id = None
        if data.get('parent_code'):
            parent = Account.query.filter_by(account_code=data['parent_code']).first()
            if not parent:
                return jsonify({'error': f"Parent account code '{data['parent_code']}' not found"}), 400
            if not parent.is_header:
                return jsonify({'error': f"Akun '{parent.account_code}' bukan akun induk (header), tidak bisa dijadikan induk"}), 400
            parent_id = parent.id

        if (data['type'] or '').lower() == 'expense' and data.get('normal_balance') and data['normal_balance'] != 'debit':
            return jsonify({'error': 'Akun biaya saldo normalnya harus debit. Saldo kredit membuat Laba Rugi tampil minus.'}), 400

        new_account = Account(
            account_code=data['code'],
            account_name=data['name'],
            account_type=data['type'],
            normal_balance=data.get('normal_balance') or ('debit' if data['type'].lower() in ['asset', 'expense'] else 'credit'),
            description=data.get('description', ''),
            is_active=True,
            is_header=bool(data.get('is_header', False)),
            is_cash_bank=bool(data.get('is_cash_bank', False)) and not data.get('is_header', False),
            parent_id=parent_id,
            level=2 if parent_id else 1,
            currency=(data.get('currency') or 'IDR').strip().upper()[:10],
            **_bank_info_fields(data, bool(data.get('is_cash_bank', False)) and not data.get('is_header', False)),
        )

        db.session.add(new_account)
        db.session.commit()
        
        return jsonify({'message': 'Account created successfully', 'id': new_account.id}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

def _bank_info_fields(data, is_cash_bank, partial=False):
    """Informasi bank hanya berlaku untuk akun Kas/Bank; akun lain selalu dikosongkan."""
    keys = ('bank_name', 'account_number', 'account_holder')
    out = {}
    for k in keys:
        if not is_cash_bank:
            if not partial or k in data:
                out[k] = None
        elif k in data or not partial:
            out[k] = ((data.get(k) or '').strip() or None)
    return out


@finance_bp.route('/chart-of-accounts/<string:code>', methods=['PUT'])
@jwt_required()
@require_permission('accounting.edit')
def update_account(code):
    """Update an account by code"""
    try:
        data = request.get_json()
        account = Account.query.filter_by(account_code=code).first_or_404()
        
        if 'name' in data:
            account.account_name = data['name']
        if 'type' in data:
            account.account_type = data['type']
            account.normal_balance = 'debit' if data['type'].lower() in ['asset', 'expense'] else 'credit'
        if 'description' in data:
            account.description = data['description']
        if 'is_active' in data:
            account.is_active = data['is_active']
        if 'is_header' in data:
            account.is_header = data['is_header']
        if 'currency' in data:
            new_ccy = (data.get('currency') or 'IDR').strip().upper()[:10]
            if new_ccy != (account.currency or 'IDR') and AccountingEntry.query.filter_by(account_code=account.account_code).first():
                return jsonify({'error': 'Mata uang akun tidak bisa diubah karena sudah ada jurnal pada akun ini'}), 400
            account.currency = new_ccy
        for k, v in _bank_info_fields(data, bool(account.is_cash_bank), partial=True).items():
            setattr(account, k, v)
        if 'parent_code' in data:
            if not data['parent_code']:
                account.parent_id = None
                account.level = 1
            else:
                if data['parent_code'] == account.account_code:
                    return jsonify({'error': 'Account cannot be its own parent'}), 400
                parent = Account.query.filter_by(account_code=data['parent_code']).first()
                if not parent:
                    return jsonify({'error': f"Parent account code '{data['parent_code']}' not found"}), 400
                account.parent_id = parent.id
                account.level = 2

        db.session.commit()
        return jsonify({'message': 'Account updated successfully'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@finance_bp.route('/chart-of-accounts/<string:code>', methods=['DELETE'])
@jwt_required()
@require_permission('finance.delete')
def delete_account(code):
    """Delete an account by code"""
    try:
        account = Account.query.filter_by(account_code=code).first_or_404()
        
        # Check if account has journal entries before deleting
        if AccountingEntry.query.filter_by(account_code=code).first():
            return jsonify({'error': 'Cannot delete account with existing journal entries. Deactivate it instead.'}), 400
            
        db.session.delete(account)
        db.session.commit()
        return jsonify({'message': 'Account deleted successfully'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@finance_bp.route('/accounting/journal-entries', methods=['GET'])
@jwt_required()
@require_permission('journal.view')
def get_journal_entries():
    """Journal list, one row per journal, paginated per JOURNAL (not per GL line).

    Void/cancel posts a reversing journal (reference_type 'void_<x>') and leaves the original posted, so both
    exist in the books. Each row gets kind = 'normal' | 'reversal' (the void journal) | 'voided' (the original
    that was reversed). hide_voided=1 (default) hides reversal+voided pairs; the summary counts and sums only
    'normal' journals either way, so cancelled transactions never inflate the numbers."""
    try:
        from models import User
        from routes.finance_reports import _doc_url
        page = max(request.args.get('page', 1, type=int), 1)
        per_page = min(max(request.args.get('per_page', 20, type=int), 1), 200)
        hide_voided = request.args.get('hide_voided', '1') != '0'

        rows = db.session.query(
            AccountingEntry.id, AccountingEntry.entry_number, AccountingEntry.entry_date, AccountingEntry.description,
            AccountingEntry.reference_number, AccountingEntry.reference_type, AccountingEntry.reference_id,
            AccountingEntry.debit_amount, AccountingEntry.credit_amount, AccountingEntry.status, AccountingEntry.posted_by,
        ).filter(AccountingEntry.status == 'posted').order_by(AccountingEntry.entry_date.desc(), AccountingEntry.id.desc()).all()

        voided_keys = {(r.reference_type[5:], r.reference_id) for r in rows
                       if r.reference_type and r.reference_type.startswith('void_') and r.reference_id}
        users = {}
        journals = {}
        for r in rows:
            base = r.entry_number.rsplit('-', 1)[0] if r.entry_number else f'JE-{r.id}'
            if base not in journals:
                if r.reference_type and r.reference_type.startswith('void_'):
                    kind = 'reversal'
                elif (r.reference_type, r.reference_id) in voided_keys:
                    kind = 'voided'
                else:
                    kind = 'normal'
                if r.posted_by and r.posted_by not in users:
                    u = db.session.get(User, r.posted_by)
                    users[r.posted_by] = u.username if u else 'N/A'
                journals[base] = {
                    'id': r.id, 'entry_number': base, 'entry_date': r.entry_date.isoformat(), 'description': r.description,
                    'reference_number': r.reference_number, 'reference_type': r.reference_type, 'kind': kind,
                    'document_url': None if r.reference_type == 'manual_journal' else _doc_url(r.reference_type, r.reference_id),
                    'total_debit': 0.0, 'total_credit': 0.0, 'status': r.status or 'posted',
                    'created_by': users.get(r.posted_by, 'N/A'),
                }
            journals[base]['total_debit'] += float(r.debit_amount or 0)
            journals[base]['total_credit'] += float(r.credit_amount or 0)

        all_journals = list(journals.values())
        source = request.args.get('source')
        if source == 'manual':
            all_journals = [j for j in all_journals if j['reference_type'] == 'manual_journal']
        elif source == 'auto':
            all_journals = [j for j in all_journals if j['reference_type'] != 'manual_journal']
        sort_key = request.args.get('sort')
        sort_fns = {
            'entry_number': lambda j: j['entry_number'] or '',
            'entry_date': lambda j: (j['entry_date'], j['id']),
            'description': lambda j: (j['description'] or '').lower(),
            'total_debit': lambda j: j['total_debit'],
            'status': lambda j: j['kind'] + (j['status'] or ''),
            'created_by': lambda j: (j['created_by'] or '').lower(),
        }
        if sort_key in sort_fns:
            all_journals.sort(key=sort_fns[sort_key], reverse=request.args.get('dir', 'desc') != 'asc')
        normal = [j for j in all_journals if j['kind'] == 'normal']
        summary = {'journals': len(normal), 'total_debit': round(sum(j['total_debit'] for j in normal), 2),
                   'total_credit': round(sum(j['total_credit'] for j in normal), 2),
                   'hidden': len(all_journals) - len(normal)}
        shown = normal if hide_voided else all_journals
        total = len(shown)
        start = (page - 1) * per_page
        return jsonify({
            'entries': shown[start:start + per_page],
            'total': total,
            'pages': max((total + per_page - 1) // per_page, 1),
            'summary': summary,
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500


def _budget_line_actuals(budget):
    """Realisasi per baris anggaran dihitung langsung dari buku besar (jurnal
    posted pada akun baris tsb dalam periode anggaran) - kolom
    BudgetLine.actual_amount tidak pernah diisi oleh transaksi apa pun."""
    out = {}
    for line in budget.lines:
        if not line.account_id:
            out[line.id] = float(line.actual_amount or 0)
            continue
        acc = db.session.get(Account, line.account_id)
        q = db.session.query(
            db.func.coalesce(db.func.sum(AccountingEntry.debit_amount - AccountingEntry.credit_amount), 0)
        ).filter(AccountingEntry.account_id == line.account_id, AccountingEntry.status == 'posted')
        if budget.start_date:
            q = q.filter(AccountingEntry.entry_date >= budget.start_date)
        if budget.end_date:
            q = q.filter(AccountingEntry.entry_date <= budget.end_date)
        net = float(q.scalar() or 0)
        out[line.id] = net if (acc and acc.normal_balance == 'debit') else -net
    return out


@finance_bp.route('/budget/budgets', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_budget_list():
    """Get budget data"""
    try:
        # Get budgets from database - need to create Budget model first
        budgets = []
        
        # Get budgets from Budget model
        try:
            from models.finance import Budget
            budgets = Budget.query.filter_by(is_active=True).all()
            
            budget_list = []
            for b in budgets:
                total_actual = sum(_budget_line_actuals(b).values())
                # Commitment/encumbrance (2026-09-17) - reserved by approved
                # Purchase Orders but not yet invoiced/actual. See
                # utils.finance_helpers.reserve_po_budget_commitment().
                total_committed = sum(float(line.committed_amount or 0) for line in b.lines)
                variance = total_actual - float(b.total_budget)
                variance_percent = (variance / float(b.total_budget) * 100) if b.total_budget > 0 else 0

                budget_list.append({
                    'id': b.id,
                    'budget_name': b.budget_name,
                    'budget_period': b.budget_period,
                    'budget_year': b.budget_year,
                    'total_budget': float(b.total_budget),
                    'total_actual': total_actual,
                    'total_committed': total_committed,
                    'total_available': float(b.total_budget) - total_committed - total_actual,
                    'variance': variance,
                    'variance_percent': variance_percent,
                    'status': b.status
                })
            
            return jsonify({'budgets': budget_list}), 200
        except ImportError:
            return jsonify({
                'budgets': [],
                'message': 'No budgets configured. Please create your budgets first.'
            }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@finance_bp.route('/budget/variance-analysis', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_variance_analysis():
    """Get budget variance analysis, grouped by BudgetLine.category, summed
    across all active budgets. Computed live from budget_amount/actual_amount
    (BudgetLine.variance_amount/variance_percent are dead columns - never
    written anywhere in the codebase, so reading them would always return 0)."""
    try:
        from models.finance import Budget, BudgetLine

        lines = BudgetLine.query.join(Budget).filter(Budget.is_active == True).all()

        actuals = {}
        for b in Budget.query.filter_by(is_active=True).all():
            actuals.update(_budget_line_actuals(b))

        by_category = {}
        for line in lines:
            cat = by_category.setdefault(line.category, {'budget': 0.0, 'actual': 0.0})
            cat['budget'] += float(line.budget_amount or 0)
            cat['actual'] += actuals.get(line.id, float(line.actual_amount or 0))

        analysis = []
        for category, totals in sorted(by_category.items()):
            budget_amt = totals['budget']
            actual_amt = totals['actual']
            variance = actual_amt - budget_amt
            variance_percent = (variance / budget_amt * 100) if budget_amt > 0 else 0

            analysis.append({
                'category': category,
                'budget': budget_amt,
                'actual': actual_amt,
                'variance': variance,
                'variance_percent': variance_percent
            })

        response = {'analysis': analysis}
        if not analysis:
            response['message'] = 'No budget variance data available. Please set up budgets first.'
        return jsonify(response), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@finance_bp.route('/cash-flow/forecast', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_cash_flow_forecast():
    """Get cash flow forecast - projects forward using the REAL average
    weekly net cash flow from the last 8 weeks of actual GL postings, not a
    fixed 2%/week growth + 85% cash-out-ratio assumption. Opening balance is
    the real current Kas/Bank balance, not weekly_avg*20."""
    try:
        from datetime import timedelta
        from utils.finance_helpers import get_real_cash_flow, get_cash_balance_as_of

        today = get_local_now().date()
        lookback_start = today - timedelta(weeks=8)
        historical = get_real_cash_flow(lookback_start, today)
        weekly_avg_in = historical['cash_in'] / 8
        weekly_avg_out = historical['cash_out'] / 8

        forecast = []
        if historical['cash_in'] > 0 or historical['cash_out'] > 0:
            current_balance = get_cash_balance_as_of(today)

            for i in range(4):
                period_name = f"Week {i+1}"
                opening_balance = current_balance
                closing_balance = opening_balance + weekly_avg_in - weekly_avg_out
                current_balance = closing_balance

                forecast.append({
                    'period': period_name,
                    'opening_balance': opening_balance,
                    'cash_in': weekly_avg_in,
                    'cash_out': weekly_avg_out,
                    'closing_balance': closing_balance
                })

        return jsonify({
            'forecast': forecast,
            'message': f'Proyeksi berdasarkan rata-rata riil arus kas 8 minggu terakhir (Kas masuk/keluar dari GL), bukan asumsi pertumbuhan tetap.' if forecast else 'Belum ada data arus kas riil 8 minggu terakhir untuk membuat proyeksi.'
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@finance_bp.route('/cash-flow/analysis', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_cash_flow_analysis():
    """Get cash flow analysis - operating/investing/financing computed from
    real GL postings for the current year (previously fixed 28%/6.8%/2% of
    revenue). cash_conversion_cycle now uses a real Days Sales Outstanding
    estimate from actual receivables/revenue instead of a hardcoded "standard
    estimate: 45" - inventory/payable days aren't tracked yet so this is a
    partial (DSO-only) real metric, not the full 3-part CCC, reported as such
    rather than faking the rest."""
    try:
        from datetime import date as date_cls
        from utils.finance_helpers import get_real_cash_flow

        today = get_local_now().date()
        year_start = date_cls(today.year, 1, 1)
        real = get_real_cash_flow(year_start, today)

        operating_cash_flow = real['operating']['net']
        investing_cash_flow = real['investing']['net']
        financing_cash_flow = real['financing']['net']
        net_cash_flow = real['net_cash_flow']
        free_cash_flow = operating_cash_flow + investing_cash_flow

        # Real DSO: average receivables / (annual revenue / 365)
        avg_receivables = db.session.query(func.sum(Invoice.balance_due)).filter(
            Invoice.invoice_type == 'sales', Invoice.balance_due > 0,
            Invoice.status != 'cancelled'
        ).scalar() or 0
        annual_revenue = db.session.query(func.sum(Invoice.total_amount)).filter(
            Invoice.invoice_type == 'sales', Invoice.invoice_date >= year_start,
            Invoice.status != 'cancelled'
        ).scalar() or 0
        dso = round(float(avg_receivables) / (float(annual_revenue) / 365), 1) if annual_revenue else None

        analysis = {
            'operating_cash_flow': operating_cash_flow,
            'investing_cash_flow': investing_cash_flow,
            'financing_cash_flow': financing_cash_flow,
            'net_cash_flow': net_cash_flow,
            'days_sales_outstanding': dso,
            'free_cash_flow': free_cash_flow
        }
        
        return jsonify({'analysis': analysis}), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============ ACCOUNT PREFERENCES (Barang & Jasa 9-slot) ============
_ACCOUNT_PREF_SLOTS = [
    'akun_persediaan_id', 'akun_penjualan_id', 'akun_retur_penjualan_id',
    'akun_diskon_penjualan_id', 'akun_barang_terkirim_id', 'akun_hpp_id',
    'akun_retur_pembelian_id', 'akun_beban_id', 'akun_pembelian_belum_tertagih_id',
]


@finance_bp.route('/account-preferences/category-defaults/<int:category_id>', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_category_account_defaults(category_id):
    try:
        from models.finance import CategoryAccountDefault

        row = CategoryAccountDefault.query.filter_by(category_id=category_id).first()
        if not row:
            # No defaults saved yet for this category - return all-null slots
            # rather than 404, so the frontend form starts empty/editable.
            return jsonify({slot: None for slot in _ACCOUNT_PREF_SLOTS}), 200

        return jsonify({slot: getattr(row, slot) for slot in _ACCOUNT_PREF_SLOTS}), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/category-defaults/<int:category_id>', methods=['PUT'])
@jwt_required()
@require_permission('accounting.edit')
def update_category_account_defaults(category_id):
    try:
        from models.finance import CategoryAccountDefault
        from models.product import ProductCategory

        category = db.session.get(ProductCategory, category_id)
        if not category:
            return jsonify({'error': f'Product category {category_id} not found'}), 404

        data = request.get_json() or {}

        row = CategoryAccountDefault.query.filter_by(category_id=category_id).first()
        if not row:
            row = CategoryAccountDefault(category_id=category_id)
            db.session.add(row)

        for slot in _ACCOUNT_PREF_SLOTS:
            if slot in data:
                setattr(row, slot, data[slot])

        db.session.commit()

        return jsonify({slot: getattr(row, slot) for slot in _ACCOUNT_PREF_SLOTS}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/product-overrides/<int:product_id>', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_product_account_overrides(product_id):
    try:
        from models.product import Product

        product = db.session.get(Product, product_id)
        if not product:
            return jsonify({'error': f'Product {product_id} not found'}), 404

        return jsonify({slot: getattr(product, slot) for slot in _ACCOUNT_PREF_SLOTS}), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/product-overrides/<int:product_id>', methods=['PUT'])
@jwt_required()
@require_permission('accounting.edit')
def update_product_account_overrides(product_id):
    try:
        from models.product import Product

        product = db.session.get(Product, product_id)
        if not product:
            return jsonify({'error': f'Product {product_id} not found'}), 404

        data = request.get_json() or {}

        for slot in _ACCOUNT_PREF_SLOTS:
            if slot in data:
                setattr(product, slot, data[slot])

        db.session.commit()

        return jsonify({slot: getattr(product, slot) for slot in _ACCOUNT_PREF_SLOTS}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============ SINGLE-ROW SETTINGS TABS (Penjualan/Pembelian/Pajak/Perusahaan/Persediaan) ============
_SALES_SETTINGS_FIELDS = ['akun_uang_muka_pelanggan_id', 'akun_uang_muka_pelanggan_usd_id',
                          'akun_uang_muka_pelanggan_cny_id', 'rekening_kwitansi']
_PURCHASE_SETTINGS_FIELDS = ['akun_selisih_pembelian_id', 'akun_perintah_pembayaran_id']
_TAX_SETTINGS_FIELDS = ['akun_ppn_keluaran_id', 'akun_ppn_masukan_id', 'akun_pph22_id', 'akun_pph23_id']
_COMPANY_SETTINGS_FIELDS = ['akun_ekuitas_id', 'akun_laba_ditahan_id', 'exchange_rate_refresh_enabled']
_INVENTORY_SETTINGS_FIELDS = ['akun_penyesuaian_id']


def _settings_get(model_class, fields):
    from utils.finance_helpers import get_or_create_singleton
    row = get_or_create_singleton(model_class)
    return jsonify({f: getattr(row, f) for f in fields}), 200


def _settings_put(model_class, fields):
    from utils.finance_helpers import get_or_create_singleton
    row = get_or_create_singleton(model_class)
    data = request.get_json() or {}
    for f in fields:
        if f in data:
            setattr(row, f, data[f])
    db.session.commit()
    return jsonify({f: getattr(row, f) for f in fields}), 200


@finance_bp.route('/account-preferences/sales-settings', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_sales_account_settings():
    try:
        from models.finance import SalesAccountSettings
        return _settings_get(SalesAccountSettings, _SALES_SETTINGS_FIELDS)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/sales-settings', methods=['PUT'])
@jwt_required()
@require_permission('accounting.edit')
def update_sales_account_settings():
    try:
        from models.finance import SalesAccountSettings
        return _settings_put(SalesAccountSettings, _SALES_SETTINGS_FIELDS)
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/purchase-settings', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_purchase_account_settings():
    try:
        from models.finance import PurchaseAccountSettings
        return _settings_get(PurchaseAccountSettings, _PURCHASE_SETTINGS_FIELDS)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/purchase-settings', methods=['PUT'])
@jwt_required()
@require_permission('accounting.edit')
def update_purchase_account_settings():
    try:
        from models.finance import PurchaseAccountSettings
        return _settings_put(PurchaseAccountSettings, _PURCHASE_SETTINGS_FIELDS)
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/tax-settings', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_tax_account_settings():
    try:
        from models.finance import TaxAccountSettings
        return _settings_get(TaxAccountSettings, _TAX_SETTINGS_FIELDS)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/tax-settings', methods=['PUT'])
@jwt_required()
@require_permission('accounting.edit')
def update_tax_account_settings():
    try:
        from models.finance import TaxAccountSettings
        return _settings_put(TaxAccountSettings, _TAX_SETTINGS_FIELDS)
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/company-settings', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_company_account_settings():
    try:
        from models.finance import CompanyAccountSettings
        return _settings_get(CompanyAccountSettings, _COMPANY_SETTINGS_FIELDS)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/company-settings', methods=['PUT'])
@jwt_required()
@require_permission('accounting.edit')
def update_company_account_settings():
    try:
        from models.finance import CompanyAccountSettings
        return _settings_put(CompanyAccountSettings, _COMPANY_SETTINGS_FIELDS)
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/inventory-settings', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_inventory_account_settings():
    try:
        from models.finance import InventoryAccountSettings
        return _settings_get(InventoryAccountSettings, _INVENTORY_SETTINGS_FIELDS)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/inventory-settings', methods=['PUT'])
@jwt_required()
@require_permission('accounting.edit')
def update_inventory_account_settings():
    try:
        from models.finance import InventoryAccountSettings
        return _settings_put(InventoryAccountSettings, _INVENTORY_SETTINGS_FIELDS)
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============ GLOBAL ACCOUNT DEFAULTS (final-fallback GL account map - OBYC-style) ============
# GlobalAccountDefault is the 3rd and final fallback level under item-override
# and category-default (see utils/finance_helpers.py:resolve_account /
# resolve_payroll_account). transaction_key is free text, not a DB enum - code
# across the app resolves whatever key it needs (the 9 item slots, 7 payroll
# keys, plus standalone keys like 'cash', 'accounts_payable',
# 'depreciation_expense', 'beban_operasional', etc), so this config surface
# lists whatever rows already exist and lets an admin add/edit any key by
# name rather than restricting to one hardcoded list.
_GLOBAL_DEFAULT_KEY_REFERENCE = [
    {'key': 'akun_persediaan_id', 'label': 'Akun Persediaan (fallback global)'},
    {'key': 'akun_penjualan_id', 'label': 'Akun Penjualan (fallback global)'},
    {'key': 'akun_retur_penjualan_id', 'label': 'Akun Retur Penjualan (fallback global)'},
    {'key': 'akun_diskon_penjualan_id', 'label': 'Akun Diskon Penjualan (fallback global)'},
    {'key': 'akun_barang_terkirim_id', 'label': 'Akun Barang Terkirim (fallback global)'},
    {'key': 'akun_hpp_id', 'label': 'Akun HPP (fallback global)'},
    {'key': 'akun_retur_pembelian_id', 'label': 'Akun Retur Pembelian (fallback global)'},
    {'key': 'akun_beban_id', 'label': 'Akun Beban (fallback global)'},
    {'key': 'akun_pembelian_belum_tertagih_id', 'label': 'Akun Pembelian Belum Tertagih (fallback global)'},
    {'key': 'payroll_expense', 'label': 'Beban Gaji (Payroll)'},
    {'key': 'payroll_pph21_expense', 'label': 'Beban PPh 21 (Payroll)'},
    {'key': 'payroll_tax_payable', 'label': 'Hutang PPh 21 (Payroll)'},
    {'key': 'payroll_insurance_payable', 'label': 'Hutang BPJS (Payroll)'},
    {'key': 'payroll_pension_payable', 'label': 'Hutang Dana Pensiun (Payroll)'},
    {'key': 'payroll_other_deduction_payable', 'label': 'Hutang Potongan Lain (Payroll)'},
    {'key': 'payroll_net_payable', 'label': 'Hutang Gaji Bersih (Payroll)'},
    {'key': 'cash', 'label': 'Kas (default, dipakai saat tidak ada supplier/kas eksplisit)'},
    {'key': 'accounts_payable', 'label': 'Hutang Usaha'},
    {'key': 'accounts_receivable', 'label': 'Piutang Usaha'},
    {'key': 'aset_tetap', 'label': 'Aset Tetap (akuisisi)'},
    {'key': 'accumulated_depreciation', 'label': 'Akumulasi Penyusutan'},
    {'key': 'akumulasi_penyusutan', 'label': 'Akumulasi Penyusutan (alias lama)'},
    {'key': 'depreciation_expense', 'label': 'Beban Penyusutan'},
    {'key': 'beban_operasional', 'label': 'Beban Operasional'},
    {'key': 'persediaan', 'label': 'Persediaan (alias lama, lihat juga akun_persediaan_id)'},
    {'key': 'hutang_karyawan', 'label': 'Hutang Karyawan'},
    {'key': 'gr_ir_clearing', 'label': 'GR/IR Clearing - Barang Diterima Belum Ditagih'},
]


@finance_bp.route('/account-preferences/global-defaults', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_global_account_defaults():
    try:
        from models.finance import GlobalAccountDefault, Account

        rows = GlobalAccountDefault.query.order_by(GlobalAccountDefault.transaction_key).all()
        account_ids = {row.account_id for row in rows if row.account_id}
        accounts_by_id = {
            a.id: a for a in Account.query.filter(Account.id.in_(account_ids)).all()
        } if account_ids else {}
        configured = {
            row.transaction_key: {
                'transaction_key': row.transaction_key,
                'account_id': row.account_id,
                'account_code': accounts_by_id[row.account_id].account_code if row.account_id in accounts_by_id else None,
                'account_name': accounts_by_id[row.account_id].account_name if row.account_id in accounts_by_id else None,
                'description': row.description,
            }
            for row in rows
        }

        # Merge in the known-key reference list so the UI can show
        # not-yet-configured keys (account_id: None) alongside real rows,
        # without hiding rows for keys outside the reference list either.
        reference_keys = {r['key'] for r in _GLOBAL_DEFAULT_KEY_REFERENCE}
        result = []
        for ref in _GLOBAL_DEFAULT_KEY_REFERENCE:
            entry = configured.pop(ref['key'], {
                'transaction_key': ref['key'], 'account_id': None,
                'account_code': None, 'account_name': None, 'description': None,
            })
            entry['known_label'] = ref['label']
            result.append(entry)
        # Any remaining configured rows use a key outside the reference list
        # (set up directly via API/DB previously) - still show them.
        for key, entry in configured.items():
            entry['known_label'] = None
            result.append(entry)

        return jsonify({'defaults': result}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/global-defaults/<string:transaction_key>', methods=['PUT'])
@jwt_required()
@require_permission('accounting.edit')
def update_global_account_default(transaction_key):
    try:
        from models.finance import GlobalAccountDefault

        data = request.get_json() or {}
        account_id = data.get('account_id')
        if not account_id:
            return jsonify({'error': 'account_id wajib diisi'}), 400

        row = GlobalAccountDefault.query.filter_by(transaction_key=transaction_key).first()
        if not row:
            row = GlobalAccountDefault(transaction_key=transaction_key)
            db.session.add(row)

        row.account_id = account_id
        if 'description' in data:
            row.description = data['description']

        db.session.commit()

        return jsonify({
            'transaction_key': row.transaction_key,
            'account_id': row.account_id,
            'description': row.description,
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/account-preferences/global-defaults/<string:transaction_key>', methods=['DELETE'])
@jwt_required()
@require_permission('accounting.edit')
def delete_global_account_default(transaction_key):
    try:
        from models.finance import GlobalAccountDefault

        row = GlobalAccountDefault.query.filter_by(transaction_key=transaction_key).first()
        if not row:
            return jsonify({'error': 'Not found'}), 404

        db.session.delete(row)
        db.session.commit()
        return jsonify({'message': 'Deleted'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============ EXCHANGE RATES ============
@finance_bp.route('/exchange-rates/sync-cron', methods=['POST'])
@require_cron_secret
def sync_exchange_rates_cron():
    """
    Daily cron endpoint (no @jwt_required - matches the existing pattern for
    other cron endpoints like accurate/sync-scan-cron, called via curl from
    the server's own crontab, not from the browser).
    """
    try:
        from utils.exchange_rates import fetch_exchange_rates
        stored = fetch_exchange_rates()
        return jsonify({'message': f'Synced {stored} exchange rate(s)', 'stored': stored}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/exchange-rates/current/<string:currency_pair>', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_current_exchange_rate(currency_pair):
    try:
        from utils.exchange_rates import get_current_rate
        rate = get_current_rate(currency_pair)
        if rate is None:
            return jsonify({'error': f'No rate found for {currency_pair}'}), 404
        return jsonify({'currency_pair': currency_pair, 'rate': rate}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============ RECURRING PAYMENTS (WiFi/Listrik/Air, dll) ============
@finance_bp.route('/recurring-payments', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_recurring_payments():
    try:
        from models.finance import RecurringPayment

        payments = RecurringPayment.query.filter_by(is_active=True).order_by(RecurringPayment.name).all()
        return jsonify({
            'recurring_payments': [{
                'id': p.id,
                'name': p.name,
                'category': p.category,
                'vendor_name': p.vendor_name,
                'notes': p.notes,
                'is_factory_cost': p.is_factory_cost,
            } for p in payments]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/recurring-payments', methods=['POST'])
@jwt_required()
@require_permission('finance.create')
def create_recurring_payment():
    try:
        from models.finance import RecurringPayment

        data = request.get_json() or {}
        if not data.get('name') or not data.get('category'):
            return jsonify({'error': 'name and category are required'}), 400

        payment = RecurringPayment(
            name=data['name'],
            category=data['category'],
            vendor_name=data.get('vendor_name'),
            notes=data.get('notes'),
            is_factory_cost=bool(data.get('is_factory_cost', False)),
        )
        db.session.add(payment)
        db.session.commit()

        return jsonify({'message': 'Recurring payment created', 'id': payment.id}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/recurring-payments/<int:id>/transactions', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_recurring_payment_transactions(id):
    try:
        from models.finance import RecurringPaymentTransaction

        transactions = (
            RecurringPaymentTransaction.query
            .filter_by(recurring_payment_id=id)
            .order_by(RecurringPaymentTransaction.payment_date.desc())
            .all()
        )
        return jsonify({
            'transactions': [{
                'id': t.id,
                'transaction_number': t.transaction_number,
                'payment_date': t.payment_date.isoformat() if t.payment_date else None,
                'period_label': t.period_label,
                'amount': float(t.amount),
                'notes': t.notes,
            } for t in transactions]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/recurring-payments/<int:id>/transactions', methods=['POST'])
@jwt_required()
@require_permission('finance.create')
def create_recurring_payment_transaction(id):
    try:
        from models.finance import (
            RecurringPayment, RecurringPaymentTransaction,
            GlobalAccountDefault,
        )
        from models.approval_workflow import PendingJournalEntry
        from utils.finance_helpers import post_pending_journal, is_period_locked

        recurring_payment = db.session.get(RecurringPayment, id)
        if not recurring_payment:
            return jsonify({'error': 'Recurring payment not found'}), 404

        data = request.get_json() or {}
        if not data.get('payment_date') or not data.get('amount'):
            return jsonify({'error': 'payment_date and amount are required'}), 400

        payment_date = datetime.strptime(data['payment_date'], '%Y-%m-%d').date()
        amount = float(data['amount'])
        if amount <= 0:
            return jsonify({'error': 'Amount harus lebih besar dari 0'}), 400

        if is_period_locked(payment_date, transaction_type='recurring_payment'):
            return jsonify({'error': f'Periode {payment_date.strftime("%Y-%m")} sudah ditutup (period-close). Tidak bisa mencatat pembayaran di periode ini.'}), 400

        transaction_number = generate_number('RCP', RecurringPaymentTransaction, 'transaction_number')

        transaction = RecurringPaymentTransaction(
            transaction_number=transaction_number,
            recurring_payment_id=id,
            payment_date=payment_date,
            period_label=data.get('period_label') or f'{payment_date.year}-{payment_date.month:02d}',
            amount=amount,
            notes=data.get('notes'),
            created_by=get_jwt_identity(),
        )
        db.session.add(transaction)
        db.session.flush()

        # GL posting: Credit Kas, Debit either -
        # - 5-1300 HPP - Overhead (Cost of Sales), if this template is
        #   flagged is_factory_cost (e.g. "Listrik Pabrik") - 2026-10-22,
        #   previously ALL recurring bills shared the generic Beban
        #   Operasional account regardless of whether they were factory
        #   overhead or office spend.
        # - Beban Operasional (shared account), everything else - unchanged
        #   from the 2026-08-16 decision.
        if recurring_payment.is_factory_cost:
            from utils.coa_roles import CoaRoles
            debit_account = CoaRoles().factory_overhead_account()
            if not debit_account:
                db.session.rollback()
                return jsonify({'error': 'Akun HPP - Overhead pabrik tidak ditemukan'}), 400
            debit_account_id = debit_account.id
        else:
            beban_default = GlobalAccountDefault.query.filter_by(transaction_key='beban_operasional').first()
            if not beban_default:
                db.session.rollback()
                return jsonify({'error': 'Akun Beban Operasional belum diatur di Preferensi Akun'}), 400
            debit_account_id = beban_default.account_id

        cash_default = GlobalAccountDefault.query.filter_by(transaction_key='cash').first()
        if not cash_default:
            db.session.rollback()
            return jsonify({'error': 'Akun Kas belum diatur di Preferensi Akun'}), 400

        journal_lines = [
            {
                'account_id': debit_account_id,
                'debit': amount,
                'credit': 0,
                'description': f'{recurring_payment.name} - {transaction.period_label}',
            },
            {
                'account_id': cash_default.account_id,
                'debit': 0,
                'credit': amount,
                'description': f'{recurring_payment.name} - {transaction.period_label}',
            },
        ]

        pending = PendingJournalEntry(
            workflow_id=None,
            entry_date=payment_date,
            description=f'{recurring_payment.name} - {transaction.period_label}',
            reference=transaction_number,
            lines=journal_lines,
            total_debit=amount,
            total_credit=amount,
            created_by=get_jwt_identity(),
        )
        db.session.add(pending)
        db.session.flush()
        post_pending_journal(pending.id, posted_by_user_id=get_jwt_identity(), reference_type='recurring_payment', reference_id=transaction.id)

        db.session.commit()
        return jsonify({'message': 'Payment recorded', 'transaction_id': transaction.id}), 201

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============ NUMBER SEQUENCE CONFIG (Settings) ============
@finance_bp.route('/number-sequences', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_number_sequences():
    try:
        from models.finance import NumberSequence

        sequences = NumberSequence.query.order_by(NumberSequence.sequence_key).all()
        return jsonify({
            'number_sequences': [{
                'id': s.id,
                'sequence_key': s.sequence_key,
                'prefix': s.prefix,
                'description': s.description,
                'number_format': s.number_format,
                'reset_period': s.reset_period or 'month',
                'preview': _sequence_preview(s),
            } for s in sequences]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


def _sequence_preview(seq):
    """What a number made right now would look like - shown next to the format
    so a typo in the template is visible before any document is created."""
    from utils.helpers import render_number_format

    fmt = (seq.number_format or '').strip()
    if not fmt:
        from datetime import datetime as _dt
        return f"{seq.prefix}-{_dt.now():%Y%m}-00001"
    try:
        return render_number_format(fmt, 1)
    except Exception:
        return ''


@finance_bp.route('/number-sequences', methods=['POST'])
@jwt_required()
@require_permission('finance.create')
def upsert_number_sequence():
    try:
        from models.finance import NumberSequence

        data = request.get_json() or {}
        if not data.get('sequence_key') or not data.get('prefix'):
            return jsonify({'error': 'sequence_key and prefix are required'}), 400

        fmt = (data.get('number_format') or '').strip()
        if fmt:
            import re as _re
            if not _re.search(r'#', fmt):
                return jsonify({'error': "Format harus memuat tanda # untuk nomor urut, contoh YY-MM-OLC-###"}), 400
            if len(fmt) > 100:
                return jsonify({'error': 'Format maksimal 100 karakter'}), 400
        reset = (data.get('reset_period') or 'month').strip()
        if reset not in ('year', 'month', 'never'):
            return jsonify({'error': "Pengulangan nomor hanya 'year', 'month', atau 'never'"}), 400

        seq = NumberSequence.query.filter_by(sequence_key=data['sequence_key']).first()
        if seq:
            seq.prefix = data['prefix']
            seq.description = data.get('description', seq.description)
            if 'number_format' in data:
                seq.number_format = fmt or None
            if 'reset_period' in data:
                seq.reset_period = reset
        else:
            seq = NumberSequence(
                sequence_key=data['sequence_key'],
                prefix=data['prefix'],
                description=data.get('description'),
                number_format=fmt or None,
                reset_period=reset,
            )
            db.session.add(seq)

        db.session.commit()
        return jsonify({'message': 'Number sequence saved', 'id': seq.id}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============ PERIOD-END CLOSE (Proses Akhir Bulan) ============
@finance_bp.route('/period-close', methods=['POST'])
@jwt_required()
@require_permission('finance.create')
def close_accounting_period():
    """
    Runs SMITH's "Proses Akhir Bulan" (Period End), mirroring Accurate's
    monthly period-end process: computes and posts monthly depreciation,
    then locks the period so past transactions dated within it get
    rejected by is_period_locked() checks. Enforced (2026-09-28) at
    Purchase Invoice, Sales Invoice, manual Journal Entry, Payment,
    Expense, Asset Depreciation, Payroll, and the generic Approval
    Workflow endpoint - see finance_helpers.is_period_locked()'s docstring
    for the full coverage note including which flows are structurally
    safe without an explicit check.

    Body: {"period_year": int, "period_month": int, "force": bool (optional)}

    Two pre-close checks (2026-09-28):
    - Closing checklist (ClosingTaskDefinition/PeriodClosingTaskStatus):
      blocks the close if any REQUIRED task for this period isn't marked
      done, UNLESS force=true is passed - kept overridable rather than a
      hard rule, since HR/Finance may have a legitimate reason to close
      anyway (mirrors the existing "reopening is always an explicit,
      logged manual action" philosophy - force=true is the same kind of
      explicit override, not a silent bypass).
    - Negative stock (Accurate's guard rail) - ADVISORY ONLY, included in
      the response as a warning list, never blocks closing. See
      get_negative_stock_items()'s docstring for why this isn't a hard
      block: quantity_on_hand has a known pre-existing accuracy issue
      elsewhere in the system that hasn't been fixed, so trusting it to
      hard-block a close would risk locking the process out based on
      data that might itself be wrong.
    """
    try:
        from models.finance import PeriodClose, ClosingTaskDefinition, PeriodClosingTaskStatus
        from utils.finance_helpers import run_monthly_depreciation, get_negative_stock_items

        data = request.get_json() or {}
        period_year = data.get('period_year')
        period_month = data.get('period_month')
        force = bool(data.get('force'))
        user_id = get_jwt_identity()

        if not period_year or not period_month:
            return jsonify({'error': 'period_year and period_month are required'}), 400
        if not (1 <= period_month <= 12):
            return jsonify({'error': 'period_month must be between 1 and 12'}), 400

        existing_close = PeriodClose.query.filter_by(period_year=period_year, period_month=period_month).first()
        if existing_close:
            return jsonify({'error': f'Periode {period_year}-{period_month:02d} sudah ditutup sebelumnya'}), 400

        if not force:
            required_codes = {t.code for t in ClosingTaskDefinition.query.filter_by(is_required=True, is_active=True).all()}
            done_codes = {
                s.task_code for s in PeriodClosingTaskStatus.query.filter_by(
                    period_year=period_year, period_month=period_month, is_completed=True
                ).all()
            }
            missing = required_codes - done_codes
            if missing:
                missing_tasks = ClosingTaskDefinition.query.filter(ClosingTaskDefinition.code.in_(missing)).all()
                return jsonify({
                    'error': 'Ada checklist closing yang belum selesai untuk periode ini.',
                    'missing_tasks': [{'code': t.code, 'label': t.label} for t in missing_tasks],
                    'hint': 'Selesaikan checklist dulu, atau kirim ulang dengan force=true untuk menutup tanpa checklist lengkap.',
                }), 400

        # Tutup berurutan (2026-09-28, gap ditemukan saat verifikasi fitur
        # Closing Period): sebelumnya bisa saja menutup Maret tanpa menutup
        # Januari/Februari dulu - saldo awal periode yang di-skip jadi tidak
        # pernah "dikunci" walau periode setelahnya sudah closed, merusak
        # asumsi umum period-end closing (tiap periode ditutup berurutan).
        # Bootstrap exception: kalau ini closing PERTAMA yang pernah dibuat
        # sama sekali (tabel PeriodClose masih kosong total), boleh mulai
        # dari periode manapun - normal untuk sistem yang baru go-live di
        # tengah tahun, tidak ada histori periode sebelumnya untuk ditutup.
        any_close_exists = PeriodClose.query.first() is not None
        if any_close_exists:
            prev_month, prev_year = (12, period_year - 1) if period_month == 1 else (period_month - 1, period_year)
            prev_closed = PeriodClose.query.filter_by(period_year=prev_year, period_month=prev_month).first()
            if not prev_closed:
                return jsonify({
                    'error': f'Periode {prev_year}-{prev_month:02d} belum ditutup. '
                             'Periode harus ditutup berurutan - tutup periode sebelumnya dulu.'
                }), 400

        depreciation_summary = run_monthly_depreciation(period_year, period_month, posted_by_user_id=user_id)

        period_close = PeriodClose(
            period_year=period_year,
            period_month=period_month,
            closed_by=user_id,
            depreciation_summary=depreciation_summary,
            notes=data.get('notes'),
        )
        db.session.add(period_close)
        db.session.commit()

        negative_stock_items = get_negative_stock_items()

        return jsonify({
            'message': f'Periode {period_year}-{period_month:02d} berhasil ditutup',
            'depreciation_summary': depreciation_summary,
            'negative_stock_warning': negative_stock_items,  # advisory only, lihat docstring - closing tetap berhasil walau ada isinya
        }), 200

    except ValueError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/period-close', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_period_closes():
    try:
        from models.finance import PeriodClose

        closes = PeriodClose.query.order_by(
            PeriodClose.period_year.desc(), PeriodClose.period_month.desc()
        ).all()
        return jsonify({
            'period_closes': [{
                'id': c.id,
                'period_year': c.period_year,
                'period_month': c.period_month,
                'closed_at': c.closed_at.isoformat() if c.closed_at else None,
                'depreciation_summary': c.depreciation_summary,
                'notes': c.notes,
            } for c in closes]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/period-close/<int:id>', methods=['DELETE'])
@jwt_required()
@require_permission('finance.delete')
def reopen_accounting_period(id):
    """
    Manually reopens a closed period (deletes its PeriodClose row), for
    when a correction is needed. Per Bayu's 2026-08-16 decision, there is
    no automatic grace period - reopening is always an explicit, logged
    manual action rather than a time-based auto-allowance.

    NOTE: this does NOT reverse the depreciation journal that was posted
    when the period was closed - if depreciation needs correcting too,
    that must be done as a separate manual adjusting entry. This only
    removes the lock so transactions can be entered/edited again.
    """
    try:
        from models.finance import PeriodClose

        period_close = db.session.get(PeriodClose, id)
        if not period_close:
            return jsonify({'error': 'Period close record not found'}), 404

        period_label = f'{period_close.period_year}-{period_close.period_month:02d}'

        # Reopen guard (2026-09-28, gap ditemukan saat verifikasi fitur
        # Closing Period): sebelumnya periode manapun bisa dibuka kembali
        # kapan saja tanpa cek apakah periode SETELAHNYA sudah ditutup.
        # Membuka Januari lagi padahal Februari sudah closed itu janggal
        # secara akuntansi - saldo awal Februari sudah "dikunci" berdasarkan
        # saldo akhir Januari, jadi koreksi di Januari bisa merusak Februari
        # tanpa sistem memperingatkan. Blokir dulu - kalau memang perlu
        # koreksi periode lama, buka periode-periode setelahnya secara
        # eksplisit dulu (urutan terbalik), sesuai filosofi "reopening is
        # always an explicit, logged manual action" yang sudah ada di sini.
        next_month, next_year = (1, period_close.period_year + 1) if period_close.period_month == 12 else (period_close.period_month + 1, period_close.period_year)
        later_close_exists = PeriodClose.query.filter_by(period_year=next_year, period_month=next_month).first()
        if later_close_exists:
            return jsonify({
                'error': f'Tidak bisa membuka periode {period_label} - periode {next_year}-{next_month:02d} sudah ditutup. '
                         'Buka periode-periode setelahnya dulu (urutan terbalik) sebelum membuka periode ini.'
            }), 400

        db.session.delete(period_close)
        db.session.commit()

        return jsonify({'message': f'Periode {period_label} berhasil dibuka kembali'}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ==================== CLOSING CHECKLIST (2026-09-28) ====================
# Versi ringan "Closing Cockpit" SAP - daftar tugas GLOBAL (ClosingTaskDefinition)
# + status per-periode (PeriodClosingTaskStatus). close_accounting_period()
# di atas memblokir closing kalau ada task required yang belum selesai.

@finance_bp.route('/closing-tasks', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def list_closing_task_definitions():
    from models.finance import ClosingTaskDefinition
    tasks = ClosingTaskDefinition.query.filter_by(is_active=True).order_by(ClosingTaskDefinition.display_order).all()
    return jsonify({'tasks': [{
        'code': t.code, 'label': t.label, 'description': t.description,
        'is_required': t.is_required, 'display_order': t.display_order,
    } for t in tasks]}), 200


@finance_bp.route('/closing-tasks', methods=['POST'])
@jwt_required()
@require_permission('finance.approve')
def create_closing_task_definition():
    """Admin menambah item checklist baru - kebijakan closing bisa berubah
    tanpa migrasi skema (lihat model docstring)."""
    from models.finance import ClosingTaskDefinition
    data = request.get_json() or {}
    code = (data.get('code') or '').strip()
    label = (data.get('label') or '').strip()
    if not code or not label:
        return jsonify({'error': 'code dan label wajib diisi'}), 400
    if ClosingTaskDefinition.query.filter_by(code=code).first():
        return jsonify({'error': f'Task dengan code "{code}" sudah ada'}), 400

    task = ClosingTaskDefinition(
        code=code, label=label, description=data.get('description'),
        is_required=data.get('is_required', True),
        display_order=data.get('display_order', 0),
    )
    db.session.add(task)
    db.session.commit()
    return jsonify({'message': 'Task checklist dibuat', 'code': task.code}), 201


@finance_bp.route('/closing-tasks/<string:code>', methods=['DELETE'])
@jwt_required()
@require_permission('finance.approve')
def deactivate_closing_task_definition(code):
    """Soft-delete (is_active=False) - tidak dihapus permanen supaya histori
    PeriodClosingTaskStatus lama yang mereferensikan code ini tetap valid."""
    from models.finance import ClosingTaskDefinition
    task = ClosingTaskDefinition.query.filter_by(code=code).first()
    if not task:
        return jsonify({'error': 'Task tidak ditemukan'}), 404
    task.is_active = False
    db.session.commit()
    return jsonify({'message': 'Task dinonaktifkan'}), 200


@finance_bp.route('/closing-tasks/status', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_closing_task_status():
    """Status checklist untuk satu periode - gabungan semua task aktif +
    status selesai/belumnya untuk period_year/period_month yang diminta."""
    from models.finance import ClosingTaskDefinition, PeriodClosingTaskStatus
    period_year = request.args.get('period_year', type=int)
    period_month = request.args.get('period_month', type=int)
    if not period_year or not period_month:
        return jsonify({'error': 'period_year dan period_month wajib diisi'}), 400

    tasks = ClosingTaskDefinition.query.filter_by(is_active=True).order_by(ClosingTaskDefinition.display_order).all()
    statuses = {
        s.task_code: s for s in PeriodClosingTaskStatus.query.filter_by(
            period_year=period_year, period_month=period_month
        ).all()
    }
    return jsonify({'checklist': [{
        'code': t.code, 'label': t.label, 'description': t.description, 'is_required': t.is_required,
        'is_completed': statuses[t.code].is_completed if t.code in statuses else False,
        'completed_at': statuses[t.code].completed_at.isoformat() if t.code in statuses and statuses[t.code].completed_at else None,
        'notes': statuses[t.code].notes if t.code in statuses else None,
    } for t in tasks]}), 200


@finance_bp.route('/closing-tasks/status', methods=['POST'])
@jwt_required()
@require_permission('finance.approve')
def set_closing_task_status():
    """Tandai satu task checklist selesai/belum untuk satu periode."""
    from models.finance import ClosingTaskDefinition, PeriodClosingTaskStatus
    data = request.get_json() or {}
    period_year = data.get('period_year')
    period_month = data.get('period_month')
    task_code = data.get('task_code')
    is_completed = bool(data.get('is_completed', True))
    user_id = get_jwt_identity()

    if not (period_year and period_month and task_code):
        return jsonify({'error': 'period_year, period_month, task_code wajib diisi'}), 400
    if not ClosingTaskDefinition.query.filter_by(code=task_code).first():
        return jsonify({'error': f'Task "{task_code}" tidak dikenal'}), 404

    status = PeriodClosingTaskStatus.query.filter_by(
        period_year=period_year, period_month=period_month, task_code=task_code
    ).first()
    if not status:
        status = PeriodClosingTaskStatus(period_year=period_year, period_month=period_month, task_code=task_code)
        db.session.add(status)

    status.is_completed = is_completed
    status.completed_by = user_id if is_completed else None
    status.completed_at = datetime.utcnow() if is_completed else None
    status.notes = data.get('notes')
    db.session.commit()
    return jsonify({'message': 'Status checklist diperbarui'}), 200


# ==================== PARTIAL PERIOD LOCK (2026-09-28) ====================
# Kunci per jenis transaksi tanpa menutup periode secara penuh - lihat
# PeriodTransactionTypeLock model docstring. Beda dari PeriodClose: tidak
# ada validasi berurutan/depresiasi/checklist, murni kunci satu jenis
# transaksi untuk satu periode.

@finance_bp.route('/period-transaction-locks', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def list_period_transaction_locks():
    from models.finance import PeriodTransactionTypeLock
    period_year = request.args.get('period_year', type=int)
    period_month = request.args.get('period_month', type=int)
    query = PeriodTransactionTypeLock.query
    if period_year:
        query = query.filter_by(period_year=period_year)
    if period_month:
        query = query.filter_by(period_month=period_month)
    locks = query.order_by(PeriodTransactionTypeLock.period_year.desc(), PeriodTransactionTypeLock.period_month.desc()).all()
    return jsonify({'locks': [{
        'id': l.id, 'period_year': l.period_year, 'period_month': l.period_month,
        'transaction_type': l.transaction_type, 'locked_at': l.locked_at.isoformat() if l.locked_at else None,
        'notes': l.notes,
    } for l in locks]}), 200


@finance_bp.route('/period-transaction-locks', methods=['POST'])
@jwt_required()
@require_permission('finance.approve')
def create_period_transaction_lock():
    from models.finance import PeriodTransactionTypeLock
    data = request.get_json() or {}
    period_year = data.get('period_year')
    period_month = data.get('period_month')
    transaction_type = (data.get('transaction_type') or '').strip()
    user_id = get_jwt_identity()

    if not (period_year and period_month and transaction_type):
        return jsonify({'error': 'period_year, period_month, transaction_type wajib diisi'}), 400
    if not (1 <= period_month <= 12):
        return jsonify({'error': 'period_month harus 1-12'}), 400

    existing = PeriodTransactionTypeLock.query.filter_by(
        period_year=period_year, period_month=period_month, transaction_type=transaction_type
    ).first()
    if existing:
        return jsonify({'error': 'Kombinasi periode + jenis transaksi ini sudah dikunci'}), 400

    lock = PeriodTransactionTypeLock(
        period_year=period_year, period_month=period_month, transaction_type=transaction_type,
        locked_by=user_id, notes=data.get('notes'),
    )
    db.session.add(lock)
    db.session.commit()
    return jsonify({'message': f'{transaction_type} untuk {period_year}-{period_month:02d} dikunci', 'id': lock.id}), 201


@finance_bp.route('/period-transaction-locks/<int:id>', methods=['DELETE'])
@jwt_required()
@require_permission('finance.approve')
def delete_period_transaction_lock(id):
    from models.finance import PeriodTransactionTypeLock
    lock = db.session.get(PeriodTransactionTypeLock, id)
    if not lock:
        return jsonify({'error': 'Lock tidak ditemukan'}), 404
    db.session.delete(lock)
    db.session.commit()
    return jsonify({'message': 'Kunci parsial dibuka'}), 200


# ============= ACCOUNT TYPE LOCK, SAP-style D/K/M/S/A (2026-10-06) =====
# Kunci yang lebih kasar dari PeriodTransactionTypeLock di atas - satu
# bucket SAP mengunci SEMUA transaction_type yang masuk ke bucket itu
# sekaligus (lihat utils.finance_helpers.TRANSACTION_TYPE_TO_SAP_BUCKET).
# Berdampingan, bukan pengganti, PeriodTransactionTypeLock.

_SAP_BUCKET_LABELS = {
    'D': 'D - Piutang (AR / Debitur)',
    'K': 'K - Hutang (AP / Kreditur)',
    'M': 'M - Material / Inventory',
    'S': 'S - Buku Besar Langsung',
    'A': 'A - Aset Tetap',
}


@finance_bp.route('/period-account-type-locks', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def list_period_account_type_locks():
    from models.finance import PeriodAccountTypeLock
    period_year = request.args.get('period_year', type=int)
    period_month = request.args.get('period_month', type=int)
    query = PeriodAccountTypeLock.query
    if period_year:
        query = query.filter_by(period_year=period_year)
    if period_month:
        query = query.filter_by(period_month=period_month)
    locks = query.order_by(PeriodAccountTypeLock.period_year.desc(), PeriodAccountTypeLock.period_month.desc()).all()
    return jsonify({
        'locks': [{
            'id': l.id, 'period_year': l.period_year, 'period_month': l.period_month,
            'account_type_bucket': l.account_type_bucket,
            'account_type_label': _SAP_BUCKET_LABELS.get(l.account_type_bucket, l.account_type_bucket),
            'locked_at': l.locked_at.isoformat() if l.locked_at else None,
            'notes': l.notes,
        } for l in locks],
        'bucket_labels': _SAP_BUCKET_LABELS,
    }), 200


@finance_bp.route('/period-account-type-locks', methods=['POST'])
@jwt_required()
@require_permission('finance.approve')
def create_period_account_type_lock():
    from models.finance import PeriodAccountTypeLock
    data = request.get_json() or {}
    period_year = data.get('period_year')
    period_month = data.get('period_month')
    bucket = (data.get('account_type_bucket') or '').strip().upper()
    user_id = get_jwt_identity()

    if not (period_year and period_month and bucket):
        return jsonify({'error': 'period_year, period_month, account_type_bucket wajib diisi'}), 400
    if not (1 <= period_month <= 12):
        return jsonify({'error': 'period_month harus 1-12'}), 400
    if bucket not in _SAP_BUCKET_LABELS:
        return jsonify({'error': f'account_type_bucket harus salah satu dari: {", ".join(_SAP_BUCKET_LABELS)}'}), 400

    existing = PeriodAccountTypeLock.query.filter_by(
        period_year=period_year, period_month=period_month, account_type_bucket=bucket
    ).first()
    if existing:
        return jsonify({'error': 'Kombinasi periode + bucket ini sudah dikunci'}), 400

    lock = PeriodAccountTypeLock(
        period_year=period_year, period_month=period_month, account_type_bucket=bucket,
        locked_by=user_id, notes=data.get('notes'),
    )
    db.session.add(lock)
    db.session.commit()
    return jsonify({'message': f'{_SAP_BUCKET_LABELS[bucket]} untuk {period_year}-{period_month:02d} dikunci', 'id': lock.id}), 201


@finance_bp.route('/period-account-type-locks/<int:id>', methods=['DELETE'])
@jwt_required()
@require_permission('finance.approve')
def delete_period_account_type_lock(id):
    from models.finance import PeriodAccountTypeLock
    lock = db.session.get(PeriodAccountTypeLock, id)
    if not lock:
        return jsonify({'error': 'Lock tidak ditemukan'}), 404
    db.session.delete(lock)
    db.session.commit()
    return jsonify({'message': 'Kunci bucket dibuka'}), 200


@finance_bp.route('/accounts/<int:id>/transactions', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_account_transactions(id):
    """
    List all AccountingEntry rows posted to a given account, most recent
    first. Powers the "Lihat Detail" drill-down for a single account in
    Chart of Accounts / Accounting Management - each row here is one leg
    of a journal (see reference_type/reference_id/reference_number for
    grouping rows from the same journal together, and post_pending_journal()
    in finance_helpers.py for how these rows get created).
    """
    try:
        account = db.session.get(Account, id)
        if not account:
            return jsonify({'error': 'Account not found'}), 404

        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)
        start_date = datetime.fromisoformat(request.args['start_date']).date() if request.args.get('start_date') else None
        end_date = datetime.fromisoformat(request.args['end_date']).date() if request.args.get('end_date') else None

        # A header (induk) account shows everything posted to the accounts below it.
        account_ids = {account.id}
        if account.is_header:
            frontier = [account.id]
            while frontier:
                kids = Account.query.filter(Account.parent_id.in_(frontier)).all()
                frontier = [k.id for k in kids if k.id not in account_ids]
                account_ids.update(frontier)
            account_ids.update(a.id for a in Account.query.filter(
                Account.account_code.like(account.account_code + '%'), Account.account_code != account.account_code).all())

        base = AccountingEntry.query.filter(AccountingEntry.account_id.in_(account_ids))
        period = base
        if start_date:
            period = period.filter(AccountingEntry.entry_date >= start_date)
        if end_date:
            period = period.filter(AccountingEntry.entry_date <= end_date)

        def sums(q):
            row = q.with_entities(
                db.func.coalesce(db.func.sum(AccountingEntry.debit_amount), 0),
                db.func.coalesce(db.func.sum(AccountingEntry.credit_amount), 0),
            ).filter(AccountingEntry.status == 'posted').one()
            return float(row[0]), float(row[1])

        sign = 1 if account.normal_balance == 'debit' else -1
        opening = 0.0
        if start_date:
            od, oc = sums(base.filter(AccountingEntry.entry_date < start_date))
            opening = sign * (od - oc)
        period_debit, period_credit = sums(period)
        closing = opening + sign * (period_debit - period_credit)

        entries = (
            period
            .order_by(AccountingEntry.entry_date.desc(), AccountingEntry.id.desc())
            .paginate(page=page, per_page=per_page, error_out=False)
        )

        return jsonify({
            'account': {
                'id': account.id,
                'code': account.account_code,
                'name': account.account_name,
                'type': account.account_type,
            },
            'transactions': [{
                'id': e.id,
                'entry_number': e.entry_number,
                'entry_date': e.entry_date.isoformat() if e.entry_date else None,
                'entry_type': e.entry_type,
                'reference_type': e.reference_type,
                'reference_id': e.reference_id,
                'reference_number': e.reference_number,
                'description': e.description,
                'debit_amount': float(e.debit_amount or 0),
                'credit_amount': float(e.credit_amount or 0),
                'status': e.status,
            } for e in entries.items],
            'total': entries.total,
            'pages': entries.pages,
            'current_page': entries.page,
            'summary': {
                'opening_balance': round(opening, 2),
                'total_debit': round(period_debit, 2),
                'total_credit': round(period_credit, 2),
                'closing_balance': round(closing, 2),
                'start_date': start_date.isoformat() if start_date else None,
                'end_date': end_date.isoformat() if end_date else None,
                'is_header': bool(account.is_header),
            },
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/recurring-payments/<int:master_id>/transactions/<int:tx_id>', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_recurring_payment_transaction_detail(master_id, tx_id):
    """
    Single-record detail for a RecurringPaymentTransaction, powering the
    account detail drill-down (see routes/finance.py's
    get_account_transactions() and its reference_type='recurring_payment'
    links) as well as any direct detail page/link for a specific payment.
    """
    try:
        from models.finance import RecurringPayment, RecurringPaymentTransaction, AccountingEntry

        transaction = RecurringPaymentTransaction.query.filter_by(
            id=tx_id, recurring_payment_id=master_id
        ).first()
        if not transaction:
            return jsonify({'error': 'Transaction not found'}), 404

        master = db.session.get(RecurringPayment, master_id)

        # Pull the GL entries this specific transaction posted. reference_id
        # is set to transaction.id (fixed 2026-08-17 - previously pointed at
        # the master's id, which meant multiple payments under the same
        # master couldn't be told apart; matches Accurate's pattern of every
        # individual transaction, recurring or not, getting its own
        # identifying number rather than sharing its category/master's id).
        journal_lines = AccountingEntry.query.filter_by(
            reference_type='recurring_payment', reference_id=transaction.id
        ).all()

        return jsonify({
            'transaction': {
                'id': transaction.id,
                'transaction_number': transaction.transaction_number,
                'payment_date': transaction.payment_date.isoformat() if transaction.payment_date else None,
                'period_label': transaction.period_label,
                'amount': float(transaction.amount),
                'notes': transaction.notes,
                'created_at': transaction.created_at.isoformat() if transaction.created_at else None,
            },
            'recurring_payment': {
                'id': master.id,
                'name': master.name,
                'category': master.category,
                'vendor_name': master.vendor_name,
            } if master else None,
            'journal_lines': [{
                'id': j.id,
                'entry_number': j.entry_number,
                'account_id': j.account_id,
                'account_code': j.account_code,
                'account_name': j.account_name,
                'debit_amount': float(j.debit_amount or 0),
                'credit_amount': float(j.credit_amount or 0),
                'description': j.description,
            } for j in journal_lines],
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/recurring-payment-transactions/<int:tx_id>', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_recurring_payment_transaction_by_id(tx_id):
    """
    Lookup a RecurringPaymentTransaction by its own id alone (no master_id
    needed) - used as a canonical short-link target, e.g. from
    getReferenceLink() in AccountingManagement.tsx's account detail
    drill-down, which only has the transaction's own id (reference_id)
    available, not its master's id. Frontend redirects from this to the
    full /recurring-payments/<master_id>/transactions/<tx_id> detail route.
    """
    try:
        from models.finance import RecurringPaymentTransaction

        transaction = db.session.get(RecurringPaymentTransaction, tx_id)
        if not transaction:
            return jsonify({'error': 'Transaction not found'}), 404

        return jsonify({
            'id': transaction.id,
            'recurring_payment_id': transaction.recurring_payment_id,
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@finance_bp.route('/accounting/journal-entries/<string:entry_number_base>', methods=['GET'])
@jwt_required()
@require_permission('journal.view')
def get_journal_entry_detail(entry_number_base):
    """
    Full line-item detail for one "journal entry" as grouped by entry_number's
    BASE segment (before the "-NN" line suffix) in get_journal_entries() -
    powers the "Lihat" drill-down on the Journal Entries tab in
    AccountingManagement.tsx. Returns every AccountingEntry row sharing this
    base entry_number (e.g. all debit/credit lines from one Purchase
    Invoice), not just the one AccountingEntry.id the summary list happened
    to expose.

    BUG FIX 2026-08-17: this used to filter by reference_number, which
    matched the OLD (buggy) grouping key in get_journal_entries(). After
    that grouping was fixed to use the entry_number base (reference_number
    isn't unique per journal), this lookup had to switch to match - it was
    left on the old key, causing every "Lihat" click to 404 (reference_number
    values like 'PAYROLL-1' never match a URL param built from
    entry.entry_number like 'JE-202608-00001'), which the frontend showed as
    the detail modal flashing open then immediately closing on the error.
    """
    try:
        entries = (
            AccountingEntry.query
            .filter(AccountingEntry.entry_number.like(f'{entry_number_base}-%'))
            .order_by(AccountingEntry.id.asc())
            .all()
        )
        if not entries:
            return jsonify({'error': 'Journal entry not found'}), 404

        first = entries[0]
        total_debit = sum(float(e.debit_amount or 0) for e in entries)
        total_credit = sum(float(e.credit_amount or 0) for e in entries)

        return jsonify({
            'reference_number': first.reference_number,
            'reference_type': first.reference_type,
            'reference_id': first.reference_id,
            'document_url': None if first.reference_type == 'manual_journal' else __import__('routes.finance_reports', fromlist=['_doc_url'])._doc_url(first.reference_type, first.reference_id),
            'entry_date': first.entry_date.isoformat() if first.entry_date else None,
            'description': first.description,
            'status': first.status,
            'total_debit': total_debit,
            'total_credit': total_credit,
            'lines': [{
                'id': e.id,
                'entry_number': e.entry_number,
                'account_id': e.account_id,
                'account_code': e.account_code,
                'account_name': e.account_name,
                'debit_amount': float(e.debit_amount or 0),
                'credit_amount': float(e.credit_amount or 0),
                'description': e.description,
            } for e in entries],
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500


# get_fixed_asset_detail retired 2026-09-17 along with the rest of FixedAsset -
# the account drill-down for reference_type='asset'/'asset_disposal' now goes
# straight to the frontend's existing /app/assets/<id> page (Asset Management),
# which already has its own detail endpoint (GET /api/assets/<id>).
