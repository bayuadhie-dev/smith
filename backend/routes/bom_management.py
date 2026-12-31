"""
BOM Management Routes with Versioning
Handles BOM CRUD operations, versioning, and history tracking
"""
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.auth_decorators import has_permission, require_permission
from models import db, Product, Material, BillOfMaterials, BOMItem, User
from models.bom_history import BOMHistory, BOMImportLog
from utils import generate_number
from utils.i18n import success_response, error_response
from datetime import datetime, date
from decimal import Decimal, InvalidOperation
from sqlalchemy.orm import joinedload, selectinload
from sqlalchemy import or_, desc
from utils.timezone import get_local_now, get_local_today

bom_management_bp = Blueprint('bom_management', __name__)


class InvalidBOMLine(ValueError):
    """A line that cannot be saved; the message is shown to the user."""


def _line_as_dict(item):
    return {
        'material_id': item.material_id, 'product_id': item.product_id, 'quantity': item.quantity, 'uom': item.uom,
        'conversion_factor': item.conversion_factor, 'scrap_percent': item.scrap_percent, 'unit_cost': item.unit_cost,
        'is_critical': item.is_critical, 'supplier_id': item.supplier_id, 'lead_time_days': item.lead_time_days,
        'notes': item.notes,
    }


def _add_items(bom, items, previous=()):
    """Create the lines of `bom`.

    A component is a material OR a product (fabric is a WIP product). product_id
    and conversion_factor used to be dropped here, so saving a BOM silently lost
    its fabric line (2026-12-23). A line with neither is refused, never skipped.
    """
    before = {(i.material_id, i.product_id): i for i in previous}
    may_set_cost = has_permission('harga.lihat')
    for number, line in enumerate(items, 1):
        material_id, product_id = line.get('material_id') or None, line.get('product_id') or None
        if bool(material_id) == bool(product_id):
            raise InvalidBOMLine(f'Baris {number}: pilih satu material atau produk.')
        if float(line.get('quantity') or 0) <= 0:
            raise InvalidBOMLine(f'Baris {number}: jumlah harus lebih dari 0.')
        old = before.get((material_id, product_id))
        # Without harga.lihat the form never received the cost and sends 0 back: keep the stored one.
        unit_cost = line.get('unit_cost', 0) if may_set_cost else (old.unit_cost if old else 0)
        bom.items.append(BOMItem(
            line_number=number, material_id=material_id, product_id=product_id,
            quantity=line['quantity'], uom=line['uom'],
            conversion_factor=line.get('conversion_factor') or 1,
            scrap_percent=line.get('scrap_percent') or 0,
            unit_cost=unit_cost, is_critical=line.get('is_critical', False),
            supplier_id=line['supplier_id'] if 'supplier_id' in line else (old.supplier_id if old else None),
            lead_time_days=line['lead_time_days'] if 'lead_time_days' in line else (old.lead_time_days if old else 0),
            notes=line.get('notes'), created_at=get_local_now(),
        ))
    db.session.flush()
    # Share of the total cost: a result, never an input.
    total = sum(i.total_cost for i in bom.items)
    for item in bom.items:
        item.percentage = round(item.total_cost / total * 100, 2) if total else 0

def _batch_dict(bom):
    return {'premix_batch_size': float(bom.premix_batch_size) if bom.premix_batch_size else None,
            'premix_batch_uom': bom.premix_batch_uom, 'is_alternate': bom.is_alternate,
            'alternate_name': bom.alternate_name}


def _main_bom(product_id):
    return BillOfMaterials.query.filter_by(product_id=product_id, is_active=True).first()


def _alternate_fields(product_id, name, remark, own_id=None):
    """Name and remark of an alternate BOM. Both are required: PPIC picks by them on the work order."""
    name, remark = (name or '').strip(), (remark or '').strip()
    if not name or len(name) > 100:
        raise InvalidBOMLine('Nama BOM alternatif harus diisi, paling banyak 100 huruf.')
    if not remark:
        raise InvalidBOMLine('Keterangan BOM alternatif harus diisi.')
    others = BillOfMaterials.query.filter_by(product_id=product_id, is_alternate=True).all()
    if any((b.alternate_name or '').lower() == name.lower() and b.id != own_id for b in others):
        raise InvalidBOMLine(f'Produk ini sudah punya BOM alternatif bernama {name}.')
    return {'is_alternate': True, 'is_active': False, 'alternate_name': name, 'notes': remark}


