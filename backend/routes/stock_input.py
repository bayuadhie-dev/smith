from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.auth_decorators import require_permission
from models import db
from models.warehouse import Inventory, InventoryMovement, WarehouseLocation
from models.product import Product, Material
from models.purchasing import Supplier
from utils.i18n import success_response, error_response
from utils import generate_number
from utils.inventory_helpers import record_inventory_transaction
from datetime import datetime, date
from sqlalchemy import func
from utils.timezone import get_local_now, get_local_today
from utils.finance_helpers import manual_stock_unit_cost, post_manual_stock_inflow_journal

stock_input_bp = Blueprint('stock_input', __name__)


def _product_lot(product_id, location_id, batch_number, expiry_date, user_id):
    """Stock row for one product batch at one location, created when missing.

    Products used to share a single row per location whatever batch was typed,
    so the number never reached the delivery note or the invoice and different
    batches were mixed. The QC status is part of the key: newly entered goods
    must not be added to a row that QC has already released."""
    from utils.inventory_helpers import resolve_initial_stock_status
    product = db.session.get(Product, product_id)
    if not product:
        raise ValueError('Produk tidak ditemukan')
    batch = (batch_number or '').strip() or None
    expiry = date.fromisoformat(str(expiry_date)[:10]) if expiry_date else None
    status = resolve_initial_stock_status('available', product=product)
    query = Inventory.query.filter_by(product_id=product_id, location_id=location_id,
                                      stock_status=status, is_active=True)
    query = (query.filter(Inventory.batch_number == batch) if batch
             else query.filter(func.coalesce(Inventory.batch_number, '') == ''))
    lot = query.with_for_update().first()
    if not lot:
        lot = Inventory(product_id=product_id, location_id=location_id, batch_number=batch,
                        stock_status=status, expiry_date=expiry, quantity_on_hand=0,
                        quantity_reserved=0, quantity_available=0, min_stock_level=0,
                        max_stock_level=0, is_active=True, created_by=user_id)
        db.session.add(lot)
        db.session.flush()
    elif expiry and lot.expiry_date and lot.expiry_date != expiry:
        raise ValueError(f'Batch {batch or "tanpa nomor"} sudah tercatat dengan kedaluwarsa '
                         f'{lot.expiry_date:%d-%m-%Y}, berbeda dengan yang diisi')
    elif expiry:
        lot.expiry_date = expiry
    return lot

@stock_input_bp.route('/stock-input', methods=['POST'])
@jwt_required()
@require_permission('inventory.create')
def create_stock_input():
    """Create manual stock input with multiple items"""
    try:
        data = request.get_json()
        user_id = int(get_jwt_identity())
        
        # Validate required fields
        if not data.get('items') or len(data['items']) == 0:
            return error_response('At least one stock item is required'), 400
        
        # Generate reference number if not provided
        reference_number = data.get('reference_number')
        if not reference_number:
            reference_number = generate_number('SI', InventoryMovement, 'reference_number')
        
        movement_date = datetime.fromisoformat(data['movement_date']).date() if data.get('movement_date') else get_local_today()
        
        created_movements = []
        
        # Process each stock item
        for item_data in data['items']:
            # Validate item data
            if not item_data.get('quantity') or item_data['quantity'] <= 0:
                continue
                
            if not item_data.get('location_id'):
                return error_response('Location is required for all items'), 400
            
            # Determine if it's product or material
            product_id = item_data.get('product_id')
            material_id = item_data.get('material_id')
            
            if not product_id and not material_id:
                return error_response('Either product_id or material_id is required'), 400
            
            # Get or create inventory record
            inventory = None
            if product_id:
                inventory = _product_lot(product_id, item_data['location_id'], item_data.get('batch_number'),
                                         item_data.get('expiry_date'), user_id)
            
            elif material_id:
                inventory = Inventory.query.filter_by(
                    material_id=material_id,
                    location_id=item_data['location_id'],
                    batch_number=item_data.get('batch_number')
                ).first()
                
                if not inventory:
                    from utils.inventory_helpers import resolve_initial_stock_status
                    # Create new inventory record for material
                    inventory = Inventory(
                        material_id=material_id,
                        location_id=item_data['location_id'],
                        quantity_on_hand=0,
                        quantity_reserved=0,
                        quantity_available=0,
                        min_stock_level=0,
                        max_stock_level=0,
                        batch_number=item_data.get('batch_number'),
                        stock_status=resolve_initial_stock_status('available', material=db.session.get(Material, material_id)),  # Material default status
                        supplier_batch=item_data.get('supplier_batch'),
                        is_active=True,
                        created_by=user_id
                    )
                    db.session.add(inventory)
                    db.session.flush()
            
            # Update inventory quantities
            quantity = float(item_data['quantity'])
            inventory.quantity_on_hand = float(inventory.quantity_on_hand or 0) + quantity
            inventory.quantity_available = float(inventory.quantity_available or 0) + quantity
            inventory.updated_at = get_local_now()
            
            # Create inventory movement record
            movement = record_inventory_transaction(
                transaction_type='stock_in',
                direction='in',
                quantity=quantity,
                product_id=product_id,
                material_id=material_id,
                to_location_id=item_data['location_id'],
                reference_number=reference_number,
                reference_type='manual_input',
                batch_number=inventory.batch_number if product_id else item_data.get('batch_number', ''),
                notes=item_data.get('notes', ''),
                unit_cost=manual_stock_unit_cost(product_id, material_id) or None,
                created_by=user_id
            )
            post_manual_stock_inflow_journal(movement, user_id, product_id=product_id, material_id=material_id)

            created_movements.append(movement)

        # No separate "header" movement record - this endpoint always crashed
        # (NotNullViolation on InventoryMovement.quantity) because that extra
        # row never had a real quantity to give it. The per-item movements
        # above already share reference_number, which is enough to look up
        # the whole batch together - removed rather than faked with quantity=0.

        db.session.commit()
        
        return success_response('Stock input created successfully', {
            'reference_number': reference_number,
            'total_items': len(created_movements),
            'movement_date': movement_date.isoformat()
        }), 201
        
    except ValueError as e:
        db.session.rollback()
        return error_response(str(e)), 400
    except Exception as e:
        db.session.rollback()
        return error_response(str(e)), 500

