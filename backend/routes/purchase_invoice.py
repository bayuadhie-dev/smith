import json
from flask import Blueprint, current_app, request, jsonify, abort
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.auth_decorators import require_permission
from models import db, Invoice, InvoiceItem, PurchaseOrder, PurchaseOrderItem, Supplier, User, Payment, Account
from utils.i18n import success_response, error_response, get_message
from utils import generate_number, generate_number_v2, tanggal_dokumen
from datetime import datetime, date
from utils.timezone import get_local_now, get_local_today
from utils.invoice_errors import InvoiceInputError

purchase_invoice_bp = Blueprint('purchase_invoice', __name__)

# ===============================
# STATUS MAPPING
# ===============================
# Prior to the 2026-08-18 migration, purchase invoices lived in their own
# PurchaseInvoice table with two separate fields: status (draft/posted/paid/
# cancelled) and payment_status (unpaid/partial/paid/overdue). The unified
# Invoice table (shared with Sales) only has a single `status` field -
# Bayu's 2026-08-18 decision was to follow the Sales pattern rather than
# reintroduce a second field: draft -> sent -> partial -> paid -> overdue ->
# cancelled. `posted_at`/`posted_by` (non-null once the accounting journal
# is posted) now carry the "has this been posted to the GL" signal that
# status='posted' used to carry.
_LEGACY_TO_UNIFIED_STATUS = {
    'draft': 'draft',
    'posted': 'sent',
    'paid': 'paid',
    'cancelled': 'cancelled',
}


def _resolve_incoming_status(data, default='draft'):
    """Collapse legacy (status, payment_status) pair from old frontend
    payloads into a single Invoice.status value."""
    payment_status = data.get('payment_status')
    if payment_status == 'paid':
        return 'paid'
    if payment_status == 'partial':
        return 'partial'
    if payment_status == 'overdue':
        return 'overdue'
    status = data.get('status')
    if status:
        return _LEGACY_TO_UNIFIED_STATUS.get(status, status)
    return default


def _inv_amount_idr(inv, amount):
    return float(amount or 0) * float(inv.exchange_rate or 1)


def _serialize_invoice_list_item(inv):
    return {
        'id': inv.id,
        'invoice_number': inv.invoice_number,
        'po_id': inv.purchase_order_id,
        'po_number': inv.purchase_order.po_number if inv.purchase_order else None,
        'supplier_id': inv.supplier_id,
        'supplier_name': inv.supplier.company_name if inv.supplier else None,
        'supplier_code': inv.supplier.code if inv.supplier else None,
        # Catatan ikut di daftar dan di ekspor - dulu hanya terbaca kalau
        # fakturnya dibuka satu per satu (Giwa, 2026-12-02).
        'notes': inv.notes,
        'invoice_date': inv.invoice_date.isoformat() if inv.invoice_date else None,
        'due_date': inv.due_date.isoformat() if inv.due_date else None,
        'supplier_invoice_number': inv.supplier_invoice_number,
        'supplier_invoice_date': inv.supplier_invoice_date.isoformat() if inv.supplier_invoice_date else None,
        'status': inv.status,
        # Kept for old frontend callers still reading payment_status - derived
        # from the unified status field rather than stored separately.
        'payment_status': _status_to_legacy_payment_status(inv.status),
        'on_hold': inv.on_hold,
        'hold_reason': inv.hold_reason,
        'currency': inv.currency,
        'exchange_rate': float(inv.exchange_rate) if inv.exchange_rate else None,
        'subtotal': float(inv.subtotal) if inv.subtotal else 0,
        'tax_amount': float(inv.tax_amount) if inv.tax_amount else 0,
        'pph_type': inv.pph_type, 'pph_rate': float(inv.pph_rate) if inv.pph_rate is not None else None,
        'pph_amount': float(inv.pph_amount) if inv.pph_amount else 0,
        'discount_amount': float(inv.discount_amount) if inv.discount_amount else 0,
        'shipping_amount': float(inv.shipping_amount) if inv.shipping_amount else 0,
        'other_charges': float(inv.other_charges) if inv.other_charges else 0,
        'total_amount': float(inv.total_amount) if inv.total_amount else 0,
        'amount_paid': float(inv.paid_amount) if inv.paid_amount else 0,
        'balance_due': float(inv.balance_due) if inv.balance_due else 0,
        'subtotal_idr': _inv_amount_idr(inv, inv.subtotal),
        'total_amount_idr': _inv_amount_idr(inv, inv.total_amount),
        'amount_paid_idr': _inv_amount_idr(inv, inv.paid_amount),
        'balance_due_idr': _inv_amount_idr(inv, inv.balance_due),
        'notes': inv.notes,
        'received_by': inv.received_by,
        'received_by_name': inv.received_by_user.username if inv.received_by_user else None,
        'posted_by': inv.posted_by,
        'posted_by_name': inv.posted_by_user.username if inv.posted_by_user else None,
        'posted_at': inv.posted_at.isoformat() if inv.posted_at else None,
        'created_at': inv.created_at.isoformat() if inv.created_at else None,
        'updated_at': inv.updated_at.isoformat() if inv.updated_at else None,
    }


def _status_to_legacy_payment_status(status):
    if status == 'paid':
        return 'paid'
    if status == 'partial':
        return 'partial'
    if status == 'overdue':
        return 'overdue'
    return 'unpaid'


# ===============================
# PURCHASE INVOICE CRUD
# ===============================