def _premix_from(data, old=None):
    """Premix batch size and unit from the request. Left out: keep the old version's. Empty: none."""
    if 'premix_batch_size' not in data:
        return {'premix_batch_size': old.premix_batch_size, 'premix_batch_uom': old.premix_batch_uom} if old else {}
    raw = data['premix_batch_size']
    if raw in (None, '', 0, '0'):
        return {'premix_batch_size': None, 'premix_batch_uom': None}
    try:
        size = Decimal(str(raw))
    except InvalidOperation:
        size = Decimal('-1')
    if not size.is_finite() or size < 0:
        raise InvalidBOMLine('Ukuran batch premix harus berupa angka lebih dari 0.')
    uom = (data.get('premix_batch_uom') or 'KG').strip().upper()
    if uom not in ('KG', 'LTR'):
        raise InvalidBOMLine('Satuan batch premix harus KG atau LTR.')
    return {'premix_batch_size': size, 'premix_batch_uom': uom}


@bom_management_bp.route('/boms', methods=['GET'])
@jwt_required()
@require_permission('bom.view')
def get_boms():
    """Get all BOMs with filtering and pagination"""
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 20, type=int)
        search = request.args.get('search', '')
        product_id = request.args.get('product_id', type=int)
        is_active = request.args.get('is_active', type=str)
        
        # Produk dan nama pembuat/penyetuju ikut diambil sekalian: tanpa ini
        # tiap baris menembak empat query sendiri, dan daftar 500 BOM butuh
        # hampir satu menit (2026-11-22).
        query = BillOfMaterials.query.options(
            joinedload(BillOfMaterials.product),
            joinedload(BillOfMaterials.created_by_user),
            joinedload(BillOfMaterials.approved_by_user),
            # BOMItem.total_cost melihat harga bahan/produknya, jadi dua
            # relasi itu ikut dimuat - kalau tidak, 1700 baris BOM berarti
            # 3400 query tambahan.
            selectinload(BillOfMaterials.items).selectinload(BOMItem.material),
            selectinload(BillOfMaterials.items).selectinload(BOMItem.product)
        )
        
        # Filter by product
        if product_id:
            query = query.filter_by(product_id=product_id)
        
        # Filter by active status
        if is_active == 'true':
            query = query.filter_by(is_active=True)
        elif is_active == 'false':
            query = query.filter_by(is_active=False)
        
        # Search
        if search:
            query = query.join(Product).filter(
                or_(
                    BillOfMaterials.bom_number.ilike(f'%{search}%'),
                    Product.code.ilike(f'%{search}%'),
                    Product.name.ilike(f'%{search}%')
                )
            )
        
        # Order by created date (newest first)
        query = query.order_by(desc(BillOfMaterials.created_at))
        
        # Paginate
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)
        
        boms = []
        for bom in pagination.items:
            boms.append({
                'id': bom.id,
                'bom_number': bom.bom_number,
                'product_id': bom.product_id,
                'product_code': bom.product.code if bom.product else None,
                'product_name': bom.product.name if bom.product else None,
                'version': bom.version,
                'is_active': bom.is_active,
                'effective_date': bom.effective_date.isoformat() if bom.effective_date else None,
                'expiry_date': bom.expiry_date.isoformat() if bom.expiry_date else None,
                'batch_size': float(bom.batch_size),
                'batch_uom': bom.batch_uom,
                'pack_per_carton': bom.pack_per_carton,
                **_batch_dict(bom),
                'notes': bom.notes,
                'total_materials': bom.total_materials,
                'total_cost': float(bom.total_cost) if bom.total_cost else 0,
                'created_by': bom.created_by_user.full_name if bom.created_by_user else None,
                'approved_by': bom.approved_by_user.full_name if bom.approved_by_user else None,
                'approved_at': bom.approved_at.isoformat() if bom.approved_at else None,
                'created_at': bom.created_at.isoformat() if bom.created_at else None,
                'updated_at': bom.updated_at.isoformat() if bom.updated_at else None
            })
        
        return jsonify({
            'boms': boms,
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page,
            'per_page': per_page
        }), 200
        
    except Exception as e:
        return jsonify(error_response(str(e), 500)), 500

@bom_management_bp.route('/boms/<int:bom_id>/rincian', methods=['GET'])
@jwt_required()
@require_permission('bom.view')
def bom_breakdown(bom_id):
    """The BOM opened down to its raw materials, for ?jumlah= units (default one batch)."""
    from utils.rincian_bom import rincian
    bom = db.session.get(BillOfMaterials, bom_id) or abort(404)
    jumlah = request.args.get('jumlah', type=float)
    if jumlah is not None and jumlah <= 0:
        return jsonify({'error': 'Jumlah harus lebih dari 0'}), 400
    return jsonify(rincian(bom, jumlah)), 200