@stock_input_bp.route('/stock-input/history', methods=['GET'])
@jwt_required()
@require_permission('inventory.view')
def get_stock_input_history():
    """Get stock input history with pagination"""
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 20, type=int)
        search = request.args.get('search', '')
        
        query = InventoryMovement.query.filter(
            InventoryMovement.movement_type == 'stock_in',
            InventoryMovement.reference_type == 'manual_input'
        )
        
        if search:
            query = query.filter(
                db.or_(
                    InventoryMovement.reference_number.ilike(f'%{search}%'),
                    InventoryMovement.notes.ilike(f'%{search}%')
                )
            )
        
        movements = query.order_by(InventoryMovement.created_at.desc()).paginate(
            page=page, per_page=per_page, error_out=False
        )
        
        # Group movements by reference number
        grouped_movements = {}
        for movement in movements.items:
            ref_num = movement.reference_number
            if ref_num not in grouped_movements:
                grouped_movements[ref_num] = {
                    'reference_number': ref_num,
                    'movement_date': movement.movement_date.isoformat() if movement.movement_date else None,
                    'notes': movement.notes,
                    'created_at': movement.created_at.isoformat(),
                    'created_by': movement.created_by_user.username if movement.created_by_user else None,
                    'items': []
                }
            
            # Add item details if inventory exists
            if movement.inventory:
                item_info = {
                    'quantity': float(movement.quantity),
                    'batch_number': movement.batch_number,
                    'expiry_date': movement.expiry_date.isoformat() if movement.expiry_date else None,
                    'location_name': movement.inventory.location.location_code if movement.inventory.location else None
                }
                
                if movement.inventory.product:
                    item_info.update({
                        'item_type': 'product',
                        'item_name': movement.inventory.product.name,
                        'item_code': movement.inventory.product.code,
                        'uom': movement.inventory.product.primary_uom
                    })
                elif movement.inventory.material:
                    item_info.update({
                        'item_type': 'material',
                        'item_name': movement.inventory.material.name,
                        'item_code': movement.inventory.material.code,
                        'uom': movement.inventory.material.primary_uom
                    })
                
                grouped_movements[ref_num]['items'].append(item_info)
        
        return jsonify({
            'stock_inputs': list(grouped_movements.values()),
            'total': movements.total,
            'pages': movements.pages,
            'current_page': movements.page
        }), 200
        
    except Exception as e:
        return error_response(str(e)), 500

@stock_input_bp.route('/stock-input/validate-location', methods=['POST'])
@jwt_required()
@require_permission('inventory.create')
def validate_location_capacity():
    """Validate if location has enough capacity for stock input"""
    try:
        data = request.get_json()
        location_id = data.get('location_id')
        additional_quantity = float(data.get('quantity', 0))
        
        if not location_id:
            return error_response('Location ID is required'), 400
        
        location = db.session.get(WarehouseLocation, location_id)
        if not location:
            return error_response('Location not found'), 404
        
        # Calculate current usage
        current_usage = db.session.query(func.sum(Inventory.quantity_on_hand)).filter(
            Inventory.location_id == location_id,
            Inventory.is_active == True
        ).scalar() or 0
        
        available_capacity = location.capacity - current_usage
        
        return jsonify({
            'location_name': location.name,
            'zone_name': location.zone.name if location.zone else None,
            'total_capacity': float(location.capacity),
            'current_usage': float(current_usage),
            'available_capacity': float(available_capacity),
            'can_accommodate': additional_quantity <= available_capacity,
            'usage_percentage': (current_usage / location.capacity * 100) if location.capacity > 0 else 0
        }), 200
        
    except Exception as e:
        return error_response(str(e)), 500