@purchase_invoice_bp.route('/purchase-invoices/next-number', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def purchase_invoice_next_number():
    from models.finance import NumberSequence
    from utils.helpers import peek_number
    cfg = NumberSequence.query.filter_by(sequence_key='purchase_invoice').first()
    return jsonify({'next_number': peek_number(cfg.prefix if cfg else 'PI', Invoice, 'invoice_number', style='slashed')}), 200


@purchase_invoice_bp.route('/purchase-invoices', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def get_purchase_invoices():
    """
    Get all purchase invoices with filtering
    ---
    tags:
      - Purchasing
    summary: Get all purchase invoices
    description: Retrieve all purchase invoices (Invoice rows with invoice_type='purchase') with optional filtering
    security:
      - BearerAuth: []
    parameters:
      - name: page
        in: query
        type: integer
        default: 1
      - name: per_page
        in: query
        type: integer
        default: 50
      - name: status
        in: query
        type: string
        description: Filter by unified status (draft, sent, partial, paid, overdue, cancelled)
      - name: payment_status
        in: query
        type: string
        description: Legacy filter (unpaid, partial, paid, overdue) - mapped onto status
      - name: supplier_id
        in: query
        type: integer
      - name: po_id
        in: query
        type: integer
      - name: date_from
        in: query
        type: string
        format: date
      - name: date_to
        in: query
        type: string
        format: date
    responses:
      200:
        description: Purchase invoices retrieved successfully
    """
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)
        status = request.args.get('status')
        payment_status = request.args.get('payment_status')
        supplier_id = request.args.get('supplier_id', type=int)
        po_id = request.args.get('po_id', type=int)
        date_from = request.args.get('date_from')
        date_to = request.args.get('date_to')

        query = Invoice.query.filter(Invoice.invoice_type == 'purchase')

        if status:
            query = query.filter(Invoice.status == status)
        else:
            query = query.filter(Invoice.status != 'cancelled')
        if payment_status == 'unpaid':
            query = query.filter(Invoice.status.in_(['draft', 'sent']))
        elif payment_status in ('partial', 'paid', 'overdue'):
            query = query.filter(Invoice.status == payment_status)
        if supplier_id:
            query = query.filter(Invoice.supplier_id == supplier_id)
        if po_id:
            query = query.filter(Invoice.purchase_order_id == po_id)
        if date_from:
            query = query.filter(Invoice.invoice_date >= date_from)
        if date_to:
            query = query.filter(Invoice.invoice_date <= date_to)

        invoices = query.order_by(Invoice.invoice_date.desc()).paginate(
            page=page, per_page=per_page
        )

        return jsonify({
            'invoices': [_serialize_invoice_list_item(inv) for inv in invoices.items],
            'total': invoices.total,
            'pages': invoices.pages,
            'current_page': invoices.page
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@purchase_invoice_bp.route('/purchase-invoices/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def get_purchase_invoice(id):
    """
    Get purchase invoice detail by ID
    ---
    tags:
      - Purchasing
    summary: Get purchase invoice detail
    security:
      - BearerAuth: []
    parameters:
      - name: id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: Purchase invoice detail retrieved successfully
      404:
        description: Purchase invoice not found
    """
    try:
        invoice = db.session.get(Invoice, id)
        if not invoice or invoice.invoice_type != 'purchase':
            abort(404)

        return jsonify({
            'id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'po_id': invoice.purchase_order_id,
            'po_number': invoice.purchase_order.po_number if invoice.purchase_order else None,
            'grn_id': invoice.grn_id,
            'payment_terms': invoice.payment_terms,
            'supplier_id': invoice.supplier_id,
            'supplier_name': invoice.supplier.company_name if invoice.supplier else None,
            'invoice_date': invoice.invoice_date.isoformat() if invoice.invoice_date else None,
            'due_date': invoice.due_date.isoformat() if invoice.due_date else None,
            'supplier_invoice_number': invoice.supplier_invoice_number,
            'supplier_invoice_date': invoice.supplier_invoice_date.isoformat() if invoice.supplier_invoice_date else None,
            'tax_invoice_number': invoice.tax_invoice_number,
            'tax_invoice_date': invoice.tax_invoice_date.isoformat() if invoice.tax_invoice_date else None,
            'status': invoice.status,
            'payment_status': _status_to_legacy_payment_status(invoice.status),
            'on_hold': invoice.on_hold,
            'hold_reason': invoice.hold_reason,
            'currency': invoice.currency,
            'exchange_rate': float(invoice.exchange_rate) if invoice.exchange_rate else None,
            'payment_terms': invoice.payment_terms,
            'payment_method': invoice.payment_method,
            'subtotal': float(invoice.subtotal) if invoice.subtotal else 0,
            'tax_amount': float(invoice.tax_amount) if invoice.tax_amount else 0,
            'pph_type': invoice.pph_type, 'pph_rate': float(invoice.pph_rate) if invoice.pph_rate is not None else None,
            'pph_amount': float(invoice.pph_amount) if invoice.pph_amount else 0,
            'discount_amount': float(invoice.discount_amount) if invoice.discount_amount else 0,
            'shipping_amount': float(invoice.shipping_amount) if invoice.shipping_amount else 0,
            'other_charges': float(invoice.other_charges) if invoice.other_charges else 0,
            'total_amount': float(invoice.total_amount) if invoice.total_amount else 0,
            'amount_paid': float(invoice.paid_amount) if invoice.paid_amount else 0,
            'balance_due': float(invoice.balance_due) if invoice.balance_due else 0,
            'subtotal_idr': _inv_amount_idr(invoice, invoice.subtotal),
            'total_amount_idr': _inv_amount_idr(invoice, invoice.total_amount),
            'amount_paid_idr': _inv_amount_idr(invoice, invoice.paid_amount),
            'balance_due_idr': _inv_amount_idr(invoice, invoice.balance_due),
            'notes': invoice.notes,
            'internal_notes': invoice.internal_notes,
            'received_by': invoice.received_by,
            'received_by_name': invoice.received_by_user.username if invoice.received_by_user else None,
            'posted_by': invoice.posted_by,
            'posted_by_name': invoice.posted_by_user.username if invoice.posted_by_user else None,
            'posted_at': invoice.posted_at.isoformat() if invoice.posted_at else None,
            'created_at': invoice.created_at.isoformat() if invoice.created_at else None,
            'updated_at': invoice.updated_at.isoformat() if invoice.updated_at else None,
            'items': [{
                'id': item.id,
                'line_number': item.line_number,
                'po_item_id': item.po_item_id,
                'account_id': item.account_id,
                'product_id': item.product_id,
                'product_name': item.product.name if item.product else None,
                'material_id': item.material_id,
                'material_name': item.material.name if item.material else None,
                'description': item.description,
                'quantity': float(item.quantity) if item.quantity else 0,
                'uom': item.uom,
                'unit_price': float(item.unit_price) if item.unit_price else 0,
                'discount_percent': float(item.discount_percent) if item.discount_percent else 0,
                'discount_amount': float(item.discount_amount) if item.discount_amount else 0,
                'tax_percent': float(item.tax_percent) if item.tax_percent else 0,
                'tax_amount': float(item.tax_amount) if item.tax_amount else 0,
                'total_price': float(item.total_amount) if item.total_amount else 0,
                'unit_price_idr': _inv_amount_idr(invoice, item.unit_price),
                'total_price_idr': _inv_amount_idr(invoice, item.total_amount),
                'quantity_returned': float(item.quantity_returned) if item.quantity_returned else 0,
                'notes': item.notes,
            } for item in invoice.items]
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@purchase_invoice_bp.route('/purchase-invoices', methods=['POST'])
@jwt_required()
@require_permission('purchasing.create')
def create_purchase_invoice():
    """
    Create new purchase invoice
    ---
    tags:
      - Purchasing
    summary: Create purchase invoice
    description: Create a new Invoice (invoice_type='purchase') with line items linked to a purchase order
    security:
      - BearerAuth: []
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          required:
            - po_id
          properties:
            po_id:
              type: integer
            supplier_id:
              type: integer
            invoice_date:
              type: string
              format: date
            due_date:
              type: string
              format: date
            supplier_invoice_number:
              type: string
            status:
              type: string
            payment_status:
              type: string
            currency:
              type: string
            exchange_rate:
              type: number
            subtotal:
              type: number
            tax_amount:
              type: number
            discount_amount:
              type: number
            shipping_amount:
              type: number
            total_amount:
              type: number
            items:
              type: array
              items:
                type: object
                properties:
                  po_item_id:
                    type: integer
                  product_id:
                    type: integer
                  material_id:
                    type: integer
                  quantity:
                    type: number
                  uom:
                    type: string
                  unit_price:
                    type: number
                  total_price:
                    type: number
    responses:
      201:
        description: Purchase invoice created successfully
      400:
        description: Invalid request data
      404:
        description: Purchase order not found
    """
    try:
        result = create_purchase_invoice_core(request.get_json(), get_jwt_identity(), commit=True)
        return jsonify(result), 201
    except InvoiceInputError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), e.status
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


AUTO_GRN_NOTE = 'Otomatis dari faktur pembelian'


def _auto_grn_for_non_inventory(invoice, po, items_data, user_id, receipt_date):
    """Barang biaya/jasa (non-persediaan) tidak punya penerimaan fisik. Supaya PO, nomor BPB, dan pelacakan tetap
    sejajar dengan faktur, sistem membuat GRN otomatis (tanpa gerakan stok dan tanpa jurnal) saat faktur dibuat."""
    from models.purchasing import GoodsReceivedNote, GRNItem
    from utils.finance_helpers import is_non_inventory_material
    rows = []
    for d in items_data:
        poi = db.session.get(PurchaseOrderItem, d.get('po_item_id')) if d.get('po_item_id') else None
        if poi and poi.material_id and is_non_inventory_material(poi.material_id) and float(d.get('quantity') or 0) > 0:
            # Hanya selisih yang belum tercatat diterima: kalau GRN manual sudah mencatat penerimaan jasa/biaya ini, jangan dobel.
            from models.purchasing import GRNItem as _GI, GoodsReceivedNote as _G
            got = float(db.session.query(db.func.coalesce(db.func.sum(_GI.quantity_accepted), 0))
                        .join(_G, _G.id == _GI.grn_id).filter(_GI.po_item_id == poi.id, _G.status != 'rejected').scalar() or 0)
            gap = float(poi.quantity_invoiced or 0) - got
            if gap > 0.0005:
                rows.append((poi, min(float(d['quantity']), gap)))
    if not rows:
        return None
    grn = GoodsReceivedNote(
        grn_number=generate_number_v2('grn', 'BPB', GoodsReceivedNote, 'grn_number', style='slash'),
        po_id=po.id, supplier_id=invoice.supplier_id or po.supplier_id, receipt_date=datetime.combine(receipt_date, datetime.min.time()),
        delivery_note_number=invoice.supplier_invoice_number, status='approved', quality_status='passed',
        notes=f'{AUTO_GRN_NOTE} {invoice.invoice_number}', received_by=user_id, approved_by=user_id, approved_at=get_local_now())
    db.session.add(grn)
    db.session.flush()
    for poi, qty in rows:
        db.session.add(GRNItem(grn_id=grn.id, po_item_id=poi.id, product_id=poi.product_id, material_id=poi.material_id,
                               quantity_ordered=poi.quantity, quantity_received=qty, quantity_accepted=qty, quantity_rejected=0,
                               uom=poi.uom or 'PCS', notes=f'{AUTO_GRN_NOTE} {invoice.invoice_number}'))
    db.session.flush()
    from routes.purchasing import _sync_po_received
    _sync_po_received(po.id)
    return grn


def _invoice_snapshot(inv):
    def d(x):
        return x.isoformat() if x else None
    return {
        'Tanggal faktur': d(inv.invoice_date), 'Jatuh tempo': d(inv.due_date), 'No. faktur pemasok': inv.supplier_invoice_number,
        'Tanggal faktur pemasok': d(inv.supplier_invoice_date), 'Catatan': inv.notes, 'Total': float(inv.total_amount or 0), 'PPh': float(inv.pph_amount or 0),
        'Baris': sorted(f"{(i.description or '')[:40]}: {float(i.quantity or 0):g} x {float(i.unit_price or 0):g}" for i in inv.items),
    }


def _record_invoice_edit_history(old_inv, new_inv, old_snapshot, user_id):
    """Riwayat perubahan dipindah ke faktur pengganti, supaya yang terlihat satu faktur dengan catatan perubahan."""
    import json
    from models.settings_extended import AuditLog
    from models.record_attachment import RecordAttachment
    new_snapshot = _invoice_snapshot(new_inv)
    old_v, new_v = {}, {}
    for k, v in old_snapshot.items():
        if new_snapshot.get(k) != v:
            old_v[k] = v
            new_v[k] = new_snapshot.get(k)
    AuditLog.query.filter_by(resource_type='invoices', resource_id=str(old_inv.id)).update({'resource_id': str(new_inv.id)})
    RecordAttachment.query.filter_by(entity_type='purchase_invoice', entity_id=old_inv.id).update({'entity_id': new_inv.id})
    db.session.add(AuditLog(user_id=user_id, action='update', resource_type='invoices', resource_id=str(new_inv.id),
                            old_values=json.dumps(old_v, default=str), new_values=json.dumps(new_v, default=str),
                            request_method='POST', request_url=request.url, status='success', timestamp=datetime.utcnow()))
    db.session.flush()


def _from_grn(item_data, grn_src):
    """Baris faktur dari GRN tanpa PO: ada barang (material/produk) dan tidak memilih akun sendiri."""
    return bool(grn_src and (item_data.get('material_id') or item_data.get('product_id')) and not item_data.get('account_id'))


def create_purchase_invoice_core(data, user_id, commit=True):
    """Buat faktur pembelian terkait PO + jurnal GL. commit=False dipakai Pusat Impor (savepoint dipegang pemanggil).
    Kesalahan input -> InvoiceInputError."""

    # Get PO to validate
    po = db.session.get(PurchaseOrder, data.get('po_id')) if data.get('po_id') else None
    grn_src = None
    if not po and data.get('po_id'):
        raise InvoiceInputError('Purchase Order not found', 404)
    if not po and data.get('grn_id'):
        # Faktur dari GRN tanpa PO: barang diambil dari GRN, harga diisi di faktur.
        from models.purchasing import GoodsReceivedNote
        grn_src = db.session.get(GoodsReceivedNote, data.get('grn_id'))
        if not grn_src or grn_src.po_id:
            raise InvoiceInputError('Penerimaan barang tidak ditemukan', 404)
        dup = Invoice.query.filter(Invoice.grn_id == grn_src.id, Invoice.status != 'cancelled',
                                   Invoice.id != (data.get('replace_invoice_id') or 0)).first()
        if dup:
            raise InvoiceInputError(f'GRN {grn_src.grn_number} sudah dibuatkan faktur {dup.invoice_number}')
    if not po and not grn_src:
        # Faktur JASA / BIAYA tanpa PO (angkutan, sewa, jasa lain yang tidak
        # pernah dibuatkan PO) - permintaan 2026-12-14: "mau buat PI angkutan,
        # tapi itemnya ga muncul". Setiap barisnya baris biaya: akun beban +
        # keterangan wajib (diperiksa di bawah), jurnalnya Dr Beban / Cr Hutang.
        # Barang persediaan tetap harus lewat PO atau GRN - tanpa penerimaan,
        # stoknya tidak pernah masuk.
        from models.purchasing import Supplier
        if not data.get('supplier_id') or not db.session.get(Supplier, data.get('supplier_id')):
            raise InvoiceInputError('Faktur tanpa PO wajib memilih pemasok')
        if not data.get('items'):
            raise InvoiceInputError('Isi minimal satu baris biaya')
        for n, it in enumerate(data['items'], 1):
            if it.get('po_item_id') or it.get('material_id') or it.get('product_id'):
                raise InvoiceInputError(f'Item {n}: faktur tanpa PO hanya untuk jasa/biaya. '
                                        'Barang persediaan dibuatkan PO atau Penerimaan Barang dulu.')

    # Ubah faktur = batalkan faktur lama lalu buat penggantinya dengan nomor yang sama, dalam satu transaksi.
    old_invoice, old_snapshot, invoice_number = None, None, None
    reused_auto_grns = []
    if data.get('replace_invoice_id'):
        old_invoice = db.session.get(Invoice, data['replace_invoice_id'])
        if not old_invoice or old_invoice.invoice_type != 'purchase':
            raise InvoiceInputError('Faktur yang akan diubah tidak ditemukan', 404)
        if po and old_invoice.purchase_order_id != po.id:
            raise InvoiceInputError('Faktur pengganti harus untuk PO yang sama dengan faktur lama')
        from models.purchase_down_payment import PurchaseDownPaymentAllocation
        if PurchaseDownPaymentAllocation.query.filter_by(invoice_id=old_invoice.id, status='active').first():
            raise InvoiceInputError('Faktur ini sudah dialokasikan uang muka. Batalkan alokasinya dulu sebelum mengubah faktur.')
        if Payment.query.filter_by(invoice_id=old_invoice.id).first():
            raise InvoiceInputError('Faktur ini sudah punya pembayaran. Batalkan pembayarannya dulu sebelum mengubah faktur.')
        old_snapshot = _invoice_snapshot(old_invoice)
        from routes.finance import _void_invoice_core
        orig_no = old_invoice.invoice_number
        err = _void_invoice_core(old_invoice, user_id, 'Diubah menjadi transaksi baru')
        if err:
            raise InvoiceInputError(err[0], err[1])
        db.session.flush()
        invoice_number = old_invoice.invoice_number
        n = Invoice.query.filter(Invoice.invoice_number.like(f'{invoice_number}-V%')).count() + 1
        old_invoice.invoice_number = f'{invoice_number}-V{n}'
        db.session.flush()
        # Nomor faktur boleh diganti saat Ubah (mis. mengikuti format baru); harus unik.
        new_no = (data.get('invoice_number') or '').strip()
        if new_no and new_no != invoice_number:
            if Invoice.query.filter(Invoice.invoice_number == new_no).first():
                raise InvoiceInputError(f'Nomor faktur {new_no} sudah dipakai')
            invoice_number = new_no
        # GRN otomatis (jasa/biaya) milik faktur lama dipakai ulang oleh faktur pengganti, bukan dibuat baru tiap kali diubah.
        from models.purchasing import GoodsReceivedNote as _GRN
        for g in _GRN.query.filter(_GRN.notes == f'{AUTO_GRN_NOTE} {orig_no}', _GRN.status == 'rejected').all():
            g.status = 'approved'
            g.notes = f'{AUTO_GRN_NOTE} {invoice_number}'
            reused_auto_grns.append(g)
        db.session.flush()
    else:
        manual = (data.get('invoice_number') or '').strip()
        if manual:
            if Invoice.query.filter_by(invoice_number=manual).first():
                raise InvoiceInputError(f'Nomor faktur {manual} sudah dipakai')
            invoice_number = manual
        else:
            # Nomor mengikuti tanggal faktur, bukan bulan berjalan (Giwa, 2026-12-02).
            invoice_number = generate_number_v2('purchase_invoice', 'PI', Invoice, 'invoice_number',
                                                style='slashed',
                                                tanggal=tanggal_dokumen(data.get('invoice_date')))

    # Multi-currency (2026-10-19, po_multicurrency_plan.md): currency and
    # exchange_rate come strictly from the PO (single source of truth).
    if po and po.currency != 'IDR' and po.status == 'draft':
        raise InvoiceInputError(f'PO {po.currency} masih draft, kurs belum dikunci. Submit PO terlebih dahulu.')
    po_currency = po.currency if po else 'IDR'
    if data.get('currency') and data['currency'].strip().upper() != po_currency:
        raise InvoiceInputError(f"Mata uang invoice harus mengikuti PO ({po_currency}), tidak bisa diubah ke '{data['currency']}'")
    # Kurs faktur valas boleh diisi sendiri (bawaan: kurs PO). Barang impor tiba
    # ~30 hari setelah PO, kurs PO sudah jauh; selisihnya dipindah ke persediaan,
    # lihat utils/kurs_faktur_pembelian.py (Pak Giwa, 2026-12-18).
    inv_currency = po_currency
    inv_rate = float(po.exchange_rate or 1) if po else 1.0
    if po and po_currency != 'IDR' and data.get('exchange_rate') not in (None, ''):
        try:
            inv_rate = float(data['exchange_rate'])
        except (TypeError, ValueError):
            raise InvoiceInputError('Kurs faktur harus berupa angka')
        if inv_rate <= 0:
            raise InvoiceInputError('Kurs faktur harus lebih dari 0')

    invoice_date_parsed = datetime.strptime(data.get('invoice_date'), '%Y-%m-%d').date() if data.get('invoice_date') else get_local_today()

    from utils.finance_helpers import is_period_locked
    if is_period_locked(invoice_date_parsed, transaction_type='purchase_invoice'):
        raise InvoiceInputError(f'Periode {invoice_date_parsed.strftime("%Y-%m")} sudah ditutup (period-close). Tidak bisa membuat transaksi baru di periode ini.')

    # Create invoice - journal is posted immediately below (see original
    # PurchaseInvoice behavior), so posted_by/posted_at are set here too.
    invoice = Invoice(
        invoice_number=invoice_number,
        invoice_type='purchase',
        purchase_order_id=po.id if po else None,
        grn_id=grn_src.id if grn_src else None,
        supplier_id=data.get('supplier_id') or (po.supplier_id if po else grn_src.supplier_id),
        invoice_date=invoice_date_parsed,
        due_date=datetime.strptime(data.get('due_date'), '%Y-%m-%d').date() if data.get('due_date') else None,
        supplier_invoice_number=data.get('supplier_invoice_number'),
        supplier_invoice_date=datetime.strptime(data.get('supplier_invoice_date'), '%Y-%m-%d').date() if data.get('supplier_invoice_date') else None,
        status=_resolve_incoming_status(data, default='sent'),
        currency=inv_currency,
        exchange_rate=inv_rate,
        payment_terms=data.get('payment_terms'),
        payment_method=data.get('payment_method'),
        subtotal=data.get('subtotal', 0),
        tax_amount=data.get('tax_amount', 0),
        discount_amount=data.get('discount_amount', 0),
        shipping_amount=data.get('shipping_amount', 0),
        other_charges=data.get('other_charges', 0),
        total_amount=data.get('total_amount', 0),
        paid_amount=data.get('amount_paid', 0),
        balance_due=data.get('balance_due', data.get('total_amount', 0)),
        notes=data.get('notes'),
        internal_notes=data.get('internal_notes'),
        received_by=data.get('received_by') or user_id,
        posted_by=user_id,
        posted_at=get_local_now(),
        created_by=user_id,
        created_at=get_local_now()
    )

    db.session.add(invoice)
    db.session.flush()
    from utils import faktur_pajak
    try:
        faktur_pajak.terapkan(invoice, data, lama=old_invoice)
    except ValueError as e:
        raise InvoiceInputError(str(e))

    # Add invoice items
    # Guard rail: every item must link back to a PO line item, so
    # quantity_invoiced tracking and 3-way match stay accurate.
    items_data = data.get('items', [])
    for idx, item_data in enumerate(items_data, 1):
        if not item_data.get('po_item_id') and not _from_grn(item_data, grn_src):
            # Baris tambahan di luar PO (ongkir, jasa, biaya lain): wajib akun beban dan keterangan.
            acc = db.session.get(Account, item_data.get('account_id')) if item_data.get('account_id') else None
            if not acc or acc.is_header or not acc.is_active:
                raise InvoiceInputError(f'Item {idx}: baris tambahan di luar PO wajib memilih akun (bukan akun induk)')
            if not (item_data.get('description') or '').strip():
                raise InvoiceInputError(f'Item {idx}: baris tambahan di luar PO wajib diberi keterangan')

    from models.product import Product, Material
    from models.approval_workflow import PendingJournalEntry
    from utils.finance_helpers import post_pending_journal, resolve_account, resolve_accounts_payable

    journal_lines = []
    total_items_amount = 0.0
    total_debit_amount = 0.0
    ppn_masukan_total = 0.0
    from utils.finance_helpers import resolve_ppn_masukan_account_id
    from utils.tax_helpers import ppn_rate_for_code, resolve_item_tax_percent
    ppn_masukan_account_id = None

    for idx, item_data in enumerate(items_data, 1):
        # Item identity (material/product/description/uom) comes from the PO
        # line when the caller didn't send it - otherwise an inventory
        # purchase silently fell through to the EXPENSE debit below.
        _poi = db.session.get(PurchaseOrderItem, item_data.get('po_item_id')) if item_data.get('po_item_id') else None
        if _poi:
            if not item_data.get('material_id') and not item_data.get('product_id'):
                item_data['material_id'] = getattr(_poi, 'material_id', None)
                item_data['product_id'] = getattr(_poi, 'product_id', None)
            if not item_data.get('description'):
                item_data['description'] = getattr(_poi, 'description', None) or ''
            if not item_data.get('uom'):
                item_data['uom'] = getattr(_poi, 'uom', None)
        # total_price is NOT NULL and was left entirely to the caller to
        # supply - auto-compute from quantity*unit_price when omitted,
        # same fallback already used in purchase_return.py. Found via
        # real production testing 2026-10-01 (500 NotNullViolation).
        total_price = item_data.get('total_price')
        if total_price is None and not float(item_data.get('tax_amount') or 0):
            # PPN per baris: kode PPN yang dipilih di baris (ppn_code: Y/A/B/L, kosong = tanpa PPN),
            # atau persen eksplisit, atau default dari master barang.
            if item_data.get('tax_percent'):
                pct = float(item_data['tax_percent'])
            elif 'ppn_code' in item_data:
                pct = ppn_rate_for_code(item_data.get('ppn_code')) or 0
            else:
                pct = resolve_item_tax_percent(0, product_id=item_data.get('product_id'),
                                               material_id=item_data.get('material_id')) or 0
            if pct:
                base = (float(item_data.get('quantity') or 0) * float(item_data.get('unit_price') or 0)
                        - float(item_data.get('discount_amount') or 0))
                item_data['tax_percent'] = pct
                item_data['tax_amount'] = round(base * pct / 100, 2)
        if total_price is None:
            quantity = float(item_data.get('quantity') or 0)
            unit_price = float(item_data.get('unit_price') or 0)
            discount_amount = float(item_data.get('discount_amount') or 0)
            tax_amount = float(item_data.get('tax_amount') or 0)
            total_price = quantity * unit_price - discount_amount + tax_amount
            item_data['total_price'] = total_price

        item = InvoiceItem(
            invoice_id=invoice.id,
            po_item_id=item_data.get('po_item_id'),
            line_number=idx,
            product_id=item_data.get('product_id'),
            material_id=item_data.get('material_id'),
            account_id=(int(item_data['account_id']) if item_data.get('account_id') and not item_data.get('po_item_id') else None),
            description=item_data.get('description') or '',
            quantity=item_data.get('quantity'),
            uom=item_data.get('uom'),
            unit_price=item_data.get('unit_price'),
            discount_percent=item_data.get('discount_percent', 0),
            discount_amount=item_data.get('discount_amount', 0),
            tax_percent=item_data.get('tax_percent', 0),
            tax_amount=item_data.get('tax_amount', 0),
            total_amount=total_price,
            notes=item_data.get('notes'),
            created_at=get_local_now()
        )
        db.session.add(item)

        # Track quantity_invoiced on the PO line item
        po_item = db.session.get(PurchaseOrderItem, item_data.get('po_item_id')) if item_data.get('po_item_id') else None
        if po_item:
            po_item.quantity_invoiced = float(po_item.quantity_invoiced or 0) + float(item_data.get('quantity') or 0)

        # Release the matching budget commitment (reserved when the PO
        # was approved) by exactly the amount now becoming actual -
        # partial invoicing releases proportionally, not all-or-nothing.
        if po and item_data.get('po_item_id'):
            from utils.finance_helpers import release_po_budget_commitment
            release_po_budget_commitment(po, items=[{
                'product_id': item_data.get('product_id'),
                'material_id': item_data.get('material_id'),
                'amount': item_data.get('total_price') or 0,
            }])

        # Determine debit account: inventory if this is a stocked item
        # (barang dari PO/GRN selalu persediaan; jasa/biaya punya jalurnya sendiri),
        # otherwise expense.
        line_amount = float(item_data.get('total_price') or 0)
        line_amount_idr = line_amount * inv_rate
        product_id = item_data.get('product_id')
        material_id = item_data.get('material_id')

        is_inventory_item = False
        non_inventory_account_id = None
        if not item_data.get('po_item_id') and not _from_grn(item_data, grn_src):
            non_inventory_account_id = int(item_data['account_id'])   # baris tambahan: langsung ke akun pilihan
        elif material_id:
            from utils.finance_helpers import is_non_inventory_material, non_inventory_expense_account
            if is_non_inventory_material(material_id):
                non_inventory_account_id = non_inventory_expense_account(material_id)   # jasa/biaya: langsung ke beban, tanpa GR/IR
            else:
                is_inventory_item = True
        elif product_id:
            # Barang yang datang lewat PO/GRN selalu masuk stok - penerimaannya
            # (routes/purchasing.py) tidak menyaring jenis apa pun, jadi di sini
            # pun tidak boleh menyaring. Dulu hanya empat jenis yang dianggap
            # persediaan; jenis lain - 'wip', 'premix', 'waste' - jatuh ke akun
            # beban, padahal GRN-nya sudah mengkredit GR/IR. Akibatnya di
            # Fengsheng: GR/IR BPB-26/11/004 Rp 372.800.539 tidak pernah lunas,
            # dan nilai yang sama tercatat dua kali - sekali sebagai persediaan,
            # sekali sebagai Biaya Umum dan Adm Lainnya (dilaporkan 2026-11-24;
            # 122 dari 293 produk Fengsheng berjenis 'wip').
            is_inventory_item = True

        # Fase 3 (2026-09-21): for stocked items, GRN already posted a
        # provisional Dr Persediaan / Cr GR/IR Clearing when the goods
        # physically arrived (routes/purchasing.py:create_grn). This
        # invoice's debit must therefore reverse GR/IR Clearing here,
        # NOT debit Persediaan again - debiting Persediaan a second time
        # would double the inventory value for every stocked line. Falls
        # back to the old direct-Persediaan behavior only if gr_ir_clearing
        # isn't configured yet (keeps invoices postable during rollout,
        # matching this GRN/GR-IR pair's other fallback points).
        gr_ir_default = None
        if is_inventory_item:
            from models.finance import GlobalAccountDefault
            gr_ir_default = GlobalAccountDefault.query.filter_by(transaction_key='gr_ir_clearing').first()

        if non_inventory_account_id:
            debit_account_id = non_inventory_account_id
        elif gr_ir_default:
            debit_account_id = gr_ir_default.account_id
        else:
            slot = 'akun_persediaan_id' if is_inventory_item else 'akun_beban_id'
            # material_id ikut: ini pasangan jurnal GRN, kalau akunnya beda
            # GR/IR-nya tidak pernah bersih (Giwa, 2026-12-07).
            debit_account_id = resolve_account(slot, product_id=product_id,
                                               material_id=material_id, category_id=None)

        # PPN Masukan dipisah dari nilai barang (kalau akunnya sudah diatur) supaya persediaan/GR-IR
        # hanya berisi nilai barang dan PPN bisa dikreditkan.
        line_tax_idr = 0.0
        if float(item_data.get('tax_amount') or 0) > 0:
            ppn_masukan_account_id = ppn_masukan_account_id or resolve_ppn_masukan_account_id()
            line_tax_idr = min(round(float(item_data.get('tax_amount') or 0) * inv_rate, 2), line_amount_idr)
        ppn_masukan_total += line_tax_idr
        journal_lines.append({
            'account_id': debit_account_id,
            'debit': line_amount_idr - line_tax_idr,
            'credit': 0,
            'description': item_data.get('description') or f'Purchase invoice {invoice_number} line {idx}',
        })
        total_items_amount += line_amount
        total_debit_amount += line_amount_idr

    if po:
        if reused_auto_grns:
            qty_by_poi = {}
            for d in items_data:
                if d.get('po_item_id'):
                    qty_by_poi[d['po_item_id']] = qty_by_poi.get(d['po_item_id'], 0.0) + float(d.get('quantity') or 0)
            for g in reused_auto_grns:
                g.receipt_date = datetime.combine(invoice_date_parsed, datetime.min.time())
                for gi in g.items:
                    q = qty_by_poi.get(gi.po_item_id, 0.0)
                    if q <= 0:
                        # Baris yang tidak ditagih lagi di faktur ini (dipisah ke faktur
                        # lain): penerimaannya tetap, supaya faktur berikutnya memakai
                        # BPB yang sama, bukan membuat BPB baru (Giwa, 2026-12-18).
                        continue
                    gi.quantity_received = q
                    gi.quantity_accepted = q
                    gi.notes = f'{AUTO_GRN_NOTE} {invoice_number}'
            db.session.flush()
            from routes.purchasing import _sync_po_received
            _sync_po_received(po.id)
        _auto_grn_for_non_inventory(invoice, po, items_data, user_id, invoice_date_parsed)
    if old_invoice is not None:
        _record_invoice_edit_history(old_invoice, invoice, old_snapshot, user_id)
        from utils.finance_helpers import purge_cancelled_invoice
        from models.record_attachment import RecordAttachment
        RecordAttachment.query.filter_by(entity_type='purchase_invoice', entity_id=old_invoice.id).update({'entity_id': invoice.id})
        purge_cancelled_invoice(old_invoice)   # faktur lama hasil Ubah tidak disimpan; perubahannya ada di Riwayat

    # Header total_amount had the same gap as item total_price: left
    # entirely to the caller, defaulting to 0 when omitted - an invoice
    # with correct item lines could still show Rp0 total/balance_due,
    # misleading AP/payment reports. Auto-sum from the items' total_price
    # (now itself guaranteed non-null by the fallback above) when the
    # caller didn't supply total_amount. Found via real production
    # testing 2026-10-02, same session as the item-level fix.
    if data.get('total_amount') is None:
        invoice.total_amount = total_items_amount
        invoice.balance_due = total_items_amount - float(invoice.paid_amount or 0)

    # Invoice blocking (SAP MM concept, 2026-09-14) - a 3-way-match discrepancy
    # bigger than the configured tolerance now HOLDS the invoice's journal entry
    # for manual review instead of always silently auto-posting the variance
    # (the direction found inverted vs real SAP during the MM gap audit -
    # see project_sap_alignment_survey memory). Small/no variance still
    # auto-posts exactly as before - this only changes behavior for genuine
    # discrepancies past the tolerance.
    from models.finance import PurchaseAccountSettings
    from utils.finance_helpers import get_or_create_singleton
    purchase_settings = get_or_create_singleton(PurchaseAccountSettings, commit=commit)
    hold_reason = None
    try:
        match_result = _compute_three_way_match(invoice)
        total_price_variance = sum(
            (line['inv_price'] - line['po_price']) * line['inv_qty'] * inv_rate
            for line in match_result['lines']
            if abs(line['price_variance']) > 0.01
        )
        variance_percent = (abs(total_price_variance) / total_debit_amount * 100) if total_debit_amount else 0
        tolerance = float(purchase_settings.invoice_variance_tolerance_percent or 0)
        if abs(total_price_variance) > 0.01 and variance_percent > tolerance:
            discrepancy_lines = [
                f"{l.get('description', l.get('product_id') or l.get('material_id'))}: PO {inv_currency} {l['po_price']:,.2f} vs Invoice {inv_currency} {l['inv_price']:,.2f}"
                for l in match_result['lines'] if abs(l['price_variance']) > 0.01
            ]
            hold_reason = (
                f"Selisih harga {variance_percent:.1f}% melebihi toleransi {tolerance:.1f}%. " +
                '; '.join(discrepancy_lines)
            )
        if abs(total_price_variance) > 0.01 and not hold_reason:
            if purchase_settings.akun_selisih_pembelian_id:
                if total_price_variance > 0:
                    journal_lines.append({
                        'account_id': purchase_settings.akun_selisih_pembelian_id,
                        'debit': float(total_price_variance),
                        'credit': 0,
                        'description': f'Selisih harga pembelian - {invoice_number}',
                    })
                    for line in journal_lines:
                        if line['debit'] > 0 and line['account_id'] != purchase_settings.akun_selisih_pembelian_id:
                            reduction = min(line['debit'], float(total_price_variance))
                            line['debit'] -= reduction
                            break
                else:
                    journal_lines.append({
                        'account_id': purchase_settings.akun_selisih_pembelian_id,
                        'debit': 0,
                        'credit': float(abs(total_price_variance)),
                        'description': f'Selisih harga pembelian - {invoice_number}',
                    })
                    for line in journal_lines:
                        if line['debit'] > 0:
                            line['debit'] += float(abs(total_price_variance))
                            break
    except ValueError:
        # No PO linked, or no GRN yet - skip variance posting silently,
        # this is a normal case (e.g. invoice created before any goods
        # receipt), not an error condition for invoice creation itself.
        pass

    header_tax = float(data.get('tax_amount') or 0)
    if ppn_masukan_total <= 0 and header_tax > 0 and items_data:
        # PPN hanya diisi di header (item tanpa PPN): bukukan sebagai PPN Masukan di atas nilai barang
        # dan tambahkan ke hutang.
        ppn_masukan_account_id = ppn_masukan_account_id or resolve_ppn_masukan_account_id()
        header_tax_idr = round(header_tax * inv_rate, 2)
        ppn_masukan_total = header_tax_idr
        total_debit_amount += header_tax_idr
        if data.get('total_amount') is None:
            invoice.total_amount = float(invoice.total_amount or 0) + header_tax
            invoice.balance_due = float(invoice.total_amount) - float(invoice.paid_amount or 0)
    # PPh dipotong dari tagihan pemasok (mis. PPh 22 batubara): hutang ke pemasok berkurang, hutang PPh bertambah.
    pph_idr = 0.0
    try:
        pph_in = float(data.get('pph_amount') or 0)
    except (TypeError, ValueError):
        pph_in = 0.0
    if pph_in > 0:
        pph_idr = round(pph_in * inv_rate, 2)
        if pph_idr >= total_debit_amount + 0.005:
            raise InvoiceInputError('Nilai PPh tidak boleh melebihi total tagihan')
        invoice.pph_type = (data.get('pph_type') or 'PPh').strip()[:30]
        invoice.pph_rate = data.get('pph_rate') if data.get('pph_rate') not in (None, '') else None
        invoice.pph_amount = pph_in
        if data.get('total_amount') is None:
            invoice.total_amount = float(invoice.total_amount or 0) - pph_in
            invoice.balance_due = float(invoice.total_amount) - float(invoice.paid_amount or 0)
    db.session.flush()
    from utils import kurs_faktur_pembelian
    journal_lines.extend(kurs_faktur_pembelian.baris_jurnal(invoice))
    kurs_faktur_pembelian.terapkan_ke_stok(invoice, 1)
    if ppn_masukan_total > 0:
        journal_lines.append({
            'account_id': ppn_masukan_account_id,
            'debit': round(ppn_masukan_total, 2),
            'credit': 0,
            'description': f'PPN Masukan - {invoice_number}',
        })

    # Credit: accounts payable (resolved per-supplier per Accurate's pattern)
    payable_account_id = resolve_accounts_payable(invoice.supplier_id)
    if pph_idr > 0:
        from utils.finance_helpers import resolve_pph_payable_account_id
        journal_lines.append({
            'account_id': resolve_pph_payable_account_id(invoice.pph_type),
            'debit': 0, 'credit': pph_idr,
            'description': f'{invoice.pph_type} dipotong - {invoice_number}',
        })
    journal_lines.append({
        'account_id': payable_account_id,
        'debit': 0,
        'credit': round(total_debit_amount - pph_idr, 2),
        'description': f'Accounts payable for {invoice_number}',
    })

    pending = PendingJournalEntry(
        workflow_id=None,
        entry_date=invoice.invoice_date,
        description=f'Purchase Invoice {invoice_number}',
        reference=invoice_number,
        lines=journal_lines,
        total_debit=total_debit_amount,
        total_credit=total_debit_amount,
        created_by=user_id,
    )
    db.session.add(pending)
    db.session.flush()

    invoice.pending_journal_entry_id = pending.id
    if hold_reason:
        # Held for review - journal deliberately left UNPOSTED (see
        # POST /purchase-invoices/<id>/release-hold). The invoice row itself
        # still exists so nothing is lost, but no GL entries exist yet.
        invoice.on_hold = True
        invoice.hold_reason = hold_reason
        invoice.posted_by = None
        invoice.posted_at = None
    else:
        post_pending_journal(pending.id, posted_by_user_id=user_id, reference_type='purchase_invoice', reference_id=invoice.id)

    # Faktur bernilai 0 (barang milik pelanggan / titipan yang tetap diakui stoknya): tidak ada yang perlu dibayar, langsung lunas.
    if abs(float(invoice.total_amount or 0)) < 0.005 and not hold_reason:
        invoice.status = 'paid'
        invoice.paid_amount = 0
        invoice.balance_due = 0

    if commit:
        db.session.commit()

    return {
        'message': 'Purchase invoice ditahan untuk review (selisih harga melebihi toleransi)' if hold_reason else 'Purchase invoice created successfully',
        'invoice': {
            'id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'on_hold': bool(hold_reason),
            'hold_reason': hold_reason,
        }
    }


@purchase_invoice_bp.route('/purchase-invoices/<int:id>', methods=['PUT'])
@jwt_required()
@require_permission('purchasing.edit')
def update_purchase_invoice(id):
    """
    Update purchase invoice
    ---
    tags:
      - Purchasing
    summary: Update purchase invoice
    security:
      - BearerAuth: []
    parameters:
      - name: id
        in: path
        type: integer
        required: true
      - name: body
        in: body
        required: true
        schema:
          type: object
    responses:
      200:
        description: Purchase invoice updated successfully
      400:
        description: Invalid request data
      404:
        description: Purchase invoice not found
    """
    try:
        invoice = db.session.get(Invoice, id)
        if not invoice or invoice.invoice_type != 'purchase':
            abort(404)
        data = request.get_json()
        user_id = get_jwt_identity()

        # Update invoice fields
        if 'invoice_date' in data:
            invoice.invoice_date = datetime.strptime(data['invoice_date'], '%Y-%m-%d').date()
        if 'due_date' in data:
            invoice.due_date = datetime.strptime(data['due_date'], '%Y-%m-%d').date()
        if 'supplier_invoice_number' in data:
            invoice.supplier_invoice_number = data['supplier_invoice_number']
        if 'supplier_invoice_date' in data:
            invoice.supplier_invoice_date = datetime.strptime(data['supplier_invoice_date'], '%Y-%m-%d').date()
        if 'tax_invoice_number' in data or 'tax_invoice_date' in data:
            from utils import faktur_pajak
            try:
                faktur_pajak.terapkan(invoice, data)
            except ValueError as e:
                return jsonify({'error': str(e)}), 400
        if 'status' in data or 'payment_status' in data:
            new_status = _resolve_incoming_status(data, default=invoice.status)
            invoice.status = new_status
            if new_status == 'sent' and not invoice.posted_at:
                invoice.posted_by = user_id
                invoice.posted_at = get_local_now()
        if 'currency' in data:
            if invoice.purchase_order_id and data['currency'].strip().upper() != invoice.currency:
                return jsonify({'error': f"Mata uang invoice mengikuti PO ({invoice.currency}), tidak bisa diubah"}), 400
            invoice.currency = data['currency']
        if 'exchange_rate' in data:
            if invoice.purchase_order_id and abs(float(data['exchange_rate']) - float(invoice.exchange_rate or 1)) > 1e-6:
                return jsonify({'error': 'Kurs faktur diubah lewat tombol Ubah, supaya jurnal dan nilai persediaannya ikut dihitung ulang'}), 400
            invoice.exchange_rate = data['exchange_rate']
        if 'payment_terms' in data:
            invoice.payment_terms = data['payment_terms']
        if 'payment_method' in data:
            invoice.payment_method = data['payment_method']
        if 'subtotal' in data:
            invoice.subtotal = data['subtotal']
        if 'tax_amount' in data:
            invoice.tax_amount = data['tax_amount']
        if 'discount_amount' in data:
            invoice.discount_amount = data['discount_amount']
        if 'shipping_amount' in data:
            invoice.shipping_amount = data['shipping_amount']
        if 'other_charges' in data:
            invoice.other_charges = data['other_charges']
        if 'total_amount' in data:
            invoice.total_amount = data['total_amount']
        if 'amount_paid' in data:
            invoice.paid_amount = data['amount_paid']
        if 'balance_due' in data:
            invoice.balance_due = data['balance_due']
        if 'notes' in data:
            invoice.notes = data['notes']
        if 'internal_notes' in data:
            invoice.internal_notes = data['internal_notes']
        invoice.updated_at = get_local_now()

        # Update items if provided
        if 'items' in data:
            # Delete existing items
            InvoiceItem.query.filter_by(invoice_id=id).delete()

            # Add new items
            for idx, item_data in enumerate(data['items'], 1):
                total_price = item_data.get('total_price')
                if total_price is None:
                    quantity = float(item_data.get('quantity') or 0)
                    unit_price = float(item_data.get('unit_price') or 0)
                    discount_amount = float(item_data.get('discount_amount') or 0)
                    tax_amount = float(item_data.get('tax_amount') or 0)
                    total_price = quantity * unit_price - discount_amount + tax_amount

                item = InvoiceItem(
                    invoice_id=invoice.id,
                    po_item_id=item_data.get('po_item_id'),
                    line_number=idx,
                    product_id=item_data.get('product_id'),
                    material_id=item_data.get('material_id'),
                    account_id=(int(item_data['account_id']) if item_data.get('account_id') and not item_data.get('po_item_id') else None),
                    description=item_data.get('description') or '',
                    quantity=item_data.get('quantity'),
                    uom=item_data.get('uom'),
                    unit_price=item_data.get('unit_price'),
                    discount_percent=item_data.get('discount_percent', 0),
                    discount_amount=item_data.get('discount_amount', 0),
                    tax_percent=item_data.get('tax_percent', 0),
                    tax_amount=item_data.get('tax_amount', 0),
                    total_amount=total_price,
                    notes=item_data.get('notes'),
                )
                db.session.add(item)

        db.session.commit()

        return jsonify({'message': 'Purchase invoice updated successfully'}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@purchase_invoice_bp.route('/purchase-invoices/<int:id>', methods=['DELETE'])
@jwt_required()
@require_permission('purchasing.delete')
def delete_purchase_invoice(id):
    """
    Delete purchase invoice
    ---
    tags:
      - Purchasing
    summary: Delete purchase invoice
    description: Delete a purchase invoice - only allowed if nothing has been paid against it yet (same guard rail as the shared /api/finance/invoices/<id> DELETE)
    security:
      - BearerAuth: []
    parameters:
      - name: id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: Purchase invoice deleted successfully
      400:
        description: Cannot delete invoice with payments recorded
      404:
        description: Purchase invoice not found
    """
    try:
        invoice = db.session.get(Invoice, id)
        if not invoice or invoice.invoice_type != 'purchase':
            abort(404)

        if float(invoice.paid_amount or 0) > 0:
            return jsonify({'error': f'Faktur {invoice.invoice_number} sudah ada pembayarannya. '
                                     'Batalkan pembayarannya dulu, baru fakturnya bisa dihapus.'}), 400

        # Faktur ini sudah menyentuh buku besar (Dr GR/IR atau persediaan, Cr Hutang
        # Usaha) dan sudah menaikkan "jumlah tertagih" di baris PO-nya. Sampai
        # 2026-11-25 penghapusannya membuang barisnya SAJA: jurnalnya tetap
        # terposting selamanya - hutang usaha jadi kelebihan sebesar faktur yang
        # sudah tidak ada - dan PO-nya tetap mengira sudah tertagih, jadi faktur
        # penggantinya mengusulkan jumlah yang kurang.
        from models.purchasing import PurchaseOrderItem
        from utils.finance_helpers import is_period_locked, reverse_accounting_entries

        tanggal = get_local_today()
        if is_period_locked(tanggal, transaction_type='journal_entry'):
            return jsonify({'error': f'Periode {tanggal:%Y-%m} sudah ditutup, '
                                     'pembatalan fakturnya tidak bisa dijurnal'}), 409

        from utils import kurs_faktur_pembelian
        kurs_faktur_pembelian.terapkan_ke_stok(invoice, -1)
        dibalik = reverse_accounting_entries(
            'purchase_invoice', invoice.id, tanggal, int(get_jwt_identity()),
            description=f'Pembatalan faktur pembelian {invoice.invoice_number}')

        dikembalikan = 0
        for item in invoice.items:
            if not item.po_item_id:
                continue
            poi = db.session.get(PurchaseOrderItem, item.po_item_id)
            if not poi:
                continue
            poi.quantity_invoiced = max(0.0, float(poi.quantity_invoiced or 0) - float(item.quantity or 0))
            dikembalikan += 1

        nomor = invoice.invoice_number
        db.session.delete(invoice)
        db.session.commit()

        return jsonify({'message': f'Faktur {nomor} dihapus',
                        'jurnal_dibalik': len(dibalik or []),
                        'baris_po_dikembalikan': dikembalikan}), 200

    except Exception as e:
        db.session.rollback()
        current_app.logger.exception('Gagal menghapus faktur pembelian')
        return jsonify({'error': str(e)}), 500


# =============================================
# 3-WAY MATCHING: PO vs GRN vs Invoice
# =============================================

def _compute_three_way_match(invoice):
    """
    Pure computation, extracted from the three_way_match() endpoint so it
    can also be called internally from create_purchase_invoice() to
    auto-post price variances to akun_selisih_pembelian_id, matching
    Accurate's behavior of posting variance automatically when the invoice
    is created rather than via a separate manual step.

    Returns a dict (not a Flask response) with the same shape as the
    three-way-match endpoint's JSON body, or raises ValueError if there is
    no PO linked to the invoice.
    """
    from models import GoodsReceivedNote, GRNItem

    po = invoice.purchase_order
    if not po:
        raise ValueError('No PO linked to this invoice')

    # Gather all GRN items for this PO
    grns = GoodsReceivedNote.query.filter_by(po_id=po.id).all()
    # Sum received quantity per po_item_id across all GRNs
    grn_received: dict = {}   # po_item_id -> total received
    grn_accepted: dict = {}   # po_item_id -> total accepted
    for grn in grns:
        for gi in grn.items:
            key = gi.po_item_id
            # GRN bisa mencatat satuan stok (240.000 PCS) untuk pesanan 30 ROL; bandingkan
            # dalam satuan PO lewat jumlah sebagaimana diketik (Giwa, 2026-12-18).
            faktor = 1.0
            poi_gi = gi.po_item
            if (poi_gi and (gi.uom or '').upper() != (poi_gi.uom or '').upper() and gi.entered_qty
                    and (gi.entered_uom or '').upper() == (poi_gi.uom or '').upper() and float(gi.quantity_received or 0) > 0):
                faktor = float(gi.entered_qty) / float(gi.quantity_received)
            grn_received[key] = grn_received.get(key, 0.0) + float(gi.quantity_received or 0) * faktor
            grn_accepted[key] = grn_accepted.get(key, 0.0) + float(gi.quantity_accepted or 0) * faktor

    # Build match lines
    lines = []
    has_price_variance = False
    has_qty_variance = False
    has_missing_grn = False

    for inv_item in invoice.items:
        po_item = db.session.get(PurchaseOrderItem, inv_item.po_item_id) if inv_item.po_item_id else None
        if not po_item:
            continue

        po_qty = float(po_item.quantity or 0)
        po_price = float(po_item.unit_price or 0)
        inv_qty = float(inv_item.quantity or 0)
        inv_price = float(inv_item.unit_price or 0)
        rcv_qty = grn_received.get(po_item.id, 0.0)
        acc_qty = grn_accepted.get(po_item.id, 0.0)
        from utils.finance_helpers import is_non_inventory_material
        if is_non_inventory_material(po_item.material_id):
            rcv_qty = acc_qty = inv_qty   # jasa/biaya tidak punya GRN: kolom 'diterima' mengikuti faktur (PI), bukan PO

        price_variance = round(inv_price - po_price, 4)
        qty_vs_grn = round(inv_qty - acc_qty, 4)   # invoice bills more than accepted?
        qty_vs_po = round(inv_qty - po_qty, 4)

        status = 'matched'
        issues = []

        if abs(price_variance) > 0.01:
            has_price_variance = True
            ccy_label = 'Rp' if invoice.currency == 'IDR' else f'{invoice.currency} '
            issues.append(f'Harga berbeda: PO {ccy_label}{po_price:,.2f} vs Invoice {ccy_label}{inv_price:,.2f}')
            status = 'discrepancy'

        if qty_vs_grn > 0.001:
            has_qty_variance = True
            issues.append(f'Tagihan {inv_qty} > diterima {acc_qty} {inv_item.uom}')
            status = 'discrepancy'

        if rcv_qty == 0 and inv_qty > 0:
            has_missing_grn = True
            issues.append('Belum ada GRN untuk item ini')
            status = 'discrepancy'

        lines.append({
            'po_item_id': po_item.id,
            'invoice_item_id': inv_item.id,
            'item_name': getattr(po_item, 'item_name', None) or (inv_item.description or ''),
            'uom': inv_item.uom,
            # PO column
            'po_qty': po_qty,
            'po_price': po_price,
            'po_total': round(po_qty * po_price, 2),
            # GRN column
            'grn_received': rcv_qty,
            'grn_accepted': acc_qty,
            # Invoice column
            'inv_qty': inv_qty,
            'inv_price': inv_price,
            'inv_total': float(inv_item.total_amount or 0),
            # Variances
            'price_variance': price_variance,
            'qty_vs_grn': qty_vs_grn,
            'qty_vs_po': qty_vs_po,
            'status': status,
            'issues': issues,
        })

    # Overall status
    if has_missing_grn:
        overall = 'missing_grn'
    elif has_price_variance or has_qty_variance:
        overall = 'discrepancy'
    else:
        overall = 'matched'

    po_total_val = sum(float(i.total_price or 0) for i in po.items)
    # Pembanding apel-ke-apel: baris yang ditagih, tanpa PPN (PPN tidak ada di harga PO)
    invoice_subtotal = round(sum(l['inv_qty'] * l['inv_price'] for l in lines), 2)
    po_total_invoiced = round(sum(l['inv_qty'] * l['po_price'] for l in lines), 2)
    rate = float(invoice.exchange_rate or 1)
    extra_lines = []
    for it in invoice.items:
        if it.po_item_id:
            continue
        acc = db.session.get(Account, it.account_id) if it.account_id else None
        extra_lines.append({
            'description': it.description, 'account': f'{acc.account_code} - {acc.account_name}' if acc else None,
            'quantity': float(it.quantity or 0), 'uom': it.uom, 'unit_price': float(it.unit_price or 0),
            'total': round(float(it.quantity or 0) * float(it.unit_price or 0) - float(it.discount_amount or 0), 2), 'notes': it.notes,
        })
    return {
        'invoice_id': invoice.id,
        'invoice_number': invoice.invoice_number,
        'po_id': po.id,
        'po_number': po.po_number,
        'supplier_name': invoice.supplier.company_name if invoice.supplier else None,
        'currency': invoice.currency,
        'exchange_rate': rate,
        'invoice_total': float(invoice.total_amount or 0),
        'invoice_total_idr': _inv_amount_idr(invoice, invoice.total_amount),
        'po_total': po_total_val,
        'invoice_subtotal': invoice_subtotal,
        'po_total_invoiced': po_total_invoiced,
        'po_total_idr': po_total_val * rate,
        'grn_count': len(grns),
        'overall_status': overall,
        'has_price_variance': has_price_variance,
        'has_qty_variance': has_qty_variance,
        'has_missing_grn': has_missing_grn,
        'lines': lines,
        'extra_lines': extra_lines,
        'notes': invoice.notes,
        'dpp': round(sum(float(i.quantity or 0) * float(i.unit_price or 0) - float(i.discount_amount or 0) for i in invoice.items), 2),
        'tax_amount': float(invoice.tax_amount or 0),
        'pph_amount': float(getattr(invoice, 'pph_amount', 0) or 0),
    }


@purchase_invoice_bp.route('/purchase-invoices/<int:id>/three-way-match', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def three_way_match(id):
    """
    Compare PO ordered quantities/prices vs GRN received quantities vs Invoice billed quantities/prices.
    Returns line-level discrepancies and an overall match status.
    """
    try:
        invoice = db.session.get(Invoice, id)
        if not invoice or invoice.invoice_type != 'purchase':
            return jsonify({'error': 'Invoice not found'}), 404

        result = _compute_three_way_match(invoice)
        return jsonify(result), 200

    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@purchase_invoice_bp.route('/purchase-invoices/<int:id>/release-hold', methods=['POST'])
@jwt_required()
@require_permission('purchasing.create')
def release_invoice_hold(id):
    """Release an invoice held by the invoice-blocking check (3-way-match discrepancy
    beyond tolerance, see create_purchase_invoice) - posts its previously-unposted
    PendingJournalEntry to the real ledger now that a human has reviewed it."""
    try:
        invoice = db.session.get(Invoice, id)
        if not invoice or invoice.invoice_type != 'purchase':
            return jsonify({'error': 'Invoice not found'}), 404
        if not invoice.on_hold:
            return jsonify({'error': 'Invoice ini tidak sedang ditahan'}), 400
        if not invoice.pending_journal_entry_id:
            return jsonify({'error': 'Tidak ada jurnal tertunda untuk invoice ini'}), 400

        from utils.finance_helpers import post_pending_journal
        user_id = get_jwt_identity()
        post_pending_journal(invoice.pending_journal_entry_id, posted_by_user_id=user_id,
                             reference_type='purchase_invoice', reference_id=invoice.id)

        invoice.on_hold = False
        invoice.posted_by = user_id
        invoice.posted_at = get_local_now()
        db.session.commit()

        return jsonify({'message': 'Invoice dilepas dari hold dan jurnal diposting'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@purchase_invoice_bp.route('/purchase-invoices/summary', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def invoice_match_summary():
    """List invoices with their match status overview"""
    try:
        from models import GoodsReceivedNote, GRNItem
        page = request.args.get('page', 1, type=int)
        per_page = min(request.args.get('per_page', 30, type=int), 1000)
        status = request.args.get('status')
        search = request.args.get('search', '').strip()

        q = Invoice.query.filter(Invoice.invoice_type == 'purchase')
        if status:
            q = q.filter(Invoice.status == status)
        else:
            q = q.filter(Invoice.status != 'cancelled')   # faktur lama hasil "Ubah" cukup terlihat di Riwayat, bukan di daftar
        if search:
            like = f'%{search}%'
            q = q.filter(db.or_(
                Invoice.invoice_number.ilike(like),
                Invoice.supplier_invoice_number.ilike(like),
                Invoice.purchase_order_id.in_(db.select(PurchaseOrder.id).where(PurchaseOrder.po_number.ilike(like))),
                Invoice.supplier_id.in_(db.select(Supplier.id).where(db.or_(Supplier.company_name.ilike(like), Supplier.code.ilike(like)))),
            ))

        paginated = q.order_by(Invoice.created_at.desc()).paginate(
            page=page, per_page=per_page, error_out=False
        )

        result = []
        for inv in paginated.items:
            po = inv.purchase_order
            grn_count = GoodsReceivedNote.query.filter_by(po_id=inv.purchase_order_id).count() if inv.purchase_order_id else 0
            result.append({
                'id': inv.id,
                'invoice_number': inv.invoice_number,
                'supplier_invoice_number': inv.supplier_invoice_number,
                'po_number': po.po_number if po else None,
                'supplier_name': inv.supplier.company_name if inv.supplier else None,
                'invoice_date': inv.invoice_date.isoformat() if inv.invoice_date else None,
                'due_date': inv.due_date.isoformat() if inv.due_date else None,
                'currency': inv.currency,
                'exchange_rate': float(inv.exchange_rate or 1),
                'total_amount': float(inv.total_amount or 0),
                'total_amount_idr': _inv_amount_idr(inv, inv.total_amount),
                'status': inv.status,
                'payment_status': _status_to_legacy_payment_status(inv.status),
                'grn_count': grn_count,
                # The list has shown these columns all along, but they were never sent.
                'notes': inv.notes,
                'on_hold': bool(inv.on_hold),
                'hold_reason': inv.hold_reason,
            })

        return jsonify({
            'invoices': result,
            'total': paginated.total,
            'pages': paginated.pages,
            'current_page': page,
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500


# =============================================
# PEMBAYARAN (PAYMENT RECORDING)
# =============================================
# Per Bayu's 2026-08-18 decision: this now creates a real Payment row and
# requires bank_account_id (a Kas/Bank account), reusing the same
# validation POST /api/finance/payments already enforces, rather than just
# mutating amount_paid/balance_due in place like before.

@purchase_invoice_bp.route('/purchase-invoices/<int:id>/record-payment', methods=['POST'])
@jwt_required()
@require_permission('ap.create')
def record_payment(id):
    """Catat pembayaran untuk purchase invoice - membuat baris Payment sungguhan."""
    try:
        invoice = db.session.get(Invoice, id)
        if not invoice or invoice.invoice_type != 'purchase':
            return jsonify({'error': 'Invoice not found'}), 404
        if invoice.status == 'cancelled':
            return jsonify({'error': 'Invoice sudah dibatalkan'}), 400
        if invoice.status == 'paid':
            return jsonify({'error': 'Invoice sudah lunas'}), 400

        data = request.get_json() or {}
        user_id = get_jwt_identity()

        amount = float(data.get('amount', 0))
        if amount <= 0:
            return jsonify({'error': 'Jumlah pembayaran harus lebih dari 0'}), 400

        if not data.get('bank_account_id'):
            return jsonify({'error': 'bank_account_id is required'}), 400

        bank_account = db.session.get(Account, data['bank_account_id'])
        if not bank_account or not bank_account.is_cash_bank:
            return jsonify({'error': 'bank_account_id must reference a Kas/Bank account'}), 400

        balance = float(invoice.balance_due or invoice.total_amount or 0)
        if amount > balance + 0.01:
            return jsonify({'error': f'Jumlah melebihi sisa tagihan Rp {balance:,.2f}'}), 400

        pay_date = datetime.strptime(data['payment_date'], '%Y-%m-%d').date() if data.get('payment_date') else get_local_today()
        from utils.finance_helpers import is_period_locked
        if is_period_locked(pay_date, transaction_type='payment', sap_bucket='K'):
            return jsonify({'error': f'Periode {pay_date.strftime("%Y-%m")} sudah ditutup (period-close). Tidak bisa mencatat pembayaran di periode ini.'}), 400

        payment_number = generate_number('PAY', Payment, 'payment_number')
        payment = Payment(
            payment_number=payment_number,
            payment_date=pay_date,
            payment_type='payment',
            invoice_id=invoice.id,
            supplier_id=invoice.supplier_id,
            payment_method=data.get('payment_method', 'transfer'),
            amount=amount,
            reference_number=data.get('reference_number'),
            bank_account_id=data['bank_account_id'],
            notes=data.get('notes'),
            received_by=user_id,
        )
        db.session.add(payment)

        invoice.paid_amount = float(invoice.paid_amount or 0) + amount
        invoice.balance_due = max(0, float(invoice.total_amount or 0) - float(invoice.paid_amount))

        if invoice.balance_due <= 0.01:
            invoice.status = 'paid'
        else:
            invoice.status = 'partial'

        db.session.flush()

        # Post to GL: Dr Hutang Usaha, Cr Kas/Bank - this endpoint duplicated
        # POST /api/finance/payments' AP-payment business function (updating
        # Invoice.paid_amount/status) but was missing that endpoint's GL
        # posting entirely, so an AP payment recorded here flipped the
        # invoice to "paid" while zero journal entry was ever created.
        from utils.finance_helpers import resolve_accounts_payable, post_pending_journal
        from models.approval_workflow import PendingJournalEntry

        ap_account_id = resolve_accounts_payable(invoice.supplier_id)
        # Faktur valas: amount dalam mata uang faktur; hutang dibukukan dalam Rupiah dengan kurs faktur,
        # kas keluar = amount_idr (default sama dengan nilai hutang), selisihnya ke Laba/Rugi Selisih Kurs.
        ap_idr = amount
        cash_idr = amount
        if (invoice.currency or 'IDR') != 'IDR':
            ap_idr = round(amount * float(invoice.exchange_rate or 1), 2)
            cash_idr = round(float(data['amount_idr']), 2) if data.get('amount_idr') is not None else ap_idr
            if cash_idr <= 0:
                db.session.rollback()
                return jsonify({'error': 'amount_idr harus lebih dari 0'}), 400
            payment.currency = invoice.currency
        elif data.get('amount_idr') is not None:
            db.session.rollback()
            return jsonify({'error': 'amount_idr hanya untuk invoice valas'}), 400
        lines = [
            {'account_id': ap_account_id, 'debit': ap_idr, 'credit': 0,
             'description': f'Pelunasan hutang - {invoice.invoice_number}'},
        ]
        from utils.finance_helpers import fx_difference_line
        fx_line = fx_difference_line(cash_idr, ap_idr, f'Selisih kurs pelunasan - {payment.payment_number}')
        if fx_line:
            lines.append(fx_line)
        lines.append({'account_id': data['bank_account_id'], 'debit': 0, 'credit': cash_idr,
                      'description': f'Pembayaran ke supplier - {payment.payment_number}'})
        journal_total = round(sum(l['debit'] for l in lines), 2)
        pending = PendingJournalEntry(
            workflow_id=None,
            entry_date=payment.payment_date,
            description=f'Payment {payment.payment_number} - {invoice.invoice_number}',
            reference=payment.payment_number,
            lines=lines,
            total_debit=journal_total,
            total_credit=journal_total,
            created_by=user_id,
        )
        db.session.add(pending)
        db.session.flush()
        post_pending_journal(pending.id, posted_by_user_id=user_id, reference_type='payment', reference_id=payment.id)

        db.session.commit()

        return jsonify({
            'message': f'Pembayaran Rp {amount:,.0f} berhasil dicatat',
            'invoice_id': invoice.id,
            'payment_id': payment.id,
            'amount_paid': float(invoice.paid_amount),
            'balance_due': float(invoice.balance_due),
            'status': invoice.status,
            'payment_status': _status_to_legacy_payment_status(invoice.status),
        }), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500