@bom_management_bp.route('/boms/<int:bom_id>', methods=['GET'])
@jwt_required()
@require_permission('bom.view')
def get_bom_detail(bom_id):
    """Get detailed BOM with all items"""
    try:
        bom = db.session.get(BillOfMaterials, bom_id)
        if not bom:
            return jsonify(error_response('BOM not found', 404)), 404
        
        # Get BOM items
        items = []
        for item in bom.items:
            items.append({
                'id': item.id,
                'line_number': item.line_number,
                'material_id': item.material_id,
                'material_code': item.material.code if item.material else None,
                'material_name': item.material.name if item.material else None,
                'product_id': item.product_id,
                'product_code': item.product.code if item.product else None,
                'product_name': item.product.name if item.product else None,
                'conversion_factor': float(item.conversion_factor or 1),
                'quantity': float(item.quantity),
                'uom': item.uom,
                'scrap_percent': float(item.scrap_percent) if item.scrap_percent else 0,
                'unit_cost': float(item.unit_cost) if item.unit_cost else 0,
                'total_cost': float(item.total_cost) if item.total_cost else 0,
                'percentage': float(item.percentage) if item.percentage else 0,
                'is_critical': item.is_critical,
                'supplier_id': item.supplier_id,
                'lead_time_days': item.lead_time_days,
                'notes': item.notes
            })
        
        return jsonify({
            'bom': {
                'id': bom.id,
                'bom_number': bom.bom_number,
                'product_id': bom.product_id,
                'product_code': bom.product.code if bom.product else None,
                'product_name': bom.product.name if bom.product else None,
                'version': bom.version,
                'is_active': bom.is_active,
                'effective_date': bom.effective_date.isoformat() if bom.effective_date else None,
                'expiry_date': bom.expiry_date.isoformat() if bom.expiry_date else None,
                'batch_size': float(bom.batch_size),
                'batch_uom': bom.batch_uom,
                **_batch_dict(bom),
                'pack_per_carton': bom.pack_per_carton,
                'notes': bom.notes,
                'total_materials': bom.total_materials,
                'total_cost': float(bom.total_cost) if bom.total_cost else 0,
                'critical_materials': bom.critical_materials,
                'created_by': bom.created_by_user.full_name if bom.created_by_user else None,
                'approved_by': bom.approved_by_user.full_name if bom.approved_by_user else None,
                'approved_at': bom.approved_at.isoformat() if bom.approved_at else None,
                'created_at': bom.created_at.isoformat() if bom.created_at else None,
                'updated_at': bom.updated_at.isoformat() if bom.updated_at else None,
                'items': items
            }
        }), 200
        
    except Exception as e:
        return jsonify(error_response(str(e), 500)), 500

@bom_management_bp.route('/boms', methods=['POST'])
@jwt_required()
@require_permission('bom.create')
def create_bom():
    """Create new BOM"""
    try:
        data = request.get_json()
        user_id = get_jwt_identity()
        
        # Validate required fields
        if 'product_id' not in data:
            return jsonify(error_response('Product ID is required', 400)), 400
        
        # Check if product exists
        product = db.session.get(Product, data['product_id'])
        if not product:
            return jsonify(error_response('Product not found', 404)), 404
        
        # Check if active BOM exists. An alternate sits next to the main BOM, so it needs one.
        existing_bom = _main_bom(product.id)
        alternate = bool(data.get('is_alternate'))
        if alternate and not existing_bom:
            return jsonify(error_response('Produk ini belum punya BOM utama. Buat BOM utamanya dulu.', 400)), 400
        kind = (_alternate_fields(product.id, data.get('alternate_name'), data.get('notes')) if alternate
                else {'is_active': data.get('is_active', True), 'notes': data.get('notes')})

        if existing_bom and not alternate:
            return jsonify(error_response('Active BOM already exists for this product. Please deactivate it first or create a new version.', 400)), 400
        
        # Generate BOM number
        bom_number = generate_number('BOM', BillOfMaterials, 'bom_number')
        
        # Create BOM
        bom = BillOfMaterials(
            bom_number=bom_number,
            product_id=data['product_id'],
            version=data.get('version', '1.0'),
            **kind,
            effective_date=datetime.fromisoformat(data['effective_date']) if data.get('effective_date') else get_local_today(),
            batch_size=data.get('batch_size', 1),
            batch_uom=data.get('batch_uom', product.primary_uom),
            pack_per_carton=data.get('pack_per_carton', 1),
            **_premix_from(data),
            created_by=user_id,
            created_at=get_local_now()
        )
        db.session.add(bom)
        db.session.flush()
        
        _add_items(bom, data.get('items') or [])
        
        # Create history record
        history = BOMHistory(
            bom_id=bom.id,
            version=bom.version,
            change_type='created',
            change_description='BOM created',
            changed_by=user_id,
            changed_at=get_local_now()
        )
        db.session.add(history)
        
        db.session.commit()
        
        return success_response('BOM created successfully', {
            'bom_id': bom.id,
            'bom_number': bom.bom_number,
            'version': bom.version
        }), 201
        
    except InvalidBOMLine as e:
        db.session.rollback()
        return jsonify(error_response(str(e), 400)), 400
    except Exception as e:
        db.session.rollback()
        return jsonify(error_response(str(e), 500)), 500