@stock_input_bp.route('/stock-input/quick-add', methods=['POST'])
@jwt_required()
@require_permission('inventory.create')
def quick_stock_add():
    """Quick add single item to stock"""
    try:
        data = request.get_json()
        user_id = int(get_jwt_identity())
        
        # Validate required fields
        required_fields = ['quantity', 'location_id']
        for field in required_fields:
            if not data.get(field):
                return error_response(f'{field} is required'), 400
        
        product_id = data.get('product_id')
        material_id = data.get('material_id')
        
        if not product_id and not material_id:
            return error_response('Either product_id or material_id is required'), 400
        
        # Generate reference number
        reference_number = generate_number('QA', InventoryMovement, 'reference_number')
        
        # Get or create inventory record
        inventory = None
        if product_id:
            inventory = _product_lot(product_id, data['location_id'], data.get('batch_number'),
                                     data.get('expiry_date'), user_id)
        
        elif material_id:
            inventory = Inventory.query.filter_by(
                material_id=material_id,
                location_id=data['location_id']
            ).first()
            
            if not inventory:
                inventory = Inventory(
                    material_id=material_id,
                    location_id=data['location_id'],
                    quantity_on_hand=0,
                    quantity_reserved=0,
                    quantity_available=0,
                    is_active=True,
                    created_by=user_id
                )
                db.session.add(inventory)
                db.session.flush()
        
        # Update inventory
        quantity = float(data['quantity'])
        inventory.quantity_on_hand = float(inventory.quantity_on_hand or 0) + quantity
        inventory.quantity_available = float(inventory.quantity_available or 0) + quantity
        inventory.updated_at = get_local_now()
        
        # Create movement record
        movement = record_inventory_transaction(
            transaction_type='stock_in',
            direction='in',
            quantity=quantity,
            product_id=product_id,
            material_id=material_id,
            to_location_id=data['location_id'],
            reference_number=reference_number,
            reference_type='quick_add',
            batch_number=inventory.batch_number if product_id else data.get('batch_number', ''),
            notes=data.get('notes', 'Quick add via API'),
            unit_cost=manual_stock_unit_cost(product_id, material_id) or None,
            created_by=user_id
        )
        post_manual_stock_inflow_journal(movement, user_id, product_id=product_id, material_id=material_id)

        db.session.commit()
        
        return success_response('Stock added successfully', {
            'reference_number': reference_number,
            'new_stock_level': float(inventory.quantity_on_hand)
        }), 201
        
    except ValueError as e:
        db.session.rollback()
        return error_response(str(e)), 400
    except Exception as e:
        db.session.rollback()
        return error_response(str(e)), 500

@stock_input_bp.route('/stock-input/templates', methods=['GET'])
@jwt_required()
@require_permission('inventory.view')
def get_stock_input_templates():
    """Get common stock input templates"""
    try:
        # Get most frequently used materials
        frequent_materials = db.session.query(
            Material.id,
            Material.code,
            Material.name,
            Material.material_type,
            Material.primary_uom,
            func.count(InventoryMovement.id).label('usage_count')
        ).join(
            Inventory, Material.id == Inventory.material_id
        ).join(
            InventoryMovement, Inventory.id == InventoryMovement.inventory_id
        ).filter(
            InventoryMovement.movement_type == 'stock_in'
        ).group_by(
            Material.id
        ).order_by(
            func.count(InventoryMovement.id).desc()
        ).limit(10).all()
        
        # Get most frequently used locations
        frequent_locations = db.session.query(
            WarehouseLocation.id,
            WarehouseLocation.code,
            WarehouseLocation.name,
            WarehouseLocation.zone_id,
            func.count(InventoryMovement.id).label('usage_count')
        ).join(
            Inventory, WarehouseLocation.id == Inventory.location_id
        ).join(
            InventoryMovement, Inventory.id == InventoryMovement.inventory_id
        ).filter(
            InventoryMovement.movement_type == 'stock_in'
        ).group_by(
            WarehouseLocation.id
        ).order_by(
            func.count(InventoryMovement.id).desc()
        ).limit(5).all()
        
        return jsonify({
            'frequent_materials': [{
                'id': material.id,
                'code': material.code,
                'name': material.name,
                'material_type': material.material_type,
                'primary_uom': material.primary_uom,
                'usage_count': material.usage_count
            } for material in frequent_materials],
            'frequent_locations': [{
                'id': location.id,
                'code': location.code,
                'name': location.name,
                'zone_id': location.zone_id,
                'usage_count': location.usage_count
            } for location in frequent_locations]
        }), 200
        
    except Exception as e:
        return error_response(str(e)), 500
