from flask import Blueprint, current_app, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
import redis
import os
import json
from models import db, Supplier, PurchaseOrder, PurchaseOrderItem, GoodsReceivedNote, GRNItem, Notification, Invoice
from utils.i18n import success_response, error_response, get_message
from utils.auth_decorators import require_permission
from models.purchasing import (
    PurchaseOrderItemSchedule,
    PurchaseApproval, SupplierQuote, PurchaseRFQ, RFQItem, SupplierQuoteItem,
    SupplierContract, ContractItem, PriceHistory
)
from models.user import User
from models.product import Product, Material
from utils import generate_number, generate_number_v2, tanggal_dokumen
from utils.business_rules import BusinessRules, ValidationError, PURCHASE_ORDER_TRANSITIONS
from datetime import datetime, date, timedelta
from sqlalchemy import and_, or_, desc, asc, func
from utils.timezone import get_local_now, get_local_today

from utils import batch_internal
purchasing_bp = Blueprint('purchasing', __name__)


def _clean_currency(v):
    c = (v or 'IDR').strip().upper()[:10]
    return c if c in ('IDR', 'USD', 'CNY') else 'IDR'


def _sync_po_received(po_id):
    """Hitung ulang PurchaseOrderItem.quantity_received dari jumlah DITERIMA (accepted) di semua GRN PO ini
    (GRN yang ditolak tidak dihitung). Sumber kebenaran tetap baris GRN; kolom ini hanya salinan untuk tampilan."""
    from utils.satuan_po import jumlah_satuan_po
    for it in PurchaseOrderItem.query.filter_by(po_id=po_id).all():
        baris = GRNItem.query.join(GoodsReceivedNote, GoodsReceivedNote.id == GRNItem.grn_id) \
            .filter(GRNItem.po_item_id == it.id, GoodsReceivedNote.status != 'rejected').all()
        # In the order's unit: 55 ROLL, not the 275,000 PCS that went into stock.
        it.quantity_received = round(sum(jumlah_satuan_po(gi, gi.quantity_accepted) for gi in baris), 4)


def _norm_item_ppn(value):
    """Jenis PPN per baris PO: Y/A/B/L, N = tanpa PPN, kosong = ikut PO."""
    code = str(value or '').strip().upper()[:1]
    return code if code in ('Y', 'A', 'B', 'L', 'N') else None


def _apply_po_tax(po):
    """Hitung pajak PO dari dua centang: Kena Pajak (is_taxable) dan Total termasuk pajak (tax_inclusive).
    - tidak kena pajak: tanpa PPN
    - kena pajak: PPN sesuai kode (Y/A/B/L) ditambahkan di atas harga
    - kena pajak + termasuk pajak: harga sudah memuat PPN; PPN dipisahkan (DPP = harga - PPN), total tetap
    Tiap baris boleh punya jenis PPN sendiri (ppn_code baris; N = tanpa PPN, kosong = ikut PO).
    Mengisi tax_percent/tax_amount tiap baris, po.subtotal (DPP), po.tax_amount dan po.total_amount."""
    from utils.tax_helpers import ppn_rate_for_code
    items = PurchaseOrderItem.query.filter_by(po_id=po.id).all()
    header_code = None
    if po.is_taxable:
        if not po.ppn_code:
            sup = db.session.get(Supplier, po.supplier_id)
            po.ppn_code = (sup.ppn_code if sup and sup.ppn_code else 'Y')
        header_code = po.ppn_code
    gross = tax_total = 0.0
    for it in items:
        base = float(it.total_price or 0)
        code = (it.ppn_code or header_code) if po.is_taxable else None
        rate = 0.0 if (not code or code == 'N') else (ppn_rate_for_code(code) or 0.0)
        inclusive = bool(po.is_taxable and po.tax_inclusive and rate)
        if not rate:
            tax = 0.0
        elif inclusive:
            tax = round(base - base / (1 + rate / 100), 2)
        else:
            tax = round(base * rate / 100, 2)
        it.tax_percent = rate
        it.tax_amount = tax
        # baris harga termasuk pajak: DPP = harga - PPN; selain itu DPP = harga
        gross += (base - tax) if inclusive else base
        tax_total += tax
    po.tax_amount = round(tax_total, 2)
    po.subtotal = round(gross, 2)
    po.total_amount = _calculate_po_total(po, float(po.subtotal))


def _calculate_po_total(po, subtotal):
    """Single source of truth for PurchaseOrder.total_amount - create and
    update used to compute this two different ways (create ignored tax/
    discount/shipping entirely, update included them), so a PO approved
    without ever being edited kept a permanently wrong total whenever those
    fields applied."""
    return subtotal + float(po.shipping_cost or 0) + float(po.tax_amount or 0) - float(po.discount_amount or 0)


# Multi-currency PO (2026-10-19, po_multicurrency_plan.md). Only currencies
# that utils/exchange_rates.py actually tracks rates for.
PO_ALLOWED_CURRENCIES = ('IDR', 'USD', 'CNY')


def _validate_po_currency(value):
    """Return the normalized currency code, or raise ValueError."""
    currency = (value or 'IDR').strip().upper()
    if currency not in PO_ALLOWED_CURRENCIES:
        raise ValueError(f"Mata uang '{currency}' tidak didukung. Pilihan: {', '.join(PO_ALLOWED_CURRENCIES)}")
    return currency


def _parse_manual_rate(value):
    """Kurs manual dari form: kosong -> None; angka > 0 -> float; selain itu ValueError."""
    if value in (None, ''):
        return None
    try:
        rate = float(value)
    except (TypeError, ValueError):
        raise ValueError('Kurs manual harus berupa angka')
    if rate <= 0:
        raise ValueError('Kurs manual harus lebih dari 0')
    return rate


def _po_amount_idr(po, amount):
    return float(amount or 0) * float(po.exchange_rate or 1)

def _angka_atau_none(v):
    """Angka dari isian formulir, atau None kalau kosong/bukan angka."""
    if v in (None, ''):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


@purchasing_bp.route('/suppliers', methods=['GET'])
@jwt_required()
@require_permission('suppliers.view', 'finance.view')
def get_suppliers():
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)
        search = request.args.get('search', '')
        supplier_type = request.args.get('supplier_type', '')
        is_active_raw = request.args.get('is_active', '')

        # Try cache
        cache_key = f'purchasing_suppliers_page{page}_per{per_page}_search{search}_type{supplier_type}_active{is_active_raw}'
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            cached_data = r.get(cache_key)
            if cached_data:
                return jsonify(json.loads(cached_data)), 200
        except Exception as cache_error:
            print(f"Redis cache error (using fallback): {cache_error}")

        query = Supplier.query

        if search:
            query = query.filter(
                db.or_(
                    Supplier.company_name.ilike(f'%{search}%'),
                    Supplier.code.ilike(f'%{search}%'),
                    Supplier.contact_person.ilike(f'%{search}%')
                )
            )

        if supplier_type:
            query = query.filter(Supplier.supplier_type == supplier_type)

        if is_active_raw == 'true':
            query = query.filter(Supplier.is_active == True)
        elif is_active_raw == 'false':
            query = query.filter(Supplier.is_active == False)
        else:
            query = query.filter(Supplier.is_active == True)

        suppliers = query.paginate(
            page=page, per_page=per_page, error_out=False
        )
        
        response_data = {
            'suppliers': [{
                'id': s.id,
                'code': s.code,
                'name': s.company_name,  # Frontend expects 'name'
                'company_name': s.company_name,
                'contact_person': s.contact_person,
                'email': s.email,
                'phone': s.phone,
                'mobile': s.mobile,
                'address': s.address,
                'tax_address': s.tax_address,
                'city': s.city,
                'country': s.country,
                'supplier_type': s.supplier_type,
                'currency': s.currency or 'IDR',
                'supplier_subtype': s.supplier_subtype,
                'payment_terms': str(s.payment_terms_days) if s.payment_terms_days is not None else '30',
                'credit_limit': float(s.credit_limit) if s.credit_limit else 0.0,
                'rating': s.rating,
                'ppn_code': s.ppn_code,
                'is_active': s.is_active,
                'created_at': s.created_at.isoformat() if s.created_at else None
            } for s in suppliers.items],
            'total': suppliers.total,
            'pages': suppliers.pages,
            'current_page': suppliers.page
        }
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            r.setex(cache_key, 300, json.dumps(response_data))
        except Exception as cache_error:
            print(f"Redis cache set error (continuing without cache): {cache_error}")
            
        return jsonify(response_data), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/suppliers/types', methods=['GET'])
@jwt_required()
@require_permission('suppliers.view')
def get_supplier_types():
    """Distinct supplier_type values actually in use - the filter dropdown
    used to hardcode manufacturer/distributor/trader/service, which never
    matched the real category values imported from Accurate's vendor export."""
    rows = db.session.query(Supplier.supplier_type).filter(
        Supplier.supplier_type.isnot(None), Supplier.supplier_type != ''
    ).distinct().order_by(Supplier.supplier_type).all()
    return jsonify({'types': [r[0] for r in rows]}), 200