@bom_management_bp.route('/boms/<int:bom_id>', methods=['PUT'])
@jwt_required()
@require_permission('bom.edit')
def update_bom(bom_id):
    """Update BOM - creates new version"""
    try:
        data = request.get_json()
        user_id = get_jwt_identity()
        
        # Get existing BOM
        old_bom = db.session.get(BillOfMaterials, bom_id)
        if not old_bom:
            return jsonify(error_response('BOM not found', 404)), 404
        
        # A save without `items` edits the header only: the new version keeps every line.
        items = data['items'] if 'items' in data else [_line_as_dict(i) for i in old_bom.items]
        if not items and old_bom.items:
            return jsonify(error_response('BOM harus punya minimal satu komponen.', 400)), 400

        main = _main_bom(old_bom.product_id)
        if old_bom.is_alternate:
            kind = _alternate_fields(old_bom.product_id, data.get('alternate_name', old_bom.alternate_name),
                                     data.get('notes', old_bom.notes), own_id=old_bom.id)
        elif main and main.id != old_bom.id:
            # Saving an old version used to leave the product with two active BOMs.
            return jsonify(error_response('Ini versi lama. Ubah BOM yang aktif, atau buat BOM alternatif.', 409)), 409
        else:
            kind = {'is_active': True, 'notes': data.get('notes', old_bom.notes)}

        # Deactivate old BOM
        old_bom.is_active = old_bom.is_alternate = False
        old_bom.expiry_date = get_local_today()
        
        # Create history for old BOM
        old_history = BOMHistory(
            bom_id=old_bom.id,
            version=old_bom.version,
            change_type='deactivated',
            change_description='Deactivated due to update',
            changed_by=user_id,
            changed_at=get_local_now(),
            snapshot_data={
                'bom_number': old_bom.bom_number,
                'version': old_bom.version,
                'items_count': len(old_bom.items),
                'total_cost': float(old_bom.total_cost) if old_bom.total_cost else 0
            }
        )
        db.session.add(old_history)
        
        # Increment version
        version_parts = old_bom.version.split('.')
        major = int(version_parts[0])
        minor = int(version_parts[1]) if len(version_parts) > 1 else 0
        new_version = f"{major}.{minor + 1}"
        
        # Generate new BOM number
        bom_number = generate_number('BOM', BillOfMaterials, 'bom_number')
        
        # Create new BOM
        new_bom = BillOfMaterials(
            bom_number=bom_number,
            product_id=old_bom.product_id,
            version=new_version,
            **kind,
            effective_date=get_local_today(),
            batch_size=data.get('batch_size', old_bom.batch_size),
            batch_uom=data.get('batch_uom', old_bom.batch_uom),
            pack_per_carton=data.get('pack_per_carton', old_bom.pack_per_carton),
            **_premix_from(data, old_bom),
            created_by=user_id,
            created_at=get_local_now()
        )
        db.session.add(new_bom)
        db.session.flush()
        
        _add_items(new_bom, items, previous=old_bom.items)
        
        # Create history for new BOM
        new_history = BOMHistory(
            bom_id=new_bom.id,
            version=new_version,
            change_type='updated',
            change_description=data.get('change_description', 'BOM updated'),
            changed_by=user_id,
            changed_at=get_local_now()
        )
        db.session.add(new_history)
        
        db.session.commit()
        
        return success_response('BOM updated successfully (new version created)', {
            'old_bom_id': old_bom.id,
            'old_version': old_bom.version,
            'new_bom_id': new_bom.id,
            'new_bom_number': new_bom.bom_number,
            'new_version': new_version
        })
        
    except InvalidBOMLine as e:
        db.session.rollback()
        return jsonify(error_response(str(e), 400)), 400
    except Exception as e:
        db.session.rollback()
        return jsonify(error_response(str(e), 500)), 500

@bom_management_bp.route('/boms/<int:bom_id>', methods=['DELETE'])
@jwt_required()
@require_permission('bom.delete')
def delete_bom(bom_id):
    """Delete BOM (soft delete - deactivate)"""
    try:
        user_id = get_jwt_identity()
        
        bom = db.session.get(BillOfMaterials, bom_id)
        if not bom:
            return jsonify(error_response('BOM not found', 404)), 404
        
        if bom.is_active and BillOfMaterials.query.filter_by(product_id=bom.product_id, is_alternate=True).count():
            return jsonify(error_response('BOM utama ini masih punya alternatif. Jadikan salah satu alternatifnya '
                                          'BOM utama dulu.', 409)), 409

        # Soft delete - deactivate
        bom.is_active = bom.is_alternate = False
        bom.expiry_date = get_local_today()
        
        # Create history record
        history = BOMHistory(
            bom_id=bom.id,
            version=bom.version,
            change_type='deleted',
            change_description='BOM deleted (deactivated)',
            changed_by=user_id,
            changed_at=get_local_now()
        )
        db.session.add(history)
        
        db.session.commit()
        
        return success_response('BOM deleted successfully')
        
    except Exception as e:
        db.session.rollback()
        return jsonify(error_response(str(e), 500)), 500

@bom_management_bp.route('/boms/<int:bom_id>/make-main', methods=['POST'])
@jwt_required()
@require_permission('bom.edit')
def make_main_bom(bom_id):
    """Swap an alternate with the main BOM. The former main BOM stays available as an alternate."""
    from models import WorkOrder
    try:
        bom = db.session.get(BillOfMaterials, bom_id)
        if not bom:
            return jsonify(error_response('BOM not found', 404)), 404
        if not bom.is_alternate:
            return jsonify(error_response('Hanya BOM alternatif yang bisa dijadikan BOM utama.', 409)), 409
        # Lock every BOM of the product: two swaps at once must not leave two main BOMs.
        rows = BillOfMaterials.query.filter_by(product_id=bom.product_id).with_for_update().all()
        main = next((b for b in rows if b.is_active), None)
        user_id, name = get_jwt_identity(), bom.alternate_name
        if main:
            # Open work orders on the main BOM keep the recipe they were issued with.
            WorkOrder.query.filter(
                WorkOrder.product_id == bom.product_id, WorkOrder.bom_id.is_(None),
                WorkOrder.status.notin_(('completed', 'cancelled', 'closed')),
            ).update({'bom_id': main.id}, synchronize_session=False)
            taken = {(b.alternate_name or '').lower() for b in rows if b.is_alternate and b.id != bom.id}
            old_name = f'BOM utama lama v{main.version}'
            if old_name.lower() in taken:
                old_name = f'{old_name} ({main.bom_number})'
            main.is_active, main.is_alternate, main.alternate_name = False, True, old_name
            main.notes = main.notes or f'BOM utama sampai {get_local_today():%d/%m/%Y}'
            db.session.flush()
        bom.is_active, bom.is_alternate, bom.alternate_name = True, False, None
        bom.expiry_date = None
        for b, text in ((bom, f'Alternatif "{name}" dijadikan BOM utama'), (main, 'BOM utama dijadikan alternatif')):
            if b:
                db.session.add(BOMHistory(bom_id=b.id, version=b.version, change_type='updated', change_description=text,
                                          changed_by=user_id, changed_at=get_local_now()))
        db.session.commit()
        return success_response('BOM utama diganti', {'bom_id': bom.id})
    except Exception as e:
        db.session.rollback()
        return jsonify(error_response(str(e), 500)), 500