@purchasing_bp.route('/suppliers', methods=['POST'])
@jwt_required()
@require_permission('suppliers.create')
def create_supplier():
    try:
        data = request.get_json()
        
        # Generate supplier code if not provided
        supplier_code = (data.get('code') or '').strip()
        if not supplier_code:
            # Generate code like SUP-001, SUP-002, etc.
            last_supplier = Supplier.query.order_by(Supplier.id.desc()).first()
            next_num = (last_supplier.id + 1) if last_supplier else 1
            supplier_code = f"SUP-{next_num:03d}"
            while Supplier.query.filter_by(code=supplier_code).first():
                next_num += 1
                supplier_code = f"SUP-{next_num:03d}"
        elif Supplier.query.filter_by(code=supplier_code).first():
            return jsonify({'error': f'Nomor pemasok {supplier_code} sudah dipakai'}), 400
        
        supplier = Supplier(
            code=supplier_code,
            company_name=data.get('name') or data.get('company_name'),  # Frontend sends 'name'
            contact_person=data.get('contact_person'),
            email=data.get('email'),
            phone=data.get('phone'),
            mobile=data.get('mobile'),
            address=data.get('address'),
            tax_address=(data.get('tax_address') or None),
            city=data.get('city'),
            postal_code=data.get('postal_code'),
            country=data.get('country', 'Indonesia'),
            tax_id=data.get('tax_id'),
            payment_terms_days=int(data.get('payment_terms', 30)) if data.get('payment_terms') else 30,
            credit_limit=float(data.get('credit_limit', 0)) if data.get('credit_limit') else 0.0,
            supplier_type=data.get('supplier_type'),
            currency=_clean_currency(data.get('currency')),
            supplier_subtype=(data.get('supplier_subtype') or '').strip()[:100] or None,
            ppn_code=(str(data.get('ppn_code')).strip().upper()[:1] or None) if data.get('ppn_code') else None,
            is_active=data.get('is_active', True),
            notes=data.get('notes'),
            created_at=get_local_now()
        )
        db.session.add(supplier)
        db.session.commit()
        
        # Invalidate cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            keys = r.keys('purchasing_suppliers_*')
            if keys:
                r.delete(*keys)
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
            
        return jsonify({'message': 'Supplier created', 'supplier_id': supplier.id}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/suppliers/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('suppliers.view')
def get_supplier(id):
    try:
        supplier = db.session.get(Supplier, id)
        if not supplier:
            return jsonify(error_response('api.error', error_code=404)), 404
        
        return jsonify({
            'id': supplier.id,
            'code': supplier.code,
            'name': supplier.company_name,  # Frontend expects 'name'
            'company_name': supplier.company_name,
            'contact_person': supplier.contact_person,
            'email': supplier.email,
            'phone': supplier.phone,
            'mobile': supplier.mobile,
            'address': supplier.address,
            'tax_address': supplier.tax_address,
            'city': supplier.city,
            'postal_code': supplier.postal_code,
            'country': supplier.country,
            'tax_id': supplier.tax_id,
            'payment_terms': str(supplier.payment_terms_days) if supplier.payment_terms_days is not None else '30',
            'credit_limit': float(supplier.credit_limit) if supplier.credit_limit else 0.0,
            'supplier_type': supplier.supplier_type,
            'currency': supplier.currency or 'IDR',
            'supplier_subtype': supplier.supplier_subtype,
            'rating': supplier.rating,
            'ppn_code': supplier.ppn_code,
            'is_active': supplier.is_active,
            'notes': supplier.notes,
            'created_at': supplier.created_at.isoformat() if supplier.created_at else None
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/suppliers/<int:id>/scorecard', methods=['GET'])
@jwt_required()
@require_permission('suppliers.view')
def get_supplier_scorecard(id):
    """Vendor Scorecard (SAP MM concept) - real score computed from this supplier's
    actual PO/GRN/Invoice history, not the manual/unused-elsewhere A/B/C `rating`
    field. See utils/vendor_scorecard.py for the calculation."""
    try:
        supplier = db.session.get(Supplier, id)
        if not supplier:
            return jsonify(error_response('api.error', error_code=404)), 404
        from utils.vendor_scorecard import compute_vendor_scorecard
        return jsonify(compute_vendor_scorecard(id)), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/suppliers/scorecards', methods=['GET'])
@jwt_required()
@require_permission('suppliers.view')
def get_all_supplier_scorecards():
    """Bulk vendor scorecards for every active supplier - powers a list/dashboard view
    without N+1 requests from the frontend."""
    try:
        from utils.vendor_scorecard import compute_vendor_scorecard
        suppliers = Supplier.query.filter_by(is_active=True).all()
        return jsonify({
            'scorecards': [compute_vendor_scorecard(s.id) for s in suppliers]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/suppliers/<int:id>', methods=['PUT'])
@jwt_required()
@require_permission('suppliers.edit')
def update_supplier(id):
    try:
        supplier = db.session.get(Supplier, id)
        if not supplier:
            return jsonify(error_response('api.error', error_code=404)), 404
        
        data = request.get_json()
        
        # Update supplier fields
        if 'name' in data:
            supplier.company_name = data['name']
        if (data.get('code') or '').strip() and data['code'].strip() != supplier.code:
            if Supplier.query.filter(Supplier.code == data['code'].strip(), Supplier.id != supplier.id).first():
                return jsonify({'error': f"Nomor pemasok {data['code'].strip()} sudah dipakai"}), 400
            supplier.code = data['code'].strip()
        if 'company_name' in data:
            supplier.company_name = data['company_name']
        if 'contact_person' in data:
            supplier.contact_person = data['contact_person']
        if 'email' in data:
            supplier.email = data['email']
        if 'phone' in data:
            supplier.phone = data['phone']
        if 'mobile' in data:
            supplier.mobile = data['mobile']
        if 'address' in data:
            supplier.address = data['address']
        if 'tax_address' in data:
            supplier.tax_address = data['tax_address'] or None
        if 'city' in data:
            supplier.city = data['city']
        if 'postal_code' in data:
            supplier.postal_code = data['postal_code']
        if 'country' in data:
            supplier.country = data['country']
        if 'tax_id' in data:
            supplier.tax_id = data['tax_id']
        if 'payment_terms' in data:
            supplier.payment_terms_days = int(data['payment_terms']) if data['payment_terms'] else 30
        if 'credit_limit' in data:
            supplier.credit_limit = float(data['credit_limit']) if data['credit_limit'] else 0.0
        if 'supplier_type' in data:
            supplier.supplier_type = data['supplier_type']
        if 'currency' in data:
            supplier.currency = _clean_currency(data['currency'])
        if 'supplier_subtype' in data:
            supplier.supplier_subtype = (data['supplier_subtype'] or '').strip()[:100] or None
        if 'ppn_code' in data:
            supplier.ppn_code = (str(data['ppn_code']).strip().upper()[:1] or None) if data['ppn_code'] else None
        if 'is_active' in data:
            supplier.is_active = bool(data['is_active'])
        if 'notes' in data:
            supplier.notes = data['notes']
        
        supplier.updated_at = get_local_now()
        
        db.session.commit()
        
        # Invalidate cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            keys = r.keys('purchasing_suppliers_*')
            if keys:
                r.delete(*keys)
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
            
        return jsonify(success_response('api.success')), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/suppliers/<int:id>', methods=['DELETE'])
@jwt_required()
@require_permission('suppliers.delete')
def delete_supplier(id):
    try:
        supplier = db.session.get(Supplier, id)
        if not supplier:
            return jsonify(error_response('api.error', error_code=404)), 404
        
        # Check if supplier has any purchase orders
        if supplier.purchase_orders:
            return jsonify(error_response('api.error', error_code=400)), 400
        
        # Soft delete by setting is_active to False
        supplier.is_active = False
        supplier.updated_at = get_local_now()
        
        db.session.commit()
        
        # Invalidate cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            keys = r.keys('purchasing_suppliers_*')
            if keys:
                r.delete(*keys)
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
            
        return jsonify(success_response('api.success')), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/purchase-orders', methods=['GET'])
@jwt_required()
@require_permission('purchase_orders.view', 'purchasing.view', 'warehouse.view')
def get_purchase_orders():
    try:
        page = request.args.get('page', 1, type=int)
        per_page = min(request.args.get('per_page', 50, type=int), 1000)
        search = request.args.get('search', '').strip()
        status = request.args.get('status', '').strip()
        priority = request.args.get('priority', '').strip()
        supplier_filter = request.args.get('supplier_id', type=int)

        query = PurchaseOrder.query
        if supplier_filter:
            query = query.filter(PurchaseOrder.supplier_id == supplier_filter)
        if search:
            query = query.filter(PurchaseOrder.po_number.ilike(f'%{search}%'))
        if status:
            statuses = [s.strip() for s in status.split(',') if s.strip()]
            query = query.filter(PurchaseOrder.status.in_(statuses))
        else:
            query = query.filter(PurchaseOrder.status != 'cancelled')
        if request.args.get('receivable') in ('1', 'true'):
            # Hanya PO yang masih punya barang (bukan jasa) yang belum diterima penuh.
            from models.product import Material as _Mat
            outstanding = db.session.query(PurchaseOrderItem.po_id).outerjoin(_Mat, PurchaseOrderItem.material_id == _Mat.id).filter(
                PurchaseOrderItem.quantity > db.func.coalesce(PurchaseOrderItem.quantity_received, 0),
                db.or_(PurchaseOrderItem.material_id.is_(None), _Mat.material_type != 'non_inventory'))
            query = query.filter(PurchaseOrder.id.in_(outstanding.subquery().select()))
        if priority:
            query = query.filter(PurchaseOrder.priority == priority)

        pos = query.order_by(PurchaseOrder.order_date.desc()).paginate(page=page, per_page=per_page)

        return jsonify({
            'purchase_orders': [{
                'id': po.id,
                'po_number': po.po_number,
                'supplier_id': po.supplier_id,
                'supplier_name': po.supplier.company_name if po.supplier else None,
                'order_date': po.order_date.isoformat(),
                'required_date': po.required_date.isoformat() if getattr(po, 'required_date', None) else None,
                'status': po.status,
                'notes': po.notes,
                'priority': po.priority,
                'total_amount': float(po.total_amount),
                'currency': po.currency,
                'exchange_rate': float(po.exchange_rate or 1),
                'exchange_rate_source': po.exchange_rate_source,
                'total_amount_idr': _po_amount_idr(po, po.total_amount)
            } for po in pos.items],
            'total': pos.total
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def _apply_item_schedules(item, schedules):
    """Replace the planned deliveries of a PO line. Raises ValueError when invalid."""
    rows = []
    total = 0.0
    for sc in schedules or []:
        if not sc.get('expected_date') and not sc.get('quantity'):
            continue
        try:
            qty = float(sc.get('quantity') or 0)
            when = datetime.fromisoformat(str(sc['expected_date'])[:10]).date()
        except (KeyError, ValueError, TypeError):
            raise ValueError(f'Jadwal baris {item.line_number}: tanggal atau jumlah tidak valid')
        if qty <= 0:
            raise ValueError(f'Jadwal baris {item.line_number}: jumlah harus lebih dari 0')
        total += qty
        rows.append((when, qty, (sc.get('notes') or '')[:255] or None))
    if total > float(item.quantity) + 0.0001:
        raise ValueError(f'Jadwal baris {item.line_number}: total jadwal ({total:g}) melebihi jumlah pesanan ({float(item.quantity):g})')
    item.schedules[:] = [PurchaseOrderItemSchedule(expected_date=w, quantity=q, notes=n) for w, q, n in rows]


def _po_source_list_errors(data, supplier_id):
    """Pelanggaran source list (material dengan ApprovedVendor aktif hanya boleh dibeli dari supplier terdaftar)."""
    from models.purchasing import ApprovedVendor
    source_list_errors = []
    for item_data in data.get('items', []):
        material_id = item_data.get('material_id')
        if not material_id:
            continue
        has_source_list = ApprovedVendor.query.filter_by(material_id=material_id, is_active=True).first()
        if has_source_list:
            approved = ApprovedVendor.query.filter_by(
                material_id=material_id, supplier_id=supplier_id, is_active=True
            ).first()
            if not approved:
                material = db.session.get(Material, material_id)
                source_list_errors.append(
                    f"{material.name if material else f'Material #{material_id}'} tidak ada di source list supplier ini"
                )
    return source_list_errors


def create_purchase_order_core(data, user_id, po_number=None):
    """Buat PurchaseOrder draft + item (+ jadwal kedatangan) + total, TANPA commit (dipakai endpoint dan Pusat Impor). ValueError bila mata uang tidak valid."""
    custom_number = (str(data.get('po_number')).strip() if data.get('po_number') else '')
    if not po_number and custom_number:
        if len(custom_number) > 100:
            raise ValueError('Nomor PO maksimal 100 karakter')
        if PurchaseOrder.query.filter(db.func.lower(PurchaseOrder.po_number) == custom_number.lower()).first():
            raise ValueError(f'Nomor PO {custom_number} sudah dipakai')
        po_number = custom_number
    # Nomor mengikuti tanggal PO-nya, bukan bulan berjalan (Giwa, 2026-12-02).
    po_number = po_number or generate_number_v2('purchase_order', 'PO', PurchaseOrder, 'po_number',
                                                tanggal=tanggal_dokumen(data.get('order_date')))

    currency = _validate_po_currency(data.get('currency'))
    manual_rate = _parse_manual_rate(data.get('manual_exchange_rate')) if currency != 'IDR' else None

    po = PurchaseOrder(
        po_number=po_number,
        supplier_id=data['supplier_id'],
        order_date=datetime.fromisoformat(data['order_date']),
        required_date=datetime.fromisoformat(data['required_date']) if data.get('required_date') else None,
        expected_date=datetime.fromisoformat(data['expected_date']).date() if data.get('expected_date') else None,
        status='draft',
        payment_terms=data.get('payment_terms'),
        delivery_address=data.get('delivery_address'),
        notes=data.get('notes'),
        # exchange_rate is never taken from the client; it stays 1 until
        # submit_for_approval locks the real rate.
        currency=currency,
        exchange_rate=1,
        manual_exchange_rate=manual_rate,
        is_taxable=bool(data.get('is_taxable')),
        tax_inclusive=bool(data.get('is_taxable') and data.get('tax_inclusive')),
        ppn_code=(str(data.get('ppn_code')).strip().upper()[:1] or None) if data.get('ppn_code') else None,
        created_by=user_id
    )
    
    db.session.add(po)
    db.session.flush()
    
    subtotal = 0
    for idx, item_data in enumerate(data.get('items', []), 1):
        item_total = item_data['quantity'] * item_data['unit_price']
        
        item = PurchaseOrderItem(
            po_id=po.id,
            line_number=idx,
            product_id=item_data.get('product_id'),
            material_id=item_data.get('material_id'),
            quantity=item_data['quantity'],
            uom=item_data.get('uom', 'PCS'),  # Default to PCS if not provided
            description=(item_data.get('description') or None),
            notes=(item_data.get('notes') or None),
            unit_price=item_data['unit_price'],
            ppn_code=_norm_item_ppn(item_data.get('ppn_code')),
            total_price=item_total
        )
        db.session.add(item)
        if item_data.get('schedules'):
            _apply_item_schedules(item, item_data['schedules'])
        subtotal += item_total
    
    po.subtotal = subtotal
    po.total_amount = _calculate_po_total(po, subtotal)
    db.session.flush()
    _apply_po_tax(po)
    return po


@purchasing_bp.route('/purchase-orders', methods=['POST'])
@jwt_required()
@require_permission('purchase_orders.create')
def create_purchase_order():
    try:
        data = request.get_json()
        user_id = get_jwt_identity()
        
        # BUSINESS RULE: Validate supplier status
        supplier_id = data.get('supplier_id')
        if supplier_id:
            try:
                supplier = db.session.get(Supplier, supplier_id)
                if not supplier:
                    return jsonify({'error': 'Supplier not found'}), 404
                if not supplier.is_active:
                    return jsonify({'error': 'Supplier is inactive'}), 400
            except Exception as supplier_error:
                print(f"Supplier validation warning: {supplier_error}")
        
        # Source List enforcement (2026-09-14, readiness build - see
        # project_accurate_vs_custom_erp_scope memory) - a material with ANY
        # active ApprovedVendor row restricts which supplier a PO for it can
        # use; a material with none is unrestricted (opt-in, never
        # retroactively blocks materials nobody has configured yet).
        source_list_errors = _po_source_list_errors(data, supplier_id)
        if source_list_errors:
            return jsonify({'error': 'Source list violation', 'details': source_list_errors}), 400

        po = create_purchase_order_core(data, user_id)
        po_number = po.po_number

        db.session.commit()

        return jsonify({'message': 'PO created', 'po_id': po.id, 'po_number': po_number}), 201
    except ValueError as ve:
        db.session.rollback()
        return jsonify({'error': str(ve)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/purchase-orders/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('purchase_orders.view', 'purchasing.view', 'warehouse.view')
def get_purchase_order(id):
    try:
        po = db.session.get(PurchaseOrder, id)
        if not po:
            return jsonify(error_response('api.error', error_code=404)), 404
        
        return jsonify({
            'id': po.id,
            'po_number': po.po_number,
            'supplier_id': po.supplier_id,
            'supplier': ({'id': po.supplier.id, 'company_name': po.supplier.company_name} if po.supplier else None),
            'order_date': po.order_date.isoformat(),
            'required_date': po.required_date.isoformat() if po.required_date else None,
            'expected_date': po.expected_date.isoformat() if po.expected_date else None,
            'delivery_date': po.delivery_date.isoformat() if po.delivery_date else None,
            'status': po.status,
            'priority': po.priority,
            'payment_terms': po.payment_terms,
            'payment_method': po.payment_method,
            'is_taxable': bool(po.is_taxable),
            'tax_inclusive': bool(po.tax_inclusive),
            'ppn_code': po.ppn_code,
            'delivery_address': po.delivery_address,
            'shipping_method': po.shipping_method,
            'shipping_cost': float(po.shipping_cost or 0),
            'notes': po.notes,
            'internal_notes': po.internal_notes,
            'subtotal': float(po.subtotal or 0),
            'tax_amount': float(po.tax_amount or 0),
            'discount_amount': float(po.discount_amount or 0),
            'total_amount': float(po.total_amount),
            'currency': po.currency,
            'exchange_rate': float(po.exchange_rate or 1),
            'exchange_rate_source': po.exchange_rate_source,
            'manual_exchange_rate': float(po.manual_exchange_rate) if po.manual_exchange_rate else None,
            'total_amount_idr': _po_amount_idr(po, po.total_amount),
            'has_grn': len(po.grn_records) > 0,
            'items': [{
                'id': i.id,
                'product_id': i.product_id,
                'product_code': i.product.code if i.product else None,
                'product_name': i.product.name if i.product else None,
                'material_id': i.material_id,
                'material_code': i.material.code if i.material else None,
                'material_name': i.material.name if i.material else None,
                'description': i.description,
                'notes': i.notes,
                'is_non_inventory': bool(i.material and i.material.material_type == 'non_inventory'),
                'quantity': float(i.quantity),
                'uom': i.uom,
                'unit_price': float(i.unit_price),
                'total_price': float(i.total_price),
                'ppn_code': i.ppn_code,
                'tax_percent': float(i.tax_percent or 0),
                'tax_amount': float(i.tax_amount or 0),
                'quantity_received': float(i.quantity_received or 0),
                'quantity_invoiced': float(i.quantity_invoiced or 0),
                'schedules': [sc.to_dict() for sc in i.schedules],
                'require_expiry': bool(getattr((i.material or i.product), 'require_expiry', False)) if (i.material or i.product) else False,
            } for i in po.items]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/purchase-orders/<int:id>', methods=['PUT'])
@jwt_required()
@require_permission('purchase_orders.edit')
def update_purchase_order(id):
    """Update a Purchase Order. Accurate Online links Penerimaan Barang
    (goods receipt) directly to a PO, auto-filling the receipt from the
    PO's items/quantities (help.accurate.id, "Cara Menerima Barang dari
    Pesanan Pembelian yang Sudah Dibuat") - once a receipt exists against a
    PO, the PO's committed quantities/prices are the values already used to
    post that receipt, so we lock item-level (product/quantity/price)
    changes once any GoodsReceivedNote exists for this PO. Header fields
    that don't affect what was already received (notes, delivery date,
    priority, payment terms, shipping) remain editable at any time."""
    try:
        po = db.session.get(PurchaseOrder, id)
        if not po:
            return jsonify(error_response('api.error', error_code=404)), 404

        if po.status == 'cancelled':
            return jsonify({'error': 'Purchase Order sudah dibatalkan, tidak bisa diubah'}), 400

        data = request.get_json() or {}
        has_grn = len(po.grn_records) > 0

        # Setting status='cancelled' through this endpoint used to skip the
        # same GRN/Invoice checks delete_purchase_order already enforces -
        # a PO with real receipts/invoices against it could be cancelled
        # here with no guard at all. Apply the identical check.
        if data.get('status') == 'cancelled' and po.status != 'cancelled':
            if has_grn:
                return jsonify({'error': 'Purchase Order tidak bisa dibatalkan karena sudah memiliki Penerimaan Barang (GRN)'}), 400
            invoiced = Invoice.query.filter(
                Invoice.purchase_order_id == po.id,
                Invoice.invoice_type == 'purchase',
                Invoice.status != 'cancelled'
            ).first()
            if invoiced:
                return jsonify({'error': 'Purchase Order tidak bisa dibatalkan karena sudah memiliki Faktur Pembelian'}), 400

            # No GRN/Invoice exists yet (checked above), so any budget
            # commitment reserved at approval is still fully outstanding -
            # release it all now that the PO itself is being cancelled.
            if po.status == 'approved':
                from utils.finance_helpers import release_po_budget_commitment
                release_po_budget_commitment(po)

        if 'currency' in data:
            try:
                new_currency = _validate_po_currency(data['currency'])
            except ValueError as ve:
                return jsonify({'error': str(ve)}), 400
            if new_currency != po.currency:
                if po.status != 'draft':
                    return jsonify({'error': 'Mata uang hanya bisa diubah saat PO masih draft'}), 400
                po.currency = new_currency

        header_fields = ['priority', 'payment_terms', 'payment_method', 'delivery_address',
                          'shipping_method', 'notes', 'internal_notes', 'status']
        for field in header_fields:
            if field in data:
                setattr(po, field, data[field])

        if 'manual_exchange_rate' in data:
            if po.status != 'draft':
                return jsonify({'error': 'Kurs manual hanya bisa diubah saat PO masih draft'}), 400
            po.manual_exchange_rate = _parse_manual_rate(data['manual_exchange_rate']) if po.currency != 'IDR' else None
        if po.currency == 'IDR':
            po.manual_exchange_rate = None
        tax_changed = False
        if not has_grn and ('is_taxable' in data or 'tax_inclusive' in data or 'ppn_code' in data):
            po.is_taxable = bool(data.get('is_taxable', po.is_taxable))
            po.tax_inclusive = bool(po.is_taxable and data.get('tax_inclusive', po.tax_inclusive))
            if 'ppn_code' in data:
                po.ppn_code = (str(data['ppn_code']).strip().upper()[:1] or None) if data['ppn_code'] else None
            tax_changed = True

        for date_field in ['required_date', 'expected_date', 'delivery_date']:
            if date_field in data and data[date_field]:
                setattr(po, date_field, datetime.fromisoformat(data[date_field]))

        if has_grn and data.get('item_text'):
            by_id = {i.id: i for i in po.items}
            for row in data['item_text']:
                it = by_id.get(row.get('id'))
                if it:
                    it.description = (row.get('description') or None)
                    it.notes = (row.get('notes') or None)

        if 'items' in data or 'supplier_id' in data:
            if has_grn:
                return jsonify({'error': 'Purchase Order sudah memiliki Penerimaan Barang (GRN), item dan supplier tidak bisa diubah'}), 400

            if 'supplier_id' in data:
                po.supplier_id = data['supplier_id']

            if 'items' in data:
                PurchaseOrderItem.query.filter_by(po_id=po.id).delete()
                subtotal = 0
                for idx, item_data in enumerate(data.get('items', []), 1):
                    item_total = item_data['quantity'] * item_data['unit_price']
                    item = PurchaseOrderItem(
                        po_id=po.id,
                        line_number=idx,
                        product_id=item_data.get('product_id'),
                        material_id=item_data.get('material_id'),
                        quantity=item_data['quantity'],
                        uom=item_data.get('uom', 'PCS'),
                        description=(item_data.get('description') or None),
                        notes=(item_data.get('notes') or None),
                        unit_price=item_data['unit_price'],
                        ppn_code=_norm_item_ppn(item_data.get('ppn_code')),
                        total_price=item_total
                    )
                    db.session.add(item)
                    if item_data.get('schedules'):
                        _apply_item_schedules(item, item_data['schedules'])
                    subtotal += item_total
                po.subtotal = subtotal
                po.total_amount = _calculate_po_total(po, subtotal)

        if not has_grn and ('items' in data or tax_changed or 'supplier_id' in data):
            db.session.flush()
            _apply_po_tax(po)

        db.session.commit()
        return jsonify({'message': 'PO updated', 'po_id': po.id}), 200
    except ValueError as ve:
        db.session.rollback()
        return jsonify({'error': str(ve)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/purchase-orders/<int:id>/schedules', methods=['PUT'])
@jwt_required()
@require_permission('purchase_orders.edit')
def update_po_schedules(id):
    """Update planned delivery dates/qty per line; allowed even after GRN exists."""
    try:
        po = db.session.get(PurchaseOrder, id)
        if not po:
            return jsonify({'error': 'PO tidak ditemukan'}), 404
        if po.status in ('cancelled', 'closed', 'received'):
            return jsonify({'error': 'PO sudah selesai/dibatalkan, jadwal tidak bisa diubah'}), 400
        by_id = {i.id: i for i in po.items}
        for row in (request.get_json() or {}).get('items', []):
            item = by_id.get(row.get('item_id'))
            if item:
                _apply_item_schedules(item, row.get('schedules'))
        db.session.commit()
        return jsonify({'message': 'Jadwal kedatangan disimpan'}), 200
    except ValueError as ve:
        db.session.rollback()
        return jsonify({'error': str(ve)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/purchase-orders/<int:id>/close', methods=['POST'])
@jwt_required()
@require_permission('purchase_orders.update', 'purchase_orders.approve')
def close_purchase_order(id):
    """Tutup PO yang barangnya tidak akan datang lagi.

    Dipakai untuk PO yang sudah diterima sebagian lalu sisanya dibatalkan pemasok
    atau memang tidak dikirim: tanpa ini, PO menggantung di daftar sebagai masih
    berjalan dan sisa komitmen anggarannya tidak pernah dilepas.
    """
    po = db.session.get(PurchaseOrder, id)
    if not po:
        return jsonify({'error': 'Purchase Order tidak ditemukan'}), 404
    if po.status in ('closed', 'received', 'cancelled'):
        return jsonify({'error': f'PO berstatus {po.status} tidak perlu ditutup lagi'}), 409
    if po.status in ('draft', 'pending_approval', 'rejected'):
        return jsonify({'error': 'PO yang belum disetujui dibatalkan atau dihapus, bukan ditutup'}), 409

    data = request.get_json(silent=True) or {}
    reason = (data.get('reason') or '').strip()
    if not reason:
        return jsonify({'error': 'Isi alasan penutupan PO'}), 400

    # Sisa komitmen anggaran dilepas, sama seperti saat PO dihapus atau ditolak.
    if po.status in ('approved', 'partial', 'confirmed', 'sent'):
        try:
            from utils.finance_helpers import release_po_budget_commitment
            release_po_budget_commitment(po)
        except Exception as e:
            current_app.logger.warning(f'Gagal melepas komitmen anggaran PO {po.po_number}: {e}')

    po.status = 'closed'
    po.closed_at = datetime.utcnow()
    po.closed_by = int(get_jwt_identity())
    po.close_reason = reason[:500]
    db.session.commit()
    return jsonify({'message': f'PO {po.po_number} ditutup', 'status': po.status}), 200


@purchasing_bp.route('/purchase-orders/<int:id>', methods=['DELETE'])
@jwt_required()
@require_permission('purchase_orders.delete')
def delete_purchase_order(id):
    """Delete a Purchase Order. Blocked once a Penerimaan Barang (GRN) has
    been recorded against it, mirroring Accurate's linkage between PO and
    goods receipt - deleting the PO at that point would orphan real
    inventory-receipt history."""
    try:
        po = db.session.get(PurchaseOrder, id)
        if not po:
            return jsonify(error_response('api.error', error_code=404)), 404

        if len(po.grn_records) > 0:
            return jsonify({'error': 'Purchase Order tidak bisa dihapus karena sudah memiliki Penerimaan Barang (GRN)'}), 400

        invoiced = Invoice.query.filter(
            Invoice.purchase_order_id == po.id,
            Invoice.invoice_type == 'purchase',
            Invoice.status != 'cancelled'
        ).first()
        if invoiced:
            return jsonify({'error': 'Purchase Order tidak bisa dihapus karena sudah memiliki Faktur Pembelian'}), 400

        if po.status == 'approved':
            from utils.finance_helpers import release_po_budget_commitment
            release_po_budget_commitment(po)

        db.session.delete(po)
        db.session.commit()
        return jsonify({'message': 'Purchase Order deleted'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


def _status_faktur_grn(grns):
    """Sudah difakturkan (PI) atau belum, per GRN: {grn_id: (status, [nomor PI])}.

    status: 'sudah' | 'sebagian' | 'belum' | None (GRN ditolak / tanpa baris).
    GRN tanpa PO tertaut lewat Invoice.grn_id. GRN dengan PO ditagih per baris
    PO, jadi jumlah yang sudah difakturkan per baris PO dibagikan ke GRN-nya
    urut tanggal terima (yang datang duluan dianggap ditagih duluan).
    Permintaan Pak Giwa 2026-12-18: penginput PI perlu tahu GRN mana yang belum.
    """
    from models.finance import InvoiceItem
    hasil = {g.id: (None, []) for g in grns}
    aktif = [g for g in grns if g.status != 'rejected']
    hidup = db.and_(Invoice.invoice_type == 'purchase', Invoice.status != 'cancelled')

    tanpa_po = [g.id for g in aktif if not g.po_id]
    if tanpa_po:
        nomor = {}
        for gid, no in db.session.query(Invoice.grn_id, Invoice.invoice_number).filter(hidup, Invoice.grn_id.in_(tanpa_po)):
            nomor.setdefault(gid, []).append(no)
        for gid in tanpa_po:
            hasil[gid] = ('sudah' if nomor.get(gid) else 'belum', nomor.get(gid, []))

    po_ids = {g.po_id for g in aktif if g.po_id}
    if not po_ids:
        return hasil
    nomor_po = {}
    for pid, no in db.session.query(Invoice.purchase_order_id, Invoice.invoice_number).filter(hidup, Invoice.purchase_order_id.in_(po_ids)):
        nomor_po.setdefault(pid, []).append(no)
    sisa = {pi: float(q or 0) for pi, q in db.session.query(InvoiceItem.po_item_id, func.sum(InvoiceItem.quantity))
            .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
            .filter(hidup, Invoice.purchase_order_id.in_(po_ids), InvoiceItem.po_item_id.isnot(None))
            .group_by(InvoiceItem.po_item_id)}
    # Semua GRN dari PO yang sama, bukan hanya yang tampil, supaya pembagiannya tetap benar saat disaring.
    semua = (GoodsReceivedNote.query.filter(GoodsReceivedNote.po_id.in_(po_ids), GoodsReceivedNote.status != 'rejected')
             .order_by(GoodsReceivedNote.receipt_date, GoodsReceivedNote.id).all())
    from utils.satuan_po import jumlah_satuan_po
    for g in semua:
        tertagih = kurang = 0
        for it in g.items:
            qty = float(it.quantity_accepted or 0) or float(it.quantity_received or 0)
            if qty <= 0 or not it.po_item_id:
                continue
            # Faktur menagih dalam satuan PO (mis. 30 ROL), GRN bisa mencatat
            # satuan stok (240.000 PCS): ubah ke satuan PO dulu.
            qty = jumlah_satuan_po(it, qty)
            ambil = min(qty, max(sisa.get(it.po_item_id, 0.0), 0.0))
            sisa[it.po_item_id] = sisa.get(it.po_item_id, 0.0) - ambil
            if ambil >= qty - 0.001:
                tertagih += 1
            elif ambil > 0.001:
                tertagih += 1; kurang += 1
            else:
                kurang += 1
        if g.id in hasil:
            status = None if not (tertagih or kurang) else ('sudah' if not kurang else ('belum' if not tertagih else 'sebagian'))
            hasil[g.id] = (status, nomor_po.get(g.po_id, []) if status in ('sudah', 'sebagian') else [])
    return hasil


@purchasing_bp.route('/grn', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view', 'warehouse.view')
def get_grns():
    try:
        q = GoodsReceivedNote.query
        if request.args.get('po_id', type=int):
            q = q.filter(GoodsReceivedNote.po_id == request.args.get('po_id', type=int))
        # GRN otomatis hasil faktur yang sudah dibatalkan/diubah tidak perlu tampil di daftar.
        q = q.filter(db.not_(db.and_(GoodsReceivedNote.status == 'rejected', GoodsReceivedNote.notes.like('Otomatis dari faktur pembelian%'))))
        grns = q.order_by(GoodsReceivedNote.receipt_date.desc()).all()
        faktur = _status_faktur_grn(grns)
        return jsonify({
            'grns': [{
                'id': g.id,
                'po_id': g.po_id,
                'supplier_invoice_number': g.supplier_invoice_number,
                'grn_number': g.grn_number,
                'po_number': g.purchase_order.po_number if g.purchase_order else None,
                'supplier_name': g.supplier.company_name,
                'supplier_code': g.supplier.code if g.supplier else None,
                'receipt_date': g.receipt_date.isoformat(),
                # Catatan ikut tampil di daftar dan ikut terbawa ke ekspor -
                # dulu hanya terbaca kalau dokumennya dibuka satu per satu
                # (Giwa, 2026-12-02).
                'notes': g.notes,
                'delivery_note_number': g.delivery_note_number,
                'quality_status': g.quality_status,
                'status': g.status,
                'status_faktur': faktur[g.id][0],
                'nomor_faktur': faktur[g.id][1],
            } for g in grns]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/purchase-orders/next-number', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def po_next_number():
    """Preview of the number the next purchase order will get.

    Shown in the form so nobody types their own number "to be safe" and ends up
    with two formats side by side, which is exactly what happened before the
    template was configurable (Finance, 2026-11-19).
    """
    from utils.helpers import peek_number_v2
    return jsonify({'next_number': peek_number_v2('purchase_order', 'PO', PurchaseOrder, 'po_number')}), 200


@purchasing_bp.route('/grn/next-number', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view', 'warehouse.view')
def grn_next_number():
    """Pratinjau nomor penerimaan berikutnya.

    ?tanggal=YYYY-MM-DD supaya pratinjaunya ikut berubah saat tanggal
    penerimaan diubah ke bulan lain - nomornya memang mengikuti tanggal itu,
    jadi pratinjau bulan berjalan akan menyesatkan (Giwa, 2026-12-02).
    """
    from utils.helpers import peek_number
    return jsonify({'next_number': peek_number(
        'BPB', GoodsReceivedNote, 'grn_number', style='slash',
        tanggal=tanggal_dokumen(request.args.get('tanggal')))}), 200


@purchasing_bp.route('/grn', methods=['POST'])
@jwt_required()
@require_permission('purchasing.create', 'warehouse.create')
def create_grn():
    try:
        data = request.get_json()
        user_id = get_jwt_identity()
        
        for it_in in data.get('items') or []:
            for fld, label in (('batch_number', 'No. batch'), ('lot_number', 'No. lot')):
                v = (it_in.get(fld) or '').strip() if isinstance(it_in.get(fld), str) else it_in.get(fld)
                if v and len(str(v)) > 100:
                    return jsonify({'error': f'{label} terlalu panjang (maksimal 100 karakter). Kalau ada beberapa batch, isi per batch (satu baris per batch) atau pisahkan dengan koma di form.'}), 400

        # Tanggal penerimaan dibaca DULU: nomornya mengikuti bulan tanggal itu,
        # bukan bulan berjalan. Penerimaan yang dibackdate ke bulan lalu dulu
        # tetap mendapat nomor bulan ini, jadi nomornya bertentangan dengan
        # tanggalnya sendiri (masukan Giwa, 2026-12-02).
        receipt_dt = get_local_now()
        if data.get('receipt_date'):
            try:
                receipt_dt = datetime.strptime(str(data['receipt_date'])[:10], '%Y-%m-%d')
            except ValueError:
                return jsonify({'error': 'Tanggal penerimaan tidak valid'}), 400

        manual_grn = (data.get('grn_number') or '').strip()
        if manual_grn:
            if GoodsReceivedNote.query.filter_by(grn_number=manual_grn).first():
                return jsonify({'error': f'Nomor penerimaan {manual_grn} sudah dipakai'}), 400
            grn_number = manual_grn
        else:
            grn_number = generate_number_v2('grn', 'BPB', GoodsReceivedNote, 'grn_number',
                                            style='slash', tanggal=receipt_dt)

        # Multi-currency (2026-10-19): PO prices are in po.currency; stock
        # cost and the GR/IR journal must be IDR, using the rate locked at
        # submit_for_approval. A foreign-currency PO still in draft has no
        # locked rate yet, so it can't be received.
        grn_po = db.session.get(PurchaseOrder, data['po_id']) if data.get('po_id') else None
        if data.get('po_id') and not grn_po:
            return jsonify({'error': 'Purchase Order tidak ditemukan'}), 404
        if grn_po is not None:
            if grn_po.status in ('draft', 'pending_approval', 'rejected', 'cancelled'):
                reason = {
                    'draft': 'masih draft (belum di-submit untuk approval)',
                    'pending_approval': 'masih menunggu approval',
                    'rejected': 'ditolak',
                    'cancelled': 'dibatalkan',
                }[grn_po.status]
                return jsonify({'error': f'PO {grn_po.po_number} {reason}. Barang baru bisa diterima setelah PO disetujui.'}), 400
            if data.get('supplier_id') and int(data['supplier_id']) != grn_po.supplier_id:
                return jsonify({'error': 'Pemasok tidak sama dengan pemasok pada PO'}), 400
        supplier_id = data.get('supplier_id') or (grn_po.supplier_id if grn_po else None)
        if not supplier_id:
            return jsonify({'error': 'Pilih pemasok terlebih dahulu'}), 400
        if not data.get('items'):
            return jsonify({'error': 'Tambahkan minimal satu baris barang'}), 400
        po_rate = float(grn_po.exchange_rate or 1) if grn_po else 1.0

        # Gerbang QC penerimaan sedang dimatikan? Penerimaan lahir langsung
        # disetujui. Alasannya TIDAK lagi dititipkan ke kolom Catatan (diminta
        # 2026-12-01): kalimat yang sama terulang di tiap dokumen dan memenuhi
        # kolom catatan di layar maupun di berkas ekspor, sampai catatan asli
        # dari gudang tenggelam. Jejaknya tetap ada tanpa itu - status approved
        # dengan approved_at sama persis dengan waktu dokumen dibuat, dan
        # saklarnya sendiri tercatat di Pengaturan.
        tanpa_persetujuan = grn_tanpa_persetujuan()
        catatan = (data.get('notes') or '').strip()

        grn = GoodsReceivedNote(
            grn_number=grn_number,
            po_id=grn_po.id if grn_po else None,
            supplier_id=supplier_id,
            receipt_date=receipt_dt,
            delivery_note_number=data.get('delivery_note_number'),
            supplier_invoice_number=(data.get('supplier_invoice_number') or '').strip() or None,
            vehicle_number=data.get('vehicle_number'),
            driver_name=data.get('driver_name'),
            notes=(catatan or None),
            status='approved' if tanpa_persetujuan else 'pending',
            # Sengaja TIDAK ditandai "lulus QC": tidak ada yang memeriksanya.
            # Kolom QC tetap berbunyi "Belum inspeksi", dan itu memang benar.
            quality_status=None,
            approved_by=user_id if tanpa_persetujuan else None,
            approved_at=get_local_now() if tanpa_persetujuan else None,
            received_by=user_id
        )
        
        db.session.add(grn)
        db.session.flush()
        
        from models import Inventory
        from utils.inventory_helpers import record_inventory_transaction
        from utils.finance_helpers import resolve_account
        from models.finance import GlobalAccountDefault

        stock_txns = []
        journal_lines = []
        total_gr_ir_amount = 0.0

        for item_data in data.get('items', []):
            product_id = item_data.get('product_id')
            material_id = item_data.get('material_id')
            location_id = item_data.get('location_id')
            from utils.finance_helpers import is_non_inventory_material
            # Jasa/biaya (non persediaan) boleh dicatat diterima tanpa gudang: tidak ada mutasi stok maupun jurnal GR/IR.
            is_service = bool(material_id) and is_non_inventory_material(material_id)
            if is_service:
                location_id = None
            quantity_received = float(item_data['quantity_received'])
            quantity_accepted = float(item_data.get('quantity_accepted', quantity_received))
            # Hanya barang bertanda "Pakai tanggal kadaluarsa" (master barang) yang wajib tanggal kedaluwarsa saat diterima.
            # Nomor batch TIDAK diwajibkan di penerimaan: batch dipakai di pengiriman (FIFO).
            _item_obj = db.session.get(Material, material_id) if material_id else (db.session.get(Product, product_id) if product_id else None)
            # Tanggal kedaluwarsa TIDAK diwajibkan (permintaan user 2026-11-20:
            # "dibuat ga wajib isi aja") - sebagian pemasok mengirim barang tanpa
            # tanggal tercetak. Kalau diisi, tanggalnya tetap ikut turun ke baris
            # stok dan terbaca laporan Batch Segera Kedaluwarsa.
            uom = item_data['uom']
            batch_number = item_data.get('batch_number')
            stocked = bool(product_id or material_id) and not is_service
            if stocked and quantity_accepted > 0 and not location_id:
                db.session.rollback()
                return jsonify({'error': f'Pilih gudang untuk {(_item_obj.code + " - " + _item_obj.name) if _item_obj is not None else "barang"} sebelum disimpan.'}), 400

            grn_item = GRNItem(
                grn_id=grn.id,
                po_item_id=item_data.get('po_item_id') or None,
                product_id=product_id,
                material_id=material_id,
                quantity_ordered=item_data.get('quantity_ordered') if item_data.get('quantity_ordered') is not None else quantity_received,
                quantity_received=quantity_received,
                quantity_accepted=quantity_accepted,
                uom=uom,
                item_name=((item_data.get('item_name') or '').strip()[:255] or None),
                entered_qty=item_data.get('entered_qty'),
                entered_uom=((item_data.get('entered_uom') or '').strip()[:20] or None),
                batch_number=batch_number,
                lot_number=(item_data.get('lot_number') or None),
                production_date=datetime.strptime(item_data['production_date'][:10], '%Y-%m-%d').date() if item_data.get('production_date') else None,
                expiry_date=datetime.strptime(item_data['expiry_date'][:10], '%Y-%m-%d').date() if item_data.get('expiry_date') else None,
                notes=(item_data.get('notes') or None),
                cukai_status=((item_data.get('cukai_status') or '').strip()[:80] or None),
                cukai_dokumen=((item_data.get('cukai_dokumen') or '').strip()[:100] or None),
                cukai_tarif=(item_data.get('cukai_tarif') if item_data.get('cukai_tarif') not in ('', None) else None),
                location_id=location_id
            )
            db.session.add(grn_item)

            if location_id and stocked:
                tunggu_qc = batch_internal.wajib(grn_item)
                if tunggu_qc:
                    batch_number = batch_internal.tahan(grn_item, batch_number)
                # Process inventory update
                inv_query = Inventory.query.filter_by(location_id=location_id)
                if product_id:
                    inv_query = inv_query.filter_by(product_id=product_id)
                else:
                    inv_query = inv_query.filter_by(material_id=material_id)
                
                if batch_number:
                    inv_query = inv_query.filter_by(batch_number=batch_number)
                
                inventory = inv_query.first()
                
                if not inventory:
                    # Semua barang di master bertanda wajib persetujuan, jadi stok
                    # normalnya lahir karantina dan baru lepas saat GRN disetujui.
                    # Since 2026-12-31 a line also waits for its internal batch from QC, unless its item says not to.
                    if tunggu_qc:
                        status_awal = 'quarantine'
                    elif tanpa_persetujuan:
                        status_awal = 'available'
                    else:
                        from utils.inventory_helpers import resolve_initial_stock_status
                        status_awal = resolve_initial_stock_status(
                            'available', product=db.session.get(Product, product_id) if product_id else None,
                            material=db.session.get(Material, material_id) if material_id else None)
                    inventory = Inventory(
                        product_id=product_id,
                        material_id=material_id,
                        location_id=location_id,
                        quantity_on_hand=0,
                        quantity_available=0,
                        batch_number=batch_number,
                        supplier_batch=grn_item.batch_pemasok,
                        stock_status=status_awal,
                        grn_id=grn.id
                    )
                    db.session.add(inventory)
                
                # Update quantity
                inventory.quantity_on_hand = float(inventory.quantity_on_hand) + quantity_accepted
                inventory.quantity_available = float(inventory.quantity_available) + quantity_accepted
                inventory.updated_at = get_local_now()

                # Tanggal kedaluwarsa ikut turun ke baris stok. Sebelumnya hanya
                # tersimpan di baris GRN, jadi laporan batch kedaluwarsa dan
                # urutan FEFO di faktur penjualan tidak pernah melihatnya.
                from utils.expiry_helper import isi_kedaluwarsa_stok
                isi_kedaluwarsa_stok(
                    inventory,
                    explicit=grn_item.expiry_date,
                    base_date=grn_item.production_date or grn.receipt_date,
                    product=db.session.get(Product, product_id) if product_id else None,
                    material=db.session.get(Material, material_id) if material_id else None,
                )
                
                # Ensure the inventory record is saved so we can get its ID for movement
                db.session.flush()

                # 2026-09-21: look up the PO item's price up front so it can
                # be stamped onto the movement as unit_cost - fifo_helper.py's
                # _get_inventory_unit_cost() reads this back later (via the
                # most recent 'in' InventoryTransaction for the same batch)
                # as the primary cost source for FIFO deduction/COGS, so a
                # receipt with no unit_cost here silently falls through to a
                # less accurate material/product-level fallback cost.
                po_item = db.session.get(PurchaseOrderItem, item_data['po_item_id']) if item_data.get('po_item_id') else None

                # Harga PO itu per satuan PESAN; kuantitas di sini sudah dalam
                # satuan STOK. Kalau berbeda (pesan 30 ROL, stok 240.000 PCS),
                # harganya harus dibagi faktor yang sama - tanpa itu
                # 240.000 x Rp 1.863.000 masuk ke nilai persediaan dan ke
                # jurnal GR/IR sebagai Rp 447 miliar. `po_rate` di rumus ini
                # kurs mata uang, bukan konversi satuan (ketahuan 2026-12-11).
                faktor_satuan = 1.0
                _ket = _angka_atau_none(item_data.get('entered_qty'))
                if _ket and _ket > 0 and quantity_accepted:
                    faktor_satuan = float(quantity_accepted) / _ket

                receipt_unit_cost = ((float(po_item.unit_price) * po_rate / faktor_satuan)
                                     if po_item and po_item.unit_price else None)
                if receipt_unit_cost is None and not po_item:
                    # penerimaan tanpa PO: nilai dari harga yang diisi, atau harga pokok master barang
                    _c = item_data.get('unit_price') or (getattr(_item_obj, 'cost_per_unit', None) if material_id else getattr(_item_obj, 'cost', None))
                    receipt_unit_cost = float(_c) if _c else None

                # Record movement
                movement = record_inventory_transaction(
                    transaction_type='stock_in',
                    direction='in',
                    quantity=quantity_accepted,
                    product_id=product_id,
                    material_id=material_id,
                    to_location_id=location_id,
                    reference_number=grn_number,
                    reference_type='purchase_order',
                    reference_id=grn.id,
                    batch_number=batch_number,
                    unit_cost=receipt_unit_cost,
                    total_cost=(receipt_unit_cost * quantity_accepted) if receipt_unit_cost else None,
                    notes=f"Receipt from GRN {grn_number}",
                    created_by=user_id
                )
                stock_txns.append(movement)

                # Fase 3 (2026-09-21): GR/IR clearing - post a provisional
                # journal for the goods just received, valued at the PO
                # price (the invoice hasn't arrived yet). Purchase Invoice's
                # own journal construction (routes/purchase_invoice.py) is
                # the counterpart that reverses this clearing balance when
                # the real invoice posts - see plan.md section 7. Only
                # stocked items go through GR/IR (service/expense lines on
                # an invoice never receive goods via GRN in the first
                # place), so this reuses the same "is it inventory" gate as
                # the stock movement above (product_id/material_id present).
                if quantity_accepted > 0 and (po_item or receipt_unit_cost):
                    # Dibagi faktor satuan juga - lihat catatan di atas.
                    line_amount = ((quantity_accepted * float(po_item.unit_price or 0) * po_rate / faktor_satuan)
                                   if po_item else (quantity_accepted * float(receipt_unit_cost or 0)))
                    if line_amount > 0:
                        debit_slot = 'akun_persediaan_id'
                        try:
                            # material_id ikut dikirim: penerimaan BAHAN dulu
                            # selalu jatuh ke akun persediaan bawaan (Bahan
                            # Baku) karena akun di master bahannya tidak pernah
                            # dibaca - kemasan dan kimia pun ikut ke situ
                            # (Giwa, 2026-12-07).
                            debit_account_id = resolve_account(debit_slot, product_id=product_id,
                                                               material_id=material_id,
                                                               category_id=None)
                            journal_lines.append({
                                'account_id': debit_account_id,
                                'debit': line_amount,
                                'credit': 0,
                                'description': f'Penerimaan barang GRN {grn_number} - {grn_item.batch_pemasok or ""}',
                            })
                            total_gr_ir_amount += line_amount
                        except ValueError:
                            # Persediaan default not configured - stock/GRN
                            # effect above still applies, GR/IR posting is
                            # skipped for this line rather than failing the
                            # whole GRN (same fallback pattern used
                            # elsewhere - see purchase_return.py).
                            pass

        # Fase 3: post the GR/IR clearing journal for this GRN as a whole
        # (one journal, credit side once) - only if at least one debit line
        # resolved above.
        if journal_lines and total_gr_ir_amount > 0:
            gr_ir_default = GlobalAccountDefault.query.filter_by(transaction_key='gr_ir_clearing').first()
            if gr_ir_default:
                from models.approval_workflow import PendingJournalEntry
                from utils.finance_helpers import post_pending_journal

                journal_lines.append({
                    'account_id': gr_ir_default.account_id,
                    'debit': 0,
                    'credit': total_gr_ir_amount,
                    'description': f'GR/IR Clearing - GRN {grn_number}',
                })
                pending = PendingJournalEntry(
                    workflow_id=None,
                    entry_date=get_local_now().date(),
                    description=f'Penerimaan Barang (GRN) {grn_number}',
                    reference=grn_number,
                    lines=journal_lines,
                    total_debit=total_gr_ir_amount,
                    total_credit=total_gr_ir_amount,
                    created_by=user_id,
                )
                db.session.add(pending)
                db.session.flush()
                posted_entries = post_pending_journal(pending.id, posted_by_user_id=user_id, reference_type='goods_receipt', reference_id=grn.id)
                if posted_entries:
                    base_number = posted_entries[0].entry_number.rsplit('-', 1)[0]
                    for txn in stock_txns:
                        txn.accounting_entry_number = base_number
                        txn.accounting_entry_status = 'posted'
            # If gr_ir_clearing isn't configured yet, the stock/GRN effect
            # above still applies - GR/IR posting is skipped rather than
            # failing the whole receipt, same fallback pattern as elsewhere.

        # Advance PO status based on total received-vs-ordered across ALL
        # GRNs for this PO (not just this one) - previously create_grn()
        # never touched po.status at all, so it stayed stuck at 'approved'
        # forever after the first receipt, and the GRN form's PO picker
        # (filtered by status=confirmed,partial) could never find anything.
        # Fixed 2026-09-11.
        po = grn_po
        db.session.flush()
        if po:
            _sync_po_received(po.id)
        if po and po.status in ('approved', 'partial'):
            from utils.finance_helpers import is_non_inventory_material
            # jasa/biaya tidak punya penerimaan barang, jadi tidak ikut dihitung agar PO tetap bisa berstatus 'received'
            po_items = [i for i in PurchaseOrderItem.query.filter_by(po_id=po.id).all() if not is_non_inventory_material(i.material_id)]
            total_ordered = sum(float(i.quantity) for i in po_items)
            total_accepted = sum(float(i.quantity_received or 0) for i in po_items)
            if total_ordered > 0:
                if float(total_accepted) >= total_ordered:
                    po.status = 'received'
                else:
                    po.status = 'partial'

        db.session.commit()

        try:
            from utils.auto_reserve import requeue_insufficient_items
            requeue_insufficient_items()
        except Exception:
            pass  # requeue is best-effort, never blocks GRN creation

        try:
            from utils.notify_events import notify_batch_menunggu, notify_grn_received
            notify_grn_received(grn)
            notify_batch_menunggu(grn)
        except Exception:
            pass
        return jsonify({'message': 'GRN created', 'grn_id': grn.id, 'grn_number': grn_number}), 201
    except Exception as e:
        db.session.rollback()
        msg = str(e)
        if 'StringDataRightTruncation' in msg or 'value too long' in msg:
            return jsonify({'error': 'Ada isian yang terlalu panjang (misalnya No. batch, No. lot, atau catatan). Persingkat atau pisahkan per baris, lalu simpan lagi.'}), 400
        return jsonify({'error': 'Penerimaan barang gagal disimpan: ' + msg.split('\n')[0][:200]}), 500


def grn_tanpa_persetujuan():
    """Gerbang QC penerimaan sedang dimatikan?

    Diminta manajemen 2026-11-25: QC belum dilatih dan semua divisi baru mulai
    memakai sistem, sementara stok tertahan karantina dan fakturnya tidak bisa
    dibuat. Selagi saklar ini menyala, penerimaan lahir langsung disetujui dan
    stoknya tidak lewat karantina. Dimatikan lagi begitu QC jalan - saklarnya di
    Pengaturan > Konfigurasi Sistem Lanjutan, hanya bisa diubah akun pemilik.
    """
    from models.settings import SystemSetting
    row = SystemSetting.query.filter_by(setting_key='purchasing.grn_tanpa_persetujuan').first()
    return bool(row) and str(row.setting_value).strip().lower() in ('true', '1', 'yes')


def _uom_factors(material_id=None, product_id=None):
    """(satuan dasar, {kode: faktor ke satuan dasar}) dari konversi satuan barang (khusus barang didahulukan dari global)."""
    from models.uom import UoMConversion
    from models.product import Material, Product
    item = db.session.get(Material, material_id) if material_id else (db.session.get(Product, product_id) if product_id else None)
    if not item:
        return None, {}
    base = item.primary_uom
    out = {base: 1.0}
    # Konversi milik barang ini, ditambah konversi UMUM (yang tidak menyebut barang
    # apa pun). Dulu syaratnya cuma "material_id cocok ATAU material_id kosong" -
    # padahal konversi milik sebuah PRODUK juga punya material_id kosong, jadi
    # satuan produk lain ikut terbawa ke bahan. Akibatnya pilihan satuan PLASTIK
    # CRYOPACK memuat INR milik FALMED ALCOHOL SWAB (1 INR = 100 PCS), dan kalau
    # terpilih, 53.800 tercatat jadi 5.380.000 PCS (dilaporkan 2026-11-25).
    umum = db.and_(UoMConversion.material_id.is_(None), UoMConversion.product_id.is_(None))
    q = UoMConversion.query.filter(UoMConversion.is_active == True)
    q = q.filter(db.or_(UoMConversion.material_id == material_id, umum)) if material_id else \
        q.filter(db.or_(UoMConversion.product_id == product_id, umum))
    rows = q.all()
    rows.sort(key=lambda r: 0 if (r.material_id or r.product_id) else 1)
    b = str(base).lower()
    for r in rows:
        f, t, factor = (r.from_uom.code if r.from_uom else None), (r.to_uom.code if r.to_uom else None), float(r.conversion_factor or 0)
        if f and t and factor > 0 and t.lower() == b and f not in out:
            out[f] = factor
    for r in rows:
        f, t, factor = (r.from_uom.code if r.from_uom else None), (r.to_uom.code if r.to_uom else None), float(r.conversion_factor or 0)
        if f and t and factor > 0 and f.lower() == b and t not in out:
            out[t] = round(1 / factor, 6)
    return base, out


def _display_qty(item):
    """Jumlah GRN sebagaimana diinput Finance (mis. 94 ROL), bukan satuan dasar (PCS). Dipakai tampilan dan cetak.
    Memakai catatan yang diinput; untuk GRN lama tanpa catatan, dipilih satuan turunan terbesar yang membagi jumlah dengan bulat."""
    qty = float(item.quantity_received or 0)
    poi = item.po_item
    if poi and poi.uom and qty:
        # A receipt reads in the unit of its order, whatever unit was typed or stored.
        from utils.satuan_po import jumlah_satuan_po, satuan_sama
        dalam_po = jumlah_satuan_po(item, qty)
        if dalam_po != qty or satuan_sama(item.uom, poi.uom):
            dalam_po = round(dalam_po, 6)
            return dalam_po, poi.uom, qty / dalam_po if dalam_po else 1.0
    if item.entered_uom and item.entered_qty is not None and qty:
        factor = qty / float(item.entered_qty) if float(item.entered_qty) else 1.0
        return float(item.entered_qty), item.entered_uom, factor
    base, factors = _uom_factors(item.material_id, item.product_id)
    best = None
    for code, f in factors.items():
        if f > 1 and qty > 0:
            n = qty / f
            if n >= 1 and abs(n - round(n)) < 1e-6 and (best is None or f > best[1]):
                best = (code, f)
    if best:
        return round(qty / best[1]), best[0], best[1]
    return qty, item.uom, 1.0


@purchasing_bp.route('/uom-options', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view', 'warehouse.view')
def uom_options():
    """Satuan yang boleh dipakai saat menerima barang: satuan dasar (faktor 1) + konversi material/produk
    (mis. 1 ROL = 13.635 PCS) dihitung ke satuan dasar."""
    base, out = _uom_factors(request.args.get('material_id', type=int), request.args.get('product_id', type=int))
    if base is None:
        return jsonify({'base': None, 'options': []}), 200
    return jsonify({'base': base, 'options': [{'code': k, 'factor': v} for k, v in out.items()]}), 200


@purchasing_bp.route('/grn/<int:grn_id>', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view', 'warehouse.view')
def get_grn(grn_id):
    try:
        grn = db.session.get(GoodsReceivedNote, grn_id)
        if not grn:
            return jsonify({'error': 'GRN not found'}), 404
        po = grn.purchase_order
        diawasi = _kode_barang_diawasi()
        return jsonify({
            'id': grn.id,
            'grn_number': grn.grn_number,
            'po_id': grn.po_id,
            'po_number': po.po_number if po else None,
            'supplier_id': grn.supplier_id,
            'supplier_name': grn.supplier.company_name if grn.supplier else None,
            'receipt_date': grn.receipt_date.isoformat() if grn.receipt_date else None,
            'delivery_note_number': grn.delivery_note_number,
            'supplier_invoice_number': grn.supplier_invoice_number,
            'vehicle_number': grn.vehicle_number,
            'driver_name': grn.driver_name,
            'status': grn.status,
            'quality_status': grn.quality_status,
            'notes': grn.notes,
            'received_by': grn.received_by,
            'received_by_name': grn.received_by_user.full_name if grn.received_by_user else None,
            'inspected_by': grn.inspected_by,
            'inspected_by_name': grn.inspected_by_user.full_name if grn.inspected_by_user else None,
            'approved_by': grn.approved_by,
            'approved_by_name': grn.approved_by_user.full_name if grn.approved_by_user else None,
            'approved_at': grn.approved_at.isoformat() if grn.approved_at else None,
            'created_at': grn.created_at.isoformat() if grn.created_at else None,
            'items': [{
                'id': item.id,
                'po_item_id': item.po_item_id,
                'product_id': item.product_id,
                'material_id': item.material_id,
                'item_name': (
                    item.item_name or
                    (item.po_item.description if item.po_item and item.po_item.description else None) or
                    (item.product.name if item.product else None) or
                    (item.material.name if item.material else None) or f'Item #{item.id}'
                ),
                'master_name': (item.product.name if item.product else (item.material.name if item.material else None)),
                'quantity_ordered': float(item.quantity_ordered),
                'quantity_received': float(item.quantity_received),
                'quantity_accepted': float(item.quantity_accepted or 0),
                'quantity_rejected': float(item.quantity_rejected or 0),
                'uom': item.uom,
                'display_qty': _display_qty(item)[0], 'display_uom': _display_qty(item)[1], 'display_factor': _display_qty(item)[2],
                'entered_qty': float(item.entered_qty) if item.entered_qty is not None else None,
                'entered_uom': item.entered_uom,
                # Supplier batch, as typed at receipt; the internal one comes from QC.
                'batch_number': batch_internal.batch_tampil(item),
                'batch_internal': item.batch_number if item.status_batch == batch_internal.TERISI else None,
                'status_batch': item.status_batch,
                'lot_number': item.lot_number,
                'production_date': item.production_date.isoformat() if item.production_date else None,
                'expiry_date': item.expiry_date.isoformat() if item.expiry_date else None,
                'location_id': item.location_id,
                # Nama gudangnya ikut: detail GRN harus bisa menjawab "barangnya
                # ditaruh di mana" tanpa membuka form ubah.
                'location_code': item.location.location_code if item.location else None,
                'zone_id': (item.location.zone_id if item.location else None),
                'zone_name': (item.location.zone.name if item.location and item.location.zone else None),
                'notes': item.notes,
                # Status cukai hanya ditampilkan untuk barang yang memang diawasi
                # Bea Cukai - selebihnya kolomnya cuma bikin ramai.
                'cukai_diawasi': bool(item.material and item.material.code == diawasi),
                'cukai_status': item.cukai_status,
                'cukai_dokumen': item.cukai_dokumen,
                'cukai_tarif': float(item.cukai_tarif) if item.cukai_tarif is not None else None,
            } for item in grn.items],
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


def _kode_barang_diawasi():
    """Kode bahan yang kartunya dibaca Bea Cukai. Dipakai untuk memutuskan
    baris penerimaan mana yang perlu isian status cukai."""
    try:
        from routes.pengawasan_ethanol import _kode_barang
        return _kode_barang()
    except Exception:
        return None


def _resolve_grn_quarantine_location():
    """Cari lokasi karantina untuk barang reject GRN (Fase 4 audit fix,
    2026-09-30). Keputusan pemilik: pakai zona 'Gudang Reject' yang sudah
    ada (dibuat saat warehouse restructure, bukan zona baru khusus GRN),
    dicari lewat zone_type ('quarantine'/'reject'/'waste') ATAU nama zona yang
    mengandung 'reject'/'waste' (case-insensitive) supaya tidak bergantung pada
    satu ejaan nama pasti - gudangnya pernah berganti nama jadi "Gudang Waste".

    Raises ValueError kalau zona/lokasi belum ada - sengaja tidak
    auto-create WarehouseZone di sini (keputusan lokasi karantina adalah
    keputusan pemilik, bukan sesuatu yang harus ditebak/dibuat otomatis).
    """
    from models.warehouse import WarehouseZone, WarehouseLocation

    zone = WarehouseZone.query.filter(
        db.or_(
            WarehouseZone.zone_type.in_(('quarantine', 'reject', 'waste')),
            WarehouseZone.name.ilike('%reject%'),
            WarehouseZone.name.ilike('%waste%'),
        )
    ).first()
    if not zone:
        raise ValueError(
            "Zona karantina/reject/waste belum ada di sistem ini (dicari lewat "
            "zone_type quarantine/reject/waste atau nama mengandung 'reject'/'waste'). "
            "GRN reject tidak bisa diproses sampai zona ini dibuat."
        )

    location = WarehouseLocation.query.filter_by(zone_id=zone.id, is_active=True).first()
    if not location:
        raise ValueError(
            f"Zona karantina '{zone.name}' ditemukan tapi belum punya "
            "lokasi (WarehouseLocation) aktif di dalamnya."
        )
    return location


@purchasing_bp.route('/quarantine/<int:inventory_id>/destroy', methods=['POST'])
@jwt_required()
@require_permission('purchasing.create')
def destroy_quarantine_inventory(inventory_id):
    """Musnahkan barang di karantina (Fase 5 bagian B, fix_report_2.md,
    2026-10-01, disetujui pemilik via AskUserQuestion). Sebelumnya barang
    reject GRN yang masuk karantina (Fase 4 fix_report.md) tidak punya
    alur lanjutan sama sekali - endpoint ini melengkapi satu dari dua
    alur yang disetujui (yang lain: retur ke supplier, lihat
    create_purchase_return_from_quarantine()).

    Membuat WasteRecord (pola sama dengan
    routes/returns.py::_process_disposition() untuk retur penjualan: cari
    WasteCategory lewat kode/nama, buat kalau belum ada), mengurangi
    Inventory.quantity_on_hand di lokasi karantina, DAN memposting jurnal
    Dr Beban Kerugian Persediaan (slot akun_beban_id, akun beban generik
    yang sudah ada - BUKAN akun baru khusus "kerugian", supaya tidak
    butuh konfigurasi tambahan sebelum fitur ini bisa dipakai) /
    Cr Persediaan (akun_persediaan_id) sebesar cost barang - yang
    SEBELUMNYA tidak pernah ada sama sekali untuk WasteRecord manapun.

    Hanya berlaku untuk Inventory dengan stock_status 'quarantine',
    'reject', atau 'rejected' - inventory yang stoknya 'available'/
    'released' TIDAK BOLEH dimusnahkan lewat endpoint ini (barang itu
    belum tentu benar-benar rusak/ditolak).
    """
    try:
        from models import Inventory, WasteRecord
        from models.waste import WasteCategory
        from utils.inventory_helpers import record_inventory_transaction
        from utils.finance_helpers import post_pending_journal, resolve_account, is_period_locked
        from models.approval_workflow import PendingJournalEntry

        user_id = get_jwt_identity()
        data = request.get_json(silent=True) or {}

        inv = db.session.get(Inventory, inventory_id)
        if not inv:
            return jsonify({'error': 'Inventory tidak ditemukan'}), 404

        if inv.stock_status not in ('quarantine', 'reject', 'rejected'):
            return jsonify({
                'error': f"Inventory ini berstatus '{inv.stock_status}', hanya stok "
                         "quarantine/reject/rejected yang bisa dimusnahkan lewat endpoint ini."
            }), 400

        quantity = float(data.get('quantity', 0))
        if quantity <= 0:
            return jsonify({'error': 'quantity harus > 0'}), 400
        if quantity > float(inv.quantity_on_hand or 0):
            return jsonify({
                'error': f'quantity ({quantity}) melebihi stok karantina yang tersedia '
                         f'({float(inv.quantity_on_hand or 0)})'
            }), 400

        reason = data.get('reason')
        if not reason:
            return jsonify({'error': 'reason wajib diisi'}), 400

        today = get_local_now().date()
        if is_period_locked(today, transaction_type='inventory_destruction'):
            return jsonify({
                'error': f'Periode {today.strftime("%Y-%m")} sudah ditutup, tidak bisa '
                         'memposting pemusnahan persediaan.'
            }), 400

        category_name = data.get('waste_category') or 'GRN Reject - Dimusnahkan'
        category = WasteCategory.query.filter(
            db.or_(WasteCategory.code == category_name, WasteCategory.name == category_name)
        ).first()
        if not category:
            category = WasteCategory(
                code=category_name[:50], name=category_name, waste_type='general_waste',
            )
            db.session.add(category)
            db.session.flush()

        item_name = None
        cost = 0.0
        uom = 'PCS'
        if inv.material_id:
            material = db.session.get(Material, inv.material_id)
            item_name = material.name if material else None
            cost = float(material.cost_per_unit or 0) if material else 0.0
            uom = material.primary_uom if material else uom
        elif inv.product_id:
            product = db.session.get(Product, inv.product_id)
            item_name = product.name if product else None
            cost = float(product.cost or 0) if product else 0.0
            uom = product.primary_uom if product else uom

        waste_record = WasteRecord(
            record_number=generate_number('WR', WasteRecord, 'record_number'),
            category_id=category.id,
            waste_date=today,
            product_id=inv.product_id,
            material_id=inv.material_id,
            quantity=quantity,
            uom=uom,
            estimated_value=cost * quantity,
            reason=reason,
            recorded_by=user_id,
        )
        db.session.add(waste_record)

        inv.quantity_on_hand = float(inv.quantity_on_hand or 0) - quantity
        inv.quantity_available = max(0, float(inv.quantity_available or 0) - quantity)
        inv.updated_at = get_local_now()

        record_inventory_transaction(
            transaction_type='adjustment',
            direction='out',
            quantity=quantity,
            product_id=inv.product_id,
            material_id=inv.material_id,
            from_location_id=inv.location_id,
            reference_number=waste_record.record_number,
            reference_type='inventory_destruction',
            reference_id=waste_record.id,
            batch_number=inv.batch_number,
            notes=f"Pemusnahan stok karantina - {reason}",
            created_by=user_id,
        )

        cost_value = cost * quantity
        if cost_value > 0:
            beban_account_id = resolve_account('akun_beban_id', product_id=inv.product_id)
            persediaan_account_id = resolve_account('akun_persediaan_id', product_id=inv.product_id)

            pending = PendingJournalEntry(
                workflow_id=None,
                entry_date=today,
                description=f'Pemusnahan persediaan karantina - {waste_record.record_number}',
                reference=waste_record.record_number,
                lines=[
                    {'account_id': beban_account_id, 'debit': cost_value, 'credit': 0,
                     'description': f'Beban Kerugian Persediaan - {waste_record.record_number} ({reason})'},
                    {'account_id': persediaan_account_id, 'debit': 0, 'credit': cost_value,
                     'description': f'Pengurangan Persediaan - {waste_record.record_number}'},
                ],
                total_debit=cost_value,
                total_credit=cost_value,
                created_by=user_id,
            )
            db.session.add(pending)
            db.session.flush()
            post_pending_journal(
                pending.id, posted_by_user_id=user_id,
                reference_type='inventory_destruction', reference_id=waste_record.id,
            )

        db.session.commit()
        return jsonify({
            'message': f'{quantity} {uom} {item_name or ""} berhasil dimusnahkan',
            'waste_record_id': waste_record.id,
            'record_number': waste_record.record_number,
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


def _post_grn_delta_journal(grn, deltas, user_id):
    """Jurnal selisih penerimaan: deltas = [(product_id, nilai)], nilai positif = tambah persediaan. Satu jurnal, GR/IR sebagai lawan."""
    from models.finance import GlobalAccountDefault
    from models.approval_workflow import PendingJournalEntry
    from utils.finance_helpers import resolve_account, post_pending_journal
    lines, debit, credit = [], 0.0, 0.0
    for product_id, amount in deltas:
        amount = round(amount, 2)
        if abs(amount) < 0.005:
            continue
        try:
            acc = resolve_account('akun_persediaan_id', product_id=product_id, category_id=None)
        except ValueError:
            continue
        if amount > 0:
            lines.append({'account_id': acc, 'debit': amount, 'credit': 0, 'description': f'Selisih penerimaan GRN {grn.grn_number} (inspeksi)'})
            debit += amount
        else:
            lines.append({'account_id': acc, 'debit': 0, 'credit': -amount, 'description': f'Selisih penerimaan GRN {grn.grn_number} (inspeksi)'})
            credit += -amount
    if not lines:
        return
    gr_ir = GlobalAccountDefault.query.filter_by(transaction_key='gr_ir_clearing').first()
    if not gr_ir:
        return
    net = round(debit - credit, 2)
    if net > 0:
        lines.append({'account_id': gr_ir.account_id, 'debit': 0, 'credit': net, 'description': f'GR/IR Clearing - selisih GRN {grn.grn_number}'})
        credit += net
    elif net < 0:
        lines.append({'account_id': gr_ir.account_id, 'debit': -net, 'credit': 0, 'description': f'GR/IR Clearing - selisih GRN {grn.grn_number}'})
        debit += -net
    pending = PendingJournalEntry(workflow_id=None, entry_date=get_local_now().date(), description=f'Selisih Penerimaan Barang (GRN) {grn.grn_number}',
                                  reference=grn.grn_number, lines=lines, total_debit=round(debit, 2), total_credit=round(credit, 2), created_by=user_id)
    db.session.add(pending)
    db.session.flush()
    post_pending_journal(pending.id, posted_by_user_id=user_id, reference_type='goods_receipt', reference_id=grn.id)


@purchasing_bp.route('/grn/<int:grn_id>/inspect', methods=['POST'])
@jwt_required()
@require_permission('purchasing.create')
def inspect_grn(grn_id):
    """QC Inspection: record accepted/rejected qty per item and adjust inventory"""
    try:
        user_id = int(get_jwt_identity())
        grn = db.session.get(GoodsReceivedNote, grn_id)
        if not grn:
            return jsonify({'error': 'GRN not found'}), 404
        if grn.status == 'approved':
            return jsonify({'error': 'GRN sudah final, tidak bisa diubah'}), 400

        data = request.get_json()
        items_data = data.get('items', [])
        overall_notes = data.get('notes', '')

        from models import Inventory
        from utils.inventory_helpers import record_inventory_transaction

        total_accepted = 0
        total_rejected = 0

        gl_deltas = []
        for item_data in items_data:
            item = GRNItem.query.filter_by(id=item_data['id'], grn_id=grn_id).first()
            if not item:
                continue

            new_accepted = float(item_data.get('quantity_accepted', float(item.quantity_received)))
            new_rejected = float(item_data.get('quantity_rejected', 0))
            rejection_reason = item_data.get('rejection_reason', '')

            new_accepted = max(0.0, new_accepted)
            new_rejected = max(0.0, new_rejected)
            # Penerimaan melebihi jumlah tercatat (over-delivery): barang tetap diterima, jumlah diterima ikut naik.
            # Bukan penolakan, jadi jumlah ditolak tidak boleh negatif.
            qty_received = float(item.quantity_received)
            if new_accepted + new_rejected > qty_received:
                qty_received = new_accepted + new_rejected
                item.quantity_received = qty_received

            old_accepted = float(item.quantity_accepted or 0)
            old_rejected = float(item.quantity_rejected or 0)
            delta = new_accepted - old_accepted  # positive = more accepted, negative = reversed
            reject_delta = new_rejected - old_rejected  # positive = more rejected, negative = reversed

            item.quantity_accepted = new_accepted
            item.quantity_rejected = new_rejected
            # Bagian yang hanya BERPINDAH antara lokasi terima dan karantina (diterima
            # berkurang karena ditolak, atau sebaliknya saat karantina dilepas). Ini
            # bukan barang masuk atau keluar, jadi dicatat sebagai transfer supaya tidak
            # muncul sebagai mutasi keluar di laporan persediaan (keluhan Finance
            # 2026-11-17: qty yang ditolak ikut terhitung keluar).
            pindah = min(abs(delta), abs(reject_delta)) if delta * reject_delta < 0 else 0.0
            if rejection_reason:
                item.notes = f"[QC] {rejection_reason}" + (f"\n{item.notes}" if item.notes else "")

            # Adjust inventory if item has location and delta != 0
            if delta != 0 and item.location_id and (item.product_id or item.material_id):
                inv_query = Inventory.query.filter_by(location_id=item.location_id)
                if item.product_id:
                    inv_query = inv_query.filter_by(product_id=item.product_id)
                else:
                    inv_query = inv_query.filter_by(material_id=item.material_id)
                if item.batch_number:
                    inv_query = inv_query.filter_by(batch_number=item.batch_number)
                inventory = inv_query.first()
                if inventory:
                    inventory.quantity_available = max(0, float(inventory.quantity_available) + delta)
                    inventory.quantity_on_hand = max(0, float(inventory.quantity_on_hand) + delta)
                    inventory.updated_at = get_local_now()
                    mv_direction = 'in' if delta > 0 else 'out'
                    movement = record_inventory_transaction(
                        transaction_type=('transfer_in' if mv_direction == 'in' else 'transfer_out') if pindah >= abs(delta) - 0.0001 else 'adjustment',
                        direction=mv_direction,
                        quantity=abs(delta),
                        product_id=item.product_id,
                        material_id=item.material_id,
                        to_location_id=item.location_id if mv_direction == 'in' else None,
                        from_location_id=item.location_id if mv_direction == 'out' else None,
                        reference_number=grn.grn_number,
                        reference_type='grn_inspection',
                        reference_id=grn.id,
                        batch_number=item.batch_number,
                        notes=f"QC Inspection adjustment for GRN {grn.grn_number}",
                        created_by=user_id
                    )

            # Selisih jumlah diterima setelah GRN diposting (mis. over-delivery saat inspeksi) harus ikut ke GL:
            # Dr/Cr Persediaan lawan GR/IR, dinilai pada harga PO, sama seperti saat GRN dibuat.
            if delta != 0 and item.location_id and (item.product_id or item.material_id):
                _poi = db.session.get(PurchaseOrderItem, item.po_item_id) if item.po_item_id else None
                _po = db.session.get(PurchaseOrder, grn.po_id) if grn.po_id else None
                if _poi and _poi.unit_price:
                    gl_deltas.append((item.product_id, delta * float(_poi.unit_price) * (float(_po.exchange_rate or 1) if _po else 1.0)))

            # Fase 4 audit fix (2026-09-30): barang yang ditolak (quantity_rejected)
            # sebelumnya hanya angka di GRNItem, tidak pernah masuk Inventory -
            # stok fisik yang ditolak "hilang" dari sistem, tidak terlacak sama
            # sekali. Sekarang dicatat sebagai baris Inventory di lokasi
            # karantina (stock_status quarantine/reject/rejected), batch yang
            # sama, supaya tidak ikut FIFO picking (FIFO hanya mengambil
            # stock_status available/released) dan tetap kelihatan di stok
            # fisik. Idempoten lewat reject_delta (pola sama seperti delta
            # accepted di atas) - inspeksi ulang tidak menggandakan stok.
            if reject_delta != 0 and (item.product_id or item.material_id):
                quarantine_location = _resolve_grn_quarantine_location()
                q_query = Inventory.query.filter_by(location_id=quarantine_location.id)
                if item.product_id:
                    q_query = q_query.filter_by(product_id=item.product_id)
                    reject_status = 'reject'
                else:
                    q_query = q_query.filter_by(material_id=item.material_id)
                    reject_status = 'rejected'
                q_query = q_query.filter_by(batch_number=item.batch_number)
                quarantine_inventory = q_query.first()

                if quarantine_inventory:
                    quarantine_inventory.quantity_on_hand = max(0, float(quarantine_inventory.quantity_on_hand) + reject_delta)
                    quarantine_inventory.quantity_available = max(0, float(quarantine_inventory.quantity_available) + reject_delta)
                    quarantine_inventory.updated_at = get_local_now()
                else:
                    quarantine_inventory = Inventory(
                        product_id=item.product_id,
                        material_id=item.material_id,
                        location_id=quarantine_location.id,
                        quantity_on_hand=max(0, reject_delta),
                        quantity_available=max(0, reject_delta),
                        batch_number=item.batch_number,
                        stock_status=reject_status,
                        grn_id=grn.id,
                    )
                    db.session.add(quarantine_inventory)

                record_inventory_transaction(
                    transaction_type=('transfer_in' if reject_delta > 0 else 'transfer_out') if pindah >= abs(reject_delta) - 0.0001 else 'adjustment',
                    direction='in' if reject_delta > 0 else 'out',
                    quantity=abs(reject_delta),
                    product_id=item.product_id,
                    material_id=item.material_id,
                    to_location_id=quarantine_location.id if reject_delta > 0 else None,
                    from_location_id=quarantine_location.id if reject_delta < 0 else None,
                    reference_number=grn.grn_number,
                    reference_type='grn_inspection_reject',
                    reference_id=grn.id,
                    batch_number=item.batch_number,
                    notes=f"GRN {grn.grn_number} - barang ditolak QC masuk karantina",
                    created_by=user_id
                )

            total_accepted += new_accepted
            total_rejected += new_rejected

        # Update GRN header
        grn.inspected_by = user_id
        grn.status = 'inspected'
        if overall_notes:
            grn.notes = (grn.notes or '') + f'\n[QC] {overall_notes}'

        if total_rejected == 0:
            grn.quality_status = 'passed'
        elif total_accepted == 0:
            grn.quality_status = 'failed'
        else:
            grn.quality_status = 'partial'

        db.session.flush()
        _post_grn_delta_journal(grn, gl_deltas, user_id)
        if grn.po_id:
            _sync_po_received(grn.po_id)
        db.session.commit()
        return jsonify({
            'message': f'Inspeksi selesai — diterima: {total_accepted}, ditolak: {total_rejected}',
            'quality_status': grn.quality_status,
            'grn_id': grn.id,
        }), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/grn/<int:grn_id>/approve', methods=['POST'])
@jwt_required()
@require_permission('purchasing.approve')
def approve_grn(grn_id):
    """Final approval of GRN after inspection"""
    try:
        user_id = int(get_jwt_identity())
        grn = db.session.get(GoodsReceivedNote, grn_id)
        if not grn:
            return jsonify({'error': 'GRN not found'}), 404
        if grn.status == 'approved':
            return jsonify({'error': 'GRN sudah di-approve sebelumnya'}), 400

        grn.status = 'approved'
        grn.approved_by = user_id
        grn.approved_at = get_local_now()

        # Stok lahir berstatus karantina karena SEMUA barang di master bertanda
        # erp_approval - jadi tanpa ini, barang yang sudah diperiksa dan disetujui
        # di penerimaan tetap terkunci dan tidak bisa dipakai siapa pun.
        # Pemeriksaan GRN memang pemeriksaan masuknya; yang ditolak sudah pindah
        # ke gudang karantina/waste dengan status tersendiri, jadi tidak ikut lepas.
        dilepas = 0
        if grn.quality_status != 'failed':
            from models.warehouse import Inventory
            for inv in Inventory.query.filter_by(grn_id=grn.id, stock_status='quarantine').all():
                if batch_internal.menunggu(inv.batch_number):
                    continue
                inv.stock_status = 'released' if inv.product_id else 'available'
                inv.updated_at = get_local_now()
                dilepas += 1

        db.session.commit()
        return jsonify({'message': 'GRN disetujui', 'grn_id': grn.id,
                        'stok_dilepas_dari_karantina': dilepas}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


class _RebatchError(Exception):
    pass


def _pindahkan_stok_penerimaan(grn, grn_item, lokasi_baru_id, user_id):
    """Pindahkan stok hasil penerimaan ini dari gudang lama ke gudang baru.

    Dipakai saat gudang diubah lewat form Ubah GRN. Barangnya memang sudah ada di
    rak lama, jadi mengganti isi kolom saja akan membuat catatan dan kenyataan
    berbeda - stoknya ikut dipindah dan perpindahannya dicatat sebagai mutasi
    transfer, sama seperti Transfer Stok biasa.

    Menolak kalau stok di gudang lama sudah terpakai: yang sudah keluar tidak bisa
    ikut pindah, dan diam-diam memindahkan sisanya akan menyembunyikan selisih.
    """
    from models.warehouse import Inventory
    from utils.inventory_helpers import record_inventory_transaction

    lokasi_lama_id = grn_item.location_id
    qty = float(grn_item.quantity_accepted or 0)
    if not lokasi_lama_id or lokasi_lama_id == lokasi_baru_id or qty <= 0:
        grn_item.location_id = lokasi_baru_id
        return 0.0

    def _cari(lok_id):
        q = Inventory.query.filter_by(location_id=lok_id)
        q = q.filter_by(product_id=grn_item.product_id) if grn_item.product_id else q.filter_by(material_id=grn_item.material_id)
        if grn_item.batch_number:
            q = q.filter_by(batch_number=grn_item.batch_number)
        return q.first()

    asal = _cari(lokasi_lama_id)
    if not asal:
        grn_item.location_id = lokasi_baru_id
        return 0.0
    tersedia = float(asal.quantity_on_hand or 0)
    if tersedia + 0.0001 < qty:
        nama = grn_item.item_name or (grn_item.material.name if grn_item.material else None) or (grn_item.product.name if grn_item.product else 'barang')
        raise _RebatchError(
            f'Stok "{nama}" di gudang lama tinggal {tersedia:,.3f} dari {qty:,.3f} yang diterima, '
            'jadi tidak bisa dipindahkan utuh. Sebagian sudah dipakai - pakai Transfer Stok untuk sisanya.')

    asal.quantity_on_hand = tersedia - qty
    asal.quantity_available = max(0.0, float(asal.quantity_available or 0) - qty)
    asal.updated_at = get_local_now()

    tujuan = _cari(lokasi_baru_id)
    if tujuan:
        tujuan.quantity_on_hand = float(tujuan.quantity_on_hand or 0) + qty
        tujuan.quantity_available = float(tujuan.quantity_available or 0) + qty
        tujuan.updated_at = get_local_now()
    else:
        tujuan = Inventory(
            product_id=grn_item.product_id, material_id=grn_item.material_id,
            location_id=lokasi_baru_id, quantity_on_hand=qty, quantity_available=qty,
            batch_number=grn_item.batch_number, lot_number=grn_item.lot_number,
            expiry_date=asal.expiry_date, production_date=asal.production_date,
            stock_status=asal.stock_status, grn_id=grn.id, is_active=True,
        )
        db.session.add(tujuan)
    db.session.flush()

    for arah, dari, ke in (('out', lokasi_lama_id, None), ('in', None, lokasi_baru_id)):
        record_inventory_transaction(
            transaction_type='transfer_out' if arah == 'out' else 'transfer_in',
            direction=arah, quantity=qty,
            product_id=grn_item.product_id, material_id=grn_item.material_id,
            from_location_id=dari, to_location_id=ke,
            reference_number=grn.grn_number, reference_type='grn_location_change',
            reference_id=grn.id, batch_number=grn_item.batch_number,
            notes=f'Gudang penerimaan {grn.grn_number} diubah',
            created_by=user_id,
        )

    grn_item.location_id = lokasi_baru_id
    return qty


def _apply_rebatch(grn, spec):
    """Atur ulang pembagian batch satu barang pada GRN (ganti nomor, ubah jumlah per batch, tambah/hapus batch) tanpa mengubah
    total diterima. Stok dipindah antar baris batch di lokasi yang sama; ditolak kalau stok batch lama sudah terpakai.
    spec = {'ids': [id item lama...], 'items': [{'id': id|None, 'batch_number': str, 'quantity': n}, ...]}"""
    from models.warehouse import Inventory
    by_id = {i.id: i for i in grn.items}
    old = [by_id.get(x) for x in spec.get('ids') or []]
    if not old or any(o is None for o in old):
        raise _RebatchError('Baris barang yang diatur ulang tidak ditemukan pada GRN ini')
    key = {(o.po_item_id, o.material_id, o.product_id, o.location_id) for o in old}
    if len(key) != 1:
        raise _RebatchError('Batch hanya bisa diatur ulang untuk satu barang dan satu lokasi')
    if any(float(o.quantity_rejected or 0) > 0.0005 for o in old):
        raise _RebatchError('Barang ini punya jumlah ditolak; atur batch tidak tersedia')
    new = spec.get('items') or []
    total_old = sum(float(o.quantity_accepted or 0) for o in old)
    total_new = sum(float(n.get('quantity') or 0) for n in new)
    if abs(total_old - total_new) > 0.005:
        raise _RebatchError(f'Jumlah per batch ({total_new:,.3f}) harus sama dengan total diterima ({total_old:,.3f})')
    names = [str(n.get('batch_number') or '').strip() for n in new if float(n.get('quantity') or 0) > 0]
    if len(set(names)) != len(names):
        raise _RebatchError('Ada nomor batch yang sama dua kali')
    if any(len(n) > 100 for n in names):
        raise _RebatchError('Satu nomor batch maksimal 100 karakter')
    first = old[0]
    stocked = bool(first.location_id and (first.material_id or first.product_id))

    baru = bool(first.status_batch)   # lines under the internal batch rule: the typed number is the supplier's

    def inv_row(batch, create=False, like=None):
        q = Inventory.query.filter_by(location_id=first.location_id, batch_number=(batch or None))
        q = q.filter_by(product_id=first.product_id) if first.product_id else q.filter_by(material_id=first.material_id)
        row = q.first()
        if not row and create:
            row = Inventory(product_id=first.product_id, material_id=first.material_id, location_id=first.location_id, batch_number=batch or None,
                            quantity_on_hand=0, quantity_available=0, grn_id=grn.id,
                            stock_status='quarantine' if batch_internal.menunggu(batch) else (like.stock_status if like else 'available'))
            db.session.add(row)
        return row

    like = None
    if stocked:
        for o in old:
            row = inv_row(o.batch_number)
            q = float(o.quantity_accepted or 0)
            if q <= 0:
                continue
            if not row or float(row.quantity_on_hand or 0) < q - 0.005 or float(row.quantity_available or 0) < q - 0.005:
                raise _RebatchError(f'Stok batch {batch_internal.batch_tampil(o) or "(kosong)"} sudah terpakai atau dipindah, jadi pembagian batch tidak bisa diubah')
            like = like or row
            row.quantity_on_hand = float(row.quantity_on_hand) - q
            row.quantity_available = float(row.quantity_available) - q
    kept = set()
    for n in new:
        qty = float(n.get('quantity') or 0)
        if qty <= 0:
            continue
        batch = str(n.get('batch_number') or '').strip() or None
        it = by_id.get(n.get('id')) if n.get('id') else None
        if it is None or it not in old:
            it = GRNItem(grn_id=grn.id, po_item_id=first.po_item_id, product_id=first.product_id, material_id=first.material_id,
                         quantity_ordered=first.quantity_ordered, uom=first.uom, location_id=first.location_id, lot_number=first.lot_number,
                         production_date=first.production_date, expiry_date=first.expiry_date, notes=first.notes, item_name=first.item_name,
                         quantity_rejected=0)
            db.session.add(it)
            if baru:
                it.batch_number = None
        if baru:
            it.batch_pemasok = batch
            if not it.batch_number:
                it.quantity_received = it.quantity_accepted = qty
                batch_internal.tahan(it, batch)
            batch = it.batch_number
        else:
            it.batch_number = batch
        it.quantity_received = qty
        it.quantity_accepted = qty
        it.entered_qty = None
        it.entered_uom = None
        kept.add(id(it))
        if stocked:
            row = inv_row(batch, create=True, like=like)
            row.quantity_on_hand = float(row.quantity_on_hand or 0) + qty
            row.quantity_available = float(row.quantity_available or 0) + qty
            if baru:
                row.supplier_batch = it.batch_pemasok
    for o in old:
        if id(o) not in kept:
            db.session.delete(o)
    db.session.flush()


def _punya_izin(nama):
    """Apakah pengguna sekarang punya satu izin tertentu. Super admin selalu punya."""
    from utils.auth_decorators import _get_user_permissions
    user = db.session.get(User, get_jwt_identity())
    if not user:
        return False
    return bool(getattr(user, 'is_super_admin', False)) or nama in _get_user_permissions(user)


@purchasing_bp.route('/grn/<int:grn_id>', methods=['DELETE'])
@jwt_required()
@require_permission('purchasing.create')
def delete_grn(grn_id):
    """Hapus penerimaan yang salah catat, beserta jejak yang dibuatnya.

    Sampai 2026-11-24 tidak ada jalan sama sekali untuk membatalkan penerimaan
    yang salah - gudang hanya bisa membiarkannya menggantung di daftar, dan
    jumlah di PO ikut salah selamanya.

    Yang dihapus bukan cuma barisnya: stok yang lahir dari penerimaan ini ditarik
    kembali, mutasi stoknya dibuang, dan kalau sudah menyentuh buku besar,
    jurnalnya DIBALIK (bukan dihapus - jurnal yang sudah terposting tidak boleh
    hilang tanpa jejak). Jumlah diterima di PO dihitung ulang sesudahnya.

    Ditolak kalau jejaknya sudah dipakai orang lain: sudah difakturkan, atau
    stoknya sudah terpakai sebagian. Dua hal itu harus dibereskan lewat retur
    pembelian atau penyesuaian stok, bukan dengan menghapus riwayatnya.
    """
    from models.warehouse import Inventory
    from models.wms_advanced import InventoryTransaction

    grn = db.session.get(GoodsReceivedNote, grn_id)
    if not grn:
        return jsonify({'error': 'Penerimaan tidak ditemukan'}), 404

    faktur = Invoice.query.filter_by(grn_id=grn.id).first()
    if faktur:
        return jsonify({'error': f'Penerimaan ini sudah difakturkan ({faktur.invoice_number}). '
                                 'Batalkan atau ubah fakturnya dulu.'}), 409

    # Penerimaan yang sudah disetujui hanya boleh dihapus oleh yang berhak
    # menyetujui - stoknya sudah lepas karantina dan sudah boleh dipakai siapa pun.
    if grn.status == 'approved' and not _punya_izin('purchasing.approve'):
        return jsonify({'error': 'Penerimaan yang sudah disetujui hanya bisa dihapus oleh '
                                 'yang berhak menyetujui penerimaan.'}), 403

    masuk = InventoryTransaction.query.filter(
        InventoryTransaction.reference_number == grn.grn_number,
        InventoryTransaction.direction == 'in').all()
    keluar = InventoryTransaction.query.filter(
        InventoryTransaction.reference_number == grn.grn_number,
        InventoryTransaction.direction == 'out').all()

    tarik = []
    for t in masuk:
        q = Inventory.query.filter(Inventory.location_id == t.to_location_id)
        q = q.filter(Inventory.product_id == t.product_id) if t.product_id else q.filter(Inventory.material_id == t.material_id)
        q = q.filter(Inventory.batch_number == t.batch_number) if t.batch_number else q.filter(Inventory.batch_number.is_(None))
        baris = q.first()
        jumlah = float(t.quantity or 0)
        if jumlah <= 0:
            continue
        if not baris or float(baris.quantity_on_hand or 0) + 1e-6 < jumlah:
            nama = (baris.product.name if baris and baris.product else
                    (baris.material.name if baris and baris.material else 'barang'))
            return jsonify({'error': f'Stok dari penerimaan ini sudah terpakai sebagian ({nama}), '
                                     'jadi penerimaannya tidak bisa dihapus. Pakai Retur Pembelian '
                                     'atau Penyesuaian Stok.'}), 409
        tarik.append((baris, jumlah))

    try:
        for baris, jumlah in tarik:
            baris.quantity_on_hand = float(baris.quantity_on_hand or 0) - jumlah
            baris.quantity_available = max(0.0, float(baris.quantity_available or 0) - jumlah)
            baris.updated_at = get_local_now()
            if float(baris.quantity_on_hand) <= 1e-6 and float(baris.quantity_reserved or 0) <= 1e-6:
                db.session.delete(baris)

        for t in masuk + keluar:
            db.session.delete(t)

        # Baris stok menyimpan penunjuk ke penerimaan yang melahirkannya
        # (inventory.grn_id). Kalau barisnya masih bersisa - karena batch yang
        # sama juga diterima lewat penerimaan lain - penunjuk itu menahan
        # penghapusan: "violates foreign key constraint inventory_grn_id_fkey"
        # (kejadian waktu menghapus BPB-26/11/014 yang batchnya kembar dengan
        # BPB-26/11/014-1). Penunjuknya dilepas; stoknya sendiri sudah dikurangi
        # di atas sebanyak yang memang datang dari penerimaan ini.
        Inventory.query.filter(Inventory.grn_id == grn.id).update({'grn_id': None},
                                                                  synchronize_session=False)

        _balik_jurnal_penerimaan(grn, int(get_jwt_identity()))

        po_id = grn.po_id
        nomor = grn.grn_number
        for item in list(grn.items):
            db.session.delete(item)
        db.session.delete(grn)
        db.session.flush()
        if po_id:
            _sync_po_received(po_id)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception('Gagal menghapus GRN')
        return jsonify({'error': f'Gagal menghapus penerimaan: {e}'}), 500

    return jsonify({'message': f'Penerimaan {nomor} dihapus',
                    'stok_ditarik': len(tarik), 'mutasi_dihapus': len(masuk) + len(keluar)}), 200


def _balik_jurnal_penerimaan(grn, user_id):
    """Balik jurnal GR/IR penerimaan ini, kalau ada.

    Jurnal yang sudah terposting tidak dihapus - dibalik, supaya penerimaan dan
    pembatalannya dua-duanya terbaca di buku besar.
    """
    from models.approval_workflow import PendingJournalEntry
    from models.finance import AccountingEntry
    from utils.finance_helpers import is_period_locked, post_pending_journal

    baris = AccountingEntry.query.filter(
        AccountingEntry.reference_type == 'goods_receipt',
        AccountingEntry.reference_number == grn.grn_number,
        AccountingEntry.status == 'posted').all()
    if not baris:
        return None

    tanggal = get_local_today()
    if is_period_locked(tanggal, transaction_type='journal_entry'):
        raise ValueError(f'Periode {tanggal:%Y-%m} sudah ditutup, pembatalan tidak bisa dijurnal')

    catatan = f'Pembatalan penerimaan {grn.grn_number}'
    lines, total = [], 0.0
    for e in baris:
        debit = float(e.credit_amount or 0)
        kredit = float(e.debit_amount or 0)
        if debit == 0 and kredit == 0:
            continue
        lines.append({'account_id': e.account_id, 'debit': debit, 'credit': kredit,
                      'description': catatan})
        total += debit
    if not lines:
        return None

    pending = PendingJournalEntry(
        workflow_id=None, entry_date=tanggal, description=catatan[:255],
        reference=grn.grn_number, lines=lines, total_debit=total, total_credit=total,
        created_by=user_id)
    db.session.add(pending)
    db.session.flush()
    return post_pending_journal(pending.id, posted_by_user_id=user_id,
                                reference_type='goods_receipt_reversal', reference_id=grn.id)


def _tambah_item_saat_koreksi(grn, item_data, user_id):
    """Menambah satu barang ke penerimaan yang sudah tersimpan.

    Sampai 2026-11-26 layar koreksi penerimaan tidak punya jalan menambah
    barang: kalau ada satu item yang terlewat, gudang harus membuat penerimaan
    KEDUA untuk isi yang sama (kejadian BPB-26/11/014 vs 014-1, dan menurut
    gudang ada 8 nota lain yang mandek karena ini). Jadi jalurnya dibuka di
    sini, lengkap dengan jejak yang sama seperti penerimaan baru: stok
    bertambah, mutasi tercatat, dan GR/IR dijurnal.

    Mengembalikan (grn_item, baris_jurnal, nilai) - jurnalnya dikumpulkan
    pemanggil supaya beberapa item tambahan jadi satu jurnal, bukan satu
    jurnal per baris.
    """
    from models import Inventory
    from models.finance import GlobalAccountDefault  # noqa: F401  (dipakai pemanggil)
    from utils.expiry_helper import isi_kedaluwarsa_stok
    from utils.finance_helpers import is_non_inventory_material, resolve_account
    from utils.inventory_helpers import record_inventory_transaction

    product_id = item_data.get('product_id')
    material_id = item_data.get('material_id')
    if not product_id and not material_id:
        raise ValueError('Barang tambahan harus menunjuk produk atau bahan dari master barang')

    jumlah = float(item_data.get('quantity_received') or 0)
    if jumlah <= 0:
        raise ValueError('Jumlah diterima barang tambahan harus lebih dari nol')
    diterima_baik = float(item_data.get('quantity_accepted') or jumlah)

    jasa = bool(material_id) and is_non_inventory_material(material_id)
    location_id = None if jasa else item_data.get('location_id')
    if not jasa and not location_id:
        raise ValueError('Lokasi gudang wajib diisi untuk barang tambahan')

    barang = db.session.get(Material, material_id) if material_id else db.session.get(Product, product_id)
    batch_number = (item_data.get('batch_number') or None)

    grn_item = GRNItem(
        grn_id=grn.id,
        po_item_id=item_data.get('po_item_id'),
        product_id=product_id,
        material_id=material_id,
        quantity_ordered=item_data.get('quantity_ordered') or jumlah,
        quantity_received=jumlah,
        quantity_accepted=diterima_baik,
        uom=item_data.get('uom') or getattr(barang, 'primary_uom', None) or 'PCS',
        item_name=((item_data.get('item_name') or '').strip()[:255] or None),
        entered_qty=item_data.get('entered_qty'),
        entered_uom=((item_data.get('entered_uom') or '').strip()[:20] or None),
        batch_number=batch_number,
        lot_number=(item_data.get('lot_number') or None),
        production_date=datetime.strptime(item_data['production_date'][:10], '%Y-%m-%d').date() if item_data.get('production_date') else None,
        expiry_date=datetime.strptime(item_data['expiry_date'][:10], '%Y-%m-%d').date() if item_data.get('expiry_date') else None,
        notes=(item_data.get('notes') or None),
        location_id=location_id,
    )
    db.session.add(grn_item)

    if jasa or not location_id:
        return grn_item, [], 0.0

    if batch_internal.wajib(grn_item):
        batch_number = batch_internal.tahan(grn_item, batch_number)
        stok = Inventory(product_id=product_id, material_id=material_id, location_id=location_id,
                         quantity_on_hand=0, quantity_available=0, batch_number=batch_number,
                         supplier_batch=grn_item.batch_pemasok, stock_status='quarantine', grn_id=grn.id)
        db.session.add(stok)
    else:
        from utils.inventory_helpers import resolve_initial_stock_status
        q = Inventory.query.filter_by(location_id=location_id, batch_number=batch_number)
        q = q.filter_by(product_id=product_id) if product_id else q.filter_by(material_id=material_id)
        stok = q.first()
        if not stok:
            stok = Inventory(product_id=product_id, material_id=material_id, location_id=location_id,
                             quantity_on_hand=0, quantity_available=0, batch_number=batch_number, grn_id=grn.id,
                             stock_status='available' if grn_tanpa_persetujuan() else resolve_initial_stock_status(
                                 'available', product=barang if product_id else None,
                                 material=barang if material_id else None))
            db.session.add(stok)
    stok.quantity_on_hand = float(stok.quantity_on_hand or 0) + diterima_baik
    stok.quantity_available = float(stok.quantity_available or 0) + diterima_baik
    stok.updated_at = get_local_now()
    isi_kedaluwarsa_stok(stok, explicit=grn_item.expiry_date,
                         base_date=grn_item.production_date or grn.receipt_date,
                         product=barang if product_id else None,
                         material=barang if material_id else None)
    db.session.flush()

    po_item = db.session.get(PurchaseOrderItem, item_data['po_item_id']) if item_data.get('po_item_id') else None
    harga = None
    if po_item and po_item.unit_price:
        harga = float(po_item.unit_price)
    else:
        _c = item_data.get('unit_price') or (getattr(barang, 'cost_per_unit', None) if material_id
                                             else getattr(barang, 'cost', None))
        harga = float(_c) if _c else None

    record_inventory_transaction(
        transaction_type='stock_in', direction='in', quantity=diterima_baik,
        product_id=product_id, material_id=material_id, to_location_id=location_id,
        reference_number=grn.grn_number, reference_type='purchase_order', reference_id=grn.id,
        batch_number=batch_number, unit_cost=harga,
        total_cost=(harga * diterima_baik) if harga else None,
        notes=f'Barang tambahan pada koreksi GRN {grn.grn_number}', created_by=user_id)

    nilai = diterima_baik * (harga or 0)
    if nilai <= 0:
        return grn_item, [], 0.0
    try:
        akun = resolve_account('akun_persediaan_id', product_id=product_id, category_id=None)
    except ValueError:
        # Akun persediaan belum disetel: stok tetap bertambah, GR/IR dilewati -
        # pola jatuh-ke-belakang yang sama dengan penerimaan baru.
        return grn_item, [], 0.0
    return grn_item, [{
        'account_id': akun, 'debit': nilai, 'credit': 0,
        'description': f'Barang tambahan GRN {grn.grn_number} - {grn_item.batch_pemasok or ""}',
    }], nilai


def _jurnal_item_tambahan(grn, baris, nilai, user_id):
    """Satu jurnal GR/IR untuk seluruh barang yang ditambahkan dalam koreksi ini."""
    from models.approval_workflow import PendingJournalEntry
    from models.finance import GlobalAccountDefault
    from utils.finance_helpers import post_pending_journal

    if not baris or nilai <= 0:
        return
    gr_ir = GlobalAccountDefault.query.filter_by(transaction_key='gr_ir_clearing').first()
    if not gr_ir:
        return
    baris = baris + [{'account_id': gr_ir.account_id, 'debit': 0, 'credit': nilai,
                      'description': f'GR/IR Clearing - tambahan GRN {grn.grn_number}'}]
    pending = PendingJournalEntry(
        workflow_id=None, entry_date=get_local_today(), reference=grn.grn_number,
        description=f'Barang tambahan pada penerimaan {grn.grn_number}',
        lines=baris, total_debit=nilai, total_credit=nilai, created_by=user_id)
    db.session.add(pending)
    db.session.flush()
    post_pending_journal(pending.id, posted_by_user_id=user_id,
                         reference_type='goods_receipt', reference_id=grn.id)


@purchasing_bp.route('/grn/<int:grn_id>', methods=['PUT'])
@jwt_required()
@require_permission('purchasing.edit')
def update_grn(grn_id):
    """Update a GRN. Mirrors Accurate Online's Penerimaan Barang rule: once a
    Purchase Invoice has been created from a receipt, Accurate keeps the two
    documents' cost values consistent and rejects re-costing a receipt that
    has already been invoiced (help.accurate.id, faktur-pembelian /
    penerimaan-barang docs). We enforce the same rule here: a GRN can no
    longer be edited once a purchase Invoice referencing its PO exists, or
    once the GRN itself has been through final QC approval (existing
    'approved' lock used by inspect/approve endpoints)."""
    try:
        user_id = int(get_jwt_identity())
        grn = db.session.get(GoodsReceivedNote, grn_id)
        if not grn:
            return jsonify({'error': 'GRN not found'}), 404

        # Penerimaan yang sudah DIFAKTUR dengan nilai: jumlahnya tidak boleh
        # bergeser lagi, dan barang baru tidak boleh menumpang - faktur dan
        # penerimaan harus tetap bercerita hal yang sama.
        #
        # Faktur bernilai NOL tidak menahan apa-apa: tidak ada nilai yang perlu
        # dijaga kecocokannya. Penerimaan tanpa PO di sini memang selalu
        # berfaktur Rp 0 (dibuat untuk melengkapi dokumen), dan itulah yang
        # membuat gudang tidak bisa menambah barang yang terlewat (2026-11-26).
        #
        # Pencarian fakturnya lewat PO maupun lewat grn_id: penerimaan tanpa PO
        # hanya tertaut ke fakturnya lewat grn_id, jadi sebelumnya penerimaan
        # semacam itu TIDAK pernah terhitung difaktur sama sekali.
        syarat_faktur = [Invoice.invoice_type == 'purchase', Invoice.status != 'cancelled',
                         Invoice.total_amount > 0]
        tautan = [Invoice.grn_id == grn.id]
        if grn.po_id:
            tautan.append(Invoice.purchase_order_id == grn.po_id)
        faktur_bernilai = Invoice.query.filter(db.or_(*tautan), *syarat_faktur).first()

        # Stok sudah lahir sejak penerimaan disimpan, jadi JUMLAH baris yang ada
        # tetap tidak bisa diubah begitu disetujui - mengubahnya membuat catatan
        # dan stok fisik berselisih tanpa jejak. Menambah barang baru lain
        # perkara: barang tambahan membawa stoknya sendiri.
        locked = grn.status == 'approved' or bool(faktur_bernilai)
        data = request.get_json() or {}
        # location_id TIDAK ikut terkunci: mengubah gudang itu memindahkan barang,
        # bukan mengubah nilai penerimaan, dan stoknya ikut dipindahkan di bawah.
        stock_fields = {'quantity_accepted', 'quantity_rejected'}
        # Jumlah DITERIMA boleh dikoreksi (catatan fisik) selama tidak lebih kecil dari jumlah lolos QC;
        # stok dan jurnal bersumber dari jumlah lolos QC sehingga tidak ikut berubah.
        for item_data in data.get('items') or []:
            if item_data.get('quantity_received') is None:
                continue
            # Pencocokan lewat po_item_id HANYA kalau nomornya ada. Penerimaan
            # tanpa PO punya po_item_id kosong di semua barisnya, jadi pencarian
            # dengan kunci None menyambar baris pertama yang kebetulan kosong -
            # itu membuat barang tambahan dikira koreksi barang lain.
            gi = {i.id: i for i in grn.items}.get(item_data.get('id'))
            if not gi and item_data.get('po_item_id'):
                gi = {i.po_item_id: i for i in grn.items if i.po_item_id}.get(item_data.get('po_item_id'))
            if gi and float(item_data['quantity_received']) < float(gi.quantity_accepted or 0) - 0.0005:
                return jsonify({'error': f"Jumlah diterima tidak boleh kurang dari jumlah lolos QC ({float(gi.quantity_accepted or 0):,.3f}). Untuk mengurangi stok buat retur atau penyesuaian."}), 400
        if locked:
            # GRN approved / sudah difaktur: stok & jurnal sudah terposting, hanya data non-keuangan yang boleh diubah
            for item_data in data.get('items') or []:
                gi = ({i.id: i for i in grn.items}.get(item_data.get('id'))
                      or ({i.po_item_id: i for i in grn.items if i.po_item_id}.get(item_data['po_item_id'])
                          if item_data.get('po_item_id') else None))
                if not gi:
                    continue
                for f in stock_fields:
                    if f in item_data and item_data[f] is not None and str(item_data[f]) != str(getattr(gi, f)) \
                            and float(item_data[f]) != float(getattr(gi, f) or 0):
                        return jsonify({'error': 'Jumlah tidak bisa diubah karena stoknya sudah masuk gudang. '
                                                 'Barang yang terlewat bisa DITAMBAH di layar ini; untuk mengurangi '
                                                 'jumlah pakai Retur Pembelian atau Penyesuaian Stok. Gudang, catatan, '
                                                 'batch, lot, dan tanggal tetap bisa diubah.'}), 400

        new_no = (data.get('grn_number') or '').strip()
        if new_no and new_no != grn.grn_number:
            if GoodsReceivedNote.query.filter(GoodsReceivedNote.grn_number == new_no, GoodsReceivedNote.id != grn.id).first():
                return jsonify({'error': f'Nomor penerimaan {new_no} sudah dipakai'}), 400
            if len(new_no) > 100:
                return jsonify({'error': 'Nomor penerimaan maksimal 100 karakter'}), 400
            grn.grn_number = new_no
        header_fields = ['receipt_date', 'delivery_note_number', 'supplier_invoice_number', 'vehicle_number', 'driver_name', 'notes']
        for field in header_fields:
            if field in data:
                if field == 'receipt_date' and data[field]:
                    grn.receipt_date = datetime.strptime(data[field].split('T')[0], '%Y-%m-%d')
                else:
                    setattr(grn, field, data[field])

        for spec in data.get('rebatch') or []:
            try:
                _apply_rebatch(grn, spec)
            except _RebatchError as e:
                db.session.rollback()
                return jsonify({'error': str(e)}), 400

        items_data = data.get('items')
        jurnal_tambahan, nilai_tambahan = [], 0.0
        if items_data:
            items_by_po_item = {item.po_item_id: item for item in grn.items if item.po_item_id}
            items_by_id = {item.id: item for item in grn.items}
            for item_data in items_data:
                po_item_id = item_data.get('po_item_id')
                grn_item = items_by_id.get(item_data.get('id'))
                if not grn_item and po_item_id:
                    grn_item = items_by_po_item.get(po_item_id)
                if not grn_item:
                    # Baris tanpa pasangan = barang yang baru ditambahkan di layar
                    # koreksi. Baris yang tidak menunjuk barang apa pun (sisa
                    # baris kosong di layar) tetap dilewati.
                    if item_data.get('product_id') or item_data.get('material_id'):
                        if faktur_bernilai:
                            db.session.rollback()
                            return jsonify({'error': f'Penerimaan ini sudah difaktur ({faktur_bernilai.invoice_number}), '
                                                     'barang baru tidak bisa ditambahkan. Buat penerimaan tersendiri.'}), 400
                        try:
                            baru_item, baris_jurnal, nilai = _tambah_item_saat_koreksi(grn, item_data, user_id)
                        except ValueError as e:
                            db.session.rollback()
                            return jsonify({'error': str(e)}), 400
                        items_by_id[baru_item.id] = baru_item
                        jurnal_tambahan += baris_jurnal
                        nilai_tambahan += nilai
                    continue
                # Gudang diurus tersendiri supaya stoknya ikut berpindah.
                if 'location_id' in item_data and item_data['location_id'] and \
                        int(item_data['location_id']) != (grn_item.location_id or 0):
                    try:
                        _pindahkan_stok_penerimaan(grn, grn_item, int(item_data['location_id']), user_id)
                    except _RebatchError as e:
                        db.session.rollback()
                        return jsonify({'error': str(e)}), 400

                lama = float(grn_item.quantity_received or 0)
                for f in ['quantity_received', 'quantity_accepted', 'quantity_rejected', 'item_name',
                          'batch_number', 'lot_number', 'notes', 'cukai_status', 'cukai_dokumen', 'cukai_tarif']:
                    if locked and f in stock_fields:
                        continue
                    if f in item_data:
                        setattr(grn_item, 'batch_pemasok' if f == 'batch_number' and grn_item.status_batch else f, item_data[f])
                # The quantity as typed follows a corrected one, or its unit factor drifts.
                if grn_item.entered_qty and lama > 0 and float(grn_item.quantity_received or 0) != lama:
                    grn_item.entered_qty = round(float(grn_item.entered_qty) * float(grn_item.quantity_received or 0) / lama, 3)
                if item_data.get('quantity_received') is not None and 'quantity_rejected' not in item_data:
                    grn_item.quantity_rejected = max(0, float(grn_item.quantity_received) - float(grn_item.quantity_accepted or 0))
                if float(grn_item.quantity_rejected or 0) < 0:
                    grn_item.quantity_rejected = 0
                if 'production_date' in item_data and item_data['production_date']:
                    grn_item.production_date = datetime.strptime(item_data['production_date'], '%Y-%m-%d').date()
                if 'expiry_date' in item_data and item_data['expiry_date']:
                    grn_item.expiry_date = datetime.strptime(item_data['expiry_date'], '%Y-%m-%d').date()

        db.session.flush()
        _jurnal_item_tambahan(grn, jurnal_tambahan, nilai_tambahan, user_id)
        if grn.po_id:
            _sync_po_received(grn.po_id)
        db.session.commit()
        return jsonify({'message': 'GRN updated', 'grn_id': grn.id}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ===============================
# APPROVAL WORKFLOW ENDPOINTS
# ===============================
#
# NOTE (2026-08-18, punch-list item 4): PO approval was migrated from the
# module-local PurchaseApproval model to the generic ApprovalWorkflow system
# (models/approval_workflow.py, routes/approval_workflow.py — same system
# already used by Sales Orders, see routes/sales.py create_order()).
#
# get_po_approvals() and approve_purchase_order() below are kept as-is for
# backward compatibility but are DEAD CODE from the frontend's perspective —
# PurchaseOrderList.tsx no longer calls them. The PurchaseApproval model/table
# is also no longer written to by the PO flow. Left in place intentionally
# per user decision; not deleted. See PURCHASING_GAP_FIXES_REPORT.md.

@purchasing_bp.route('/purchase-orders/<int:po_id>/approvals', methods=['GET'])
@jwt_required()
@require_permission('purchase_orders.view')
def get_po_approvals(po_id):
    try:
        approvals = PurchaseApproval.query.filter_by(po_id=po_id).order_by(PurchaseApproval.approval_level).all()

        return jsonify({
            'approvals': [{
                'id': a.id,
                'approval_level': a.approval_level,
                'approver': {
                    'id': a.approver.id,
                    'name': a.approver.full_name if a.approver else None,
                    'email': a.approver.email
                },
                'status': a.status,
                'comments': a.comments,
                'approved_at': a.approved_at.isoformat() if a.approved_at else None,
                'created_at': a.created_at.isoformat()
            } for a in approvals]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/purchase-orders/<int:po_id>/approve', methods=['POST'])
@jwt_required()
@require_permission('purchase_orders.approve')
def approve_purchase_order(po_id):
    try:
        data = request.get_json()
        user_id = get_jwt_identity()

        # Find pending approval for this user
        approval = PurchaseApproval.query.filter_by(
            po_id=po_id,
            approver_id=user_id,
            status='pending'
        ).first()

        if not approval:
            return jsonify(error_response('api.error', error_code=404)), 404

        # Fase 2 audit fix (fix_report_2.md, 2026-10-01): status dari body
        # request sebelumnya dipakai langsung tanpa validasi apapun - nilai
        # sembarangan (typo, client lama yang kirim format berbeda) akan
        # tersimpan apa adanya ke PurchaseApproval.status (field yang
        # menurut modelnya cuma boleh 'pending'/'approved'/'rejected') DAN
        # otomatis jatuh ke cabang `else: po.status = 'rejected'` di bawah
        # - PO ikut berubah status akibat input yang seharusnya ditolak
        # validasi, bukan akibat keputusan approve/reject yang sebenarnya.
        requested_status = data.get('status', 'approved')
        if requested_status not in ('approved', 'rejected'):
            return jsonify({'error': f"status harus 'approved' atau 'rejected', diterima: '{requested_status}'"}), 400

        approval.status = requested_status
        approval.comments = data.get('comments')
        approval.approved_at = get_local_now()

        # Update PO status if all approvals are complete
        po = db.session.get(PurchaseOrder, po_id)
        if approval.status == 'approved':
            # Fase 7 audit fix (2026-09-30): this query runs AFTER
            # approval.status was set to 'approved' above (line ~1303), and
            # SQLAlchemy autoflushes that change before this SELECT touches
            # the same table - so pending_approvals here already EXCLUDES
            # the approval just granted, it counts only OTHER approvals
            # still pending. The old check `== 1` treated that count as if
            # it still included the current row, so with exactly one
            # approval level configured (the common case) this condition
            # was NEVER true: pending_approvals was 0, not 1. PO status
            # never flipped to 'approved' and reserve_po_budget_commitment()
            # never ran - found via Fase 7 HTTP re-verification
            # (tests/test_fase7_http_reverification.py), matching the
            # exact "works when called directly, silently fails through
            # the real endpoint" pattern the audit prompt warned about.
            pending_approvals = PurchaseApproval.query.filter_by(
                po_id=po_id,
                status='pending'
            ).count()

            if pending_approvals == 0:  # no other approval levels left pending
                po.status = 'approved'
                po.approved_by = user_id
                po.approved_at = get_local_now()
                from utils.finance_helpers import reserve_po_budget_commitment
                reserve_po_budget_commitment(po)
        else:
            po.status = 'rejected'

        db.session.commit()

        return jsonify({'message': f'Purchase order {approval.status} successfully'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/purchase-orders/<int:po_id>/submit-approval', methods=['POST'])
@jwt_required()
@require_permission('purchase_orders.create')
def submit_for_approval(po_id):
    """Submit a PO for approval via the generic ApprovalWorkflow system.

    Migrated from the module-local PurchaseApproval flow (which required the
    caller to pass a hardcoded approver_ids array — bug found in
    PurchaseOrderList.tsx). Role-based reviewer/approver assignment is now
    handled by routes/approval_workflow.py (review_workflow/approve_workflow),
    matching the pattern already used for Sales Orders in routes/sales.py.
    No approver_ids needed anymore; the request body is ignored/optional.
    """
    try:
        user_id = get_jwt_identity()

        po = db.session.get(PurchaseOrder, po_id)
        if not po:
            return jsonify(error_response('api.error', error_code=404)), 404

        if po.status != 'draft':
            return jsonify(error_response('api.error', error_code=400)), 400

        from models.approval_workflow import ApprovalWorkflow, ApprovalHistory, ApprovalConfiguration

        # Multi-currency (2026-10-19): lock the PO's exchange rate here, at
        # submit, so the release-strategy threshold and budget commitment
        # below (both in IDR) see the IDR value, and every later approval
        # path (generic ApprovalWorkflow, legacy PurchaseApproval) inherits
        # an already-locked rate. Single source: the automatic rate when it
        # exists; a user-entered rate is accepted ONLY when it doesn't.
        body = request.get_json(silent=True) or {}
        manual_rate = body.get('manual_exchange_rate')
        if po.currency == 'IDR':
            po.exchange_rate = 1
            po.exchange_rate_source = 'auto'
        elif po.manual_exchange_rate and manual_rate is None:
            # Kurs manual yang sengaja diisi user di form PO: dipakai menggantikan kurs otomatis.
            po.exchange_rate = float(po.manual_exchange_rate)
            po.exchange_rate_source = 'manual'
        else:
            from utils.exchange_rates import get_current_rate
            auto_rate = get_current_rate(f'{po.currency}_IDR')
            if auto_rate:
                if manual_rate is not None:
                    return jsonify({'error': 'Kurs otomatis tersedia, kurs manual tidak diterima', 'auto_rate': auto_rate}), 400
                po.exchange_rate = auto_rate
                po.exchange_rate_source = 'auto'
            else:
                if manual_rate is None:
                    return jsonify({
                        'error': f'Kurs otomatis {po.currency}/IDR tidak tersedia. Masukkan kurs manual setelah mengecek kurs riil.',
                        'error_code': 'EXCHANGE_RATE_UNAVAILABLE',
                        'currency': po.currency,
                    }), 400
                try:
                    manual_rate = float(manual_rate)
                except (TypeError, ValueError):
                    return jsonify({'error': 'manual_exchange_rate harus berupa angka'}), 400
                if manual_rate <= 0:
                    return jsonify({'error': 'manual_exchange_rate harus lebih dari 0'}), 400
                if body.get('manual_rate_confirmed') is not True:
                    return jsonify({'error': 'Konfirmasi bahwa kurs riil sudah dicek (manual_rate_confirmed) wajib diisi'}), 400
                po.exchange_rate = manual_rate
                po.exchange_rate_source = 'manual'
        total_idr = _po_amount_idr(po, po.total_amount)

        # Release strategy by value (SAP MM concept, 2026-09-14) - uses the
        # ApprovalConfiguration.amount_threshold field, which existed but was never
        # actually enforced anywhere (found during the MM gap audit). A PO at or
        # below the configured threshold for 'purchase_order' auto-approves with no
        # review/approval step at all - a real, single-tier release strategy. Above
        # threshold (or when no threshold is configured, preserving old behavior)
        # still goes through the full review->approve ApprovalWorkflow as before.
        config = ApprovalConfiguration.query.filter_by(transaction_type='purchase_order', is_active=True).first()
        if config and config.amount_threshold is not None and total_idr <= float(config.amount_threshold):
            po.status = 'approved'
            po.approved_by = user_id
            po.approved_at = get_local_now()
            from utils.finance_helpers import reserve_po_budget_commitment
            reserve_po_budget_commitment(po)
            db.session.commit()
            return jsonify(success_response('api.success', data={
                'auto_approved': True,
                'reason': f'Total PO Rp{total_idr:,.0f} di bawah batas release strategy Rp{float(config.amount_threshold):,.0f}, disetujui otomatis.',
            })), 200

        workflow = ApprovalWorkflow(
            transaction_type='purchase_order',
            transaction_id=po.id,
            transaction_number=po.po_number,
            status='pending_review',
            current_step='review',
            submitted_by=user_id,
            submitted_at=get_local_now()
        )
        db.session.add(workflow)
        db.session.flush()

        history = ApprovalHistory(
            workflow_id=workflow.id,
            action='submit',
            action_by=user_id,
            old_status='draft',
            new_status='pending_review',
            notes=f'Pesanan pembelian {po.po_number} diajukan untuk ditinjau'
        )
        db.session.add(history)

        po.status = 'pending_approval'
        from utils.saklar_persetujuan import setujui_otomatis
        otomatis = setujui_otomatis(workflow, user_id)
        db.session.commit()
        if otomatis:
            return jsonify(success_response('api.success', data={
                'auto_approved': True,
                'reason': 'Persetujuan sedang dinonaktifkan, PO disetujui otomatis.',
            })), 200

        from utils.approval_email import send_workflow_emails_async
        send_workflow_emails_async(workflow.id)

        return jsonify(success_response('api.success', data={'workflow_id': workflow.id})), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/exchange-rate', methods=['GET'])
@jwt_required()
@require_permission('purchase_orders.view')
def get_po_exchange_rate():
    """Read-only estimate of <currency> -> IDR for the PO form. The rate
    actually used is locked at submit_for_approval, not this value."""
    try:
        currency = _validate_po_currency(request.args.get('currency'))
    except ValueError as ve:
        return jsonify({'error': str(ve)}), 400
    if currency == 'IDR':
        return jsonify({'currency': 'IDR', 'rate': 1.0, 'available': True}), 200
    from utils.exchange_rates import get_current_rate
    rate = get_current_rate(f'{currency}_IDR')
    return jsonify({'currency': currency, 'rate': rate, 'available': rate is not None}), 200

# ===============================
# RFQ (REQUEST FOR QUOTATION) ENDPOINTS
# ===============================

@purchasing_bp.route('/rfqs', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def get_rfqs():
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)
        status = request.args.get('status')
        
        query = PurchaseRFQ.query
        if status:
            query = query.filter_by(status=status)
        
        rfqs = query.order_by(PurchaseRFQ.issue_date.desc()).paginate(
            page=page, per_page=per_page, error_out=False
        )
        
        return jsonify({
            'rfqs': [{
                'id': r.id,
                'rfq_number': r.rfq_number,
                'title': r.title,
                'issue_date': r.issue_date.isoformat(),
                'closing_date': r.closing_date.isoformat(),
                'status': r.status,
                'created_by': r.created_by_user.full_name if r.created_by_user else None,
                'quotes_count': len(r.quotes)
            } for r in rfqs.items],
            'total': rfqs.total,
            'pages': rfqs.pages,
            'current_page': rfqs.page
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/rfqs', methods=['POST'])
@jwt_required()
@require_permission('purchasing.create')
def create_rfq():
    try:
        data = request.get_json()
        user_id = get_jwt_identity()
        
        rfq_number = generate_number('RFQ', PurchaseRFQ, 'rfq_number')
        
        rfq = PurchaseRFQ(
            rfq_number=rfq_number,
            title=data['title'],
            description=data.get('description'),
            issue_date=datetime.strptime(data['issue_date'], '%Y-%m-%d').date(),
            closing_date=datetime.strptime(data['closing_date'], '%Y-%m-%d').date(),
            status='draft',
            created_by=user_id
        )
        
        db.session.add(rfq)
        db.session.flush()
        
        # Add RFQ items
        for idx, item_data in enumerate(data.get('items', []), 1):
            rfq_item = RFQItem(
                rfq_id=rfq.id,
                line_number=idx,
                product_id=item_data.get('product_id'),
                material_id=item_data.get('material_id'),
                description=item_data['description'],
                quantity=item_data['quantity'],
                uom=item_data['uom'],
                required_date=datetime.strptime(item_data['required_date'], '%Y-%m-%d').date() if item_data.get('required_date') else None,
                specifications=item_data.get('specifications')
            )
            db.session.add(rfq_item)
        
        db.session.commit()
        
        return jsonify({'message': 'RFQ created', 'rfq_id': rfq.id, 'rfq_number': rfq_number}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/rfqs/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def get_rfq(id):
    try:
        rfq = db.session.get(PurchaseRFQ, id)
        if not rfq:
            return jsonify(error_response('api.error', error_code=404)), 404
        
        return jsonify({
            'id': rfq.id,
            'rfq_number': rfq.rfq_number,
            'title': rfq.title,
            'description': rfq.description,
            'issue_date': rfq.issue_date.isoformat(),
            'closing_date': rfq.closing_date.isoformat(),
            'status': rfq.status,
            'created_by': rfq.created_by_user.full_name if rfq.created_by_user else None,
            'items': [{
                'id': i.id,
                'line_number': i.line_number,
                'product_id': i.product_id,
                'product_name': i.product.name if i.product else None,
                'description': i.description,
                'quantity': float(i.quantity),
                'uom': i.uom,
                'required_date': i.required_date.isoformat() if i.required_date else None,
                'specifications': i.specifications
            } for i in rfq.items],
            'quotes': [{
                'id': q.id,
                'quote_number': q.quote_number,
                'supplier_name': q.supplier.company_name,
                'quote_date': q.quote_date.isoformat(),
                'status': q.status,
                'total_amount': float(q.total_amount)
            } for q in rfq.quotes]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/rfqs/<int:id>', methods=['PUT'])
@jwt_required()
@require_permission('purchasing.edit')
def update_rfq(id):
    """Update an RFQ. Accurate Online doesn't model RFQ as a native document
    (RFQ/Permintaan Penawaran here is a SMITH-built feature, no Accurate
    parity to mirror), but the natural guard mirrors how Accurate locks
    header data once a downstream document exists: once at least one
    SupplierQuote has been submitted against this RFQ, its scope
    (items/closing_date) should not silently change under suppliers who
    already quoted, so item-level and closing_date edits are blocked once
    quotes exist; title/description and status transitions remain editable."""
    try:
        rfq = db.session.get(PurchaseRFQ, id)
        if not rfq:
            return jsonify(error_response('api.error', error_code=404)), 404

        data = request.get_json() or {}
        has_quotes = len(rfq.quotes) > 0

        if 'title' in data:
            rfq.title = data['title']
        if 'description' in data:
            rfq.description = data['description']
        if 'status' in data:
            rfq.status = data['status']

        if not has_quotes:
            if 'issue_date' in data and data['issue_date']:
                rfq.issue_date = datetime.strptime(data['issue_date'], '%Y-%m-%d').date()
            if 'closing_date' in data and data['closing_date']:
                rfq.closing_date = datetime.strptime(data['closing_date'], '%Y-%m-%d').date()

            if 'items' in data:
                RFQItem.query.filter_by(rfq_id=rfq.id).delete()
                for idx, item_data in enumerate(data.get('items', []), 1):
                    rfq_item = RFQItem(
                        rfq_id=rfq.id,
                        line_number=idx,
                        product_id=item_data.get('product_id'),
                        material_id=item_data.get('material_id'),
                        description=item_data['description'],
                        quantity=item_data['quantity'],
                        uom=item_data['uom'],
                        required_date=datetime.strptime(item_data['required_date'], '%Y-%m-%d').date() if item_data.get('required_date') else None,
                        specifications=item_data.get('specifications')
                    )
                    db.session.add(rfq_item)
        elif 'closing_date' in data or 'items' in data:
            return jsonify({'error': 'RFQ sudah memiliki penawaran supplier, item dan closing date tidak bisa diubah'}), 400

        db.session.commit()
        return jsonify({'message': 'RFQ updated', 'rfq_id': rfq.id}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ===============================
# SUPPLIER QUOTES ENDPOINTS
# ===============================

@purchasing_bp.route('/quotes', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def get_quotes():
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)
        supplier_id = request.args.get('supplier_id', type=int)
        status = request.args.get('status')
        
        query = SupplierQuote.query
        if supplier_id:
            query = query.filter_by(supplier_id=supplier_id)
        if status:
            query = query.filter_by(status=status)
        
        quotes = query.order_by(SupplierQuote.quote_date.desc()).paginate(
            page=page, per_page=per_page, error_out=False
        )
        
        return jsonify({
            'quotes': [{
                'id': q.id,
                'quote_number': q.quote_number,
                'supplier_name': q.supplier.company_name,
                'quote_date': q.quote_date.isoformat(),
                'valid_until': q.valid_until.isoformat() if q.valid_until else None,
                'status': q.status,
                'currency': q.currency,
                'total_amount': float(q.total_amount),
                'lead_time_days': getattr(q, 'lead_time_days', None),
                'rfq_number': q.rfq.rfq_number if q.rfq else None
            } for q in quotes.items],
            'total': quotes.total,
            'pages': quotes.pages,
            'current_page': quotes.page
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/quotes', methods=['POST'])
@jwt_required()
@require_permission('purchasing.create')
def create_quote():
    try:
        data = request.get_json()
        
        quote_number = generate_number_v2('supplier_quote', 'QUO', SupplierQuote, 'quote_number')
        
        quote = SupplierQuote(
            quote_number=quote_number,
            supplier_id=data['supplier_id'],
            rfq_id=data.get('rfq_id'),
            quote_date=datetime.strptime(data['quote_date'], '%Y-%m-%d').date(),
            valid_until=datetime.strptime(data['valid_until'], '%Y-%m-%d').date() if data.get('valid_until') else None,
            status='draft',
            currency=data.get('currency', 'USD'),
            payment_terms=data.get('payment_terms'),
            delivery_terms=data.get('delivery_terms'),
            lead_time_days=data.get('lead_time_days'),
            notes=data.get('notes')
        )
        
        db.session.add(quote)
        db.session.flush()
        
        # Add quote items
        subtotal = 0
        for idx, item_data in enumerate(data.get('items', []), 1):
            total_price = item_data['quantity'] * item_data['unit_price']
            
            quote_item = SupplierQuoteItem(
                quote_id=quote.id,
                rfq_item_id=item_data.get('rfq_item_id'),
                line_number=idx,
                product_id=item_data.get('product_id'),
                material_id=item_data.get('material_id'),
                description=item_data['description'],
                quantity=item_data['quantity'],
                uom=item_data['uom'],
                unit_price=item_data['unit_price'],
                total_price=total_price,
                lead_time_days=item_data.get('lead_time_days'),
                notes=item_data.get('notes')
            )
            db.session.add(quote_item)
            subtotal += total_price
        
        quote.subtotal = subtotal
        quote.total_amount = subtotal
        
        db.session.commit()
        
        return jsonify({'message': 'Quote created', 'quote_id': quote.id, 'quote_number': quote_number}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/quotes/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def get_quote(id):
    try:
        quote = db.session.get(SupplierQuote, id)
        if not quote:
            return jsonify(error_response('api.error', error_code=404)), 404

        return jsonify({
            'id': quote.id,
            'quote_number': quote.quote_number,
            'supplier_id': quote.supplier_id,
            'supplier_name': quote.supplier.company_name if quote.supplier else None,
            'rfq_id': quote.rfq_id,
            'quote_date': quote.quote_date.isoformat(),
            'valid_until': quote.valid_until.isoformat() if quote.valid_until else None,
            'status': quote.status,
            'currency': quote.currency,
            'payment_terms': quote.payment_terms,
            'delivery_terms': quote.delivery_terms,
            'lead_time_days': quote.lead_time_days,
            'subtotal': float(quote.subtotal or 0),
            'tax_amount': float(quote.tax_amount or 0),
            'total_amount': float(quote.total_amount or 0),
            'notes': quote.notes,
            'items': [{
                'id': i.id,
                'rfq_item_id': i.rfq_item_id,
                'line_number': i.line_number,
                'product_id': i.product_id,
                'material_id': i.material_id,
                'description': i.description,
                'quantity': float(i.quantity),
                'uom': i.uom,
                'unit_price': float(i.unit_price),
                'discount_percent': float(i.discount_percent or 0),
                'tax_percent': float(i.tax_percent or 0),
                'total_price': float(i.total_price),
                'lead_time_days': i.lead_time_days,
                'notes': i.notes
            } for i in quote.items]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/quotes/<int:id>', methods=['PUT'])
@jwt_required()
@require_permission('purchasing.edit')
def update_quote(id):
    """Update a Supplier Quote. Accurate Online has no native Penawaran
    Supplier document either (this is a SMITH-built feature layered on top
    of Accurate's PO/GRN/Invoice flow), so we apply the same "locked after
    it's been acted on downstream" principle Accurate uses elsewhere: once a
    quote has been accepted (status='accepted'), it has effectively been
    used to inform a real PO decision, so pricing/items should no longer be
    silently changed - only re-submitting a new quote or explicitly marking
    it rejected/expired remains possible."""
    try:
        quote = db.session.get(SupplierQuote, id)
        if not quote:
            return jsonify(error_response('api.error', error_code=404)), 404

        data = request.get_json() or {}

        if quote.status == 'accepted' and any(k in data for k in ('items', 'currency')):
            return jsonify({'error': 'Quote sudah diterima (accepted), item dan currency tidak bisa diubah'}), 400

        header_fields = ['payment_terms', 'delivery_terms', 'lead_time_days', 'notes', 'status', 'currency']
        for field in header_fields:
            if field in data:
                setattr(quote, field, data[field])

        if 'quote_date' in data and data['quote_date']:
            quote.quote_date = datetime.strptime(data['quote_date'], '%Y-%m-%d').date()
        if 'valid_until' in data and data['valid_until']:
            quote.valid_until = datetime.strptime(data['valid_until'], '%Y-%m-%d').date()

        if 'items' in data:
            SupplierQuoteItem.query.filter_by(quote_id=quote.id).delete()
            subtotal = 0
            for idx, item_data in enumerate(data.get('items', []), 1):
                total_price = item_data['quantity'] * item_data['unit_price']
                quote_item = SupplierQuoteItem(
                    quote_id=quote.id,
                    rfq_item_id=item_data.get('rfq_item_id'),
                    line_number=idx,
                    product_id=item_data.get('product_id'),
                    material_id=item_data.get('material_id'),
                    description=item_data['description'],
                    quantity=item_data['quantity'],
                    uom=item_data['uom'],
                    unit_price=item_data['unit_price'],
                    total_price=total_price,
                    lead_time_days=item_data.get('lead_time_days'),
                    notes=item_data.get('notes')
                )
                db.session.add(quote_item)
                subtotal += total_price
            quote.subtotal = subtotal
            quote.total_amount = subtotal

        db.session.commit()
        return jsonify({'message': 'Quote updated', 'quote_id': quote.id}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ===============================
# PRICE COMPARISON ENDPOINTS
# ===============================

@purchasing_bp.route('/price-comparison', methods=['POST'])
@jwt_required()
@require_permission('purchasing.create')
def compare_prices():
    try:
        data = request.get_json()
        product_id = data.get('product_id')
        material_id = data.get('material_id')
        quantity = data.get('quantity', 1)
        
        # Get recent quotes for the product/material
        query = SupplierQuoteItem.query.join(SupplierQuote)
        
        if product_id:
            query = query.filter(SupplierQuoteItem.product_id == product_id)
        elif material_id:
            query = query.filter(SupplierQuoteItem.material_id == material_id)
        else:
            return jsonify(error_response('api.error', error_code=400)), 400
        
        # Get quotes from last 6 months
        six_months_ago = get_local_now() - timedelta(days=180)
        quote_items = query.filter(
            SupplierQuote.quote_date >= six_months_ago,
            SupplierQuote.status.in_(['submitted', 'accepted'])
        ).order_by(SupplierQuote.quote_date.desc()).limit(20).all()
        
        # Get price history
        price_history_query = PriceHistory.query
        if product_id:
            price_history_query = price_history_query.filter_by(product_id=product_id)
        elif material_id:
            price_history_query = price_history_query.filter_by(material_id=material_id)
        
        price_history = price_history_query.filter(
            PriceHistory.price_date >= six_months_ago
        ).order_by(PriceHistory.price_date.desc()).limit(50).all()
        
        # Format response
        comparison_data = {
            'recent_quotes': [{
                'supplier_name': qi.quote.supplier.company_name,
                'quote_number': qi.quote.quote_number,
                'quote_date': qi.quote.quote_date.isoformat(),
                'unit_price': float(qi.unit_price),
                'currency': qi.quote.currency,
                'quantity': float(qi.quantity),
                'total_price': float(qi.total_price),
                'lead_time_days': qi.lead_time_days,
                'status': qi.quote.status
            } for qi in quote_items],
            'price_history': [{
                'supplier_name': ph.supplier.company_name,
                'price_date': ph.price_date.isoformat(),
                'unit_price': float(ph.unit_price),
                'currency': ph.currency,
                'quantity': float(ph.quantity) if ph.quantity else None,
                'source_type': ph.source_type
            } for ph in price_history],
            'analysis': {
                'lowest_price': min([float(qi.unit_price) for qi in quote_items]) if quote_items else None,
                'highest_price': max([float(qi.unit_price) for qi in quote_items]) if quote_items else None,
                'average_price': sum([float(qi.unit_price) for qi in quote_items]) / len(quote_items) if quote_items else None,
                'suppliers_count': len(set([qi.quote.supplier_id for qi in quote_items]))
            }
        }
        
        return jsonify(comparison_data), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ===============================
# CONTRACT MANAGEMENT ENDPOINTS
# ===============================

@purchasing_bp.route('/contracts', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def get_contracts():
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)
        supplier_id = request.args.get('supplier_id', type=int)
        status = request.args.get('status')
        contract_type = request.args.get('contract_type')
        
        query = SupplierContract.query
        if supplier_id:
            query = query.filter_by(supplier_id=supplier_id)
        if status:
            query = query.filter_by(status=status)
        if contract_type:
            query = query.filter_by(contract_type=contract_type)
        
        contracts = query.order_by(SupplierContract.start_date.desc()).paginate(
            page=page, per_page=per_page, error_out=False
        )
        
        return jsonify({
            'contracts': [{
                'id': c.id,
                'contract_number': c.contract_number,
                'supplier_name': c.supplier.company_name,
                'title': c.title,
                'contract_type': c.contract_type,
                'start_date': c.start_date.isoformat(),
                'end_date': c.end_date.isoformat(),
                'status': c.status,
                'currency': c.currency,
                'total_value': float(c.total_value) if c.total_value else None,
                'created_by': c.created_by_user.full_name if c.created_by_user else None,
                'approved_by': c.approved_by_user.full_name if c.approved_by_user else None
            } for c in contracts.items],
            'total': contracts.total,
            'pages': contracts.pages,
            'current_page': contracts.page
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/contracts', methods=['POST'])
@jwt_required()
@require_permission('purchasing.create')
def create_contract():
    try:
        data = request.get_json()
        user_id = get_jwt_identity()
        
        contract_number = generate_number('CON', SupplierContract, 'contract_number')
        
        contract = SupplierContract(
            contract_number=contract_number,
            supplier_id=data['supplier_id'],
            title=data['title'],
            contract_type=data['contract_type'],
            start_date=datetime.strptime(data['start_date'], '%Y-%m-%d').date(),
            end_date=datetime.strptime(data['end_date'], '%Y-%m-%d').date(),
            status='draft',
            currency=data.get('currency', 'USD'),
            total_value=data.get('total_value'),
            payment_terms=data.get('payment_terms'),
            delivery_terms=data.get('delivery_terms'),
            penalty_clause=data.get('penalty_clause'),
            terms_conditions=data.get('terms_conditions'),
            auto_renewal=data.get('auto_renewal', False),
            renewal_period_months=data.get('renewal_period_months'),
            created_by=user_id
        )
        
        db.session.add(contract)
        db.session.flush()
        
        # Add contract items
        for idx, item_data in enumerate(data.get('items', []), 1):
            contract_item = ContractItem(
                contract_id=contract.id,
                line_number=idx,
                product_id=item_data.get('product_id'),
                material_id=item_data.get('material_id'),
                description=item_data['description'],
                quantity=item_data.get('quantity'),
                uom=item_data['uom'],
                unit_price=item_data['unit_price'],
                min_order_qty=item_data.get('min_order_qty'),
                max_order_qty=item_data.get('max_order_qty'),
                lead_time_days=item_data.get('lead_time_days'),
                price_valid_from=datetime.strptime(item_data['price_valid_from'], '%Y-%m-%d').date() if item_data.get('price_valid_from') else None,
                price_valid_to=datetime.strptime(item_data['price_valid_to'], '%Y-%m-%d').date() if item_data.get('price_valid_to') else None
            )
            db.session.add(contract_item)
        
        db.session.commit()
        
        return jsonify({'message': 'Contract created', 'contract_id': contract.id, 'contract_number': contract_number}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/contracts/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def get_contract(id):
    try:
        contract = db.session.get(SupplierContract, id)
        if not contract:
            return jsonify(error_response('api.error', error_code=404)), 404
        
        return jsonify({
            'id': contract.id,
            'contract_number': contract.contract_number,
            'supplier': {
                'id': contract.supplier.id,
                'company_name': contract.supplier.company_name
            },
            'title': contract.title,
            'contract_type': contract.contract_type,
            'start_date': contract.start_date.isoformat(),
            'end_date': contract.end_date.isoformat(),
            'status': contract.status,
            'currency': contract.currency,
            'total_value': float(contract.total_value) if contract.total_value else None,
            'payment_terms': contract.payment_terms,
            'delivery_terms': contract.delivery_terms,
            'penalty_clause': contract.penalty_clause,
            'terms_conditions': contract.terms_conditions,
            'auto_renewal': contract.auto_renewal,
            'renewal_period_months': contract.renewal_period_months,
            'created_by': contract.created_by_user.full_name if contract.created_by_user else None,
            'approved_by': contract.approved_by_user.full_name if contract.approved_by_user else None,
            'items': [{
                'id': i.id,
                'line_number': i.line_number,
                'product_name': i.product.name if i.product else None,
                'description': i.description,
                'quantity': float(i.quantity) if i.quantity else None,
                'uom': i.uom,
                'unit_price': float(i.unit_price),
                'min_order_qty': float(i.min_order_qty) if i.min_order_qty else None,
                'max_order_qty': float(i.max_order_qty) if i.max_order_qty else None,
                'lead_time_days': i.lead_time_days,
                'price_valid_from': i.price_valid_from.isoformat() if i.price_valid_from else None,
                'price_valid_to': i.price_valid_to.isoformat() if i.price_valid_to else None
            } for i in contract.items]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/contracts/<int:id>', methods=['PUT'])
@jwt_required()
@require_permission('purchasing.edit')
def update_contract(id):
    try:
        contract = db.session.get(SupplierContract, id)
        if not contract:
            return jsonify(error_response('api.error', error_code=404)), 404

        data = request.get_json()

        # Header fields editable any time before termination/expiry, per
        # Accurate's pattern for supplier agreements (only cancelled/expired
        # contracts are locked - active/draft ones can still be amended).
        if contract.status in ('expired', 'terminated'):
            return jsonify({'error': 'Kontrak yang sudah expired/terminated tidak bisa diedit'}), 400

        if 'title' in data:
            contract.title = data['title']
        if 'contract_type' in data:
            contract.contract_type = data['contract_type']
        if 'start_date' in data:
            contract.start_date = datetime.strptime(data['start_date'], '%Y-%m-%d').date()
        if 'end_date' in data:
            contract.end_date = datetime.strptime(data['end_date'], '%Y-%m-%d').date()
        if 'currency' in data:
            contract.currency = data['currency']
        if 'total_value' in data:
            contract.total_value = data['total_value']
        if 'payment_terms' in data:
            contract.payment_terms = data['payment_terms']
        if 'delivery_terms' in data:
            contract.delivery_terms = data['delivery_terms']
        if 'penalty_clause' in data:
            contract.penalty_clause = data['penalty_clause']
        if 'terms_conditions' in data:
            contract.terms_conditions = data['terms_conditions']
        if 'auto_renewal' in data:
            contract.auto_renewal = data['auto_renewal']
        if 'renewal_period_months' in data:
            contract.renewal_period_months = data['renewal_period_months']
        if 'status' in data and data['status'] in ('draft', 'cancelled'):
            contract.status = data['status']
        contract.updated_at = get_local_now()

        if 'items' in data:
            ContractItem.query.filter_by(contract_id=id).delete()
            for idx, item_data in enumerate(data['items'], 1):
                contract_item = ContractItem(
                    contract_id=contract.id,
                    line_number=idx,
                    product_id=item_data.get('product_id'),
                    material_id=item_data.get('material_id'),
                    description=item_data['description'],
                    quantity=item_data.get('quantity'),
                    uom=item_data['uom'],
                    unit_price=item_data['unit_price'],
                    min_order_qty=item_data.get('min_order_qty'),
                    max_order_qty=item_data.get('max_order_qty'),
                    lead_time_days=item_data.get('lead_time_days'),
                    price_valid_from=datetime.strptime(item_data['price_valid_from'], '%Y-%m-%d').date() if item_data.get('price_valid_from') else None,
                    price_valid_to=datetime.strptime(item_data['price_valid_to'], '%Y-%m-%d').date() if item_data.get('price_valid_to') else None
                )
                db.session.add(contract_item)

        db.session.commit()
        return jsonify({'message': 'Contract updated'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@purchasing_bp.route('/contracts/<int:id>/activate', methods=['POST'])
@jwt_required()
@require_permission('purchasing.create')
def activate_contract(id):
    try:
        contract = db.session.get(SupplierContract, id)
        if not contract:
            return jsonify(error_response('api.error', error_code=404)), 404
        
        user_id = get_jwt_identity()
        contract.status = 'active'
        contract.approved_by = user_id
        contract.approved_at = get_local_now()
        
        db.session.commit()
        
        return jsonify(success_response('api.success')), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============================================================
# SOURCE LIST (Approved Vendor per Material) - 2026-09-14
# Readiness build ahead of Purchasing's eventual migration off
# Accurate - see project_accurate_vs_custom_erp_scope memory.
# Drill-down both ways: filter by material_id (from a material's
# detail page - "which vendors can supply this") or supplier_id
# (from a vendor's detail page - "what can this vendor supply").
# ============================================================

@purchasing_bp.route('/approved-vendors', methods=['GET'])
@jwt_required()
@require_permission('purchasing.view')
def get_approved_vendors():
    try:
        from models.purchasing import ApprovedVendor
        material_id = request.args.get('material_id', type=int)
        supplier_id = request.args.get('supplier_id', type=int)

        query = ApprovedVendor.query
        if material_id:
            query = query.filter_by(material_id=material_id)
        if supplier_id:
            query = query.filter_by(supplier_id=supplier_id)

        rows = query.order_by(ApprovedVendor.is_preferred.desc(), ApprovedVendor.id).all()
        return jsonify({
            'approved_vendors': [{
                'id': r.id,
                'material_id': r.material_id,
                'material_code': r.material.code if r.material else None,
                'material_name': r.material.name if r.material else None,
                'supplier_id': r.supplier_id,
                'supplier_name': r.supplier.company_name if r.supplier else None,
                'is_preferred': r.is_preferred,
                'is_active': r.is_active,
                'notes': r.notes,
                'created_at': r.created_at.isoformat() if r.created_at else None,
            } for r in rows]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/approved-vendors', methods=['POST'])
@jwt_required()
@require_permission('purchasing.create')
def create_approved_vendor():
    try:
        from models.purchasing import ApprovedVendor
        data = request.get_json() or {}
        material_id = data.get('material_id')
        supplier_id = data.get('supplier_id')
        if not material_id or not supplier_id:
            return jsonify({'error': 'material_id dan supplier_id wajib diisi'}), 400

        existing = ApprovedVendor.query.filter_by(material_id=material_id, supplier_id=supplier_id).first()
        if existing:
            existing.is_active = True
            existing.is_preferred = data.get('is_preferred', existing.is_preferred)
            existing.notes = data.get('notes', existing.notes)
            db.session.commit()
            return jsonify({'message': 'Approved vendor diaktifkan kembali', 'id': existing.id}), 200

        user_id = get_jwt_identity()
        row = ApprovedVendor(
            material_id=material_id,
            supplier_id=supplier_id,
            is_preferred=bool(data.get('is_preferred', False)),
            notes=data.get('notes'),
            created_by=user_id,
        )
        db.session.add(row)
        db.session.commit()
        return jsonify({'message': 'Approved vendor ditambahkan', 'id': row.id}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/approved-vendors/<int:id>', methods=['PUT'])
@jwt_required()
@require_permission('purchasing.create')
def update_approved_vendor(id):
    try:
        from models.purchasing import ApprovedVendor
        row = db.session.get(ApprovedVendor, id)
        if not row:
            return jsonify({'error': 'Not found'}), 404
        data = request.get_json() or {}
        if 'is_preferred' in data:
            row.is_preferred = bool(data['is_preferred'])
        if 'is_active' in data:
            row.is_active = bool(data['is_active'])
        if 'notes' in data:
            row.notes = data['notes']
        db.session.commit()
        return jsonify({'message': 'Approved vendor diupdate'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@purchasing_bp.route('/approved-vendors/<int:id>', methods=['DELETE'])
@jwt_required()
@require_permission('purchasing.create')
def delete_approved_vendor(id):
    try:
        from models.purchasing import ApprovedVendor
        row = db.session.get(ApprovedVendor, id)
        if not row:
            return jsonify({'error': 'Not found'}), 404
        db.session.delete(row)
        db.session.commit()
        return jsonify({'message': 'Approved vendor dihapus'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500