@bom_management_bp.route('/boms/<int:bom_id>/items/<int:item_id>', methods=['DELETE'])
@jwt_required()
@require_permission('bom.delete')
def delete_bom_item(bom_id, item_id):
    """Delete a BOM item"""
    try:
        user_id = get_jwt_identity()
        
        # Check if BOM exists
        bom = db.session.get(BillOfMaterials, bom_id)
        if not bom:
            return jsonify(error_response('BOM not found', 404)), 404
        
        # Check if item exists
        item = BOMItem.query.filter_by(id=item_id, bom_id=bom_id).first()
        if not item:
            return jsonify(error_response('BOM item not found', 404)), 404
        
        # Delete the item
        db.session.delete(item)
        
        # Create history record
        history = BOMHistory(
            bom_id=bom.id,
            version=bom.version,
            change_type='item_deleted',
            change_description=f'Deleted item: {item.material.name if item.material else item.product.name}',
            changed_by=user_id,
            changed_at=get_local_now()
        )
        db.session.add(history)
        
        db.session.commit()
        
        return success_response('BOM item deleted successfully')
        
    except Exception as e:
        db.session.rollback()
        return jsonify(error_response(str(e), 500)), 500

@bom_management_bp.route('/boms/<int:bom_id>/history', methods=['GET'])
@jwt_required()
@require_permission('bom.view')
def get_bom_history(bom_id):
    """Get BOM version history"""
    try:
        bom = db.session.get(BillOfMaterials, bom_id)
        if not bom:
            return jsonify(error_response('BOM not found', 404)), 404
        
        # Get all history for this BOM
        history = BOMHistory.query.filter_by(bom_id=bom_id).order_by(desc(BOMHistory.changed_at)).all()
        
        history_data = []
        for h in history:
            history_data.append({
                'id': h.id,
                'version': h.version,
                'change_type': h.change_type,
                'change_description': h.change_description,
                'changed_by': h.changed_by_user.full_name if h.changed_by_user else None,
                'changed_at': h.changed_at.isoformat() if h.changed_at else None,
                'snapshot_data': h.snapshot_data
            })
        
        return jsonify({
            'bom_id': bom_id,
            'bom_number': bom.bom_number,
            'current_version': bom.version,
            'history': history_data
        }), 200
        
    except Exception as e:
        return jsonify(error_response(str(e), 500)), 500

@bom_management_bp.route('/boms/product/<int:product_id>/versions', methods=['GET'])
@jwt_required()
@require_permission('bom.view')
def get_product_bom_versions(product_id):
    """Get all BOM versions for a product"""
    try:
        product = db.session.get(Product, product_id)
        if not product:
            return jsonify(error_response('Product not found', 404)), 404
        
        # Get all BOMs for this product
        boms = BillOfMaterials.query.filter_by(product_id=product_id).order_by(desc(BillOfMaterials.created_at)).all()
        
        versions = []
        for bom in boms:
            versions.append({
                'id': bom.id,
                'bom_number': bom.bom_number,
                'version': bom.version,
                'is_active': bom.is_active,
                'is_alternate': bom.is_alternate,
                'alternate_name': bom.alternate_name,
                'effective_date': bom.effective_date.isoformat() if bom.effective_date else None,
                'expiry_date': bom.expiry_date.isoformat() if bom.expiry_date else None,
                'total_materials': bom.total_materials,
                'total_cost': float(bom.total_cost) if bom.total_cost else 0,
                'created_at': bom.created_at.isoformat() if bom.created_at else None
            })
        
        return jsonify({
            'product_id': product_id,
            'product_code': product.code,
            'product_name': product.name,
            'versions': versions,
            'total_versions': len(versions)
        }), 200
        
    except Exception as e:
        return jsonify(error_response(str(e), 500)), 500

@bom_management_bp.route('/boms/import-logs', methods=['GET'])
@jwt_required()
@require_permission('bom.view')
def get_import_logs():
    """Get BOM import history"""
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 20, type=int)
        
        pagination = BOMImportLog.query.order_by(desc(BOMImportLog.import_date)).paginate(
            page=page, per_page=per_page, error_out=False
        )
        
        logs = []
        for log in pagination.items:
            logs.append({
                'id': log.id,
                'import_date': log.import_date.isoformat() if log.import_date else None,
                'imported_by': log.imported_by_user.full_name if log.imported_by_user else None,
                'file_name': log.file_name,
                'products_added': log.products_added,
                'products_updated': log.products_updated,
                'materials_added': log.materials_added,
                'materials_updated': log.materials_updated,
                'boms_created': log.boms_created,
                'boms_updated': log.boms_updated,
                'status': log.status,
                'error_message': log.error_message
            })
        
        return jsonify({
            'logs': logs,
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        }), 200
        
    except Exception as e:
        return jsonify(error_response(str(e), 500)), 500
