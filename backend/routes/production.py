from flask import Blueprint, request, jsonify, send_file, current_app
import redis
import os
import json
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.auth_decorators import require_permission
from models import db, Machine, WorkOrder, ProductionRecord, BillOfMaterials, BOMItem, ProductionSchedule, Product, Employee
from models.ews import EWSPrediction
from models.production import RemainingStock
from models.work_order_bom import WorkOrderBOMItem
from models.product import Material
from models.product_excel_schema import ProductNew
from models.notification import Notification
from models.user import User
from models.warehouse import Inventory
from utils.i18n import success_response, error_response, get_message
from utils import generate_number
from utils.timezone import get_local_now, get_local_today, utc_to_local
from datetime import datetime, timedelta
import math
from sqlalchemy import func, and_, or_
from io import BytesIO

# Status mesin yang sah beserta artinya (dipakai juga di halaman Mesin):
# idle = siap, tidak sedang produksi | running = sedang jalan (otomatis dari SPK)
# maintenance = sedang dirawat (otomatis dari modul Perawatan) | breakdown = rusak
# offline = tidak dipakai
MACHINE_STATUSES = ('idle', 'running', 'maintenance', 'breakdown', 'offline')


def _valid_machine_status(value):
    v = (value or '').strip().lower()
    return v if v in MACHINE_STATUSES else None


def create_production_notification(user_ids, notification_type, category, title, message, reference_type=None, reference_id=None, priority='normal', action_url=None):
    """Create notifications for production events"""
    try:
        for user_id in user_ids:
            notification = Notification(
                user_id=user_id,
                notification_type=notification_type,
                category=category,
                title=title,
                message=message,
                reference_type=reference_type,
                reference_id=reference_id,
                priority=priority,
                action_url=action_url
            )
            db.session.add(notification)
        db.session.commit()
    except Exception as e:
        print(f"Error creating notification: {e}")

def get_supervisor_user_ids():
    """Get user IDs of all active users for notifications"""
    try:
        # Get all active users
        users = User.query.filter(User.is_active == True).all()
        return [u.id for u in users]
    except:
        return []

def get_product_name_from_new(product_code):
    """Get updated product name from ProductNew model"""
    if not product_code:
        return None
    product_new = ProductNew.query.filter_by(code=product_code).first()
    if product_new:
        return product_new.name
    return None

production_bp = Blueprint('production', __name__)

# ============= MACHINES =============
@production_bp.route('/machines', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def get_machines():
    """
    Get all active machines (cached for 10 minutes)
    ---
    tags:
      - Production
    summary: Get all machines
    description: Retrieve all active machines in the production system
    security:
      - BearerAuth: []
    responses:
      200:
        description: Machines retrieved successfully
        schema:
          type: object
          properties:
            machines:
              type: array
              items:
                type: object
                properties:
                  id:
                    type: integer
                  code:
                    type: string
                  name:
                    type: string
                  machine_type:
                    type: string
                  status:
                    type: string
                  location:
                    type: string
                  department:
                    type: string
      401:
        description: Unauthorized
      500:
        description: Server error
    """
    try:
        # Try to get from Redis cache (direct approach)
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            cached_data = r.get('production_machines_v2')
            if cached_data:
                return jsonify(json.loads(cached_data)), 200
        except Exception as cache_error:
            print(f"Redis cache error (using fallback): {cache_error}")
        
        machines = Machine.query.filter_by(is_active=True).all()
        from utils.machine_capacity import efisiensi_nyata_banyak
        from utils.timezone import get_local_today
        hari_ini = get_local_today()
        nyata = efisiensi_nyata_banyak([m.id for m in machines],
                                       hari_ini - timedelta(days=30), hari_ini)
        result = {
            'machines': [{
                'id': m.id,
                'code': m.code,
                'name': m.name,
                'machine_type': m.machine_type,
                'manufacturer': m.manufacturer,
                'model': m.model,
                'serial_number': m.serial_number,
                'status': m.status,
                'location': m.location,
                'department': m.department,
                'capacity_per_hour': float(m.capacity_per_hour) if m.capacity_per_hour else None,
                'capacity_uom': m.capacity_uom,
                # Dulu: float(m.efficiency) if m.efficiency else 100 - dua kolom
                # tetap yang tidak pernah dihitung dari apa pun, dan karena NULL
                # untuk semua mesin, API melaporkannya sebagai 100% (2026-12-02).
                # Sekarang dihitung dari catatan produksi shift 30 hari terakhir,
                # dan None kalau catatannya belum ada.
                'efficiency': (nyata.get(m.id) or {}).get('performa'),
                'availability': (nyata.get(m.id) or {}).get('ketersediaan'),
                'oee': (nyata.get(m.id) or {}).get('oee'),
                'mutu': (nyata.get(m.id) or {}).get('mutu'),
                'jumlah_shift_tercatat': (nyata.get(m.id) or {}).get('jumlah_shift', 0),
                'efisiensi_sebab': (nyata.get(m.id) or {}).get('sebab'),
                'last_maintenance': m.last_maintenance.isoformat() if m.last_maintenance else None,
                'next_maintenance': m.next_maintenance.isoformat() if m.next_maintenance else None,
                'installation_date': m.installation_date.isoformat() if m.installation_date else None,
                'notes': m.notes,
                'created_at': m.created_at.isoformat() if m.created_at else None,
                'updated_at': m.updated_at.isoformat() if m.updated_at else None
            } for m in machines]
        }
        
        # Cache for 10 minutes (600 seconds) - direct Redis
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            r.setex('production_machines_v2', 600, json.dumps(result))
        except Exception as cache_error:
            print(f"Redis cache set error (continuing without cache): {cache_error}")
        
        return jsonify(result), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@production_bp.route('/machines/<int:id>', methods=['GET', 'PUT'])
@jwt_required()
def get_or_update_machine(id):
    """
    Get or update machine by ID
    ---
    tags:
      - Production
    summary: Get or update machine
    description: Retrieve a specific machine by ID or update it
    security:
      - BearerAuth: []
    parameters:
      - in: path
        name: id
        required: true
        type: integer
        description: Machine ID
      - in: body
        name: body
        required: false
        schema:
          type: object
          properties:
            name:
              type: string
            status:
              type: string
            location:
              type: string
            department:
              type: string
    responses:
      200:
        description: Machine retrieved/updated successfully
        schema:
          type: object
          properties:
            id:
              type: integer
            code:
              type: string
            name:
              type: string
            machine_type:
              type: string
            status:
              type: string
      401:
        description: Unauthorized
      404:
        description: Machine not found
      500:
        description: Server error
    """
    try:
        machine = db.session.get(Machine, id)
        if not machine:
            return jsonify(error_response('api.error', error_code=404)), 404
        
        # Handle PUT request - update machine
        if request.method == 'PUT':
            data = request.get_json()
            print(f"=== UPDATE MACHINE {id} ===")
            print(f"Received data: {data}")
            
            if 'name' in data:
                machine.name = data['name']
            if 'code' in data:
                machine.code = data['code']
            if 'machine_type' in data:
                machine.machine_type = data['machine_type']
            if 'manufacturer' in data:
                machine.manufacturer = data['manufacturer']
            if 'model' in data:
                machine.model = data['model']
            if 'serial_number' in data:
                machine.serial_number = data['serial_number']
            if 'status' in data:
                status = _valid_machine_status(data['status'])
                if not status:
                    return jsonify({'error': f"Status mesin harus salah satu dari: {', '.join(MACHINE_STATUSES)}"}), 400
                machine.status = status
            if 'location' in data:
                machine.location = data['location']
            if 'department' in data:
                machine.department = data['department']
            # Handle both capacity and capacity_per_hour - prefer 'capacity' from form
            if 'capacity' in data and data['capacity']:
                machine.capacity_per_hour = data['capacity']
            elif 'capacity_per_hour' in data and data['capacity_per_hour']:
                machine.capacity_per_hour = data['capacity_per_hour']
            # Handle both uom and capacity_uom - prefer 'uom' from form
            if 'uom' in data and data['uom']:
                machine.capacity_uom = data['uom']
            elif 'capacity_uom' in data and data['capacity_uom']:
                machine.capacity_uom = data['capacity_uom']
            if 'notes' in data:
                machine.notes = data['notes']
            if 'specifications' in data:
                machine.specifications = data['specifications']
            if 'is_active' in data:
                machine.is_active = data['is_active']
            if 'maintenance_schedule' in data:
                machine.maintenance_schedule = data['maintenance_schedule']
            if 'machine_number' in data:
                machine.machine_number = data['machine_number'] if data['machine_number'] not in ('', None) else None

            if data.get('installation_date'):
                try:
                    date_str = data['installation_date']
                    if isinstance(date_str, str):
                        if 'T' in date_str:
                            machine.installation_date = datetime.fromisoformat(date_str.replace('Z', '+00:00')).date()
                        else:
                            machine.installation_date = datetime.strptime(date_str, '%Y-%m-%d').date()
                except:
                    pass
            
            db.session.commit()
            
            # Invalidate cache (direct Redis)
            try:
                redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
                r = redis.from_url(redis_url)
                r.delete('production_machines_v2')
                r.delete(f'machine_{id}')
            except Exception as cache_error:
                print(f"Redis cache invalidation error (continuing): {cache_error}")
            
            # Debug: show what was saved
            print(f"=== SAVED MACHINE {id} ===")
            print(f"name: {machine.name}")
            print(f"code: {machine.code}")
            print(f"machine_type: {machine.machine_type}")
            print(f"capacity_per_hour: {machine.capacity_per_hour}")
            print(f"location: {machine.location}")
            print(f"notes: {machine.notes}")
            
            return jsonify({'message': 'Machine updated successfully', 'machine_id': machine.id}), 200
            
        # Handle GET request - return machine details
        return jsonify({
            'machine': {
                'id': machine.id,
                'code': machine.code,
                'name': machine.name,
                'machine_type': machine.machine_type,
                'manufacturer': machine.manufacturer,
                'model': machine.model,
                'serial_number': machine.serial_number,
                'status': machine.status,
                'location': machine.location,
                'department': machine.department,
                # Include both field names for compatibility
                'capacity_per_hour': float(machine.capacity_per_hour) if machine.capacity_per_hour else 0,
                'capacity': float(machine.capacity_per_hour) if machine.capacity_per_hour else 0,
                'capacity_uom': machine.capacity_uom,
                'uom': machine.capacity_uom,
                'specifications': machine.specifications,
                'efficiency': float(machine.efficiency) if machine.efficiency else 100,
                'availability': float(machine.availability) if machine.availability else 100,
                'last_maintenance': machine.last_maintenance.isoformat() if machine.last_maintenance else None,
                'next_maintenance': machine.next_maintenance.isoformat() if machine.next_maintenance else None,
                'installation_date': machine.installation_date.isoformat() if machine.installation_date else None,
                'maintenance_schedule': machine.maintenance_schedule,
                'machine_number': machine.machine_number,
                'notes': machine.notes,
                'is_active': machine.is_active if machine.is_active is not None else True,
                'created_at': machine.created_at.isoformat() if machine.created_at else None,
                'updated_at': machine.updated_at.isoformat() if machine.updated_at else None
            }
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

# ─────────────────────────────────────────────
# JEJAK PRODUKSI (dari sisi produksi)
#
# PPIC bingung "SO yg turun otomatis ke produksi itu jalannya dari mana kemana"
# (2026-12-02). Panel di halaman SO menjawab satu SO; layar ini menjawab
# semuanya sekaligus, dan ADA DI MENU PRODUKSI - PPIC tidak perlu lewat modul
# Penjualan. Izinnya work_orders.view, bukan sales_orders.view, dan TIDAK ada
# satu pun nilai harga di jawabannya.
# ─────────────────────────────────────────────
@production_bp.route('/jejak-so', methods=['GET'])
@jwt_required()
@require_permission('work_orders.view')
def jejak_so_daftar():
    """Semua SO + kemajuan produksinya + pembagian kartonnya. Tanpa harga."""
    from utils.jejak_produksi import daftar_jejak

    try:
        dari = request.args.get('dari')
        sampai = request.args.get('sampai')
        return jsonify({'orders': daftar_jejak(
            status=request.args.get('status') or None,
            dari=datetime.fromisoformat(dari).date() if dari else None,
            sampai=datetime.fromisoformat(sampai).date() if sampai else None,
            batas=min(request.args.get('batas', 300, type=int), 1000),
        )}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@production_bp.route('/jejak-so/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('work_orders.view')
def jejak_so_satu(id):
    """Jejak satu SO untuk layar produksi. Tanpa harga."""
    from models.sales import SalesOrder
    from utils.jejak_produksi import jejak_so

    try:
        order = db.session.get(SalesOrder, id)
        if not order:
            return jsonify({'error': 'Sales Order tidak ditemukan'}), 404
        return jsonify(jejak_so(order)), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ─────────────────────────────────────────────
# KAPASITAS & EFISIENSI MESIN
#
# Kolom machines.capacity_per_hour/capacity_uom sudah lama ada tapi tidak pernah
# dibaca siapa pun, sementara daftar mesin memajang machines.efficiency dan
# availability - dua kolom berisi angka tetap yang tidak dihitung dari apa pun.
# Dibereskan 2026-12-02: kapasitas jadi isian yang berarti, efisiensinya
# dihitung dari catatan produksi shift, dan kalau datanya belum ada yang
# dikembalikan sebabnya - bukan 0, bukan 100.
# ─────────────────────────────────────────────
@production_bp.route('/machines/kapasitas', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def daftar_kapasitas_mesin():
    """Kapasitas terpasang tiap mesin + efisiensi rencana & nyata.

    ?dari=&sampai= membatasi rentang catatan produksi yang dihitung
    (bawaan: 30 hari terakhir).
    """
    from utils.machine_capacity import daftar_kapasitas
    from utils.timezone import get_local_today

    try:
        hari_ini = get_local_today()
        dari = request.args.get('dari')
        sampai = request.args.get('sampai')
        dari = datetime.fromisoformat(dari).date() if dari else hari_ini - timedelta(days=30)
        sampai = datetime.fromisoformat(sampai).date() if sampai else hari_ini
        if dari > sampai:
            return jsonify({'error': 'Tanggal "dari" melewati tanggal "sampai".'}), 400
        return jsonify({
            'dari': dari.isoformat(), 'sampai': sampai.isoformat(),
            'machines': daftar_kapasitas(dari, sampai),
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@production_bp.route('/machines/<int:id>/kapasitas', methods=['PUT'])
@jwt_required()
@require_permission('production.edit')
def simpan_kapasitas_mesin(id):
    """Isian kapasitas mesin: per jam, satuannya, target efisiensinya."""
    from utils.machine_capacity import ringkas_mesin, simpan_kapasitas
    from utils.timezone import get_local_today

    try:
        machine = Machine.query.get(id)
        if not machine:
            return jsonify({'error': 'Mesin tidak ditemukan'}), 404
        simpan_kapasitas(machine, request.get_json() or {})
        db.session.commit()
        hari_ini = get_local_today()
        return jsonify({'message': f'Kapasitas {machine.code} disimpan.',
                        'machine': ringkas_mesin(machine, hari_ini - timedelta(days=30), hari_ini)}), 200
    except ValueError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/machines', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def create_machine():
    """
    Create a new machine
    ---
    tags:
      - Production
    summary: Create new machine
    description: Create a new machine in the production system
    security:
      - BearerAuth: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required:
            - code
            - name
            - machine_type
          properties:
            code:
              type: string
            name:
              type: string
            machine_type:
              type: string
            manufacturer:
              type: string
            model:
              type: string
            status:
              type: string
            location:
              type: string
            department:
              type: string
    responses:
      201:
        description: Machine created successfully
        schema:
          type: object
          properties:
            message:
              type: string
            machine:
              type: object
      401:
        description: Unauthorized
      500:
        description: Server error
    """
    try:
        data = request.get_json()
        machine = Machine(
            code=data['code'],
            name=data['name'],
            machine_type=data['machine_type'],
            manufacturer=data.get('manufacturer'),
            model=data.get('model'),
            serial_number=data.get('serial_number'),
            status='idle',
            location=data.get('location'),
            capacity_per_hour=data.get('capacity_per_hour')
        )
        db.session.add(machine)
        db.session.commit()
        return jsonify({'message': 'Machine created', 'machine_id': machine.id}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@production_bp.route('/machines/<int:id>/update', methods=['PUT'])
@jwt_required()
@require_permission('production.edit')
def update_machine(id):
    try:
        machine = db.session.get(Machine, id)
        if not machine:
            return jsonify(error_response('api.error', error_code=404)), 404
            
        data = request.get_json()
        
        # Update machine fields
        if 'name' in data:
            machine.name = data['name']
        if 'machine_type' in data:
            machine.machine_type = data['machine_type']
        if 'manufacturer' in data:
            machine.manufacturer = data['manufacturer']
        if 'model' in data:
            machine.model = data['model']
        if 'serial_number' in data:
            machine.serial_number = data['serial_number']
        if 'status' in data:
            status = _valid_machine_status(data['status'])
            if not status:
                return jsonify({'error': f"Status mesin harus salah satu dari: {', '.join(MACHINE_STATUSES)}"}), 400
            machine.status = status
        if 'location' in data:
            machine.location = data['location']
        if 'department' in data:
            machine.department = data['department']
        if 'capacity_per_hour' in data:
            machine.capacity_per_hour = data['capacity_per_hour']
        if 'capacity_uom' in data:
            machine.capacity_uom = data['capacity_uom']
        if 'efficiency' in data:
            machine.efficiency = data['efficiency']
        if 'availability' in data:
            machine.availability = data['availability']
        if 'last_maintenance' in data:
            machine.last_maintenance = datetime.fromisoformat(data['last_maintenance']).date() if data['last_maintenance'] else None
        if 'next_maintenance' in data:
            machine.next_maintenance = datetime.fromisoformat(data['next_maintenance']).date() if data['next_maintenance'] else None
        if 'notes' in data:
            machine.notes = data['notes']
        if 'is_active' in data:
            machine.is_active = data['is_active']
            
        machine.updated_at = datetime.utcnow()
        
        db.session.commit()
        return jsonify(success_response('api.success')), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@production_bp.route('/machines/<int:id>/efficiency', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def get_machine_efficiency(id):
    """Get machine efficiency data for specific time period"""
    try:
        machine = db.session.get(Machine, id)
        if not machine:
            return jsonify(error_response('api.error', error_code=404)), 404
            
        start_date = request.args.get('start_date', (get_local_now() - timedelta(days=30)).isoformat())
        end_date = request.args.get('end_date', get_local_now().isoformat())
        
        start_dt = datetime.fromisoformat(start_date)
        end_dt = datetime.fromisoformat(end_date)
        
        # Get production records for the period
        records = ProductionRecord.query.filter(
            ProductionRecord.machine_id == id,
            ProductionRecord.production_date.between(start_dt, end_dt)
        ).all()
        
        # Calculate efficiency metrics
        total_produced = sum(float(r.quantity_produced) for r in records)
        total_good = sum(float(r.quantity_good) for r in records)
        total_scrap = sum(float(r.quantity_scrap) for r in records)
        total_downtime = sum(r.downtime_minutes for r in records)
        
        # Calculate efficiency percentages
        quality_rate = (total_good / total_produced * 100) if total_produced > 0 else 0
        scrap_rate = (total_scrap / total_produced * 100) if total_produced > 0 else 0
        
        # Theoretical capacity calculation (assume 8 hours per day)
        days_in_period = (end_dt - start_dt).days + 1
        theoretical_hours = days_in_period * 8 * 60  # in minutes
        actual_runtime = theoretical_hours - total_downtime
        availability_rate = (actual_runtime / theoretical_hours * 100) if theoretical_hours > 0 else 0
        
        # Overall Equipment Effectiveness (OEE)
        oee = (availability_rate * quality_rate * float(machine.efficiency or 100)) / 10000
        
        return jsonify({
            'machine_id': id,
            'machine_name': machine.name,
            'period': {
                'start': start_date,
                'end': end_date,
                'days': days_in_period
            },
            'production': {
                'total_produced': total_produced,
                'total_good': total_good,
                'total_scrap': total_scrap,
                'quality_rate': round(quality_rate, 2),
                'scrap_rate': round(scrap_rate, 2)
            },
            'availability': {
                'theoretical_hours': theoretical_hours / 60,  # convert to hours
                'total_downtime_hours': total_downtime / 60,
                'actual_runtime_hours': actual_runtime / 60,
                'availability_rate': round(availability_rate, 2)
            },
            'efficiency': {
                'performance_rate': float(machine.efficiency or 100),
                'oee': round(oee, 2)
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@production_bp.route('/machines/<int:machine_id>/detail', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def get_machine_detail(machine_id):
    """
    Get detailed info for a single machine: current/last work order,
    7-day OEE history, and current operator/shift info.
    ---
    tags:
      - Production
    summary: Machine detail (for Work Center modal)
    security:
      - BearerAuth: []
    responses:
      200:
        description: Machine detail retrieved successfully
      404:
        description: Machine not found
      500:
        description: Server error
    """
    try:
        from models.production import ShiftProduction

        machine = db.session.get(Machine, machine_id)
        if not machine:
            return jsonify({'error': 'Machine not found'}), 404

        # 1. Current or last work order on this machine
        current_wo = WorkOrder.query.filter_by(
            machine_id=machine_id, status='in_progress'
        ).order_by(WorkOrder.id.desc()).first()

        last_wo = None
        if not current_wo:
            last_wo = WorkOrder.query.filter_by(machine_id=machine_id).filter(
                WorkOrder.status.in_(['completed', 'in_progress'])
            ).order_by(WorkOrder.id.desc()).first()

        wo_to_show = current_wo or last_wo
        work_order_info = None
        if wo_to_show:
            work_order_info = {
                'id': wo_to_show.id,
                'wo_number': wo_to_show.wo_number,
                'product_name': wo_to_show.product.name if wo_to_show.product else None,
                'status': wo_to_show.status,
                'is_current': wo_to_show.status == 'in_progress',
            }

        # 2. 7-day OEE history (aggregate per day)
        today = get_local_now().date()
        week_ago = today - __import__('datetime').timedelta(days=6)
        daily_rows = db.session.query(
            ShiftProduction.production_date,
            func.avg(ShiftProduction.oee_score).label('avg_oee')
        ).filter(
            ShiftProduction.machine_id == machine_id,
            ShiftProduction.production_date >= week_ago,
            ShiftProduction.production_date <= today,
        ).group_by(ShiftProduction.production_date).order_by(ShiftProduction.production_date).all()

        oee_by_date = {row.production_date.isoformat(): round(float(row.avg_oee), 2) if row.avg_oee is not None else None
                       for row in daily_rows}
        oee_history = []
        for i in range(7):
            d = (week_ago + __import__('datetime').timedelta(days=i)).isoformat()
            oee_history.append({'date': d, 'oee_score': oee_by_date.get(d)})

        # 3. Current operator + shift info (most recent shift record today)
        latest_shift = ShiftProduction.query.filter_by(
            machine_id=machine_id, production_date=today
        ).order_by(ShiftProduction.id.desc()).first()

        operator_info = None
        if latest_shift:
            operator = db.session.get(Employee, latest_shift.operator_id) if latest_shift.operator_id else None
            operator_info = {
                'operator_name': operator.full_name if operator else None,
                'shift': latest_shift.shift,
                'production_date': latest_shift.production_date.isoformat(),
            }

        return jsonify({
            'machine': {
                'id': machine.id,
                'code': machine.code,
                'name': machine.name,
                'status': machine.status,
            },
            'work_order': work_order_info,
            'oee_history': oee_history,
            'current_operator': operator_info,
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-center-summary', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def get_work_center_summary():
    """
    Get Work Center dashboard summary: all machines with today's aggregated
    OEE and downtime breakdown from shift_productions.
    ---
    tags:
      - Production
    summary: Work Center summary (today)
    security:
      - BearerAuth: []
    responses:
      200:
        description: Work center summary retrieved successfully
      401:
        description: Unauthorized
      500:
        description: Server error
    """
    try:
        from models.production import ShiftProduction
        date_param = request.args.get('date')
        if date_param:
            try:
                target_date = datetime.strptime(date_param, '%Y-%m-%d').date()
            except ValueError:
                return jsonify({'error': 'Invalid date format, use YYYY-MM-DD'}), 400
        else:
            target_date = get_local_now().date()
        # Aggregate today's ShiftProduction rows per machine in a single query
        agg_rows = db.session.query(
            ShiftProduction.machine_id,
            func.avg(ShiftProduction.oee_score).label('avg_oee'),
            func.sum(ShiftProduction.downtime_mesin).label('downtime_mesin'),
            func.sum(ShiftProduction.downtime_operator).label('downtime_operator'),
            func.sum(ShiftProduction.downtime_material).label('downtime_material'),
            func.sum(ShiftProduction.downtime_design).label('downtime_design'),
            func.sum(ShiftProduction.downtime_others).label('downtime_others'),
            func.count(ShiftProduction.id).label('shift_count')
        ).filter(
            ShiftProduction.production_date == target_date,
            ShiftProduction.machine_id.isnot(None)
        ).group_by(ShiftProduction.machine_id).all()

        # Index aggregation results by machine_id for O(1) lookup
        agg_by_machine = {row.machine_id: row for row in agg_rows}

        machines = Machine.query.filter_by(is_active=True).all()

        result = {
            'date': target_date.isoformat(),
            'machines': []
        }

        for m in machines:
            agg = agg_by_machine.get(m.id)

            if agg:
                oee_score = round(float(agg.avg_oee), 2) if agg.avg_oee is not None else None
                downtime_mesin = int(agg.downtime_mesin or 0)
                downtime_operator = int(agg.downtime_operator or 0)
                downtime_material = int(agg.downtime_material or 0)
                downtime_design = int(agg.downtime_design or 0)
                downtime_others = int(agg.downtime_others or 0)
                shift_count = int(agg.shift_count or 0)
            else:
                oee_score = None
                downtime_mesin = downtime_operator = downtime_material = 0
                downtime_design = downtime_others = 0
                shift_count = 0

            total_downtime = (downtime_mesin + downtime_operator + downtime_material
                               + downtime_design + downtime_others)

            result['machines'].append({
                'id': m.id,
                'code': m.code,
                'name': m.name,
                'department': m.department,
                'status': m.status,
                'capacity_per_hour': float(m.capacity_per_hour) if m.capacity_per_hour else None,
                'capacity_uom': m.capacity_uom,
                'today_shift_count': shift_count,
                'oee_score': oee_score,
                'downtime': {
                    'mesin': downtime_mesin,
                    'operator': downtime_operator,
                    'material': downtime_material,
                    'design': downtime_design,
                    'others': downtime_others,
                    'total': total_downtime
                }
            })

        return jsonify(result), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ============= WORK ORDERS =============
@production_bp.route('/work-orders', methods=['GET'])
@jwt_required()
@require_permission('work_orders.view')
def get_work_orders():
    try:
        from models.production import ShiftProduction
        
        page = request.args.get('page', 1, type=int)
        per_page = min(request.args.get('per_page', 50, type=int), 1000)
        status = request.args.get('status')
        
        # Try cache for first page without filters (most common case)
        cache_key = f'production_work_orders_page{page}_per{per_page}_status{status or "all"}'
        if page == 1 and not status:
            try:
                redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
                r = redis.from_url(redis_url)
                cached_data = r.get(cache_key)
                if cached_data:
                    return jsonify(json.loads(cached_data)), 200
            except Exception as cache_error:
                print(f"Redis cache error (using fallback): {cache_error}")
        
        query = WorkOrder.query
        if status:
            statuses = [x.strip() for x in status.split(',') if x.strip()]
            query = query.filter(WorkOrder.status.in_(statuses)) if len(statuses) > 1 else query.filter_by(status=statuses[0] if statuses else status)
        
        wos = query.order_by(WorkOrder.created_at.desc()).paginate(page=page, per_page=per_page)
        
        # Bulk query: shift counts per WO to avoid N+1
        from sqlalchemy import func as sqla_func2
        wo_ids = [wo.id for wo in wos.items]
        shift_counts = {}
        if wo_ids:
            rows = db.session.query(
                ShiftProduction.work_order_id,
                sqla_func2.count(ShiftProduction.id).label('cnt')
            ).filter(ShiftProduction.work_order_id.in_(wo_ids)).group_by(ShiftProduction.work_order_id).all()
            shift_counts = {r.work_order_id: r.cnt for r in rows}

        result = []
        for wo in wos.items:
            quantity_good = float(wo.quantity_good) if wo.quantity_good else 0
            # Resolve pack_per_carton: WO field → BOM → 0
            ppc = 0
            if wo.pack_per_carton and int(wo.pack_per_carton) > 0:
                ppc = int(wo.pack_per_carton)
            elif wo.bom and wo.bom.pack_per_carton and int(wo.bom.pack_per_carton) > 1:
                ppc = int(wo.bom.pack_per_carton)

            result.append({
                'id': wo.id,
                'wo_number': wo.wo_number,
                'product_id': wo.product_id,
                'product_name': get_product_name_from_new(wo.product.code if wo.product else None) or (wo.product.name if wo.product else 'Unknown Product'),
                'quantity': float(wo.quantity) if wo.quantity else 0,
                'quantity_produced': float(wo.quantity_produced) if wo.quantity_produced else 0,
                'quantity_good': quantity_good,
                'status': wo.status,
                'priority': wo.priority or 'normal',
                'machine': wo.machine.name if wo.machine else None,
                'machine_name': wo.machine.name if wo.machine else None,
                'scheduled_start_date': wo.scheduled_start_date.isoformat() if wo.scheduled_start_date else None,
                'scheduled_end_date': wo.scheduled_end_date.isoformat() if wo.scheduled_end_date else None,
                'start_date': wo.scheduled_start_date.isoformat() if wo.scheduled_start_date else wo.created_at.isoformat() if wo.created_at else None,
                'shift_count': shift_counts.get(wo.id, 0),
                'pack_per_carton': ppc,
                'total_cartons': int(quantity_good // ppc) if ppc > 0 else 0,
                'batch_number': wo.batch_number,
            })
        
        # Summary counts across ALL work orders (not just current page)
        from sqlalchemy import func as sqla_func
        summary_query = db.session.query(
            sqla_func.count(WorkOrder.id).label('total'),
            sqla_func.count(sqla_func.nullif(WorkOrder.status != 'in_progress', True)).label('in_progress'),
            sqla_func.count(sqla_func.nullif(WorkOrder.status != 'completed', True)).label('completed'),
            sqla_func.coalesce(sqla_func.sum(WorkOrder.quantity_produced), 0).label('total_produced')
        ).first()
        
        response_data = {
            'work_orders': result,
            'total': wos.total,
            'page': page,
            'per_page': per_page,
            'pages': wos.pages,
            'summary': {
                'total': summary_query.total if summary_query else 0,
                'in_progress': summary_query.in_progress if summary_query else 0,
                'completed': summary_query.completed if summary_query else 0,
                'total_produced': float(summary_query.total_produced) if summary_query else 0
            }
        }
        
        # Cache for 2 minutes (120 seconds) - direct Redis
        if page == 1 and not status:
            try:
                redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
                r = redis.from_url(redis_url)
                r.setex(cache_key, 120, json.dumps(response_data))
            except Exception as cache_error:
                print(f"Redis cache set error (continuing without cache): {cache_error}")
        
        return jsonify(response_data), 200
    except Exception as e:
        print(f"Work orders error: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@production_bp.route('/work-orders/status-tracking', methods=['GET'])
@jwt_required()
@require_permission('work_orders.view')
def get_work_orders_status_tracking():
    """Get work orders with input status tracking"""
    try:
        from models.production import ShiftProduction
        
        # Get active work orders (not cancelled)
        wos = WorkOrder.query.filter(
            WorkOrder.status.in_(['draft', 'planned', 'in_progress', 'completed'])
        ).order_by(WorkOrder.created_at.desc()).all()
        
        result = []
        for wo in wos:
            # Get shift productions for this work order
            shift_prods = ShiftProduction.query.filter_by(work_order_id=wo.id).order_by(
                ShiftProduction.production_date.desc(),
                ShiftProduction.created_at.desc()
            ).all()
            
            total_shifts = len(shift_prods)
            last_input = shift_prods[0] if shift_prods else None
            
            # Determine input status
            if total_shifts == 0:
                input_status = 'not_started'
            elif wo.status == 'completed':
                input_status = 'completed'
            else:
                input_status = 'in_progress'
            
            # Calculate progress
            quantity = float(wo.quantity) if wo.quantity else 0
            quantity_good = float(wo.quantity_good) if wo.quantity_good else 0
            progress_percent = (quantity_good / quantity * 100) if quantity > 0 else 0
            
            result.append({
                'id': wo.id,
                'wo_number': wo.wo_number,
                'product_id': wo.product_id,
                'product_name': wo.product.name if wo.product else 'Unknown',
                'machine_name': wo.machine.name if wo.machine else None,
                'quantity': quantity,
                'quantity_produced': float(wo.quantity_produced) if wo.quantity_produced else 0,
                'quantity_good': quantity_good,
                'status': wo.status,
                'input_status': input_status,
                'progress_percent': round(progress_percent, 1),
                'total_shifts': total_shifts,
                'last_input_date': utc_to_local(last_input.created_at).isoformat() if last_input and last_input.created_at else None,
                'last_input_by': last_input.created_by_user.full_name if last_input and last_input.created_by_user else None,
                'created_at': utc_to_local(wo.created_at).isoformat() if wo.created_at else None,
                'start_date': wo.scheduled_start_date.isoformat() if wo.scheduled_start_date else None,
                'end_date': wo.scheduled_end_date.isoformat() if wo.scheduled_end_date else None,
                'approval_status': None  # Can be extended for approval tracking
            })
        
        return jsonify({'work_orders': result}), 200
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@production_bp.route('/work-orders/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('work_orders.view')
def get_work_order(id):
    """Get single work order detail"""
    try:
        wo = db.session.get(WorkOrder, id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404
        
        # Get pack_per_carton and consumption data from Product
        pack_per_carton = 0
        consumption_data = {
            'berat_kering_per_pack': 0,  # kg - for kain consumption (per pack)
            'volume_per_pack': 0,  # liter - for ingredient consumption (per pack)
            'berat_akhir_per_pack': 0,  # kg - for packaging & stiker consumption (per pack)
        }
        if wo.product_id:
            from models.production import BillOfMaterials
            from models.product import ProductPackaging
            
            active_bom = BillOfMaterials.query.filter_by(
                product_id=wo.product_id, 
                is_active=True
            ).first()
            # Only use BOM pack_per_carton if it's greater than 1 (meaningful value)
            if active_bom and active_bom.pack_per_carton and active_bom.pack_per_carton > 1:
                pack_per_carton = active_bom.pack_per_carton
            
            # Get consumption data from products_new table (has berat_kering, ingredient, pack_per_karton)
            # Try matching by product code first, then by product name
            product_code = wo.product.code if wo.product else None
            product_name = wo.product.name if wo.product else None
            product_new_data = None
            
            if product_code:
                product_new_data = db.session.execute(
                    db.text('SELECT berat_kering, ratio, ingredient, pack_per_karton FROM products WHERE code = :code'),
                    {'code': product_code}
                ).fetchone()
            
            # If not found by code, try matching by name (partial match)
            # Remove common prefixes like "WIP " for better matching
            if not product_new_data and product_name:
                search_name = product_name
                # Remove WIP prefix if present
                if search_name.upper().startswith('WIP '):
                    search_name = search_name[4:]
                
                # Prioritize @24 packaging (standard) over other variants like @6
                product_new_data = db.session.execute(
                    db.text("SELECT berat_kering, ratio, ingredient, pack_per_karton FROM products WHERE name LIKE :name ORDER BY CASE WHEN name LIKE '%@24' THEN 0 WHEN name LIKE '%@24%' THEN 1 ELSE 2 END, pack_per_karton DESC LIMIT 1"),
                    {'name': f'%{search_name}%'}
                ).fetchone()
            
            # Process product_new_data if found
            if product_new_data:
                berat_kering = float(product_new_data[0]) if product_new_data[0] else 0  # kg per karton
                ratio = float(product_new_data[1]) if product_new_data[1] else 0
                ingredient = float(product_new_data[2]) if product_new_data[2] else 0  # liter per karton
                packs = int(product_new_data[3]) if product_new_data[3] else 1
                
                # Always use packs from products_new as it's the most accurate source
                pack_per_carton = packs
                
                # Convert per karton to per pack
                consumption_data['berat_kering_per_pack'] = berat_kering / packs if packs > 0 else 0  # kg per pack
                consumption_data['volume_per_pack'] = ingredient / packs if packs > 0 else 0  # liter per pack
                consumption_data['ratio'] = ratio
                consumption_data['packs_per_karton'] = packs
                
                # Debug logging
                print(f"DEBUG: WorkOrder {wo.wo_number} - products_new data:")
                print(f"  - product_code: {product_code}")
                print(f"  - product_name: {product_name}")
                print(f"  - packs_per_karton: {packs}")
                print(f"  - berat_kering_per_karton: {berat_kering}")
                print(f"  - ingredient_per_karton: {ingredient}")
                print(f"  - berat_kering_per_pack: {consumption_data['berat_kering_per_pack']}")
                print(f"  - volume_per_pack: {consumption_data['volume_per_pack']}")
            
            # Fallback to ProductPackaging if products_new doesn't have data
            if not consumption_data['berat_kering_per_pack'] and not consumption_data['volume_per_pack']:
                packaging = ProductPackaging.query.filter_by(product_id=wo.product_id).first()
                if packaging:
                    packs = packaging.packs_per_karton or 1
                    if not pack_per_carton:
                        pack_per_carton = packs
                    
                    if packaging.berat_kering_per_karton:
                        consumption_data['berat_kering_per_pack'] = float(packaging.berat_kering_per_karton) / 1000 / packs  # gram to kg per pack
                    
                    if packaging.volume_per_pack:
                        consumption_data['volume_per_pack'] = float(packaging.volume_per_pack) / 1000  # ml to liter
                    
                    if packaging.berat_akhir_per_karton:
                        consumption_data['berat_akhir_per_pack'] = float(packaging.berat_akhir_per_karton) / 1000 / packs  # gram to kg per pack
                else:
                    # Final fallback - use default values if no data found
                    # This ensures waste calculation always works
                    from utils.helpers import get_setting_value
                    consumption_data['berat_kering_per_pack'] = get_setting_value('production.fallback_dry_weight', 0.8)
                    consumption_data['volume_per_pack'] = get_setting_value('production.fallback_liquid_volume', 0.5)
                    consumption_data['berat_akhir_per_pack'] = get_setting_value('production.fallback_final_weight', 1.2)
        
        # Build response safely
        response_data = {
            'id': wo.id,
            'wo_number': wo.wo_number,
                'product_id': wo.product_id,
            'product_id': wo.product_id,
            'product_name': get_product_name_from_new(wo.product.code if wo.product else None) or (wo.product.name if wo.product else 'Unknown Product'),
            'product_code': wo.product.code if wo.product else None,
            'product_material_type': wo.product.material_type if wo.product else None,
            'bom_id': wo.bom_id,
            'bom_number': wo.bom.bom_number if wo.bom else None,
            # Asal SPK ini. Dulu tidak dikirim sama sekali, jadi SPK yang turun
            # otomatis dari SO tampil sama saja dengan yang dibuat tangan -
            # PPIC tidak bisa tahu dari mana (2026-12-02).
            'sales_order_id': wo.sales_order_id,
            'sales_order_number': wo.sales_order.order_number if wo.sales_order else None,
            'production_plan_id': wo.production_plan_id,
            'production_plan_number': (wo.production_plan.plan_number
                                       if getattr(wo, 'production_plan', None) else None),
            'parent_wo_id': wo.parent_wo_id,
            'parent_wo_number': (db.session.get(WorkOrder, wo.parent_wo_id).wo_number
                                 if wo.parent_wo_id else None),
            'package_role': wo.package_role,
            'quantity': float(wo.quantity) if wo.quantity else 0,
            'quantity_produced': float(wo.quantity_produced) if wo.quantity_produced else 0,
            'quantity_good': float(wo.quantity_good) if wo.quantity_good else 0,
            'quantity_scrap': float(wo.quantity_scrap) if wo.quantity_scrap else 0,
            'uom': wo.uom,
            'status': wo.status,
            'priority': wo.priority,
            'source_type': getattr(wo, 'source_type', 'manual'),  # manual, from_bom, from_schedule
            'schedule_grid_id': getattr(wo, 'schedule_grid_id', None),
            'schedule_days': {},  # Will be populated if from_schedule
            'batch_number': getattr(wo, 'batch_number', None),
            'machine_id': wo.machine_id,
            'machine_name': wo.machine.name if wo.machine else None,
            'machine_default_speed': int(wo.machine.default_speed) if wo.machine and wo.machine.default_speed else 0,
            'pack_per_carton': pack_per_carton,
            'consumption_data': consumption_data,
            'scheduled_start_date': wo.scheduled_start_date.isoformat() if wo.scheduled_start_date else None,
            'scheduled_end_date': wo.scheduled_end_date.isoformat() if wo.scheduled_end_date else None,
            'actual_start_date': wo.actual_start_date.isoformat() if wo.actual_start_date else None,
            'actual_end_date': wo.actual_end_date.isoformat() if wo.actual_end_date else None,
            'notes': wo.notes,
            'created_at': wo.created_at.isoformat() if wo.created_at else None
        }
        
        # Add supervisor info safely
        if hasattr(wo, 'supervisor_id'):
            response_data['supervisor_id'] = wo.supervisor_id
            response_data['supervisor_name'] = wo.supervisor.full_name if wo.supervisor else None
        
        # Add BOM materials used for production
        # If bom_id is not set, try to find active BOM for this product
        bom_materials = []
        bom_to_use = wo.bom
        if not wo.bom_id and wo.product_id:
            from models.production import BillOfMaterials
            active_bom = BillOfMaterials.query.filter_by(
                product_id=wo.product_id,
                is_active=True
            ).first()
            if active_bom:
                bom_to_use = active_bom
                response_data['bom_id'] = active_bom.id
                response_data['bom_number'] = active_bom.bom_number
        
        if bom_to_use:
            # Get pack_per_karton from products_new first (by code or name), then BOM, then ProductPackaging
            packs_per_karton = 1
            product_code = wo.product.code if wo.product else None
            product_name = wo.product.name if wo.product else None
            
            # Try by code first
            if product_code:
                product_new_packs = db.session.execute(
                    db.text('SELECT pack_per_karton FROM products WHERE code = :code'),
                    {'code': product_code}
                ).fetchone()
                if product_new_packs and product_new_packs[0]:
                    packs_per_karton = int(product_new_packs[0])
            
            # Try by name if code didn't work
            if packs_per_karton == 1 and product_name:
                search_name = product_name
                # Remove WIP prefix if present
                if search_name.upper().startswith('WIP '):
                    search_name = search_name[4:]
                
                product_new_packs = db.session.execute(
                    db.text('SELECT pack_per_karton FROM products WHERE name LIKE :name ORDER BY LENGTH(name) LIMIT 1'),
                    {'name': f'%{search_name}%'}
                ).fetchone()
                if product_new_packs and product_new_packs[0]:
                    packs_per_karton = int(product_new_packs[0])
            
            if packs_per_karton == 1:
                if bom_to_use.pack_per_carton and bom_to_use.pack_per_carton > 1:
                    packs_per_karton = bom_to_use.pack_per_carton
                elif wo.product_id:
                    packaging = ProductPackaging.query.filter_by(product_id=wo.product_id).first()
                    if packaging and packaging.packs_per_karton:
                        packs_per_karton = packaging.packs_per_karton
            
            response_data['packs_per_karton'] = packs_per_karton
            
            for item in bom_to_use.items:
                # BOM quantity is per karton, convert to per pack
                qty_per_batch_per_pack = (float(item.quantity) / packs_per_karton) if item.quantity else 0
                
                material_info = {
                    'id': item.id,
                    'line_number': item.line_number,
                    'item_code': item.item_code,
                    'item_name': item.item_name,
                    'item_type': item.item_type,
                    'quantity_per_batch': round(qty_per_batch_per_pack, 6),  # per pack now
                    'quantity_per_karton': float(item.quantity) if item.quantity else 0,  # original per karton
                    'uom': item.uom,
                    'scrap_percent': float(item.scrap_percent) if item.scrap_percent else 0,
                    'is_critical': item.is_critical,
                    'unit_cost': float(item.unit_cost) if item.unit_cost else 0,
                }
                
                # Calculate required quantity based on WO quantity (in packs) and BOM per pack
                # WO quantity is in packs, BOM is now converted to per pack
                wo_quantity = float(wo.quantity) if wo.quantity else 0
                required_qty = qty_per_batch_per_pack * wo_quantity
                effective_qty = required_qty * (1 + (float(item.scrap_percent) / 100)) if item.scrap_percent else required_qty
                
                material_info['required_quantity'] = round(required_qty, 4)
                material_info['effective_quantity'] = round(effective_qty, 4)
                material_info['total_cost'] = round(effective_qty * (float(item.unit_cost) if item.unit_cost else 0), 2)
                
                bom_materials.append(material_info)
        
        response_data['bom_materials'] = bom_materials
        response_data['batch_size'] = float(bom_to_use.batch_size) if bom_to_use and bom_to_use.batch_size else None
        
        # Get schedule_days if WO is from schedule
        if response_data.get('source_type') == 'from_schedule' and response_data.get('schedule_grid_id'):
            from routes.schedule_grid import ScheduleGridItem
            import json
            schedule_item = db.session.get(ScheduleGridItem, response_data['schedule_grid_id'])
            if schedule_item and schedule_item.schedule_days:
                response_data['schedule_days'] = json.loads(schedule_item.schedule_days)
        
        return jsonify({'work_order': response_data}), 200
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@production_bp.route('/work-orders', methods=['POST'])
@jwt_required()
@require_permission('work_orders.create')
def create_work_order():
    try:
        # Invalidate cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            for key in r.scan_iter("production_work_orders_*"):
                r.delete(key)
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
        
        data = request.get_json()
        user_id = get_jwt_identity()
        
        wo_number = generate_number('WO', WorkOrder, 'wo_number')
        
        # Get UOM from data or from product
        uom = data.get('uom')
        if not uom:
            from models.product import Product
            product = db.session.get(Product, data['product_id'])
            uom = product.primary_uom if product else 'pcs'
        
        # Determine source_type: manual, from_bom, from_schedule
        source_type = data.get('source_type', 'manual')
        bom_id = data.get('bom_id')

        # Rencana #2 (2026-08-25, keputusan manajemen): kalau machine_id tidak diisi
        # manual, otomatis ambil dari mesin recipe default produk itu (ProductionRecipe.
        # is_default) - supaya WO ini langsung "kebaca" sama Batch Planning
        # (pembuatan batch mensyaratkan machine_id terisi & resep produk+mesin,
        # utamakan is_default). PPIC tetap bisa ganti machine_id manual di WO ini
        # kapan saja sebelum batch-nya dibuat.
        machine_id = data.get('machine_id')
        if not machine_id:
            from models.batch_scheduling import ProductionRecipe
            default_recipe = ProductionRecipe.query.filter_by(
                product_id=data['product_id'], is_default=True, is_active=True
            ).first()
            if default_recipe:
                machine_id = default_recipe.machine_id

        # Fase 7 audit fix (fix_report_2.md, 2026-10-01): no validation
        # existed anywhere for quantity <= 0 - a WO for 0 or negative units
        # silently got created. Found alongside the date-sequence gap below
        # while triaging test_production_validation_failures.
        if data.get('quantity') is not None and float(data['quantity']) <= 0:
            return jsonify({'error': 'quantity harus lebih besar dari 0'}), 400

        # No validation existed anywhere for scheduled_end_date being before
        # scheduled_start_date - a WO scheduled to finish before it starts
        # silently got created. Found while triaging
        # test_production_validation_failures, which already expected 400
        # here but got 500 (a separate issue - unrelated KeyError from a
        # wrong field name in that test's payload, fixed in the test).
        if data.get('scheduled_start_date') and data.get('scheduled_end_date'):
            start = datetime.fromisoformat(data['scheduled_start_date'])
            end = datetime.fromisoformat(data['scheduled_end_date'])
            if end < start:
                return jsonify({'error': 'scheduled_end_date tidak boleh lebih awal dari scheduled_start_date'}), 400

        wo = WorkOrder(
            wo_number=wo_number,
            product_id=data['product_id'],
            bom_id=bom_id,
            quantity=data['quantity'],
            uom=uom,
            pack_per_carton=data.get('pack_per_carton'),
            status='planned',
            priority=data.get('priority', 'normal'),
            source_type=source_type,  # manual, from_bom, from_schedule
            sales_order_id=data.get('sales_order_id'),
            machine_id=machine_id,
            scheduled_start_date=datetime.fromisoformat(data['scheduled_start_date']) if data.get('scheduled_start_date') else None,
            scheduled_end_date=datetime.fromisoformat(data['scheduled_end_date']) if data.get('scheduled_end_date') else None,
            notes=data.get('notes'),
            created_by=user_id
        )
        
        db.session.add(wo)
        db.session.flush()

        # Snapshot the master BOM into this WO right now, not whenever
        # (or if) someone later clicks "Copy BOM" manually - see
        # utils/bom_snapshot.py for why that gap mattered.
        from utils.bom_snapshot import snapshot_bom_to_work_order
        snapshot_bom_to_work_order(wo)

        # Soft overcommit check (2026-10-20) - see utils/material_overcommit_check.py
        # for why this is a warning, not a block: material availability was
        # never checked at WO-creation time at all before this, not even
        # against on-hand stock, let alone against what other open WOs
        # already need from the same scarce material.
        from utils.material_overcommit_check import check_material_overcommit
        overcommit_warnings = check_material_overcommit(wo.product_id, wo.quantity, exclude_wo_id=wo.id)

        # Paket pengerjaan: SPK pasangan (Ingredient/WIP/WIPC/WIPP/WASTE) disiapkan sebagai draf, urutan input bebas.
        package_wos = []
        if not data.get('skip_package') and wo.product:
            for field, role in (('ingredient_product_id', 'ingredient'), ('wip_product_id', 'wip'), ('wipc_product_id', 'wipc'),
                                ('wipp_product_id', 'wipp'), ('waste_product_id', 'waste')):
                pid = getattr(wo.product, field, None)
                if not pid:
                    continue
                child = WorkOrder(
                    wo_number=generate_number('WO', WorkOrder, 'wo_number'), product_id=pid, quantity=wo.quantity,
                    uom=(db.session.get(Product, pid).primary_uom if db.session.get(Product, pid) else wo.uom) or wo.uom,
                    status='planned', priority=wo.priority, source_type='manual', sales_order_id=wo.sales_order_id,
                    parent_wo_id=wo.id, package_role=role, created_by=user_id,
                    notes=f'Paket dari SPK {wo.wo_number} ({role.upper()}). Sesuaikan qty dengan hasil proses.')
                db.session.add(child)
                db.session.flush()
                try:
                    snapshot_bom_to_work_order(child)
                except Exception:
                    pass
                package_wos.append({'id': child.id, 'wo_number': child.wo_number, 'role': role})

        db.session.commit()

        # Invalidate WO list cache
        try:
            r = redis.from_url(os.getenv('REDIS_URL', 'redis://localhost:6379/0'))
            for key in r.scan_iter('production_work_orders_*'):
                r.delete(key)
        except Exception:
            pass

        return jsonify({
            'message': 'Work order created',
            'wo_id': wo.id,
            'wo_number': wo_number,
            'material_warnings': overcommit_warnings,
            'package_work_orders': package_wos,
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@production_bp.route('/work-orders/<int:id>', methods=['PUT'])
@jwt_required()
@require_permission('work_orders.edit')
def update_work_order(id):
    """Update work order"""
    try:
        # Invalidate cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            for key in r.scan_iter("production_work_orders_*"):
                r.delete(key)
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
        
        wo = db.session.get(WorkOrder, id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404
        
        data = request.get_json()
        force = data.get('force', False)
        
        # Only allow editing if status is planned or released, unless force
        if wo.status not in ['planned', 'released', 'in_progress'] and not force:
            return jsonify({'error': 'Cannot edit work order in current status'}), 400
        
        if 'product_id' in data:
            wo.product_id = data['product_id']
        if 'quantity' in data:
            wo.quantity = data['quantity']
        if 'priority' in data:
            wo.priority = data['priority']
        if 'machine_id' in data:
            wo.machine_id = data['machine_id']
        if 'sales_order_id' in data:
            wo.sales_order_id = data['sales_order_id']
        if 'uom' in data:
            wo.uom = data['uom']
        if 'pack_per_carton' in data:
            wo.pack_per_carton = data['pack_per_carton']
        # fix_report_3.md (2026-10-02): 'batch_number' was silently dropped
        # here - the PUT returned 200 success but the field never persisted,
        # same pattern as the Asset.machine_id bug (fix_report_2.md Fase 11).
        # Found while chasing an inventory-matching bug in shipping that
        # relies on WorkOrder.batch_number being settable.
        if 'batch_number' in data:
            wo.batch_number = data['batch_number']
        if 'scheduled_start_date' in data:
            wo.scheduled_start_date = datetime.fromisoformat(data['scheduled_start_date']) if data['scheduled_start_date'] else None
        if 'scheduled_end_date' in data:
            wo.scheduled_end_date = datetime.fromisoformat(data['scheduled_end_date']) if data['scheduled_end_date'] else None
        if 'notes' in data:
            wo.notes = data['notes']
        if 'status' in data:
            wo.status = data['status']
        
        # Reset production counts if requested
        if data.get('reset_production'):
            wo.quantity_produced = 0
            wo.quantity_good = 0
            wo.quantity_scrap = 0
        
        db.session.commit()
        return jsonify({'message': 'Work order updated'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@production_bp.route('/work-orders/<int:id>', methods=['DELETE'])
@jwt_required()
@require_permission('work_orders.delete')
def delete_work_order(id):
    """Delete work order"""
    try:
        # Invalidate cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            for key in r.scan_iter("production_work_orders_*"):
                r.delete(key)
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
        
        wo = db.session.get(WorkOrder, id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404
        
        force = request.args.get('force', 'false').lower() == 'true'
        
        # Import all related models
        from models.production import ShiftProduction, PackingList, PackingListItem, ProductionSchedule, ProductionApproval, ProductChangeover, WeeklyProductionPlanItem
        from models.wip_job_costing import WIPBatch, WIPStageMovement, JobCostEntry
        
        # Check if there are production records
        has_production = ProductionRecord.query.filter_by(work_order_id=id).first() is not None
        has_shift_production = ShiftProduction.query.filter_by(work_order_id=id).first() is not None
        
        if (has_production or has_shift_production) and not force:
            return jsonify({
                'error': 'Work order has production records. Use force=true to delete anyway.',
                'has_production': True
            }), 400
        
        # Always delete related records to avoid FK constraint errors
        # 1. Delete packing lists and their items FIRST
        packing_lists = PackingList.query.filter_by(work_order_id=id).all()
        for pl in packing_lists:
            PackingListItem.query.filter_by(packing_list_id=pl.id).delete()
            db.session.delete(pl)
        
        # 2. Delete WIP batches and their related records
        wip_batches = WIPBatch.query.filter_by(work_order_id=id).all()
        for wb in wip_batches:
            WIPStageMovement.query.filter_by(wip_batch_id=wb.id).delete()
            JobCostEntry.query.filter_by(wip_batch_id=wb.id).delete()
            db.session.delete(wb)
        
        # 3. Delete production approvals
        ProductionApproval.query.filter_by(work_order_id=id).delete()
        
        # 4. Delete production schedules
        ProductionSchedule.query.filter_by(work_order_id=id).delete()
        
        # 5. Handle product changeovers
        ProductChangeover.query.filter_by(from_work_order_id=id).delete()
        ProductChangeover.query.filter_by(to_work_order_id=id).update({'to_work_order_id': None})
        
        # 6. Update weekly plan items to remove WO reference
        WeeklyProductionPlanItem.query.filter_by(work_order_id=id).update({'work_order_id': None})

        # 6b. Hapus tautan forecast (kalau WO ini hasil bulk-convert dari Sales Forecast) -
        # ini SENGAJA dihapus, bukan cuma di-null-kan: begitu WO-nya hilang, kuota
        # forecast yang sudah "terkonversi" harus balik lagi (sel forecast kebuka lagi
        # buat diedit) - lihat SalesForecastGrid.tsx realizationStatus/isLocked.
        from models.sales import ForecastLineConversion
        ForecastLineConversion.query.filter_by(work_order_id=id).delete()
        
        # 7. Delete production records if force
        if force:
            ProductionRecord.query.filter_by(work_order_id=id).delete()
            # Delete EWSPrediction rows first (FK: ews_predictions -> shift_productions)
            sp_ids = [sp.id for sp in ShiftProduction.query.filter_by(work_order_id=id).with_entities(ShiftProduction.id).all()]
            if sp_ids:
                EWSPrediction.query.filter(EWSPrediction.shift_production_id.in_(sp_ids)).delete(synchronize_session=False)
            ShiftProduction.query.filter_by(work_order_id=id).delete()
        
        # 8. Recalculate machine efficiency after deleting ShiftProduction
        if wo.machine_id:
            machine = wo.machine
            if machine:
                # Get remaining ShiftProduction for this machine (last 30 days)
                from datetime import timedelta
                thirty_days_ago = datetime.utcnow().date() - timedelta(days=30)
                remaining_shifts = ShiftProduction.query.filter(
                    ShiftProduction.machine_id == machine.id,
                    ShiftProduction.production_date >= thirty_days_ago
                ).all()
                
                if remaining_shifts:
                    # Recalculate average efficiency and availability
                    total_efficiency = sum(float(sp.efficiency_rate or 0) for sp in remaining_shifts)
                    total_availability = sum(
                        (float(sp.actual_runtime or 0) / float(sp.planned_runtime) * 100) 
                        if sp.planned_runtime and sp.planned_runtime > 0 else 100 
                        for sp in remaining_shifts
                    )
                    machine.efficiency = round(total_efficiency / len(remaining_shifts), 2)
                    machine.availability = round(total_availability / len(remaining_shifts), 2)
                else:
                    # No remaining production data, reset to default
                    machine.efficiency = 100
                    machine.availability = 100
                machine.status = 'idle'
        
        db.session.delete(wo)
        db.session.commit()
        
        # Invalidate OEE cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            keys = r.keys('oee_daily_controller_*')
            if keys:
                r.delete(*keys)
            keys_records = r.keys('oee_records_*')
            if keys_records:
                r.delete(*keys_records)
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
            
        return jsonify({'message': 'Work order deleted successfully'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@production_bp.route('/work-orders/<int:id>/status', methods=['PUT'])
@jwt_required()
@require_permission('work_orders.edit')
def update_work_order_status(id):
    """Update work order status with auto warehouse integration"""
    try:
        from routes.production_integration import auto_deduct_materials, auto_receive_finished_goods
        
        wo = db.session.get(WorkOrder, id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404
        
        data = request.get_json()
        new_status = data.get('status')
        auto_deduct = data.get('auto_deduct', False)  # Default true for auto-deduction
        
        valid_statuses = ['planned', 'released', 'in_progress', 'completed', 'cancelled']
        if new_status not in valid_statuses:
            return jsonify({'error': f'Invalid status. Must be one of: {valid_statuses}'}), 400
        
        old_status = wo.status
        integration_results = {}

        # Update status
        wo.status = new_status

        # AUTO-RESERVE (Bagian 1 / B): when a WO transitions into 'released',
        # process the full FIFO-by-document-date backlog (SO/Plan/WO), not
        # just this one WO in isolation. Never blocks the status update.
        if new_status == 'released' and old_status != 'released':
            try:
                db.session.commit()
                from utils.auto_reserve import process_auto_reserve_queue
                process_auto_reserve_queue()
            except Exception as auto_reserve_error:
                print(f"Auto-reserve queue warning: {auto_reserve_error}")
        
        # Set timestamps based on status
        if new_status == 'in_progress' and not wo.actual_start_date:
            wo.actual_start_date = datetime.utcnow()
            if wo.machine:
                wo.machine.status = 'running'
            
            # AUTO-DEDUCT MATERIALS when starting production
            # Guard: skip if materials already issued (e.g. via /start endpoint)
            if auto_deduct and wo.bom_id:
                from models.material_issue import MaterialIssue
                existing_mi = MaterialIssue.query.filter_by(
                    work_order_id=id,
                    status='issued'
                ).first()
                
                if existing_mi:
                    integration_results['material_deduction'] = {
                        'success': True,
                        'message': f'Materials already issued via {existing_mi.issue_number}',
                        'transactions': [],
                        'skipped': True
                    }
                else:
                    user_id = get_jwt_identity()
                    success, message, data_result = auto_deduct_materials(id, user_id)
                    integration_results['material_deduction'] = {
                        'success': success,
                        'message': message,
                        'transactions': data_result if success else [],
                        'insufficient_materials': data_result if not success else []
                    }
                    
                    if not success:
                        # Rollback status change if material deduction fails
                        wo.status = old_status
                        wo.actual_start_date = None
                        db.session.rollback()
                        return jsonify({
                            'error': 'Cannot start production: Material shortage',
                            'details': integration_results['material_deduction']
                        }), 400
        
        elif new_status == 'cancelled' and old_status != 'cancelled':
            # Reverse any FIFO material deduction already issued for this WO -
            # previously cancelling a WO just set the status with no reversal,
            # so material issued before cancellation was permanently treated
            # as consumed even though production never happened.
            from models.material_issue import MaterialIssue
            from models.warehouse import Inventory, InventoryMovement
            from utils.inventory_helpers import record_inventory_transaction

            reversed_count = 0
            issues = MaterialIssue.query.filter(
                MaterialIssue.work_order_id == id,
                MaterialIssue.status.in_(['issued', 'partial'])
            ).all()
            for mi in issues:
                movements = InventoryMovement.query.filter_by(
                    reference_type='material_issue', reference_id=mi.id, movement_type='stock_out'
                ).all()
                for mv in movements:
                    inv = db.session.get(Inventory, mv.inventory_id)
                    if not inv:
                        continue
                    inv.quantity_on_hand = float(inv.quantity_on_hand) + float(mv.quantity)
                    inv.quantity_available = float(inv.quantity_available or 0) + float(mv.quantity)
                    inv.updated_at = datetime.utcnow()
                    reversal = record_inventory_transaction(
                        transaction_type='stock_in',
                        direction='in',
                        quantity=mv.quantity,
                        product_id=mv.product_id,
                        material_id=mv.material_id,
                        to_location_id=mv.location_id,
                        reference_number=wo.wo_number,
                        reference_type='wo_cancellation_reversal',
                        reference_id=wo.id,
                        batch_number=mv.batch_number,
                        lot_number=mv.lot_number,
                        unit_cost=mv.unit_cost,
                        total_cost=mv.total_cost,
                        notes=f'Reversal: WO {wo.wo_number} dibatalkan setelah material issue {mi.issue_number}',
                        created_by=get_jwt_identity()
                    )
                    reversed_count += 1
                mi.status = 'cancelled'
            integration_results['material_reversal'] = {
                'material_issues_reversed': len(issues),
                'inventory_movements_reversed': reversed_count
            }

        elif new_status == 'completed' and not wo.actual_end_date:
            wo.actual_end_date = datetime.utcnow()
            if wo.machine:
                wo.machine.status = 'idle'
            
            # AUTO-RECEIVE FINISHED GOODS when completing production
            if auto_deduct and wo.quantity_produced > 0:
                user_id = get_jwt_identity()
                qty_good = float(wo.quantity_good) if wo.quantity_good else float(wo.quantity_produced)
                success, message, inventory_id = auto_receive_finished_goods(id, qty_good, user_id)
                integration_results['finished_goods_receipt'] = {
                    'success': success,
                    'message': message,
                    'inventory_id': inventory_id,
                    'quantity_received': qty_good
                }
        
        db.session.commit()

        # Invalidate WO list cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            for key in r.scan_iter('production_work_orders_*'):
                r.delete(key)
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
        
        response = {
            'message': f'Work order status updated to {new_status}',
            'wo_number': wo.wo_number,
                'product_id': wo.product_id,
            'old_status': old_status,
            'new_status': new_status
        }
        
        if integration_results:
            response['integration_results'] = integration_results
        
        return jsonify(response), 200
        
    except Exception as e:
        db.session.rollback()
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@production_bp.route('/work-orders/<int:id>/production-records', methods=['GET'])
@jwt_required()
@require_permission('work_orders.view')
def get_work_order_production_records(id):
    """Get production records for a specific work order, plus same-machine records for shift usage"""
    try:
        from models.production import ShiftProduction
        wo = db.session.get(WorkOrder, id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404
        
        # Get this WO's records
        records = ProductionRecord.query.filter_by(work_order_id=id).order_by(ProductionRecord.production_date.desc()).all()
        
        # Also get ShiftProduction records from the same machine (for shift usage calculation)
        # ShiftProduction has planned_runtime, actual_runtime, idle_time that we need
        machine_shift_records = []
        if wo.machine_id:
            machine_shift_records = ShiftProduction.query.filter(
                ShiftProduction.machine_id == wo.machine_id,
            ).order_by(ShiftProduction.production_date.desc()).limit(100).all()
        
        def format_record(r):
            # Get product name from record's own product or WO's product
            product_name = None
            product_id = r.product_id
            if r.product:
                product_name = r.product.name
            elif r.work_order and r.work_order.product:
                product_name = r.work_order.product.name
                product_id = r.work_order.product_id
            
            return {
                'id': r.id,
                'work_order_id': r.work_order_id,
                'product_id': product_id,
                'product_name': product_name,
                'production_date': r.production_date.isoformat() if r.production_date else None,
                'shift': r.shift,
                'quantity_produced': float(r.quantity_produced) if r.quantity_produced else 0,
                'quantity_good': float(r.quantity_good) if r.quantity_good else 0,
                'quantity_reject': float(r.quantity_scrap) if r.quantity_scrap else 0,
                'setting_sticker': float(r.setting_sticker) if hasattr(r, 'setting_sticker') and r.setting_sticker else 0,
                'setting_packaging': float(r.setting_packaging) if hasattr(r, 'setting_packaging') and r.setting_packaging else 0,
                'downtime_minutes': r.downtime_minutes or 0,
                'operator_name': r.operator.full_name if r.operator else None,
                'notes': r.notes
            }
        
        def format_shift_record(sp):
            product_name = sp.product.name if sp.product else None
            return {
                'id': sp.id,
                'work_order_id': sp.work_order_id,
                'production_date': sp.production_date.isoformat() if sp.production_date else None,
                'shift': sp.shift,
                'sub_shift': sp.sub_shift,
                'quantity_good': float(sp.good_quantity) if sp.good_quantity else 0,
                'downtime_minutes': sp.downtime_minutes or 0,
                'runtime': sp.actual_runtime or 0,
                'average_time': sp.planned_runtime or 0,
                'idle_time': sp.idle_time or 0,
                'product_name': product_name,
            }
        
        return jsonify({
            'records': [format_record(r) for r in records],
            'machine_records': [format_shift_record(sp) for sp in machine_shift_records]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@production_bp.route('/work-orders/<int:id>/production-records', methods=['POST'])
@jwt_required()
@require_permission('work_orders.create')
def create_work_order_production_record(id):
    """Create production record for a work order and ShiftProduction for OEE tracking"""
    try:
        from models.production import ShiftProduction
        from models.wip_job_costing import WIPBatch, JobCostEntry, WIPWorkflowIntegration
        
        user_id = get_jwt_identity()
        wo = db.session.get(WorkOrder, id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404
        
        data = request.get_json()
        
        # Debug logging
        print(f"[DEBUG] Production record creation - WO ID: {id}")
        print(f"[DEBUG] Data keys: {list(data.keys()) if data else 'None'}")
        print(f"[DEBUG] Work Order: {wo.wo_number}, Status: {wo.status}")
        
        # Build downtime notes from entries
        downtime_entries = data.get('downtime_entries', [])
        downtime_notes = ''
        if downtime_entries:
            downtime_notes = '; '.join([
                f"{e.get('total_minutes', e.get('duration_minutes', 0))} menit - {e.get('reason', '')} [{e.get('category', 'others')}]" 
                for e in downtime_entries
            ])
        
        # Parse production date
        production_date = datetime.fromisoformat(data['production_date']).date() if data.get('production_date') else datetime.utcnow().date()
        
        # Get machine_id from work order or request data
        machine_id = wo.machine_id or data.get('machine_id')
        if not machine_id:
            return jsonify({'error': 'Machine ID is required for production record'}), 400

        # Fase 7 audit fix (fix_report_2.md, 2026-10-01): no validation
        # existed for negative quantity_good/quantity_reject/quantity_produced
        # or negative runtime - a production record reporting negative
        # output/runtime silently got accepted. Found while triaging
        # test_production_output_record_validation.
        for qty_field in ('quantity_produced', 'quantity_good', 'quantity_reject'):
            if data.get(qty_field) is not None and float(data[qty_field]) < 0:
                return jsonify({'error': f'{qty_field} tidak boleh negatif'}), 400
        if data.get('actual_runtime') is not None and float(data['actual_runtime']) < 0:
            return jsonify({'error': 'actual_runtime tidak boleh negatif'}), 400

        # fix_report_3.md (2026-10-02): reject/waste reported here used to
        # be a pure number (ShiftProduction.reject_quantity, wo.quantity_scrap)
        # with no physical trace at all - no Inventory row, no WasteRecord,
        # nothing to point to for "where did these 800 rejected pieces
        # actually go". Found via a real end-to-end production test.
        # Business rule (confirmed with owner before writing this code):
        # (1) reject qty must not exceed 2% of quantity_produced for this
        #     same call, (2) a reason is mandatory whenever reject > 0.
        #
        # fix_report_3.md Fase 20 (2026-10-05, CORRECTED - found via live
        # E2E verification): rule (1) was originally a HARD BLOCK (400,
        # nothing persisted) - but real production shifts genuinely DO
        # sometimes exceed 2% reject (machine fault, a bad raw-material lot,
        # etc.), and this made the ENTIRE shift's production data
        # (quantity_produced, quantity_good, downtime, everything) silently
        # unsaveable whenever that happened - not just the reject figure.
        # Operators had no way to record a real high-reject shift at all.
        # Re-confirmed with owner: downgraded to a non-blocking warning -
        # real data is never rejected over this threshold, 2% is now a
        # flag for QA/production to investigate, not a submission gate.
        # waste_reason is still mandatory whenever reject > 0 (that part of
        # the rule was never the problem - a reject number with literally no
        # stated reason is still a real data-quality gap).
        quantity_reject_input = float(data.get('quantity_reject', 0) or 0)
        quantity_produced_input = float(data.get('quantity_produced', 0) or 0)
        high_reject_warning = None
        if quantity_reject_input > 0:
            if not (data.get('waste_reason') or '').strip():
                return jsonify({'error': 'waste_reason wajib diisi kalau ada quantity_reject'}), 400
            if quantity_produced_input > 0:
                reject_percent = (quantity_reject_input / quantity_produced_input) * 100
                if reject_percent > 2.0:
                    high_reject_warning = (
                        f'Reject {reject_percent:.2f}% dari hasil produksi melebihi ambang batas 2% '
                        f'(Reject: {quantity_reject_input}, Produksi: {quantity_produced_input}) - '
                        f'data tetap disimpan, perlu ditinjau tim QA/produksi.'
                    )

        # Optional link to a Batch Scheduling ProductionBatch (2026-09-12) -
        # NULL/omitted preserves the exact legacy behavior (one WIPBatch per
        # WorkOrder total) for WOs/companies not using Batch Scheduling yet.
        # When given, this shift's output is attributed to that specific
        # scheduled batch (one machine, one shift-slot) instead of the WO as
        # a whole - see project_sap_alignment_survey memory.
        production_batch_id = data.get('production_batch_id')
        production_batch = None
        if production_batch_id:
            from models.batch_scheduling import ProductionBatch
            production_batch = db.session.get(ProductionBatch, production_batch_id)
            if not production_batch or production_batch.work_order_id != id:
                return jsonify({'error': 'production_batch_id tidak valid untuk work order ini'}), 400
        
        # Create production record
        # Use product_id from request if provided (for multi-product per shift)
        record_product_id = data.get('product_id') or wo.product_id
        
        record = ProductionRecord(
            work_order_id=id,
            machine_id=machine_id,
            product_id=record_product_id,  # Store product_id for multi-product per shift
            production_date=datetime.fromisoformat(data['production_date']) if data.get('production_date') else datetime.utcnow(),
            shift=data.get('shift', '1'),
            quantity_produced=data.get('quantity_produced', 0),
            quantity_good=data.get('quantity_good', 0),
            quantity_scrap=data.get('quantity_reject', 0),  # Model uses quantity_scrap
            downtime_minutes=data.get('downtime_minutes', 0),
            operator_id=data.get('operator_id'),
            notes=data.get('notes'),
            uom=data.get('uom', 'pcs')
        )
        
        # Store downtime entries as JSON in notes if needed
        if downtime_notes:
            record.notes = f"{data.get('notes', '')}\n\n[Downtime Details]\n{downtime_notes}".strip()

        # High-reject warning (see note above) - kept permanently on the
        # record itself, not just the one-time API response, so it's still
        # visible to anyone reviewing this shift's data later.
        if high_reject_warning:
            record.notes = f"{record.notes or ''}\n\n[PERINGATAN QA] {high_reject_warning}".strip()

        db.session.add(record)
        
        # Get downtime by category from request
        downtime_mesin = int(data.get('downtime_mesin', 0))
        downtime_operator = int(data.get('downtime_operator', 0))
        downtime_material = int(data.get('downtime_material', 0))
        downtime_design = int(data.get('downtime_design', 0))
        downtime_others = int(data.get('downtime_others', 0))
        total_downtime = int(data.get('downtime_minutes', 0))
        
        # Get quantities first (needed for runtime calculation)
        actual_qty = float(data.get('quantity_produced', 0))
        good_qty = float(data.get('quantity_good', 0))
        
        # Get average_time from request (manual input, default 510)
        average_time = int(data.get('average_time', 510))
        
        # Calculate runtime = Grade A / speed mesin
        machine_speed = int(data.get('machine_speed', 0))
        runtime = int(data.get('runtime', 0))
        if runtime == 0 and machine_speed > 0:
            runtime = int(round(good_qty / machine_speed))
        
        # Waktu tercatat = runtime + downtime
        waktu_tercatat = int(data.get('waktu_tercatat', runtime + total_downtime))
        
        # Waktu tidak tercatat = average_time - waktu_tercatat
        waktu_tidak_tercatat = int(data.get('waktu_tidak_tercatat', max(0, average_time - waktu_tercatat)))
        
        # Keep planned_runtime for backward compatibility
        shift_num = data.get('shift', '1')
        is_friday = production_date.weekday() == 4  # 4 = Friday
        from utils.helpers import get_setting_value
        default_runtime = int(get_setting_value('production.shift1_runtime_regular', 510))
        if shift_num in ['1', 'shift_1']:
            default_runtime = int(get_setting_value('production.shift1_runtime_friday', 540)) if is_friday else int(get_setting_value('production.shift1_runtime_regular', 510))
        elif shift_num in ['2', 'shift_2']:
            default_runtime = int(get_setting_value('production.shift2_runtime', 480))
        elif shift_num in ['3', 'shift_3']:
            default_runtime = int(get_setting_value('production.shift3_runtime', 450))
        
        planned_runtime = average_time  # Use average_time as planned_runtime
        actual_runtime = runtime  # Use calculated runtime as actual_runtime
        
        # Calculate quality rate
        quality_rate = (good_qty / actual_qty * 100) if actual_qty > 0 else 100

        # Calculate efficiency rate (100% - total loss from downtime)
        efficiency_rate = float(data.get('efficiency_rate', 100))

        # Calculate availability rate (Run Time / Planned Production Time -
        # standard OEE factor, this endpoint previously omitted it entirely
        # from oee_score, silently treating a WO with heavy downtime the
        # same as one with none as long as efficiency/quality looked fine).
        availability_rate = (actual_runtime / planned_runtime * 100) if planned_runtime > 0 else 100

        # Calculate OEE score = Availability x Efficiency x Quality (standard 3-factor OEE)
        oee_score = (availability_rate * efficiency_rate * quality_rate) / 10000
        
        # Calculate loss percentages
        def calc_loss(downtime_min, planned_min):
            return round((downtime_min / planned_min * 100), 2) if planned_min > 0 else 0
        
        loss_mesin = calc_loss(downtime_mesin, planned_runtime)
        loss_operator = calc_loss(downtime_operator, planned_runtime)
        loss_material = calc_loss(downtime_material, planned_runtime)
        loss_design = calc_loss(downtime_design, planned_runtime)
        loss_others = calc_loss(downtime_others, planned_runtime)
        
        # Shift times based on shift number and day
        # Shift 1: 06:30-15:00 (normal), 06:30-15:30 (Friday)
        # Shift 2: 15:00-23:00
        # Shift 3: 23:00-06:30
        shift_key = f"shift_{data.get('shift', '1')}"
        
        # Determine shift times based on day and shift
        if shift_num in ['1', 'shift_1']:
            shift_start_str = '06:30'
            shift_end_str = '15:30' if is_friday else '15:00'
        elif shift_num in ['2', 'shift_2']:
            shift_start_str = '15:00'
            shift_end_str = '23:00'
        elif shift_num in ['3', 'shift_3']:
            shift_start_str = '23:00'
            shift_end_str = '06:30'
        else:
            # Default to shift 1
            shift_start_str = '06:30'
            shift_end_str = '15:30' if is_friday else '15:00'
        
        shift_start = datetime.strptime(shift_start_str, '%H:%M').time()
        shift_end = datetime.strptime(shift_end_str, '%H:%M').time()
        
        # Create or update ShiftProduction for OEE tracking
        # Use product_id from request if provided (for multi-product per shift), otherwise use WO's product
        product_id = data.get('product_id') or wo.product_id
        
        shift_key_value = shift_key if shift_key.startswith('shift_') else f"shift_{data.get('shift', '1')}"
        
        # Double-click guard: skip if exact same record created within last 60 seconds
        from sqlalchemy import and_
        recent_dup = ShiftProduction.query.filter(
            and_(
                ShiftProduction.machine_id == machine_id,
                ShiftProduction.production_date == production_date,
                ShiftProduction.shift == shift_key_value,
                ShiftProduction.work_order_id == id,
                ShiftProduction.product_id == product_id,
                ShiftProduction.actual_quantity == actual_qty,
                ShiftProduction.good_quantity == good_qty,
                ShiftProduction.created_at >= datetime.utcnow() - timedelta(seconds=60)
            )
        ).first()
        
        if recent_dup:
            print(f"[DEBUG] Skipped duplicate ShiftProduction (same data within 60s) ID={recent_dup.id}")
            shift_production = recent_dup
        else:
            # CREATE new ShiftProduction (always new - allows same product multiple times per shift)
            # Get sub_shift from request (manual selection) - NULL means legacy/auto-detect
            sub_shift = data.get('sub_shift')  # 'a', 'b', 'c' or None
            
            shift_production = ShiftProduction(
                production_date=production_date,
                shift=shift_key_value,
                sub_shift=sub_shift,
                shift_start=shift_start,
                shift_end=shift_end,
                machine_id=machine_id,
                product_id=product_id,
                production_batch_id=production_batch_id,
                work_order_id=id,
                batch_number=data.get('batch_number') or wo.batch_number,  # From request or fallback to WO
                target_quantity=wo.quantity,
                actual_quantity=actual_qty,
                good_quantity=good_qty,
                reject_quantity=float(data.get('quantity_reject', 0)),
                rework_quantity=float(data.get('quantity_rework', 0)),
                setting_sticker=float(data.get('setting_sticker', 0)),
                setting_packaging=float(data.get('setting_packaging', 0)),
                uom=data.get('uom', 'pcs'),
                planned_runtime=planned_runtime,
                actual_runtime=actual_runtime,
                downtime_minutes=total_downtime,
                machine_speed=int(data.get('machine_speed', 0)),
                downtime_mesin=downtime_mesin,
                downtime_operator=downtime_operator,
                downtime_material=downtime_material,
                downtime_design=downtime_design,
                downtime_others=downtime_others,
                idle_time=int(data.get('idle_time', 0)),
                waktu_tidak_tercatat=int(data.get('waktu_tidak_tercatat', 0)),
                loss_mesin=loss_mesin,
                loss_operator=loss_operator,
                loss_material=loss_material,
                loss_design=loss_design,
                loss_others=loss_others,
                quality_rate=round(quality_rate, 2),
                efficiency_rate=round(efficiency_rate, 2),
                oee_score=round(oee_score, 2),
                operator_id=data.get('operator_id'),
                notes=data.get('notes'),
                issues=downtime_notes if downtime_notes else None,
                status='completed',
                created_by=user_id,
                early_stop=data.get('early_stop', False),
                early_stop_time=datetime.strptime(data.get('early_stop_time'), '%H:%M').time() if data.get('early_stop_time') else None,
                early_stop_reason=data.get('early_stop_reason'),
                early_stop_notes=data.get('early_stop_notes'),
                operator_reassigned=data.get('operator_reassigned', False),
                reassignment_task=data.get('reassignment_task'),
                reassignment_notes=data.get('reassignment_notes'),
                pack_per_carton=int(data.get('pack_per_carton', 0)) or (wo.pack_per_carton if wo.pack_per_carton else 0)
            )
            db.session.add(shift_production)
            print(f"[DEBUG] Created new ShiftProduction")
        
        # Update work order quantities - convert to float to avoid Decimal conflicts
        wo.quantity_produced = float(wo.quantity_produced or 0) + float(data.get('quantity_produced', 0))
        wo.quantity_good = float(wo.quantity_good or 0) + float(data.get('quantity_good', 0))
        wo.quantity_scrap = float(wo.quantity_scrap or 0) + float(data.get('quantity_reject', 0))

        # fix_report_3.md (2026-10-02): land reject qty in real Inventory
        # (stock_status='reject'), same pattern already used for GRN reject
        # (_resolve_grn_quarantine_location()) - keeps it in the warehouse
        # for a QC decision (existing /quarantine/<id>/destroy endpoint)
        # instead of just vanishing into a summary number. Validated above
        # (waste_reason required, <=2% of this call's own output).
        if quantity_reject_input > 0:
            from models.warehouse import Inventory, WarehouseZone, WarehouseLocation
            from utils.inventory_helpers import record_inventory_transaction
            reject_location = WarehouseLocation.query.join(WarehouseZone).filter(
                WarehouseZone.zone_type == 'reject'
            ).first()
            if reject_location:
                reject_inv = Inventory.query.filter_by(
                    product_id=record_product_id,
                    location_id=reject_location.id,
                    batch_number=data.get('batch_number') or wo.batch_number,
                    stock_status='reject',
                ).first()
                if not reject_inv:
                    reject_inv = Inventory(
                        product_id=record_product_id, location_id=reject_location.id,
                        batch_number=data.get('batch_number') or wo.batch_number,
                        quantity_on_hand=0, quantity_available=0, quantity_reserved=0,
                        stock_status='reject', is_active=True, created_by=user_id,
                    )
                    db.session.add(reject_inv)
                    db.session.flush()
                reject_inv.quantity_on_hand = float(reject_inv.quantity_on_hand or 0) + quantity_reject_input
                reject_inv.quantity_available = float(reject_inv.quantity_available or 0) + quantity_reject_input
                reject_inv.updated_at = get_local_now()

                record_inventory_transaction(
                    transaction_type='adjustment',
                    direction='in',
                    quantity=quantity_reject_input,
                    product_id=record_product_id,
                    to_location_id=reject_location.id,
                    batch_number=data.get('batch_number') or wo.batch_number,
                    reference_type='shift_production_reject',
                    reference_id=id,
                    notes=f"Reject dari produksi WO {wo.wo_number} - {data.get('waste_reason')}",
                    created_by=user_id,
                )

        # Calculate buffer stock (production exceeding target)
        buffer_stock_qty = 0
        if wo.quantity_good > wo.quantity:
            buffer_stock_qty = float(wo.quantity_good) - float(wo.quantity)
        
        # Add buffer stock to inventory as finished goods
        if buffer_stock_qty > 0:
            from models.warehouse import Inventory, InventoryMovement, WarehouseLocation, WarehouseZone
            from utils.inventory_helpers import record_inventory_transaction

            # Find or create inventory for this product
            # First try to find existing inventory for this product
            inventory = Inventory.query.filter_by(
                product_id=wo.product_id,
                stock_status='released'
            ).first()
            
            if not inventory:
                # Find a suitable location for finished goods
                fg_location = WarehouseLocation.query.join(
                    WarehouseZone, WarehouseLocation.zone_id == WarehouseZone.id
                ).filter(
                    WarehouseZone.material_type.in_(['finished_goods', 'all'])
                ).first()
                print(f"[DEBUG BUFFER STOCK] fg_location found: {fg_location}")
     
                if fg_location:
                    from utils.inventory_helpers import resolve_initial_stock_status
                    inventory = Inventory(
                        product_id=wo.product_id,
                        location_id=fg_location.id,
                        quantity_on_hand=0,
                        quantity_reserved=0,
                        quantity_available=0,
                        stock_status=resolve_initial_stock_status('released', product=wo.product),
                        is_active=True,
                        created_by=user_id
                    )
                    db.session.add(inventory)
                    db.session.flush()
                    print(f"[DEBUG BUFFER STOCK] inventory created with id: {inventory.id}, product_id: {inventory.product_id}, stock_status: {inventory.stock_status}")          
            if inventory:
                # Add buffer stock to inventory - convert to float to avoid Decimal conflicts
                inventory.quantity_on_hand = float(inventory.quantity_on_hand or 0) + float(buffer_stock_qty)
                inventory.quantity_available = float(inventory.quantity_available or 0) + float(buffer_stock_qty)
                inventory.updated_at = datetime.utcnow()

                # Cost basis for buffer stock (2026-10-22 fix) - this 'in'
                # transaction used to carry no unit_cost at all, so any later
                # shipment that drew down THIS inventory (found via fifo_helper's
                # most-recent-'in' lookup) silently got unit_cost=0, skipping
                # the COGS journal at sale time (same root cause class as the
                # Accurate warehouse-sync gap fixed earlier today - see
                # project_fsnindonesia_domain_vps_setup.md memory). Use the
                # WO's own BOM snapshot material cost (WorkOrderBOMItem,
                # already frozen at WO creation) as the per-unit basis - the
                # same real material cost this WO actually consumed.
                buffer_unit_cost = None
                bom_total_cost = db.session.query(
                    db.func.sum(WorkOrderBOMItem.total_cost_planned)
                ).filter(WorkOrderBOMItem.work_order_id == wo.id).scalar()
                if bom_total_cost and wo.quantity_good:
                    buffer_unit_cost = float(bom_total_cost) / float(wo.quantity_good)

                # Create inventory movement for buffer stock
                buffer_movement = record_inventory_transaction(
                    transaction_type='stock_in',
                    direction='in',
                    quantity=buffer_stock_qty,
                    product_id=inventory.product_id,
                    to_location_id=inventory.location_id,
                    reference_number=wo.wo_number,
                    reference_type='buffer_stock',
                    unit_cost=buffer_unit_cost,
                    total_cost=round(buffer_unit_cost * float(buffer_stock_qty), 2) if buffer_unit_cost else None,
                    notes=f'Buffer stock dari WO {wo.wo_number} - produksi melebihi target',
                    created_by=user_id
                )
            # Flush buffer stock changes now, in a controlled manner,
            # before any later query (e.g. Machine lookup) triggers autoflush
            db.session.flush()
        
        # Update machine efficiency and availability based on latest production
        machine = db.session.get(Machine, machine_id)
        if machine:
            machine.efficiency = round(efficiency_rate, 2)
            machine.availability = round((actual_runtime / planned_runtime * 100) if planned_runtime > 0 else 100, 2)
            machine.status = 'running' if wo.status == 'in_progress' else machine.status
        
        # ============= JOB COSTING INTEGRATION =============
        # Get or create WIP batch - scoped to the specific ProductionBatch
        # when one was given (granular, one WIPBatch per scheduled
        # machine/shift batch), else the legacy WO-wide single WIPBatch
        # (production_batch_id IS NULL keeps old WOs behaving exactly as
        # before - never matches a batch-scoped row and vice versa).
        wip_batch = WIPBatch.query.filter_by(work_order_id=id, production_batch_id=production_batch_id).first()
        if not wip_batch:
            batch_qty = float(production_batch.planned_qty) if production_batch else float(wo.quantity)
            wip_batch = WIPBatch(
                wip_batch_no=f"WIP-{wo.wo_number}" + (f"-B{production_batch_id}" if production_batch_id else ""),
                work_order_id=id,
                production_batch_id=production_batch_id,
                product_id=wo.product_id,
                current_stage='production',
                qty_started=batch_qty,
                qty_in_process=batch_qty,
                status='in_progress',
                machine_id=production_batch.machine_id if production_batch else machine_id,
                shift=data.get('shift', '1'),
                created_by=int(user_id)
            )
            db.session.add(wip_batch)
            db.session.flush()

        # Update WIP batch quantities. Legacy (no production_batch_id): use
        # the WO's own cumulative totals, exactly as before. Batch-scoped:
        # aggregate from ShiftProduction rows for THIS batch only, so
        # multiple batches on the same WO never share or double-count each
        # other's quantities.
        if production_batch_id:
            batch_good, batch_reject = db.session.query(
                func.coalesce(func.sum(ShiftProduction.good_quantity), 0),
                func.coalesce(func.sum(ShiftProduction.reject_quantity), 0),
            ).filter(ShiftProduction.production_batch_id == production_batch_id).one()
            wip_batch.qty_completed = float(batch_good)
            wip_batch.qty_rejected = float(batch_reject)
            wip_batch.qty_in_process = float(wip_batch.qty_started) - wip_batch.qty_completed - wip_batch.qty_rejected
        else:
            wip_batch.qty_completed = float(wo.quantity_good or 0)
            wip_batch.qty_rejected = float(wo.quantity_scrap or 0)
            wip_batch.qty_in_process = float(wo.quantity) - wip_batch.qty_completed - wip_batch.qty_rejected
        
        # Calculate labor cost (based on actual runtime and labor rate)
        from utils.helpers import get_setting_value
        db_labor_rate = get_setting_value('job_costing.labor_rate', 25000)
        labor_rate_per_hour = float(data.get('labor_rate') or db_labor_rate)
        labor_hours = actual_runtime / 60
        labor_cost = labor_hours * labor_rate_per_hour
        
        # Calculate overhead cost (machine cost per hour)
        db_overhead_rate = get_setting_value('job_costing.overhead_rate', 50000)
        overhead_rate_per_hour = float(data.get('overhead_rate') or db_overhead_rate)
        overhead_cost = labor_hours * overhead_rate_per_hour
        
        # Create job cost entry for labor
        if labor_cost > 0:
            labor_job_cost = JobCostEntry(
                job_cost_no=generate_number('JC', JobCostEntry, 'job_cost_no'),
                wip_batch_id=wip_batch.id,
                work_order_id=id,
                cost_type='labor',
                cost_category='direct_labor',
                description=f'Labor cost - Shift {data.get("shift", "1")} - {production_date}',
                quantity=labor_hours,
                unit_cost=labor_rate_per_hour,
                total_cost=labor_cost,
                allocation_basis='per_hour',
                allocation_rate=labor_rate_per_hour,
                cost_date=datetime.utcnow(),
                production_stage='production',
                shift=f'shift_{data.get("shift", "1")}',
                created_by=int(user_id)
            )
            db.session.add(labor_job_cost)
            # Convert to float to avoid Decimal conflicts
            wip_batch.labor_cost = float(wip_batch.labor_cost or 0) + float(labor_cost)
            _post_wip_cost_absorption_gl(labor_cost, 'payroll_expense', wo.wo_number, data.get('shift', '1'), 'labor', id, int(user_id))

        # Create job cost entry for overhead
        if overhead_cost > 0:
            overhead_job_cost = JobCostEntry(
                job_cost_no=generate_number('JC', JobCostEntry, 'job_cost_no'),
                wip_batch_id=wip_batch.id,
                work_order_id=id,
                cost_type='overhead',
                cost_category='machine_overhead',
                description=f'Machine overhead - {wo.machine.name if wo.machine else "N/A"} - {production_date}',
                quantity=labor_hours,
                unit_cost=overhead_rate_per_hour,
                total_cost=overhead_cost,
                allocation_basis='per_hour',
                allocation_rate=overhead_rate_per_hour,
                cost_date=datetime.utcnow(),
                production_stage='production',
                shift=f'shift_{data.get("shift", "1")}',
                created_by=int(user_id)
            )
            db.session.add(overhead_job_cost)
            # Convert to float to avoid Decimal conflicts
            wip_batch.overhead_cost = float(wip_batch.overhead_cost or 0) + float(overhead_cost)
            _post_wip_cost_absorption_gl(overhead_cost, 'beban_operasional', wo.wo_number, data.get('shift', '1'), 'overhead', id, int(user_id))
        
        # Update total WIP value
        wip_batch.update_wip_value()
        
        # Mark WIP as completed if work order is completed
        if wo.status == 'completed':
            wip_batch.status = 'completed'
            wip_batch.completed_at = datetime.utcnow()
        
        # ============= WIP STOCK FOR PACKING LIST =============
        # Add good quantity to WIP Stock ONLY for WIP products
        # FG products don't need WIP stock - their availability is calculated from WIP components via BOM
        from models.production import WIPStock, WIPStockMovement
        
        good_qty_produced = float(data.get('quantity_good', 0))
        is_wip_product = (wo.product and (
            wo.product.material_type == 'wip' or 
            (wo.product.name or '').startswith('WIP ')
        ))
        if good_qty_produced > 0 and is_wip_product:
            # Get pack_per_carton from products_new table (same as WorkOrder detail)
            pack_per_carton = 1
            product_code = wo.product.code if wo.product else None
            product_name = wo.product.name if wo.product else None
            
            if product_code:
                product_new_data = db.session.execute(
                    db.text('SELECT pack_per_karton FROM products WHERE code = :code'),
                    {'code': product_code}
                ).fetchone()
                if product_new_data and product_new_data[0]:
                    pack_per_carton = int(product_new_data[0])
            
            # Fallback: try by product name - prioritize standard @24 packaging
            if pack_per_carton == 1 and product_name:
                search_name = product_name
                if search_name.upper().startswith('WIP '):
                    search_name = search_name[4:]
                # First try exact match with @24 suffix (standard packaging)
                product_new_data = db.session.execute(
                    db.text("SELECT pack_per_karton FROM products WHERE name LIKE :name ORDER BY CASE WHEN name LIKE '%@24' THEN 0 WHEN name LIKE '%@24%' THEN 1 ELSE 2 END, pack_per_karton DESC LIMIT 1"),
                    {'name': f'%{search_name}%'}
                ).fetchone()
                if product_new_data and product_new_data[0]:
                    pack_per_carton = int(product_new_data[0])
            
            # Calculate cartons (full cartons only for WIP tracking)
            carton_qty = int(good_qty_produced / pack_per_carton) if pack_per_carton > 0 else 0
            pcs_qty = int(good_qty_produced)
            
            if carton_qty > 0 or pcs_qty > 0:
                # Get or create WIP stock for this product
                wip_stock = WIPStock.query.filter_by(product_id=wo.product_id).first()
                
                if not wip_stock:
                    wip_stock = WIPStock(
                        product_id=wo.product_id,
                        quantity_pcs=0,
                        quantity_carton=0,
                        pack_per_carton=pack_per_carton,
                        last_wo_number=wo.wo_number
                    )
                    db.session.add(wip_stock)
                    db.session.flush()
                
                # Update WIP stock quantities
                old_balance_pcs = wip_stock.quantity_pcs
                old_balance_carton = wip_stock.quantity_carton
                
                # Convert to float to avoid Decimal conflicts
                wip_stock.quantity_pcs = float(wip_stock.quantity_pcs or 0) + float(pcs_qty)
                wip_stock.quantity_carton = float(wip_stock.quantity_carton or 0) + float(carton_qty)
                wip_stock.last_wo_number = wo.wo_number
                wip_stock.last_updated_at = datetime.utcnow()
                
                # Create movement record
                wip_movement = WIPStockMovement(
                    wip_stock_id=wip_stock.id,
                    product_id=wo.product_id,
                    movement_type='in',
                    quantity_pcs=pcs_qty,
                    quantity_carton=carton_qty,
                    balance_pcs=wip_stock.quantity_pcs,
                    balance_carton=wip_stock.quantity_carton,
                    reference_type='work_order',
                    reference_id=wo.id,
                    reference_number=wo.wo_number,
                    notes=f'Hasil produksi shift {data.get("shift", "1")} - {production_date}',
                    created_by=user_id
                )
                db.session.add(wip_movement)
        # capture IDs before commit to avoid expired-object reload issues
        record_id = record.id
        shift_production_id = shift_production.id

        # ============= SPK NATIVE WAREHOUSE STAGE LOG =============
        # Native replacement for Accurate EJO's "MS" (masuk Gudang EPD) stage -
        # auto-logged from this same shift-input submission, no extra staff action.
        from models.spk import SPKWarehouseStageLog
        if good_qty_produced > 0:
            db.session.add(SPKWarehouseStageLog(
                work_order_id=id,
                stage='epd',
                quantity=good_qty_produced,
                source_type='shift_input',
                source_id=record_id,
            ))

        db.session.commit()

        if production_batch_id:
            from routes.production_input import _recalc_batch_progress
            _recalc_batch_progress(production_batch_id)

        from models.warehouse import Inventory as _Inv
        print(f"[DEBUG BUFFER STOCK] after commit - checking inventory count: {_Inv.query.filter_by(product_id=wo.product_id, stock_status='released').count()}")

        # ============= NOTIFICATIONS =============
        try:
            supervisor_ids = get_supervisor_user_ids()
            product_name = wo.product.name if wo.product else 'Unknown'
            
            # Notification for production input
            create_production_notification(
                user_ids=supervisor_ids,
                notification_type='info',
                category='production',
                title='Input Produksi Baru',
                message=f'Input produksi untuk {wo.wo_number} - {product_name}. Grade A: {good_qty:,.0f} pcs, Efisiensi: {efficiency_rate:.1f}%',
                reference_type='work_order',
                reference_id=wo.id,
                priority='normal',
                action_url=f'/app/production/work-orders/{wo.id}'
            )
            
            # Notification if work order completed
            if wo.status == 'completed':
                create_production_notification(
                    user_ids=supervisor_ids,
                    notification_type='success',
                    category='production',
                    title='Work Order Selesai',
                    message=f'Work Order {wo.wo_number} - {product_name} telah selesai. Total produksi: {wo.quantity_good:,.0f} pcs',
                    reference_type='work_order',
                    reference_id=wo.id,
                    priority='high',
                    action_url=f'/app/production/work-orders/{wo.id}'
                )
        except Exception as notif_err:
            print(f"Notification error (non-critical): {notif_err}")
        
        # Invalidate OEE cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            keys = r.keys('oee_daily_controller_*')
            if keys:
                r.delete(*keys)
            keys_records = r.keys('oee_records_*')
            if keys_records:
                r.delete(*keys_records)
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")

        return jsonify({
            'message': 'Production record created',
            'warnings': [high_reject_warning] if high_reject_warning else [],
            'record_id': record_id,
            'shift_production_id': shift_production_id,
            'work_order_progress': {
                'quantity_produced': float(wo.quantity_produced),
                'quantity_good': float(wo.quantity_good),
                'quantity_scrap': float(wo.quantity_scrap),
                'target_quantity': float(wo.quantity),
                'status': wo.status
            },
            'buffer_stock': {
                'quantity': buffer_stock_qty,
                'added_to_inventory': buffer_stock_qty > 0,
                'message': f'{buffer_stock_qty} unit ditambahkan ke stok barang jadi' if buffer_stock_qty > 0 else None
            },
            'oee_data': {
                'efficiency_rate': round(efficiency_rate, 2),
                'quality_rate': round(quality_rate, 2),
                'oee_score': round(oee_score, 2),
                'downtime_breakdown': {
                    'mesin': {'minutes': downtime_mesin, 'loss_pct': loss_mesin},
                    'operator': {'minutes': downtime_operator, 'loss_pct': loss_operator},
                    'material': {'minutes': downtime_material, 'loss_pct': loss_material},
                    'design': {'minutes': downtime_design, 'loss_pct': loss_design},
                    'others': {'minutes': downtime_others, 'loss_pct': loss_others}
                }
            },
            'job_costing': {
                'wip_batch_id': wip_batch.id,
                'wip_batch_no': wip_batch.wip_batch_no,
                'labor_cost': round(labor_cost, 2),
                'overhead_cost': round(overhead_cost, 2),
                'total_wip_value': round(wip_batch.total_wip_value, 2),
                'material_cost': round(wip_batch.material_cost, 2)
            }
        }), 201
    except Exception as e:
        db.session.rollback()
        # Detailed error logging for debugging
        import traceback
        error_detail = {
            'error': str(e),
            'type': type(e).__name__,
            'traceback': traceback.format_exc(),
            'data_keys': list(data.keys()) if 'data' in locals() else []
        }
        print(f"[ERROR] Production record creation failed: {error_detail}")
        return jsonify({'error': str(e), 'debug_info': error_detail}), 500

@production_bp.route('/work-orders/<int:id>/start', methods=['PUT'])
@jwt_required()
@require_permission('work_orders.edit')
def start_work_order(id):
    try:
        from models.material_issue import MaterialIssue, MaterialIssueItem
        from models.warehouse import Inventory, InventoryMovement
        from utils.inventory_helpers import record_inventory_transaction
        from models.production import BillOfMaterials
        from models.wip_job_costing import WIPBatch, JobCostEntry
        from models.product import Material
        
        user_id = int(get_jwt_identity())
        total_material_cost = 0  # Track total material cost
        
        wo = db.session.get(WorkOrder, id)
        if not wo:
            return jsonify(error_response('api.error', error_code=404)), 404

        # Auto-issue materials: prefer the frozen WO-specific snapshot
        # (WorkOrderBOMItem, see utils/bom_snapshot.py) over the live master
        # BOM. Before this, this endpoint always re-queried the live BOM
        # here regardless of what was snapshotted at WO creation - if the
        # master BOM was edited in between, this silently issued against
        # whatever the BOM happens to be *right now*, not what was true
        # when the WO was planned. WOs created before the 2026-10-16
        # snapshot fix have no snapshot rows, so they fall back to the live
        # BOM exactly as this endpoint always behaved for them.
        from models.work_order_bom import WorkOrderBOMItem
        snapshot_items = WorkOrderBOMItem.query.filter_by(
            work_order_id=id, production_batch_id=None, parent_item_id=None
        ).filter(WorkOrderBOMItem.material_id.isnot(None)).all()

        if snapshot_items:
            bom = True  # sentinel - only gates the block below, never dereferenced
            bom_items_to_issue = snapshot_items
        else:
            bom = BillOfMaterials.query.filter_by(product_id=wo.product_id, is_active=True).first()
            bom_items_to_issue = bom.items if bom else []

        if bom:
            # Check opname lock for all BOM materials before issuing
            from utils.opname_lock import check_opname_lock
            for bom_item in bom_items_to_issue:
                lock = check_opname_lock(material_id=bom_item.material_id)
                if lock['locked']:
                    return jsonify({'error': lock['message']}), 423
            
            # Check if material issue already exists (prevent double deduct)
            existing_mi = MaterialIssue.query.filter_by(
                work_order_id=id,
                status='issued'
            ).first()
            
            if not existing_mi:
                # Create and auto-issue materials
                issue_number = generate_number('MI', MaterialIssue, 'issue_number')
                
                mi = MaterialIssue(
                    issue_number=issue_number,
                    work_order_id=id,
                    issue_date=datetime.utcnow(),
                    requested_by=user_id,
                    approved_by=user_id,
                    issued_by=user_id,
                    status='issued',
                    priority='normal',
                    issue_type='production',
                    approved_date=datetime.utcnow(),
                    issued_date=datetime.utcnow(),
                    notes=f'Auto-issued when starting Work Order {wo.wo_number}'
                )
                db.session.add(mi)
                db.session.flush()
                
                # Issue materials from BOM (snapshot preferred - quantity_planned
                # is already correctly scaled to this WO; live BOMItem.quantity
                # still needs the *wo.quantity scaling it always needed).
                for idx, bom_item in enumerate(bom_items_to_issue, 1):
                    if hasattr(bom_item, 'quantity_planned') and bom_item.quantity_planned is not None:
                        required_qty = float(bom_item.quantity_planned)
                    else:
                        # UOM conversion (2026-10-20): bom_item.quantity is in
                        # this BOM line's own uom, not necessarily the
                        # material's stock-tracking UOM - see BOMItem.conversion_factor.
                        required_qty = float(bom_item.quantity) * float(wo.quantity) * float(bom_item.conversion_factor or 1)
                    
                    # Find inventory with stock
                    inventories = Inventory.query.filter(
                        Inventory.material_id == bom_item.material_id,
                        Inventory.quantity_on_hand > 0,
                        Inventory.is_active == True
                    ).order_by(Inventory.expiry_date.asc().nullslast()).all()
                    
                    remaining_to_issue = required_qty

                    # 2026-09-21: resolve material cost up front so it can be
                    # stamped on each batch's InventoryTransaction below
                    # (previously computed AFTER the movements were created,
                    # at line ~2464, and only ever used for MaterialIssueItem
                    # - the ledger itself never got a cost value).
                    material_for_cost = db.session.get(Material, bom_item.material_id)
                    unit_cost = float(material_for_cost.cost_per_unit) if material_for_cost and material_for_cost.cost_per_unit else 0

                    # Find production zone for transfer (if exists)
                    from models.warehouse import WarehouseZone, WarehouseLocation
                    production_zone = WarehouseZone.query.filter_by(
                        zone_type='production',
                        is_active=True
                    ).first()
                    production_location = None
                    if production_zone:
                        production_location = WarehouseLocation.query.filter_by(
                            zone_id=production_zone.id,
                            is_active=True
                        ).first()
                    
                    for inv in inventories:
                        if remaining_to_issue <= 0:
                            break
                        
                        issue_qty = min(float(inv.quantity_on_hand), remaining_to_issue)
                        source_location_id = inv.location_id
                        
                        # Deduct from source inventory
                        inv.quantity_on_hand = float(inv.quantity_on_hand) - issue_qty
                        if float(inv.quantity_available) >= issue_qty:
                            inv.quantity_available = float(inv.quantity_available) - issue_qty
                        inv.updated_at = datetime.utcnow()
                        
                        # If production location exists, create inventory there
                        if production_location:
                            # Check if inventory already exists in production location
                            prod_inv = Inventory.query.filter_by(
                                material_id=bom_item.material_id,
                                location_id=production_location.id,
                                batch_number=inv.batch_number
                            ).first()
                            
                            if prod_inv:
                                # Convert to float to avoid Decimal conflicts
                                prod_inv.quantity_on_hand = float(prod_inv.quantity_on_hand or 0) + float(issue_qty)
                                prod_inv.quantity_available = float(prod_inv.quantity_available or 0) + float(issue_qty)
                            else:
                                prod_inv = Inventory(
                                    material_id=bom_item.material_id,
                                    location_id=production_location.id,
                                    quantity_on_hand=issue_qty,
                                    quantity_available=issue_qty,
                                    batch_number=inv.batch_number,
                                    lot_number=inv.lot_number,
                                    work_order_id=id,
                                    stock_status='in_production',
                                    is_active=True
                                )
                                db.session.add(prod_inv)
                            
                            db.session.flush()

                            # Single transfer transaction: source -> production location
                            movement = record_inventory_transaction(
                                transaction_type='transfer',
                                direction='out',
                                quantity=issue_qty,
                                material_id=bom_item.material_id,
                                from_location_id=source_location_id,
                                to_location_id=production_location.id,
                                reference_number=issue_number,
                                reference_type='material_issue',
                                batch_number=inv.batch_number,
                                unit_cost=unit_cost or None,
                                total_cost=(unit_cost * issue_qty) if unit_cost else None,
                                notes=f'Transfer to production for WO {wo.wo_number}',
                                created_by=user_id
                            )
                        else:
                            # No production location configured - record as plain stock_out
                            movement = record_inventory_transaction(
                                transaction_type='transfer',
                                direction='out',
                                quantity=issue_qty,
                                material_id=bom_item.material_id,
                                from_location_id=source_location_id,
                                reference_number=issue_number,
                                reference_type='material_issue',
                                batch_number=inv.batch_number,
                                unit_cost=unit_cost or None,
                                total_cost=(unit_cost * issue_qty) if unit_cost else None,
                                notes=f'Transfer to production for WO {wo.wo_number}',
                                created_by=user_id
                            )

                        remaining_to_issue -= issue_qty

                    # Calculate material cost
                    issued_qty = required_qty - remaining_to_issue
                    item_cost = issued_qty * unit_cost
                    total_material_cost += item_cost
                    
                    # Create material issue item
                    item = MaterialIssueItem(
                        material_issue_id=mi.id,
                        line_number=idx,
                        material_id=bom_item.material_id,
                        description=bom_item.material.name if bom_item.material else '',
                        required_quantity=required_qty,
                        issued_quantity=issued_qty,
                        uom=bom_item.uom,
                        unit_cost=unit_cost,
                        total_cost=item_cost,
                        status='issued' if remaining_to_issue <= 0 else 'partial'
                    )
                    db.session.add(item)
        
        _log_wo_status_change(wo, 'in_progress', user_id=user_id, notes='Batch dikonfirmasi / produksi dimulai')
        wo.actual_start_date = datetime.utcnow()
        
        if wo.machine:
            wo.machine.status = 'running'
        
        # ============= CREATE WIP BATCH WITH MATERIAL COST =============
        wip_batch = WIPBatch.query.filter_by(work_order_id=id).first()
        if not wip_batch:
            wip_batch = WIPBatch(
                wip_batch_no=f"WIP-{wo.wo_number}",
                work_order_id=id,
                product_id=wo.product_id,
                current_stage='production',
                qty_started=float(wo.quantity),
                qty_in_process=float(wo.quantity),
                material_cost=total_material_cost,
                status='in_progress',
                machine_id=wo.machine_id,
                created_by=user_id
            )
            wip_batch.update_wip_value()
            db.session.add(wip_batch)
            db.session.flush()
            
            # Create job cost entry for material
            if total_material_cost > 0:
                material_job_cost = JobCostEntry(
                    job_cost_no=generate_number('JC', JobCostEntry, 'job_cost_no'),
                    wip_batch_id=wip_batch.id,
                    work_order_id=id,
                    cost_type='material',
                    cost_category='raw_material',
                    description=f'Material cost for WO {wo.wo_number}',
                    quantity=float(wo.quantity),
                    unit_cost=total_material_cost / float(wo.quantity) if wo.quantity > 0 else 0,
                    total_cost=total_material_cost,
                    allocation_basis='per_batch',
                    cost_date=datetime.utcnow(),
                    production_stage='material_issue',
                    created_by=user_id
                )
                db.session.add(material_job_cost)
        
        db.session.commit()
        return jsonify({
            'success': True,
            'message': 'Work order started and materials issued',
            'material_cost': round(total_material_cost, 2),
            'wip_batch_no': wip_batch.wip_batch_no if wip_batch else None
        }), 200
    except Exception as e:
        db.session.rollback()
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

def _post_wip_cost_absorption_gl(amount, expense_transaction_key, wo_number, shift, cost_label, work_order_id, user_id):
    """fix_report_3.md Fase 18 (2026-10-02): labor/overhead cost absorbed
    into WIPBatch (via create_work_order_production_record()'s per-shift
    job costing, above) never posted to GL anywhere - found right after
    fixing the raw-material GL gap (Fase 14), this is the same shape of
    gap for the OTHER half of manufacturing cost (labor + overhead), real
    money even when it comes from a flat SystemSetting rate rather than
    actual payroll data. Design (confirmed with owner): post per shift,
    standard absorption-costing entry - Dr Persediaan Barang Dalam Proses
    (WIP) / Cr the period expense account (payroll_expense for labor,
    beban_operasional for overhead) - reclassifies cost already counted as
    a period expense into capitalized WIP value, same direction as any
    textbook job-order costing system. Best-effort: never raises past the
    caller (this fires from deep inside a 300-line endpoint that must not
    fail over a missing account-default config), skips silently (not an
    error) if the expense account or the WIP account isn't configured."""
    if amount <= 0:
        return
    try:
        from models.finance import GlobalAccountDefault
        from models.approval_workflow import PendingJournalEntry
        from utils.finance_helpers import post_pending_journal

        wip_default = GlobalAccountDefault.query.filter_by(transaction_key='wip_persediaan').first()
        expense_default = GlobalAccountDefault.query.filter_by(transaction_key=expense_transaction_key).first()
        if not wip_default or not expense_default:
            return

        pending = PendingJournalEntry(
            workflow_id=None,
            entry_date=get_local_now().date(),
            description=f'Absorpsi biaya {cost_label} ke WIP - {wo_number} shift {shift}',
            reference=wo_number,
            lines=[
                {'account_id': wip_default.account_id, 'debit': float(amount), 'credit': 0,
                 'description': f'Biaya {cost_label} diserap ke WIP - {wo_number} shift {shift}'},
                {'account_id': expense_default.account_id, 'debit': 0, 'credit': float(amount),
                 'description': f'Reklasifikasi beban {cost_label} ke WIP - {wo_number} shift {shift}'},
            ],
            total_debit=float(amount),
            total_credit=float(amount),
            created_by=user_id,
        )
        db.session.add(pending)
        db.session.flush()
        post_pending_journal(pending.id, posted_by_user_id=user_id, reference_type='wip_cost_absorption', reference_id=work_order_id)
    except Exception as e:
        print(f"WIP cost absorption GL posting warning (non-fatal): {e}")


def _check_batch_closing_requirements(batch):
    """Gate for 'Tutup Batch' (partial closing, one ProductionBatch at a time -
    see design discussion: each batch = one physical production event, the
    SMITH equivalent of Accurate's per-event Finished Good Slip). Checks
    actual material consumption for THIS batch's own WorkOrderBOMItem rows -
    packing list stays a WO-level check (PackingListItem.batch_mixing is
    free-text from OCR/manual entry, not a reliable FK to ProductionBatch.id,
    so it can't be split per-batch here without a data-model change nobody
    asked for). Return (ok: bool, missing: list[str])."""
    missing = []

    bom_items = WorkOrderBOMItem.query.filter_by(
        work_order_id=batch.work_order_id, production_batch_id=batch.id
    ).filter(WorkOrderBOMItem.item_type != 'wip_sub_assembly').all()
    unfilled = [i for i in bom_items if i.quantity_actual is None]
    if unfilled:
        missing.append(f'Pemakaian bahan aktual belum diisi untuk {len(unfilled)} item BOM batch ini')
    if not bom_items:
        missing.append('Belum ada rincian bahan aktual untuk batch ini - buka tab Bahan Aktual dan expand BOM dulu')

    # fix_report_3.md (2026-10-02, found via real production E2E testing):
    # the check above only verifies quantity_actual was TYPED IN somewhere -
    # it says nothing about whether that material was ever physically
    # issued from the warehouse (MaterialIssue/MaterialIssueItem). A batch
    # could reach 'Tutup Batch' - and from there the whole WO through
    # 'Selesaikan SPK' to shipped+invoiced - while every raw material for it
    # sat at MaterialIssue.status='approved'/issued_quantity=0 the entire
    # time (confirmed reproducible: a real WO completed, shipped and got
    # paid for before any of its 13 BOM materials ever left the warehouse).
    # Added: every MaterialIssue tied to this batch must have each item's
    # issued_quantity cover its required_quantity. Compared with a small
    # tolerance (not item.is_fully_issued's strict >=) because issued_quantity
    # accumulates via float arithmetic in issue_materials() and can land a
    # hair below required_quantity from pure floating-point rounding even
    # when the full quantity was issued in substance - MaterialIssueItem.
    # status is NOT trusted here for the same reason (see fix_report_3.md
    # for the separate 'issued_quantity==required_quantity but status stuck
    # at partial' finding this surfaced).
    from models.material_issue import MaterialIssue, MaterialIssueItem

    batch_issues = MaterialIssue.query.filter_by(production_batch_id=batch.id).filter(
        MaterialIssue.status != 'cancelled'
    ).all()
    if not batch_issues:
        missing.append('Belum ada Material Issue (staging bahan baku) untuk batch ini')
    else:
        not_issued = []
        for mi in batch_issues:
            for item in mi.items:
                required = float(item.required_quantity or 0)
                issued = float(item.issued_quantity or 0)
                if required > 0 and issued < required - max(required * 0.001, 0.01):
                    not_issued.append(item)
        if not_issued:
            missing.append(
                f'{len(not_issued)} item bahan baku belum benar-benar dikeluarkan dari gudang '
                f'(Material Issue belum "issued" sepenuhnya) - buka menu Material Issue dan proses dulu'
            )

    return len(missing) == 0, missing


@production_bp.route('/batches/<int:batch_id>/close', methods=['PUT'])
@jwt_required()
@require_permission('work_orders.complete')
def close_batch(batch_id):
    """'Tutup Batch' - Aida formalizes ONE finished batch's actual material
    consumption, independent of whether the rest of the WO's batches are
    done yet. This is the partial/bertahap closing unit; the WO-level
    'Selesaikan SPK' gate (_check_closing_requirements) just checks that
    every batch has gone through this."""
    try:
        from models.batch_scheduling import ProductionBatch

        batch = db.session.get(ProductionBatch, batch_id)
        if not batch:
            return jsonify({'error': 'Batch not found'}), 404
        if batch.admin_closed:
            return jsonify({'error': f'Batch {batch.batch_number} sudah ditutup sebelumnya.'}), 400

        ok, missing = _check_batch_closing_requirements(batch)
        if not ok:
            return jsonify({
                'error': 'Batch belum bisa ditutup - syarat penutupan belum lengkap',
                'missing': missing,
            }), 400

        user_id = int(get_jwt_identity())
        batch.admin_closed = True
        batch.admin_closed_at = datetime.utcnow()
        batch.admin_closed_by = user_id
        db.session.commit()

        return jsonify({'message': f'Batch {batch.batch_number} berhasil ditutup', 'batch_id': batch.id}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/batches/<int:batch_id>/cancel-confirmation', methods=['PUT'])
@jwt_required()
@require_permission('work_orders.complete')
def cancel_batch_confirmation(batch_id):
    """'Batalkan Konfirmasi' (2026-09-11) - the lighter counterpart to
    revert_completed_work_order(): for a batch that's still in_progress
    (Bahan Aktual filled in, but Tutup Batch never executed), undo the
    confirmation entirely so it can be redone from scratch. Unlike reverting
    a completed WO, nothing has left the system yet at this stage (no
    finished-goods transfer, no GL) - only reverses what's local to this
    batch's own material consumption:
      1. Clears WorkOrderBOMItem.quantity_actual/actual_batch_number for this
         batch (logged to AuditLog first, not silently dropped).
      2. Reverses any MaterialIssue already physically issued for this batch
         (adds stock back, same pattern as WO-level cancellation).
      3. Releases any FIFO reservation made for this batch that was never
         actually issued (quantity_reserved -> quantity_available).
      4. Batch status in_progress -> approved; WO status in_progress ->
         released (only if no other batch on the same WO is still running);
         machine reset to idle.
    Blocked entirely if the batch is already admin_closed (use the
    completed-WO revert action for that case instead - it has its own
    unwind of the warehouse transfer already built).
    """
    try:
        from models.batch_scheduling import ProductionBatch
        from models.material_issue import MaterialIssue, MaterialIssueItem
        from models.warehouse import Inventory, InventoryMovement
        from utils.inventory_helpers import record_inventory_transaction
        from models.settings_extended import AuditLog
        from utils.fifo_helper import fifo_release_reservation
        import json as _json

        batch = db.session.get(ProductionBatch, batch_id)
        if not batch:
            return jsonify({'error': 'Batch not found'}), 404
        if batch.admin_closed:
            return jsonify({'error': f'Batch {batch.batch_number} sudah ditutup (Tutup Batch) - gunakan aksi "Batalkan SPK" di level WO untuk membatalkan, bukan aksi ini.'}), 400

        user_id = int(get_jwt_identity())
        wo = db.session.get(WorkOrder, batch.work_order_id)

        # 1. Clear Bahan Aktual, logging what's being wiped first.
        bom_items = WorkOrderBOMItem.query.filter_by(production_batch_id=batch_id).all()
        cleared = []
        for item in bom_items:
            if item.quantity_actual is not None or item.actual_batch_number is not None:
                cleared.append({
                    'item_id': item.id, 'item_name': item.item_name,
                    'quantity_actual': float(item.quantity_actual) if item.quantity_actual is not None else None,
                    'actual_batch_number': item.actual_batch_number,
                })
                item.quantity_actual = None
                item.actual_batch_number = None
                item.quantity_variance = None
                item.is_modified = False

        if cleared:
            db.session.add(AuditLog(
                user_id=user_id, action='update', resource_type='production_batch_confirmation',
                resource_id=str(batch_id), resource_name=batch.batch_number,
                old_values=_json.dumps({'bahan_aktual': cleared}),
                new_values=_json.dumps({'status': 'confirmation_cancelled'}),
                request_method=request.method, request_url=request.url,
            ))

        # 2. Reverse already-issued MaterialIssue for this batch.
        issued = MaterialIssue.query.filter(
            MaterialIssue.production_batch_id == batch_id,
            MaterialIssue.status.in_(['issued', 'partial'])
        ).all()
        for mi in issued:
            movements = InventoryMovement.query.filter_by(
                reference_type='material_issue', reference_id=mi.id, movement_type='stock_out'
            ).all()
            for mv in movements:
                inv = db.session.get(Inventory, mv.inventory_id)
                if not inv:
                    continue
                inv.quantity_on_hand = float(inv.quantity_on_hand) + float(mv.quantity)
                inv.quantity_available = float(inv.quantity_available or 0) + float(mv.quantity)
                inv.updated_at = get_local_now()
                record_inventory_transaction(
                    transaction_type='stock_in', direction='in',
                    quantity=mv.quantity, product_id=mv.product_id, material_id=mv.material_id,
                    to_location_id=mv.location_id,
                    reference_number=batch.batch_number,
                    reference_type='batch_confirmation_cancel', reference_id=batch_id,
                    batch_number=mv.batch_number, lot_number=mv.lot_number,
                    notes=f'Reversal: batalkan konfirmasi batch {batch.batch_number}', created_by=user_id,
                )
            mi.status = 'cancelled'

        # 3. Release reservations that were never actually issued.
        # reservation_status lives on MaterialIssueItem, not MaterialIssue.
        reserved_only = MaterialIssue.query.filter(
            MaterialIssue.production_batch_id == batch_id,
            MaterialIssue.status.in_(['pending', 'approved'])
        ).all()
        for mi in reserved_only:
            for mi_item in MaterialIssueItem.query.filter(
                MaterialIssueItem.material_issue_id == mi.id,
                MaterialIssueItem.reservation_status != 'none'
            ).all():
                qty = float(mi_item.reserved_quantity or mi_item.required_quantity or 0)
                if qty > 0:
                    fifo_release_reservation(
                        material_id=mi_item.material_id, product_id=mi_item.product_id,
                        quantity_to_release=qty
                    )
                mi_item.reservation_status = 'none'
            mi.status = 'cancelled'

        # 4. Roll back statuses.
        if batch.status == 'in_progress':
            batch.status = 'approved'
        if batch.machine_id:
            from models.production import Machine
            machine = db.session.get(Machine, batch.machine_id)
            if machine:
                machine.status = 'idle'

        if wo and wo.status == 'in_progress':
            other_active = ProductionBatch.query.filter(
                ProductionBatch.work_order_id == wo.id,
                ProductionBatch.id != batch_id,
                ProductionBatch.status == 'in_progress'
            ).first()
            if not other_active:
                _log_wo_status_change(wo, 'released', user_id=user_id, notes=f'Batalkan konfirmasi batch {batch.batch_number}')

        db.session.commit()

        return jsonify({
            'message': f'Konfirmasi batch {batch.batch_number} dibatalkan - bisa dikonfirmasi ulang dari awal.',
            'batch_id': batch.id,
            'bom_items_cleared': len(cleared),
            'material_issues_reversed': len(issued),
            'reservations_released': len(reserved_only),
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


def _check_closing_requirements(wo):
    """Gate untuk 'Tutup SPK' (lihat routes untuk halaman Tutup SPK) - hanya berlaku untuk
    WO barang jadi (product.material_type == 'finished_goods'). WO tahap WIP/Premix/Waste
    tidak melalui packing list sama sekali, jadi TIDAK kena gate ini.

    Bahan aktual sekarang dicek PER BATCH (lihat _check_batch_closing_requirements /
    'Tutup Batch') - gate WO-level ini hanya memastikan SEMUA batch WO sudah
    ditutup satu-satu (partial/bertahap closing), plus packing list yang tetap
    dicek di level WO (lihat catatan di _check_batch_closing_requirements soal
    kenapa packing list tidak bisa dipecah per-batch).
    Return (ok: bool, missing: list[str])."""
    from routes.production_roll import _spk_spunlace

    if _spk_spunlace(wo):
        # A spunlace SPK outputs rolls, not cartons: no packing list and no
        # per-batch scheduling. The only gate is that output has been recorded.
        from models.production_roll import ProductionRoll
        ada = ProductionRoll.query.filter(ProductionRoll.work_order_id == wo.id,
                                          ProductionRoll.parent_roll_id.is_(None),
                                          ProductionRoll.status != 'cancelled').first()
        return (True, []) if ada else (False, ['Belum ada roll yang dicatat untuk SPK ini'])

    if not wo.product or (wo.product.material_type or '').strip().lower() != 'finished_goods':
        return True, []

    from models.production import PackingList
    from models.batch_scheduling import ProductionBatch

    missing = []

    batches = ProductionBatch.query.filter_by(work_order_id=wo.id).all()
    if not batches:
        missing.append('Belum ada batch produksi untuk work order ini')
    else:
        unclosed = [b for b in batches if not b.admin_closed]
        if unclosed:
            names = ', '.join(b.batch_number for b in unclosed[:5])
            more = f' (+{len(unclosed) - 5} lagi)' if len(unclosed) > 5 else ''
            missing.append(f'{len(unclosed)} batch belum ditutup: {names}{more}')

    has_packing_list = PackingList.query.filter_by(work_order_id=wo.id).filter(
        PackingList.total_karton > 0
    ).first()
    if not has_packing_list:
        missing.append('Packing list belum dibuat/di-sync untuk work order ini')

    return len(missing) == 0, missing


def _log_wo_status_change(wo, new_status, user_id=None, notes=None):
    """Write a WorkOrderStatusHistory row and apply the new status
    (2026-09-12). Every real status-changing site already has its own
    business-rule guard (closing requirements, other-batch-status checks,
    etc. - see project_sap_alignment_survey memory, "status lifecycle
    validation" finding) - this only adds the missing AUDIT TRAIL, which
    had a real model (WorkOrderStatusHistory) that literally zero code
    ever wrote to before this. Call this instead of `wo.status = ...`
    directly at every site that changes it."""
    from models.production import WorkOrderStatusHistory

    old_status = wo.status
    if old_status == new_status:
        return
    db.session.add(WorkOrderStatusHistory(
        work_order_id=wo.id,
        from_status=old_status,
        to_status=new_status,
        changed_by=user_id,
        notes=notes,
    ))
    wo.status = new_status


def _check_incoming_qc_warnings(wo):
    """Traces every raw-material batch actually consumed by this WO (via
    WorkOrderBOMItem.actual_batch_number, filled in during 'Tutup Batch')
    back to that batch's own incoming QC/stock-status history - closing the
    SAP-QM gap where outgoing/finished-goods QC never cross-checks the
    incoming QC of the materials that went into it (audited 2026-09-12, see
    project_sap_alignment_survey memory). This is a WARNING gate only, not
    a hard block, per explicit product decision - shown twice (an inline
    banner + a confirm-to-proceed modal on the frontend) so it's hard to
    miss, but never prevents closing the WO outright.

    NOTE (2026-09-12): originally designed against QualityInspection/
    QualityTest.result, but both turned out to be dead ends for this - real
    production data (erp_db) has ZERO QualityInspection rows at all, and
    QualityTest's 466 real rows are 100% test_type='final' (outgoing QC on
    finished goods only, never incoming). The system's REAL incoming
    batch-status mechanism is Inventory.stock_status + qc_notes, changed
    directly via routes/qc_batch_status.py (MSC2N-style, built earlier this
    session) - so this checks THAT instead: the batch's current
    stock_status/qc_notes, plus its AuditLog history (resource_type=
    'inventory_batch') for ever having been flagged quarantine/reject, even
    if it was later corrected/released.

    Return a list of {material_name, material_code, batch_number,
    stock_status, qc_notes, was_previously_flagged, history_reason}."""
    from models.warehouse import Inventory
    from models.settings_extended import AuditLog
    import json as _json

    items = WorkOrderBOMItem.query.filter(
        WorkOrderBOMItem.work_order_id == wo.id,
        WorkOrderBOMItem.item_type == 'material',
        WorkOrderBOMItem.material_id.isnot(None),
        WorkOrderBOMItem.actual_batch_number.isnot(None),
    ).all()

    BAD_STOCK_STATUSES = ('quarantine', 'reject', 'on_hold')

    seen = set()
    warnings = []
    for item in items:
        key = (item.material_id, item.actual_batch_number)
        if key in seen:
            continue
        seen.add(key)

        inv = Inventory.query.filter_by(
            material_id=item.material_id, batch_number=item.actual_batch_number
        ).order_by(Inventory.id.desc()).first()
        if not inv:
            continue

        bad_now = inv.stock_status in BAD_STOCK_STATUSES

        was_previously_flagged = False
        history_reason = None
        logs = AuditLog.query.filter_by(resource_type='inventory_batch', resource_id=str(inv.id)).all()
        for log in logs:
            try:
                new_vals = _json.loads(log.new_values) if log.new_values else {}
            except (ValueError, TypeError):
                continue
            if new_vals.get('stock_status') in BAD_STOCK_STATUSES:
                was_previously_flagged = True
                history_reason = new_vals.get('reason') or history_reason

        if not (bad_now or was_previously_flagged):
            continue

        warnings.append({
            'material_id': item.material_id,
            'material_name': item.item_name,
            'material_code': item.item_code,
            'batch_number': item.actual_batch_number,
            'stock_status': inv.stock_status,
            'qc_notes': inv.qc_notes,
            'was_previously_flagged': was_previously_flagged,
            'history_reason': history_reason,
        })

    return warnings


@production_bp.route('/work-orders/<int:wo_id>/qc-warnings', methods=['GET'])
@jwt_required()
@require_permission('work_orders.view')
def get_work_order_qc_warnings(wo_id):
    """Incoming-QC cross-check warnings for 'Tutup SPK' - see
    _check_incoming_qc_warnings for the full rationale."""
    wo = db.session.get(WorkOrder, wo_id)
    if not wo:
        return jsonify({'error': 'Work order not found'}), 404
    return jsonify({'warnings': _check_incoming_qc_warnings(wo)}), 200


@production_bp.route('/work-orders/<int:id>/complete', methods=['PUT'])
@jwt_required()
@require_permission('work_orders.complete')
def complete_work_order(id):
    try:
        from routes.production_integration import auto_receive_finished_goods
        from routes.production_roll import _spk_spunlace as _spk_spunlace_wo

        wo = db.session.get(WorkOrder, id)
        if not wo:
            return jsonify(error_response('api.error', error_code=404)), 404

        if wo.status == 'completed':
            return jsonify({'error': 'Work order already completed'}), 400

        ok, missing = _check_closing_requirements(wo)
        if not ok:
            return jsonify({
                'error': 'SPK belum bisa diselesaikan - syarat penutupan belum lengkap',
                'missing': missing,
            }), 400

        data = request.get_json() or {}
        user_id = int(get_jwt_identity())

        _log_wo_status_change(wo, 'completed', user_id=user_id, notes='Tutup SPK')
        wo.actual_end_date = datetime.utcnow()
        
        if wo.machine:
            wo.machine.status = 'idle'
        
        # Auto-receive finished goods to warehouse
        integration_results = {}
        qty_good = float(data.get('quantity_good', 0)) or (float(wo.quantity_good) if wo.quantity_good else 0) or (float(wo.quantity_produced) if wo.quantity_produced else 0)
        if not qty_good:
            # Neither the request nor the WO's own quantity_good/quantity_produced
            # fields (which nothing populates automatically) had a value - fall
            # back to summing the real ShiftProduction rows logged against this
            # WO, so completing a WO whose output was only ever recorded via
            # shift input doesn't silently skip finished-goods receipt (and
            # leave the WO stuck 'completed' with zero inventory and no valid
            # revert path, since revert-to-released requires an FG row to exist).
            from models.production import ShiftProduction
            qty_good = float(
                db.session.query(func.coalesce(func.sum(ShiftProduction.good_quantity), 0))
                .filter(ShiftProduction.work_order_id == id)
                .scalar()
            )

        # Spunlace SPK: stock already entered Gudang Kain per roll as each roll
        # was recorded, so receiving finished goods here would double it.
        spunlace = _spk_spunlace_wo(wo)
        if spunlace:
            integration_results['finished_goods_receipt'] = {
                'success': True,
                'message': 'Dilewati: stok roll sudah masuk Gudang Kain saat roll dicatat',
                'inventory_id': None,
                'quantity_received': 0,
            }
        elif qty_good > 0:
            success, message, inventory_id = auto_receive_finished_goods(id, qty_good, user_id)
            integration_results['finished_goods_receipt'] = {
                'success': success,
                'message': message,
                'inventory_id': inventory_id,
                'quantity_received': qty_good
            }

        # Persist real totals onto the WO row itself - WO Monitoring
        # (routes/work_order_monitoring.py) reads wo.quantity_produced/
        # quantity_good directly and nothing else ever populates them for
        # WOs produced via Batch Scheduling/ShiftProduction (only the older
        # ProductionRecord flow increments these inline). Without this, every
        # WO closed through the batch/shift path shows 0/planned and 0%
        # progress on Monitoring forever, even after real production.
        from models.production import ShiftProduction
        shift_totals = db.session.query(
            func.coalesce(func.sum(ShiftProduction.actual_quantity), 0),
            func.coalesce(func.sum(ShiftProduction.good_quantity), 0),
        ).filter(ShiftProduction.work_order_id == id).first()
        shift_produced, shift_good = float(shift_totals[0]), float(shift_totals[1])
        # Spunlace SPKs are not filled in through shift input - their output is
        # summed from roll weights, so do not overwrite it with empty shift totals.
        if shift_produced > 0 and not spunlace:
            wo.quantity_produced = shift_produced
            wo.quantity_good = shift_good

        # Cost variance summary (informasional saja, lihat komentar di
        # get_work_order_bom() - sistem ini tidak posting jurnal GL untuk
        # selisih biaya karena HPP sudah pakai biaya aktual/FIFO, bukan
        # biaya standar).
        wo_bom_items_for_cost = WorkOrderBOMItem.query.filter_by(work_order_id=id).all()
        total_planned_cost = sum(float(i.total_cost_planned or 0) for i in wo_bom_items_for_cost)
        items_with_actual_cost = [i for i in wo_bom_items_for_cost if i.total_cost_actual is not None]
        total_actual_cost = sum(float(i.total_cost_actual or 0) for i in items_with_actual_cost)
        cost_variance_summary = None
        if items_with_actual_cost:
            cost_variance_summary = {
                'total_cost_planned': total_planned_cost,
                'total_cost_actual': total_actual_cost,
                'variance': total_actual_cost - total_planned_cost,
                'variance_percent': round((total_actual_cost - total_planned_cost) / total_planned_cost * 100, 2) if total_planned_cost > 0 else None,
            }

        db.session.commit()
        # Send WhatsApp notification (best-effort, won't affect completion if it fails)
        try:
            from utils.production_notifications import trigger_wo_completion_whatsapp_notification
            trigger_wo_completion_whatsapp_notification(id)
        except Exception as notif_err:
            print(f"Failed to send WO completion notification: {notif_err}")
        response = {
            'success': True,
            'message': f'Work order completed. {qty_good} units received to warehouse.' if qty_good > 0 else 'Work order completed.',
            'wo_number': wo.wo_number,
                'product_id': wo.product_id,
            'quantity_received': qty_good,
            'cost_variance_summary': cost_variance_summary
        }
        if integration_results:
            response['integration_results'] = integration_results

        try:
            from utils.notify_events import notify_wo_completed
            notify_wo_completed(wo)
        except Exception:
            pass

        return jsonify(response), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-orders/<int:id>/revert-to-released', methods=['PUT'])
@jwt_required()
@require_permission('work_orders.complete')
def revert_completed_work_order(id):
    """'Cancel SPK' for an already-completed WO - per user design (2026-09-11):
    this is NOT a blanket status flip. It reverses the exact chain
    complete_work_order() created: un-release (if QC already released/split
    the batch) + transfer the finished goods back from Gudang Barang Jadi to
    Area Produksi, restoring the state to "goods fresh off the line, not yet
    through Tutup SPK" - only then does WorkOrder.status actually drop back
    to 'released'. Blocked entirely (not partially reversed) if the goods
    have already moved further than that (shipped, or their quantity no
    longer matches what was produced - consumed elsewhere).
    """
    try:
        from models.warehouse import Inventory, InventoryMovement, WarehouseLocation, WarehouseZone
        from utils.inventory_helpers import record_inventory_transaction
        from models.shipping import ShippingOrder

        wo = db.session.get(WorkOrder, id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404
        if wo.status != 'completed':
            return jsonify({'error': f"WO ini berstatus '{wo.status}', bukan 'completed' - aksi ini hanya untuk membatalkan SPK yang sudah completed."}), 400

        user_id = int(get_jwt_identity())

        # A spunlace SPK never receives finished goods through Tutup SPK (stock
        # arrives per roll), so there is nothing to unwind here - just put it
        # back to 'released'. Individual rolls are cancelled on the Roll Spunlace
        # page when they were recorded wrongly.
        from routes.production_roll import _spk_spunlace
        if _spk_spunlace(wo):
            _log_wo_status_change(wo, 'released', user_id=user_id, notes='Batal Tutup SPK (spunlace)')
            wo.actual_end_date = None
            db.session.commit()
            return jsonify({
                'message': f'SPK {wo.wo_number} dibuka kembali. Stok roll tidak diubah - batalkan rollnya di halaman Roll Spunlace kalau ada yang salah catat.',
                'work_order_id': wo.id, 'status': wo.status,
            }), 200

        # Block if already shipped (any active, non-cancelled shipment
        # referencing this WO) - goods are physically gone, nothing left to
        # reverse in this system.
        active_shipment = ShippingOrder.query.filter(
            ShippingOrder.work_order_id == id,
            ShippingOrder.status != 'cancelled'
        ).first()
        if active_shipment:
            return jsonify({
                'error': f'Tidak bisa dibatalkan - barang jadi WO ini sudah dikirim ({active_shipment.shipping_number}). Batalkan pengiriman itu dulu jika memang perlu.'
            }), 400

        fg_rows = Inventory.query.filter_by(work_order_id=id, product_id=wo.product_id).all()
        if not fg_rows:
            return jsonify({'error': 'Tidak ditemukan baris stok barang jadi untuk WO ini - tidak ada yang perlu dibalik.'}), 400

        total_remaining = sum(float(r.quantity_on_hand or 0) for r in fg_rows)
        expected_qty = float(wo.quantity_good) if wo.quantity_good else float(wo.quantity_produced or 0)
        if expected_qty > 0 and total_remaining + 0.01 < expected_qty:
            return jsonify({
                'error': f'Tidak bisa dibatalkan - sebagian barang jadi WO ini sudah berkurang dari yang diproduksi ({total_remaining} dari {expected_qty}), kemungkinan sudah terpakai/pindah ke tempat lain.'
            }), 400

        prod_area_loc = WarehouseLocation.query.join(WarehouseZone).filter(
            WarehouseZone.code == 'PROD-AREA', WarehouseLocation.is_active == True
        ).first()
        if not prod_area_loc:
            return jsonify({'error': 'Lokasi Area Produksi tidak ditemukan - hubungi admin gudang.'}), 400

        movement_date = get_local_now().date()
        consolidated_qty = 0.0

        # Reverse every row this WO's finished goods ended up in (could be
        # more than one if QC disposition split it into e.g. available+reject)
        # back into quarantine, logging what each row's status/location was.
        for row in fg_rows:
            qty = float(row.quantity_on_hand or 0)
            if qty <= 0:
                continue
            consolidated_qty += qty
            status_before = row.stock_status
            record_inventory_transaction(
                transaction_type='qc_disposition', direction='out',
                quantity=qty, product_id=row.product_id, material_id=row.material_id,
                from_location_id=row.location_id,
                reference_type='work_order_revert', reference_id=id,
                batch_number=row.batch_number,
                notes=f'Pembatalan SPK {wo.wo_number} - unrelease (status: {status_before} -> quarantine)',
                created_by=user_id,
            )
            row.quantity_on_hand = 0
            row.quantity_available = 0
            row.stock_status = 'quarantine'
            row.updated_at = get_local_now()

        if consolidated_qty <= 0:
            return jsonify({'error': 'Tidak ada quantity tersisa untuk dibalik.'}), 400

        # Move the (now-zeroed) primary row back to Area Produksi with the
        # full consolidated quantity, rather than leaving quantity spread
        # across now-empty rows at Gudang Barang Jadi.
        primary = fg_rows[0]
        primary_original_location_id = primary.location_id
        record_inventory_transaction(
            transaction_type='transfer', direction='out',
            quantity=consolidated_qty, product_id=primary.product_id,
            from_location_id=primary_original_location_id, to_location_id=prod_area_loc.id,
            reference_type='work_order_revert', reference_id=id, batch_number=primary.batch_number,
            notes=f'Pembatalan SPK {wo.wo_number} - transfer balik ke Area Produksi', created_by=user_id,
        )
        primary.location_id = prod_area_loc.id
        primary.quantity_on_hand = consolidated_qty
        primary.quantity_available = 0
        primary.stock_status = 'quarantine'
        primary.updated_at = get_local_now()

        _log_wo_status_change(wo, 'released', user_id=user_id, notes=f'Batalkan SPK {wo.wo_number} - kembali ke released')
        wo.actual_end_date = None

        db.session.commit()

        return jsonify({
            'message': f'SPK {wo.wo_number} dibatalkan - barang jadi ({consolidated_qty}) dikembalikan ke Area Produksi berstatus quarantine.',
            'wo_number': wo.wo_number,
            'quantity_reverted': consolidated_qty,
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-orders/bulk-complete', methods=['PUT'])
@jwt_required()
@require_permission('work_orders.complete')
def bulk_complete_work_orders():
    """Complete all in_progress work orders at once"""
    try:
        from routes.production_integration import auto_receive_finished_goods
        
        user_id = int(get_jwt_identity())
        
        # Get all in_progress work orders
        in_progress_wos = WorkOrder.query.filter_by(status='in_progress').all()
        
        if not in_progress_wos:
            return jsonify({'message': 'Tidak ada Work Order in_progress', 'completed': 0}), 200
        
        completed_list = []
        errors = []
        skipped = []

        for wo in in_progress_wos:
            try:
                ok, missing = _check_closing_requirements(wo)
                if not ok:
                    skipped.append({
                        'id': wo.id,
                        'wo_number': wo.wo_number,
                        'missing': missing,
                    })
                    continue

                _log_wo_status_change(wo, 'completed', user_id=user_id, notes='Bulk complete work orders')
                wo.actual_end_date = datetime.utcnow()

                if wo.machine:
                    wo.machine.status = 'idle'
                
                # Auto-receive finished goods to warehouse
                qty_good = (float(wo.quantity_good) if wo.quantity_good else 0) or (float(wo.quantity_produced) if wo.quantity_produced else 0)
                
                if qty_good > 0:
                    success, message, inventory_id = auto_receive_finished_goods(wo.id, qty_good, user_id)
                
                completed_list.append({
                    'id': wo.id,
                    'wo_number': wo.wo_number,
                'product_id': wo.product_id,
                    'quantity_good': qty_good
                })
            except Exception as item_err:
                errors.append({
                    'id': wo.id,
                    'wo_number': wo.wo_number,
                'product_id': wo.product_id,
                    'error': str(item_err)
                })
        
        db.session.commit()
        # Send WhatsApp notification for each completed WO (best-effort)
        try:
            from utils.production_notifications import trigger_wo_completion_whatsapp_notification
            for item in completed_list:
                trigger_wo_completion_whatsapp_notification(item['id'])
        except Exception as notif_err:
            print(f"Failed to send bulk WO completion notifications: {notif_err}")        
        return jsonify({
            'success': True,
            'message': f'{len(completed_list)} Work Order berhasil diselesaikan',
            'completed': len(completed_list),
            'completed_list': completed_list,
            'skipped': skipped,
            'errors': errors
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/production-records', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def get_production_records():
    """Get production records"""
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)
        
        records = ProductionRecord.query.order_by(ProductionRecord.production_date.desc()).paginate(
            page=page, per_page=per_page, error_out=False
        )
        
        return jsonify({
            'records': [{
                'id': r.id,
                'work_order_id': r.work_order_id,
                'work_order_number': r.work_order.wo_number if r.work_order else '',
                'machine_id': r.machine_id,
                'machine_name': r.machine.name if r.machine else '',
                'production_date': r.production_date.isoformat(),
                'shift': r.shift,
                'quantity_produced': r.quantity_produced,
                'quantity_good': r.quantity_good,
                'quantity_scrap': r.quantity_scrap,
                'uom': r.uom,
                'downtime_minutes': r.downtime_minutes,
                'efficiency': (r.quantity_good / r.quantity_produced * 100) if r.quantity_produced > 0 else 0
            } for r in records.items],
            'total': records.total,
            'pages': records.pages
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@production_bp.route('/production-records', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def create_production_record():
    try:
        data = request.get_json()
        
        # Get product_id - use provided or fallback to WO's product
        product_id = data.get('product_id')
        if not product_id:
            wo = db.session.get(WorkOrder, data['work_order_id'])
            product_id = wo.product_id if wo else None
        
        record = ProductionRecord(
            work_order_id=data['work_order_id'],
            product_id=product_id,
            machine_id=data.get('machine_id'),
            operator_id=data.get('operator_id'),
            production_date=datetime.utcnow(),
            shift=data.get('shift'),
            quantity_produced=data['quantity_produced'],
            quantity_good=data['quantity_good'],
            quantity_scrap=data.get('quantity_scrap', 0),
            uom=data['uom'],
            downtime_minutes=data.get('downtime_minutes', 0),
            notes=data.get('notes')
        )
        
        db.session.add(record)
        
        # Update work order quantities - convert to float to avoid Decimal conflicts
        wo = db.session.get(WorkOrder, data['work_order_id'])
        wo.quantity_produced = float(wo.quantity_produced or 0) + float(data['quantity_produced'])
        wo.quantity_good = float(wo.quantity_good or 0) + float(data['quantity_good'])
        wo.quantity_scrap = float(wo.quantity_scrap or 0) + float(data.get('quantity_scrap', 0))
        
        db.session.commit()
        
        # Invalidate OEE cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            keys = r.keys('oee_daily_controller_*')
            if keys:
                r.delete(*keys)
            keys_records = r.keys('oee_records_*')
            if keys_records:
                r.delete(*keys_records)
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
            
        return jsonify({'message': 'Production record created', 'record_id': record.id}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@production_bp.route('/production-records/<int:record_id>', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def get_production_record(record_id):
    """Get single production record by ID"""
    try:
        record = db.session.get(ProductionRecord, record_id)
        if not record:
            return jsonify({'error': 'Production record not found'}), 404
        
        return jsonify({
            'record': {
                'id': record.id,
                'work_order_id': record.work_order_id,
                'work_order_number': record.work_order.wo_number if record.work_order else '',
                'product_id': record.product_id,
                'product': {
                    'id': record.product.id,
                    'code': record.product.code,
                    'name': record.product.name
                } if record.product else None,
                'product_name': record.product.name if record.product else (record.work_order.product.name if record.work_order and record.work_order.product else None),
                'machine_id': record.machine_id,
                'production_date': record.production_date.isoformat() if record.production_date else None,
                'shift': record.shift,
                'quantity_produced': float(record.quantity_produced) if record.quantity_produced else 0,
                'quantity_good': float(record.quantity_good) if record.quantity_good else 0,
                'quantity_scrap': float(record.quantity_scrap) if record.quantity_scrap else 0,
                'quantity_rework': float(record.quantity_rework) if hasattr(record, 'quantity_rework') and record.quantity_rework else 0,
                'setting_sticker': float(record.setting_sticker) if hasattr(record, 'setting_sticker') and record.setting_sticker else 0,
                'setting_packaging': float(record.setting_packaging) if hasattr(record, 'setting_packaging') and record.setting_packaging else 0,
                'average_time': record.average_time if hasattr(record, 'average_time') and record.average_time else None,
                'machine_speed': record.machine_speed if hasattr(record, 'machine_speed') and record.machine_speed else None,
                'uom': record.uom,
                'downtime_minutes': record.downtime_minutes or 0,
                'operator_id': record.operator_id,
                'operator_name': record.operator.full_name if record.operator else None,
                'notes': record.notes,
                'early_stop': record.early_stop if hasattr(record, 'early_stop') else False,
                'early_stop_time': str(record.early_stop_time) if hasattr(record, 'early_stop_time') and record.early_stop_time else None,
                'early_stop_reason': record.early_stop_reason if hasattr(record, 'early_stop_reason') else None,
                'early_stop_notes': record.early_stop_notes if hasattr(record, 'early_stop_notes') else None,
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@production_bp.route('/production-records/<int:record_id>', methods=['PUT'])
@jwt_required()
@require_permission('production.edit')
def update_production_record(record_id):
    """Update production record and adjust work order totals and ShiftProduction"""
    try:
        from models.production import ShiftProduction
        
        record = db.session.get(ProductionRecord, record_id)
        if not record:
            return jsonify({'error': 'Production record not found'}), 404
        
        data = request.get_json()
        wo = record.work_order
        
        # Store old values to calculate difference
        old_produced = float(record.quantity_produced) if record.quantity_produced else 0
        old_good = float(record.quantity_good) if record.quantity_good else 0
        old_scrap = float(record.quantity_scrap) if record.quantity_scrap else 0
        old_shift = record.shift
        old_date = record.production_date.date() if record.production_date else None
        
        # Update record fields
        if 'production_date' in data:
            record.production_date = datetime.fromisoformat(data['production_date']) if data['production_date'] else record.production_date
        if 'shift' in data:
            record.shift = data['shift']
        if 'quantity_produced' in data:
            record.quantity_produced = data['quantity_produced']
        if 'quantity_good' in data:
            record.quantity_good = data['quantity_good']
        if 'quantity_scrap' in data:
            record.quantity_scrap = data['quantity_scrap']
        if 'quantity_rework' in data:
            record.quantity_rework = data['quantity_rework']
        if 'setting_sticker' in data:
            record.setting_sticker = data['setting_sticker']
        if 'setting_packaging' in data:
            record.setting_packaging = data['setting_packaging']
        if 'downtime_minutes' in data:
            record.downtime_minutes = data['downtime_minutes']
        if 'operator_id' in data:
            record.operator_id = data['operator_id']
        if 'notes' in data:
            record.notes = data['notes']
        
        # Handle product_id change (for multi-product per shift feature)
        new_product_id = data.get('product_id')
        old_product_id = record.product_id  # Save old product_id BEFORE updating
        if new_product_id:
            record.product_id = new_product_id
        
        # Calculate new values
        new_produced = float(record.quantity_produced) if record.quantity_produced else 0
        new_good = float(record.quantity_good) if record.quantity_good else 0
        new_scrap = float(record.quantity_scrap) if record.quantity_scrap else 0
        new_rework = float(data.get('quantity_rework', 0))
        
        # Update work order totals with difference
        if wo:
            wo.quantity_produced = float(wo.quantity_produced or 0) - old_produced + new_produced
            wo.quantity_good = float(wo.quantity_good or 0) - old_good + new_good
            wo.quantity_scrap = float(wo.quantity_scrap or 0) - old_scrap + new_scrap
        
        # Find and update corresponding ShiftProduction record
        shift_key = f"shift_{record.shift}" if not str(record.shift).startswith('shift_') else record.shift
        production_date = record.production_date.date() if record.production_date else old_date
        
        # Use OLD product_id for lookup (the DB still has the old value)
        lookup_product_id = old_product_id or (wo.product_id if wo else None)
        
        print(f"[UPDATE] Looking for ShiftProduction: wo={record.work_order_id}, date={production_date}, shift={shift_key}, product_id={lookup_product_id} (old_product_id={old_product_id}, new_product_id={new_product_id})")
        
        # Try to find ShiftProduction by work_order_id, date, shift, AND product_id (for multi-product per shift)
        shift_production = ShiftProduction.query.filter(
            ShiftProduction.work_order_id == record.work_order_id,
            ShiftProduction.production_date == production_date,
            ShiftProduction.shift == shift_key,
            ShiftProduction.product_id == lookup_product_id
        ).first()
        
        # If not found with product_id, ONLY fallback if there's exactly ONE match (avoid wrong row in multi-product shifts)
        if not shift_production:
            candidates = ShiftProduction.query.filter(
                ShiftProduction.work_order_id == record.work_order_id,
                ShiftProduction.production_date == production_date,
                ShiftProduction.shift == shift_key
            ).all()
            if len(candidates) == 1:
                shift_production = candidates[0]
                print(f"[UPDATE] Found single ShiftProduction fallback: id={shift_production.id}, product_id={shift_production.product_id}")
            elif len(candidates) > 1:
                print(f"[UPDATE] WARNING: {len(candidates)} ShiftProduction candidates found, cannot determine which to update")
        
        # If still not found, try with old shift and date
        if not shift_production and old_shift:
            old_shift_key = f"shift_{old_shift}" if not str(old_shift).startswith('shift_') else old_shift
            shift_production = ShiftProduction.query.filter(
                ShiftProduction.work_order_id == record.work_order_id,
                ShiftProduction.production_date == old_date,
                ShiftProduction.shift == old_shift_key,
                ShiftProduction.product_id == lookup_product_id
            ).first()
        
        # Update ShiftProduction if found
        if shift_production:
            # Update product_id if changed (multi-product per shift feature)
            if new_product_id:
                shift_production.product_id = new_product_id
            
            # Convert to float to avoid Decimal conflicts
            shift_production.actual_quantity = float(new_produced)
            shift_production.good_quantity = float(new_good)
            shift_production.reject_quantity = float(new_scrap)
            shift_production.rework_quantity = float(new_rework)
            if 'setting_sticker' in data:
                shift_production.setting_sticker = float(data.get('setting_sticker', 0))
            if 'setting_packaging' in data:
                shift_production.setting_packaging = float(data.get('setting_packaging', 0))
            shift_production.downtime_minutes = float(data.get('downtime_minutes', float(shift_production.downtime_minutes or 0)))
            
            # Update Early Stop fields
            if 'early_stop' in data:
                shift_production.early_stop = data.get('early_stop', False)
            if 'early_stop_time' in data:
                from datetime import datetime as dt
                shift_production.early_stop_time = dt.strptime(data['early_stop_time'], '%H:%M').time() if data['early_stop_time'] else None
            if 'early_stop_reason' in data:
                shift_production.early_stop_reason = data.get('early_stop_reason')
            if 'early_stop_notes' in data:
                shift_production.early_stop_notes = data.get('early_stop_notes')
            
            # Update Operator Reassignment fields
            if 'operator_reassigned' in data:
                shift_production.operator_reassigned = data.get('operator_reassigned', False)
            if 'reassignment_task' in data:
                shift_production.reassignment_task = data.get('reassignment_task')
            
            # Recalculate quality rate and OEE
            if new_produced > 0:
                shift_production.quality_rate = round((new_good / new_produced) * 100, 2)
            
            # Update downtime by category if provided
            if 'downtime_entries' in data:
                downtime_entries = data['downtime_entries']
                downtime_mesin = sum(e.get('total_minutes', 0) for e in downtime_entries if e.get('category') == 'mesin')
                downtime_operator = sum(e.get('total_minutes', 0) for e in downtime_entries if e.get('category') == 'operator')
                downtime_material = sum(e.get('total_minutes', 0) for e in downtime_entries if e.get('category') == 'material')
                downtime_design = sum(e.get('total_minutes', 0) for e in downtime_entries if e.get('category') == 'design')
                downtime_others = sum(e.get('total_minutes', 0) for e in downtime_entries if e.get('category') == 'others')
                
                shift_production.downtime_mesin = downtime_mesin
                shift_production.downtime_operator = downtime_operator
                shift_production.downtime_material = downtime_material
                shift_production.downtime_design = downtime_design
                shift_production.downtime_others = downtime_others
                
                # Update issues/notes
                downtime_notes = '; '.join([
                    f"{e.get('total_minutes', 0)} menit - {e.get('reason', '')} [{e.get('category', 'others')}]" 
                    for e in downtime_entries if e.get('reason')
                ])
                if downtime_notes:
                    shift_production.issues = downtime_notes
            
            # Recalculate availability, efficiency and OEE (standard 3-factor
            # OEE: Availability x Efficiency x Quality). This used to compute
            # actual_runtime/planned_runtime and store it INTO efficiency_rate
            # - that's the Availability formula, not Efficiency (Actual/Target
            # output) - so oee_score ended up as availability*quality only,
            # silently missing the real performance factor, and the
            # persisted efficiency_rate column meant something different here
            # than everywhere else that reads it.
            planned_runtime = shift_production.planned_runtime or 480
            total_downtime = float(shift_production.downtime_minutes or 0)
            actual_runtime = planned_runtime - total_downtime
            shift_production.actual_runtime = actual_runtime

            availability_rate = (actual_runtime / planned_runtime * 100) if planned_runtime > 0 else 100

            target_qty = float(shift_production.target_quantity or 0)
            efficiency_rate = (float(new_produced) / target_qty * 100) if target_qty > 0 else 100
            shift_production.efficiency_rate = round(efficiency_rate, 2)

            quality_rate = shift_production.quality_rate or 100
            shift_production.oee_score = round((availability_rate * efficiency_rate * quality_rate) / 10000, 2)
        
        db.session.commit()
        
        # Invalidate OEE cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            keys = r.keys('oee_daily_controller_*')
            if keys:
                r.delete(*keys)
            keys_records = r.keys('oee_records_*')
            if keys_records:
                r.delete(*keys_records)
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
            
        return jsonify({
            'message': 'Production record updated successfully',
            'record': {
                'id': record.id,
                'quantity_produced': float(record.quantity_produced),
                'quantity_good': float(record.quantity_good),
                'quantity_scrap': float(record.quantity_scrap)
            },
            'shift_production_updated': shift_production is not None
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@production_bp.route('/bom', methods=['GET'])
@jwt_required()
@require_permission('bom.view')
def get_boms():
    """
    Get all active Bill of Materials
    ---
    tags:
      - Production
    summary: Get all BOMs
    description: Retrieve all active Bill of Materials
    security:
      - BearerAuth: []
    responses:
      200:
        description: BOMs retrieved successfully
        schema:
          type: object
          properties:
            boms:
              type: array
              items:
                type: object
                properties:
                  id:
                    type: integer
                  bom_number:
                    type: string
                  product_name:
                    type: string
                  version:
                    type: string
                  batch_size:
                    type: number
                  item_count:
                    type: integer
      401:
        description: Unauthorized
      500:
        description: Server error
    """
    try:
        # Try cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            cached_data = r.get('production_boms')
            if cached_data:
                return jsonify(json.loads(cached_data)), 200
        except Exception as cache_error:
            print(f"Redis cache error (using fallback): {cache_error}")
        
        boms = BillOfMaterials.query.filter_by(is_active=True).all()
        result = {
            'boms': [{
                'id': b.id,
                'bom_number': b.bom_number,
                'product_name': get_product_name_from_new(b.product.code if b.product else None) or (b.product.name if b.product else 'Unknown'),
                'version': b.version,
                'batch_size': float(b.batch_size),
                'item_count': len(b.items)
            } for b in boms]
        }
        
        # Cache for 5 minutes (300 seconds) - direct Redis
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            r.setex('production_boms', 300, json.dumps(result))
        except Exception as cache_error:
            print(f"Redis cache set error (continuing without cache): {cache_error}")
        
        return jsonify(result), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@production_bp.route('/bom', methods=['POST'])
@jwt_required()
@require_permission('bom.create')
def create_bom():
    """
    Create a new Bill of Materials
    ---
    tags:
      - Production
    summary: Create new BOM
    description: Create a new Bill of Materials with items
    security:
      - BearerAuth: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required:
            - product_id
            - batch_size
            - batch_uom
            - items
          properties:
            product_id:
              type: integer
            version:
              type: string
              default: 1.0
            batch_size:
              type: number
            batch_uom:
              type: string
            notes:
              type: string
            items:
              type: array
              items:
                type: object
                properties:
                  material_id:
                    type: integer
                  quantity:
                    type: number
                  uom:
                    type: string
                  scrap_percent:
                    type: number
    responses:
      201:
        description: BOM created successfully
        schema:
          type: object
          properties:
            message:
              type: string
            bom_id:
              type: integer
            bom_number:
              type: string
      401:
        description: Unauthorized
      500:
        description: Server error
    """
    try:
        # Invalidate cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            r.delete('production_boms')
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
        
        data = request.get_json()
        user_id = get_jwt_identity()
        
        bom_number = generate_number('BOM', BillOfMaterials, 'bom_number')
        
        bom = BillOfMaterials(
            bom_number=bom_number,
            product_id=data['product_id'],
            version=data.get('version', '1.0'),
            batch_size=data['batch_size'],
            batch_uom=data['batch_uom'],
            notes=data.get('notes'),
            created_by=user_id
        )
        
        db.session.add(bom)
        db.session.flush()
        
        for idx, item_data in enumerate(data.get('items', []), 1):
            bom_item = BOMItem(
                bom_id=bom.id,
                line_number=idx,
                material_id=item_data['material_id'],
                quantity=item_data['quantity'],
                uom=item_data['uom'],
                scrap_percent=item_data.get('scrap_percent', 0)
            )
            db.session.add(bom_item)
        
        db.session.commit()
        return jsonify({'message': 'BOM created', 'bom_id': bom.id, 'bom_number': bom_number}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@production_bp.route('/schedules', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def get_schedules():
    try:
        schedules = ProductionSchedule.query.order_by(ProductionSchedule.scheduled_start).all()
        return jsonify({
            'schedules': [{
                'id': s.id,
                'schedule_number': s.schedule_number,
                'wo_number': s.work_order.wo_number,
                'machine_name': s.machine.name,
                'scheduled_start': s.scheduled_start.isoformat(),
                'scheduled_end': s.scheduled_end.isoformat(),
                'status': s.status
            } for s in schedules]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def _schedule_dict(s):
    return {
        'id': s.id, 'schedule_number': s.schedule_number, 'work_order_id': s.work_order_id, 'machine_id': s.machine_id,
        'scheduled_start': s.scheduled_start.isoformat(), 'scheduled_end': s.scheduled_end.isoformat(),
        'shift': s.shift, 'notes': s.notes, 'status': s.status,
    }


@production_bp.route('/schedules/<int:schedule_id>', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def get_schedule(schedule_id):
    s = db.session.get(ProductionSchedule, schedule_id)
    if not s:
        return jsonify({'error': 'Jadwal tidak ditemukan'}), 404
    return jsonify(_schedule_dict(s)), 200


@production_bp.route('/schedules/<int:schedule_id>', methods=['DELETE'])
@jwt_required()
@require_permission('production.delete')
def delete_schedule(schedule_id):
    """Hapus jadwal yang belum berjalan; jadwal berjalan/selesai dibatalkan lewat status, bukan dihapus."""
    try:
        s = db.session.get(ProductionSchedule, schedule_id)
        if not s:
            return jsonify({'error': 'Jadwal tidak ditemukan'}), 404
        if s.status != 'scheduled':
            return jsonify({'error': 'Hanya jadwal berstatus scheduled yang bisa dihapus'}), 400
        db.session.delete(s)
        db.session.commit()
        return jsonify({'message': 'Schedule deleted'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/schedules/<int:schedule_id>', methods=['PUT'])
@jwt_required()
@require_permission('production.edit')
def update_schedule(schedule_id):
    try:
        s = db.session.get(ProductionSchedule, schedule_id)
        if not s:
            return jsonify({'error': 'Jadwal tidak ditemukan'}), 404
        if s.status in ('completed', 'cancelled'):
            return jsonify({'error': 'Jadwal yang sudah selesai/dibatalkan tidak bisa diubah'}), 400
        data = request.get_json() or {}
        if data.get('work_order_id') and not db.session.get(WorkOrder, data['work_order_id']):
            return jsonify({'error': f"Work order {data['work_order_id']} not found"}), 400
        if data.get('machine_id') and not db.session.get(Machine, data['machine_id']):
            return jsonify({'error': f"Machine {data['machine_id']} not found"}), 400
        try:
            start = datetime.fromisoformat(data['scheduled_start']) if data.get('scheduled_start') else s.scheduled_start
            end = datetime.fromisoformat(data['scheduled_end']) if data.get('scheduled_end') else s.scheduled_end
        except (ValueError, TypeError):
            return jsonify({'error': 'scheduled_start/scheduled_end must be valid ISO datetime strings'}), 400
        if end <= start:
            return jsonify({'error': 'Waktu selesai harus setelah waktu mulai'}), 400
        s.work_order_id = data.get('work_order_id') or s.work_order_id
        s.machine_id = data.get('machine_id') or s.machine_id
        s.scheduled_start, s.scheduled_end = start, end
        if 'shift' in data:
            s.shift = data['shift']
        if 'notes' in data:
            s.notes = data['notes']
        db.session.commit()
        return jsonify({'message': 'Schedule updated', **_schedule_dict(s)}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============= ADVANCED SCHEDULING =============
@production_bp.route('/schedules', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def create_schedule():
    try:
        data = request.get_json()
        user_id = get_jwt_identity()

        # Validate required fields
        required_fields = ['work_order_id', 'machine_id', 'scheduled_start', 'scheduled_end']
        missing = [f for f in required_fields if f not in data or data[f] in (None, '')]
        if missing:
            return jsonify({'error': f"Missing required field(s): {', '.join(missing)}"}), 400

        # Validate FK references exist
        work_order = db.session.get(WorkOrder, data['work_order_id'])
        if not work_order:
            return jsonify({'error': f"Work order {data['work_order_id']} not found"}), 400

        machine = db.session.get(Machine, data['machine_id'])
        if not machine:
            return jsonify({'error': f"Machine {data['machine_id']} not found"}), 400

        try:
            scheduled_start = datetime.fromisoformat(data['scheduled_start'])
            scheduled_end = datetime.fromisoformat(data['scheduled_end'])
        except (ValueError, TypeError):
            return jsonify({'error': 'scheduled_start/scheduled_end must be valid ISO datetime strings'}), 400

        schedule_number = generate_number('SCH', ProductionSchedule, 'schedule_number')

        schedule = ProductionSchedule(
            schedule_number=schedule_number,
            work_order_id=data['work_order_id'],
            machine_id=data['machine_id'],
            scheduled_start=scheduled_start,
            scheduled_end=scheduled_end,
            status='scheduled',
            shift=data.get('shift'),
            notes=data.get('notes'),
            created_by=user_id
        )

        db.session.add(schedule)
        db.session.commit()

        return jsonify({'message': 'Schedule created', 'schedule_id': schedule.id, 'schedule_number': schedule_number}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500
@production_bp.route('/traceability/<search_term>', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def get_traceability(search_term):
    """Get complete traceability information for a batch or work order"""
    try:
        # Find work order by batch number or WO number
        work_order = WorkOrder.query.filter_by(batch_number=search_term).first()
        if not work_order:
            # Try searching by WO number
            work_order = WorkOrder.query.filter_by(wo_number=search_term).first()
        if not work_order:
            # Try partial match on WO number
            work_order = WorkOrder.query.filter(WorkOrder.wo_number.ilike(f'%{search_term}%')).first()
        if not work_order:
            return jsonify(error_response('api.error', error_code=404)), 404
        
        # Get production records
        production_records = ProductionRecord.query.filter_by(work_order_id=work_order.id).all()
        
        # Build production records safely
        records_list = []
        for record in production_records:
            try:
                prod_date = record.production_date
                if hasattr(prod_date, 'isoformat'):
                    prod_date_str = prod_date.isoformat()
                elif hasattr(prod_date, 'strftime'):
                    prod_date_str = prod_date.strftime('%Y-%m-%d')
                else:
                    prod_date_str = str(prod_date) if prod_date else None
                    
                records_list.append({
                    'id': record.id,
                    'production_date': prod_date_str,
                    'shift': record.shift,
                    'machine_name': record.machine.name if record.machine else None,
                    'operator_name': record.operator.full_name if record.operator else None,
                    'quantity_produced': float(record.quantity_produced or 0),
                    'quantity_good': float(record.quantity_good or 0),
                    'quantity_scrap': float(record.quantity_scrap or 0),
                    'downtime_minutes': int(record.downtime_minutes or 0),
                    'notes': record.notes
                })
            except Exception as rec_err:
                print(f"Error processing record {record.id}: {rec_err}")
                continue
        
        return jsonify({
            'batch_number': work_order.batch_number or work_order.wo_number,
            'work_order': {
                'id': work_order.id,
                'wo_number': work_order.wo_number,
                'product_name': get_product_name_from_new(work_order.product.code if work_order.product else None) or (work_order.product.name if work_order.product else 'Unknown'),
                'quantity': float(work_order.quantity or 0),
                'quantity_produced': float(work_order.quantity_produced or 0),
                'status': work_order.status,
                'machine_name': work_order.machine.name if work_order.machine else None,
                'scheduled_start_date': work_order.scheduled_start_date.isoformat() if work_order.scheduled_start_date else None,
                'scheduled_end_date': work_order.scheduled_end_date.isoformat() if work_order.scheduled_end_date else None,
                'actual_start_date': work_order.actual_start_date.isoformat() if work_order.actual_start_date else None,
                'actual_end_date': work_order.actual_end_date.isoformat() if work_order.actual_end_date else None
            },
            'production_records': records_list
        }), 200
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@production_bp.route('/dashboard/summary', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def get_production_dashboard():
    """Get production dashboard summary"""
    try:
        # Work Orders Summary
        total_wos = WorkOrder.query.count()
        active_wos = WorkOrder.query.filter(WorkOrder.status.in_(['planned', 'released', 'in_progress'])).count()
        completed_wos = WorkOrder.query.filter_by(status='completed').count()
        
        # Machine Status
        machines = Machine.query.filter_by(is_active=True).all()
        machine_status = {}
        for machine in machines:
            status = machine.status
            machine_status[status] = machine_status.get(status, 0) + 1
        
        return jsonify({
            'work_orders': {
                'total': total_wos,
                'active': active_wos,
                'completed': completed_wos
            },
            'machines': {
                'total_active': len(machines),
                'status_breakdown': machine_status
            }
        }), 200
    except Exception as e:
        print(f"Production dashboard error: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# ============= PACKING LIST =============
from models.production import PackingList, PackingListItem

# ===================== WIP STOCK =====================
# The WIP Stock page used to call /api/packing-list/wip-stock*, a blueprint that
# never existed - the page has been broken since the packing list moved to being
# per work order (found 2026-10-26, fixed 2026-11-19). The rows themselves were
# always written: shift production input and production approval both post into
# wip_stocks / wip_stock_movements. Only the read and correct endpoints were
# missing, and they belong here next to the code that writes them.

@production_bp.route('/wip-stock', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def list_wip_stock():
    from models.production import WIPStock

    page = request.args.get('page', 1, type=int)
    per_page = min(request.args.get('per_page', 20, type=int), 200)
    search = (request.args.get('search') or '').strip()

    query = WIPStock.query.join(Product, WIPStock.product_id == Product.id)
    if search:
        like = f'%{search}%'
        query = query.filter(db.or_(Product.name.ilike(like), Product.code.ilike(like)))

    rows = query.order_by(Product.name.asc()).paginate(page=page, per_page=per_page, error_out=False)
    return jsonify({
        'wip_stocks': [w.to_dict() for w in rows.items],
        'pagination': {'page': rows.page, 'pages': rows.pages or 1, 'per_page': per_page, 'total': rows.total},
    })


@production_bp.route('/wip-stock/<int:product_id>/movements', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def list_wip_stock_movements(product_id):
    from models.production import WIPStockMovement

    limit = min(request.args.get('limit', 100, type=int), 500)
    movements = (WIPStockMovement.query
                 .filter_by(product_id=product_id)
                 .order_by(WIPStockMovement.created_at.desc(), WIPStockMovement.id.desc())
                 .limit(limit).all())
    return jsonify({'movements': [m.to_dict() for m in movements]})


@production_bp.route('/wip-stock/adjustment', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def adjust_wip_stock():
    """Manual correction of a WIP figure, written as a movement like any other.

    A reason is required: a WIP balance that changes without one cannot be
    explained later, and this is the only place the figure can be edited by hand.
    """
    from models.production import WIPStock, WIPStockMovement

    data = request.get_json() or {}
    product_id = data.get('product_id')
    notes = (data.get('notes') or '').strip()
    if not product_id:
        return jsonify({'error': 'Produk wajib dipilih'}), 400
    if not notes:
        return jsonify({'error': 'Alasan penyesuaian wajib diisi'}), 400

    wip = WIPStock.query.filter_by(product_id=product_id).first()
    if not wip:
        return jsonify({'error': 'Produk ini belum punya stok WIP'}), 404

    pack = int(wip.pack_per_carton or 1) or 1
    try:
        carton = int(data.get('adjustment_carton') or 0)
        pcs = int(data.get('adjustment_pcs') if data.get('adjustment_pcs') is not None else carton * pack)
    except (TypeError, ValueError):
        return jsonify({'error': 'Jumlah penyesuaian harus angka'}), 400
    if carton == 0 and pcs == 0:
        return jsonify({'error': 'Jumlah penyesuaian tidak boleh nol'}), 400

    new_pcs = float(wip.quantity_pcs or 0) + pcs
    new_carton = float(wip.quantity_carton or 0) + carton
    if new_pcs < 0 or new_carton < 0:
        return jsonify({'error': 'Penyesuaian membuat stok WIP minus - periksa lagi jumlahnya'}), 400

    wip.quantity_pcs = new_pcs
    wip.quantity_carton = new_carton
    wip.last_updated_at = datetime.utcnow()

    user_id = int(get_jwt_identity())
    db.session.add(WIPStockMovement(
        wip_stock_id=wip.id, product_id=product_id, movement_type='adjustment',
        quantity_pcs=pcs, quantity_carton=carton,
        reference_type='adjustment', reference_number=None,
        balance_pcs=new_pcs, balance_carton=new_carton,
        notes=notes, created_by=user_id,
    ))
    db.session.commit()
    return jsonify({'message': 'Penyesuaian stok WIP tersimpan', 'wip_stock': wip.to_dict()})


@production_bp.route('/work-orders/<int:wo_id>/packing-list', methods=['GET'])
@jwt_required()
@require_permission('work_orders.view')
def get_packing_list(wo_id):
    """Get packing list for a work order and specific product"""
    try:
        work_order = db.session.get(WorkOrder, wo_id)
        if not work_order:
            return jsonify({'error': 'Work order not found'}), 404
        
        # Get product_name from query parameter (sent by frontend per shift)
        product_name_param = request.args.get('product_name', '').strip()
        
        # Get or create packing list
        # If product_name is provided, try to find packing list with matching product name
        if product_name_param:
            # Try to find existing packing list with this product name
            packing_list = PackingList.query.filter_by(
                work_order_id=wo_id,
                product_name=product_name_param
            ).first()
            
            if not packing_list:
                # Create new packing list with the specific product name
                packing_list = PackingList(
                    work_order_id=wo_id,
                    product_name=product_name_param,
                    total_karton=0,
                    last_carton_number=0
                )
                db.session.add(packing_list)
                db.session.commit()
        else:
            # Fallback: get first packing list for this WO (old behavior)
            packing_list = PackingList.query.filter_by(work_order_id=wo_id).first()
            
            if not packing_list:
                # Create new packing list
                packing_list = PackingList(
                    work_order_id=wo_id,
                    product_name=get_product_name_from_new(work_order.product.code if work_order.product else None) or (work_order.product.name if work_order.product else 'Unknown'),
                    total_karton=0,
                    last_carton_number=0
                )
                db.session.add(packing_list)
                db.session.commit()
        
        # Get items with pagination
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 20, type=int)
        
        items_query = PackingListItem.query.filter_by(packing_list_id=packing_list.id)\
            .order_by(PackingListItem.carton_number)
        
        paginated = items_query.paginate(page=page, per_page=per_page, error_out=False)
        
        return jsonify({
            'packing_list': packing_list.to_dict(),
            'items': [item.to_dict() for item in paginated.items],
            'pagination': {
                'page': page,
                'per_page': per_page,
                'total': paginated.total,
                'pages': paginated.pages
            }
        }), 200
    except Exception as e:
        print(f"Get packing list error: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-orders/<int:wo_id>/packing-list/sync', methods=['POST'])
@jwt_required()
@require_permission('work_orders.create')
def sync_packing_list(wo_id):
    """Sync packing list items based on actual karton count with user-defined start number"""
    try:
        work_order = db.session.get(WorkOrder, wo_id)
        if not work_order:
            return jsonify({'error': 'Work order not found'}), 404

        # Urutan wajib: penyelesaian barang jadi (semua batch ditutup) dulu, baru Packing List
        from models.batch_scheduling import ProductionBatch
        _batches = ProductionBatch.query.filter_by(work_order_id=wo_id).all()
        _open = [b for b in _batches if not b.admin_closed]
        if work_order.product and (work_order.product.material_type or '').strip().lower() == 'finished_goods' and _open:
            _msg = 'Penyelesaian barang jadi belum selesai: tutup semua batch dulu, baru buat Packing List.'
            return jsonify({'error': _msg, 'message': _msg}), 400
        
        data = request.get_json() or {}
        total_karton = data.get('total_karton', 0)
        start_carton_number = data.get('start_carton_number', 1)
        product_name = data.get('product_name', '').strip()
        
        # Validate start_carton_number (1-10000)
        if start_carton_number < 1:
            start_carton_number = 1
        if start_carton_number > 10000:
            start_carton_number = ((start_carton_number - 1) % 10000) + 1
        
        # Get or create packing list with specific product name
        if product_name:
            packing_list = PackingList.query.filter_by(
                work_order_id=wo_id,
                product_name=product_name
            ).first()
        else:
            packing_list = PackingList.query.filter_by(work_order_id=wo_id).first()
        
        if not packing_list:
            # Determine product name for new packing list
            if product_name:
                pl_product_name = product_name
            else:
                pl_product_name = get_product_name_from_new(work_order.product.code if work_order.product else None) or (work_order.product.name if work_order.product else 'Unknown')
            
            packing_list = PackingList(
                work_order_id=wo_id,
                product_name=pl_product_name,
                total_karton=total_karton,
                start_carton_number=start_carton_number,
                last_carton_number=0
            )
            db.session.add(packing_list)
            db.session.flush()
        else:
            # Update start_carton_number if changed
            packing_list.start_carton_number = start_carton_number
        
        # Delete existing items and recreate with new numbering
        PackingListItem.query.filter_by(packing_list_id=packing_list.id).delete()
        
        # Create items with sequential carton numbers starting from start_carton_number
        for i in range(total_karton):
            # Calculate carton number (reset at 10000)
            carton_num = ((start_carton_number + i - 1) % 10000) + 1
            
            item = PackingListItem(
                packing_list_id=packing_list.id,
                carton_number=carton_num,
                batch_mixing=packing_list.current_batch_mixing,
                is_batch_start=(i == 0)  # First item is batch start
            )
            db.session.add(item)
        
        # Update last carton number
        if total_karton > 0:
            packing_list.last_carton_number = ((start_carton_number + total_karton - 2) % 10000) + 1
        
        packing_list.total_karton = total_karton
        db.session.commit()
        
        return jsonify({
            'success': True,
            'packing_list': packing_list.to_dict(),
            'items_created': total_karton
        }), 200
    except Exception as e:
        db.session.rollback()
        print(f"Sync packing list error: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-orders/<int:wo_id>/packing-list/ocr-weigh-preview', methods=['POST'])
@jwt_required()
@require_permission('work_orders.create')
def ocr_preview_wo_packing_list(wo_id):
    """OCR the handwritten packing slip - this IS the intended data-entry
    path for Tutup SPK's packing list (2026-09-12), replacing Aida's
    one-carton-at-a-time manual typing, not just topping up cartons that
    'Sinkronkan' already pre-generated. Rows matching an existing
    PackingListItem (by carton number) will update it; rows with no match
    are flagged 'will_create' - a brand new carton straight from the photo,
    no prior Sinkronkan/manual step required at all. Preview only, no DB
    write (confirm via update_packing_list_items below)."""
    try:
        from utils.ocr_packing_list import process_packing_list_photo

        wo = db.session.get(WorkOrder, wo_id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404
        packing_list = PackingList.query.filter_by(work_order_id=wo_id).first()
        # No packing list yet? That's fine - OCR itself can be the very
        # first thing that creates one, so Aida never needs to click
        # Sinkronkan or type anything by hand first.
        packing_list_id_for_log = packing_list.id if packing_list else None

        photo = request.files.get('photo') or request.files.get('image')
        if not photo or not photo.filename:
            return jsonify({'success': False, 'error': 'File photo wajib diunggah (field: photo atau image)'}), 400
        image_bytes = photo.read()
        if not image_bytes:
            return jsonify({'success': False, 'error': 'File photo kosong (0 bytes)'}), 400

        result = process_packing_list_photo(
            image_bytes=image_bytes,
            product_name=wo.product.name if wo.product else '',
            product_id=wo.product_id,
            packing_list_id=packing_list_id_for_log,
            mime_type=photo.mimetype or 'image/jpeg'
        )

        existing_items = {item.carton_number: item.id for item in packing_list.items.all()} if packing_list else {}
        for row in result.get('rows', []):
            full_num = row.get('carton_number_full')
            row['item_id'] = existing_items.get(full_num)
            row['will_create'] = row['item_id'] is None and full_num is not None

        return jsonify({'success': True, **result}), 200
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@production_bp.route('/work-orders/<int:wo_id>/packing-list/items', methods=['PUT'])
@jwt_required()
@require_permission('work_orders.edit')
def update_packing_list_items(wo_id):
    """Update packing list items (weight, batch mixing) - and CREATE new
    cartons straight from OCR when no matching row exists yet (2026-09-12).
    This is the real intended data-entry path: Aida scans the physical
    packing slip and every carton on it lands in the system, whether or
    not 'Sinkronkan' happened to pre-generate that carton number - not
    just a top-up for cartons that already existed. See
    project_packing_list_consolidation memory."""
    try:
        wo = db.session.get(WorkOrder, wo_id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404

        # Get product_name from request body
        data = request.get_json()
        product_name = (data.get('product_name') or '').strip() or (wo.product.name if wo.product else None)
        items_data = data.get('items', [])

        # Find packing list with specific product name if provided, else
        # get-or-create - OCR can be the very first action on this WO's
        # packing list, no prior manual/Sinkronkan step required.
        if product_name:
            packing_list = PackingList.query.filter_by(
                work_order_id=wo_id,
                product_name=product_name
            ).first()
        else:
            packing_list = PackingList.query.filter_by(work_order_id=wo_id).first()

        if not packing_list:
            packing_list = PackingList(
                work_order_id=wo_id,
                product_name=product_name or (wo.product.name if wo.product else 'Unknown'),
                total_karton=0,
                start_carton_number=1,
                last_carton_number=0,
            )
            db.session.add(packing_list)
            db.session.flush()

        user_id = get_jwt_identity()
        today = get_local_today()
        now_time = get_local_now().time()
        created_count = 0

        for item_data in items_data:
            item_id = item_data.get('id')
            carton_number = item_data.get('carton_number')
            item = None
            if item_id:
                item = db.session.get(PackingListItem, item_id)
                if item and item.packing_list_id != packing_list.id:
                    item = None
            elif carton_number:
                item = PackingListItem.query.filter_by(
                    packing_list_id=packing_list.id, carton_number=carton_number
                ).first()
                if not item:
                    item = PackingListItem(packing_list_id=packing_list.id, carton_number=carton_number)
                    db.session.add(item)
                    db.session.flush()
                    created_count += 1

            if not item:
                continue

            if 'weight_kg' in item_data:
                item.weight_kg = item_data['weight_kg']
                # Manual or OCR-confirmed weigh event (2026-09-12) -
                # see project_packing_list_consolidation memory.
                item.weighed_by = user_id
                weigh_date = item_data.get('weigh_date')
                parsed_date = None
                if weigh_date and isinstance(weigh_date, str):
                    try:
                        parsed_date = datetime.strptime(weigh_date, '%Y-%m-%d').date()
                    except (ValueError, TypeError):
                        parsed_date = None
                item.weigh_date = parsed_date or today
                item.weigh_time = now_time
            if 'weight_gross_kg' in item_data:
                item.weight_gross_kg = item_data['weight_gross_kg']
            if 'qc_status' in item_data:
                item.qc_status = item_data['qc_status']
            if 'batch_mixing' in item_data:
                item.batch_mixing = item_data['batch_mixing']
            if 'is_batch_start' in item_data:
                item.is_batch_start = item_data['is_batch_start']

        if created_count:
            packing_list.total_karton = PackingListItem.query.filter_by(packing_list_id=packing_list.id).count()
            max_carton = db.session.query(func.max(PackingListItem.carton_number)).filter_by(
                packing_list_id=packing_list.id
            ).scalar()
            if max_carton:
                packing_list.last_carton_number = max_carton

        db.session.commit()

        return jsonify({
            'success': True,
            'message': 'Items updated successfully',
            'created_count': created_count,
            'packing_list_id': packing_list.id,
        }), 200
    except Exception as e:
        db.session.rollback()
        print(f"Update packing list items error: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-orders/<int:wo_id>/packing-list/batch-mixing', methods=['POST'])
@jwt_required()
@require_permission('work_orders.create')
def set_batch_mixing(wo_id):
    """Set new batch mixing for subsequent cartons"""
    try:
        data = request.get_json()
        product_name = data.get('product_name', '').strip()
        batch_mixing = data.get('batch_mixing', '')
        start_from_carton = data.get('start_from_carton')  # Optional: which carton to start from
        
        # Find packing list with specific product name if provided
        if product_name:
            packing_list = PackingList.query.filter_by(
                work_order_id=wo_id,
                product_name=product_name
            ).first()
        else:
            packing_list = PackingList.query.filter_by(work_order_id=wo_id).first()
        
        if not packing_list:
            return jsonify({'error': 'Packing list not found'}), 404
        
        packing_list.current_batch_mixing = batch_mixing
        
        # If start_from_carton specified, update that item as batch start
        if start_from_carton:
            item = PackingListItem.query.filter_by(
                packing_list_id=packing_list.id,
                carton_number=start_from_carton
            ).first()
            if item:
                item.is_batch_start = True
                item.batch_mixing = batch_mixing
                
                # Update all subsequent items with new batch
                subsequent_items = PackingListItem.query.filter(
                    PackingListItem.packing_list_id == packing_list.id,
                    PackingListItem.carton_number >= start_from_carton
                ).all()
                for sub_item in subsequent_items:
                    sub_item.batch_mixing = batch_mixing
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'current_batch_mixing': packing_list.current_batch_mixing
        }), 200
    except Exception as e:
        db.session.rollback()
        print(f"Set batch mixing error: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# ============= REMAINING STOCK (SISA ORDER) =============
@production_bp.route('/remaining-stocks', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def get_remaining_stocks():
    """Get all remaining stocks (Sisa Order)"""
    try:
        stocks = RemainingStock.query.order_by(RemainingStock.product_name).all()
        return jsonify({
            'remaining_stocks': [s.to_dict() for s in stocks],
            'total': len(stocks)
        }), 200
    except Exception as e:
        print(f"Get remaining stocks error: {e}")
        return jsonify({'error': str(e)}), 500


@production_bp.route('/remaining-stocks', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def create_remaining_stock():
    """Create new remaining stock entry"""
    try:
        user_id = get_jwt_identity()
        data = request.get_json()
        
        product_name = data.get('product_name')
        if not product_name:
            return jsonify({'error': 'Nama produk harus diisi'}), 400
        
        qty_karton = data.get('qty_karton', 0)
        if qty_karton <= 0:
            return jsonify({'error': 'Qty karton harus lebih dari 0'}), 400
        
        # If product_id provided, get product info
        product_id = data.get('product_id')
        product_code = data.get('product_code')
        
        if product_id:
            product = db.session.get(Product, product_id)
            if product:
                product_name = product.name
                product_code = product.code
        
        stock = RemainingStock(
            product_id=product_id,
            product_name=product_name,
            product_code=product_code,
            qty_karton=qty_karton,
            qty_pcs=data.get('qty_pcs'),
            pack_per_carton=data.get('pack_per_carton'),
            notes=data.get('notes'),
            location=data.get('location'),
            created_by=user_id
        )
        
        db.session.add(stock)
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Sisa order berhasil ditambahkan',
            'remaining_stock': stock.to_dict()
        }), 201
    except Exception as e:
        db.session.rollback()
        print(f"Create remaining stock error: {e}")
        return jsonify({'error': str(e)}), 500


@production_bp.route('/remaining-stocks/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def get_remaining_stock(id):
    """Get single remaining stock by ID"""
    try:
        stock = db.session.get(RemainingStock, id)
        if not stock:
            return jsonify({'error': 'Data tidak ditemukan'}), 404
        return jsonify({'remaining_stock': stock.to_dict()}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@production_bp.route('/remaining-stocks/<int:id>', methods=['PUT'])
@jwt_required()
@require_permission('production.edit')
def update_remaining_stock(id):
    """Update remaining stock entry"""
    try:
        user_id = get_jwt_identity()
        stock = db.session.get(RemainingStock, id)
        if not stock:
            return jsonify({'error': 'Data tidak ditemukan'}), 404
        
        data = request.get_json()
        
        # Update product info
        if 'product_id' in data:
            stock.product_id = data['product_id']
            if data['product_id']:
                product = db.session.get(Product, data['product_id'])
                if product:
                    stock.product_name = product.name
                    stock.product_code = product.code
        
        if 'product_name' in data:
            stock.product_name = data['product_name']
        if 'product_code' in data:
            stock.product_code = data['product_code']
        if 'qty_karton' in data:
            stock.qty_karton = data['qty_karton']
        if 'qty_pcs' in data:
            stock.qty_pcs = data['qty_pcs']
        if 'pack_per_carton' in data:
            stock.pack_per_carton = data['pack_per_carton']
        if 'notes' in data:
            stock.notes = data['notes']
        if 'location' in data:
            stock.location = data['location']
        
        stock.updated_by = user_id
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Sisa order berhasil diupdate',
            'remaining_stock': stock.to_dict()
        }), 200
    except Exception as e:
        db.session.rollback()
        print(f"Update remaining stock error: {e}")
        return jsonify({'error': str(e)}), 500


@production_bp.route('/remaining-stocks/<int:id>', methods=['DELETE'])
@jwt_required()
@require_permission('production.delete')
def delete_remaining_stock(id):
    """Delete remaining stock entry"""
    try:
        stock = db.session.get(RemainingStock, id)
        if not stock:
            return jsonify({'error': 'Data tidak ditemukan'}), 404
        
        db.session.delete(stock)
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Sisa order berhasil dihapus'
        }), 200
    except Exception as e:
        db.session.rollback()
        print(f"Delete remaining stock error: {e}")
        return jsonify({'error': str(e)}), 500


@production_bp.route('/remaining-stocks/export-excel', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def export_remaining_stocks_excel():
    """Export remaining stocks to Excel"""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
        
        stocks = RemainingStock.query.order_by(RemainingStock.product_name).all()
        
        wb = Workbook()
        ws = wb.active
        ws.title = "Sisa Order"
        
        # Styles
        header_font = Font(bold=True, color="FFFFFF", size=11)
        header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
        header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell_alignment = Alignment(horizontal="left", vertical="center")
        number_alignment = Alignment(horizontal="right", vertical="center")
        thin_border = Border(
            left=Side(style='thin'),
            right=Side(style='thin'),
            top=Side(style='thin'),
            bottom=Side(style='thin')
        )
        
        # Title
        ws.merge_cells('A1:D1')
        ws['A1'] = 'LAPORAN SISA ORDER'
        ws['A1'].font = Font(bold=True, size=14)
        ws['A1'].alignment = Alignment(horizontal="center")
        
        # Date
        ws.merge_cells('A2:D2')
        ws['A2'] = f'Tanggal: {get_local_now().strftime("%d/%m/%Y %H:%M")}'
        ws['A2'].alignment = Alignment(horizontal="center")
        
        # Headers
        headers = ['No', 'Nama Produk', 'Kode Produk', 'Qty Karton']
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=4, column=col, value=header)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_alignment
            cell.border = thin_border
        
        # Data
        for row_idx, stock in enumerate(stocks, 5):
            ws.cell(row=row_idx, column=1, value=row_idx - 4).border = thin_border
            ws.cell(row=row_idx, column=1).alignment = Alignment(horizontal="center")
            
            ws.cell(row=row_idx, column=2, value=stock.product_name).border = thin_border
            ws.cell(row=row_idx, column=2).alignment = cell_alignment
            
            ws.cell(row=row_idx, column=3, value=stock.product_code or '-').border = thin_border
            ws.cell(row=row_idx, column=3).alignment = cell_alignment
            
            ws.cell(row=row_idx, column=4, value=float(stock.qty_karton) if stock.qty_karton else 0).border = thin_border
            ws.cell(row=row_idx, column=4).alignment = number_alignment
        
        # Total row
        total_row = len(stocks) + 5
        ws.cell(row=total_row, column=1, value='').border = thin_border
        ws.merge_cells(f'B{total_row}:C{total_row}')
        ws.cell(row=total_row, column=2, value='TOTAL').border = thin_border
        ws.cell(row=total_row, column=2).font = Font(bold=True)
        ws.cell(row=total_row, column=2).alignment = Alignment(horizontal="right")
        ws.cell(row=total_row, column=3).border = thin_border
        
        total_karton = sum(float(s.qty_karton) if s.qty_karton else 0 for s in stocks)
        ws.cell(row=total_row, column=4, value=total_karton).border = thin_border
        ws.cell(row=total_row, column=4).font = Font(bold=True)
        ws.cell(row=total_row, column=4).alignment = number_alignment
        
        # Column widths
        ws.column_dimensions['A'].width = 6
        ws.column_dimensions['B'].width = 40
        ws.column_dimensions['C'].width = 20
        ws.column_dimensions['D'].width = 15
        
        # Save to BytesIO
        output = BytesIO()
        wb.save(output)
        output.seek(0)
        
        filename = f"Sisa_Order_{get_local_now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        
        return send_file(
            output,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename
        )
    except Exception as e:
        print(f"Export remaining stocks error: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# ============= WORK ORDER BOM (Editable copy of BOM for WO) =============

def _suggest_actual_from_material_issue(wo_id, material_id, target_uom, production_batch_id=None):
    """Sum MaterialIssueItem.issued_quantity (real FIFO-deducted warehouse
    output, per Tutup SPK design - Aida reviews/confirms this instead of
    typing actual consumption from scratch) across all MaterialIssue for this
    WO+material, converting each issue's own uom to the BOM row's uom via
    models/uom.py::UoMConversion. Returns (suggested_qty_or_None, note_or_None) -
    never silently guesses a wrong number when no conversion exists for a
    portion of the total; that portion is excluded and named in the note.
    When production_batch_id is given (Tutup Batch), scopes to just that
    batch's own MaterialIssue rows instead of the whole WO's."""
    from models.material_issue import MaterialIssue, MaterialIssueItem
    from models.uom import UnitOfMeasure, UoMConversion

    query = db.session.query(MaterialIssueItem.uom, func.coalesce(func.sum(MaterialIssueItem.issued_quantity), 0)) \
        .join(MaterialIssue, MaterialIssueItem.material_issue_id == MaterialIssue.id) \
        .filter(MaterialIssue.work_order_id == wo_id, MaterialIssueItem.material_id == material_id)
    if production_batch_id:
        query = query.filter(MaterialIssue.production_batch_id == production_batch_id)
    rows = query.group_by(MaterialIssueItem.uom).all()

    if not rows:
        return None, None

    target_uom_norm = (target_uom or '').strip().upper()
    total = 0.0
    unconverted = []

    for issue_uom, qty in rows:
        qty = float(qty or 0)
        if qty == 0:
            continue
        issue_uom_norm = (issue_uom or '').strip().upper()
        if issue_uom_norm == target_uom_norm:
            total += qty
            continue

        from_unit = UnitOfMeasure.query.filter(func.upper(UnitOfMeasure.code) == issue_uom_norm).first()
        to_unit = UnitOfMeasure.query.filter(func.upper(UnitOfMeasure.code) == target_uom_norm).first()
        conversion = None
        if from_unit and to_unit:
            conversion = UoMConversion.query.filter_by(
                from_uom_id=from_unit.id, to_uom_id=to_unit.id, material_id=material_id, is_active=True
            ).first() or UoMConversion.query.filter_by(
                from_uom_id=from_unit.id, to_uom_id=to_unit.id, material_id=None, product_id=None, is_active=True
            ).first()

        if conversion:
            total += qty * float(conversion.conversion_factor)
        else:
            unconverted.append(f'{qty} {issue_uom}')

    note = None
    if unconverted:
        note = f"Tidak bisa dikonversi ke {target_uom}: {', '.join(unconverted)} (belum ada rasio UOM untuk material ini)"

    if total == 0 and not unconverted:
        return None, None
    return (total if total > 0 else None), note


@production_bp.route('/batches/<int:batch_id>/bom', methods=['GET'])
@jwt_required()
@require_permission('work_orders.view')
def get_batch_bom(batch_id):
    """Bahan Aktual tree scoped to ONE ProductionBatch (Tutup Batch)."""
    try:
        from models.batch_scheduling import ProductionBatch

        batch = db.session.get(ProductionBatch, batch_id)
        if not batch:
            return jsonify({'error': 'Batch not found'}), 404

        items = WorkOrderBOMItem.query.filter_by(
            work_order_id=batch.work_order_id, production_batch_id=batch_id
        ).order_by(WorkOrderBOMItem.line_number).all()

        items_json = []
        for item in items:
            suggested_actual, suggested_note = (None, None)
            if item.item_type == 'material' and item.quantity_actual is None and item.material_id:
                suggested_actual, suggested_note = _suggest_actual_from_material_issue(
                    batch.work_order_id, item.material_id, item.uom, production_batch_id=batch_id
                )
            items_json.append({
                'id': item.id,
                'parent_item_id': item.parent_item_id,
                'depth': item.depth,
                'line_number': item.line_number,
                'material_id': item.material_id,
                'product_id': item.product_id,
                'item_name': item.item_name,
                'item_code': item.item_code,
                'item_type': item.item_type,
                'quantity_per_unit': float(item.quantity_per_unit) if item.quantity_per_unit else 0,
                'uom': item.uom,
                'scrap_percent': float(item.scrap_percent) if item.scrap_percent else 0,
                'quantity_planned': float(item.quantity_planned) if item.quantity_planned else 0,
                'quantity_actual': float(item.quantity_actual) if item.quantity_actual is not None else None,
                'actual_batch_number': item.actual_batch_number,
                'suggested_actual': suggested_actual,
                'suggested_actual_note': suggested_note,
                'unit_cost': float(item.unit_cost) if item.unit_cost else 0,
                'notes': item.notes,
            })

        return jsonify({
            'batch_id': batch_id,
            'batch_number': batch.batch_number,
            'work_order_id': batch.work_order_id,
            'planned_qty': float(batch.planned_qty),
            'admin_closed': batch.admin_closed,
            'bom_items': items_json,
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@production_bp.route('/batches/records', methods=['GET'])
@jwt_required()
@require_permission('work_orders.view')
def list_batch_records():
    """List batches available as a GMP Batch Record, newest first, with search + pagination."""
    try:
        from models.batch_scheduling import ProductionBatch

        page = request.args.get('page', 1, type=int)
        per_page = min(request.args.get('per_page', 50, type=int), 1000)
        search = request.args.get('search', '').strip()
        admin_closed = request.args.get('admin_closed')

        query = ProductionBatch.query.join(WorkOrder, ProductionBatch.work_order_id == WorkOrder.id).join(Product, WorkOrder.product_id == Product.id)

        if search:
            like = f'%{search}%'
            query = query.filter(or_(
                ProductionBatch.batch_number.ilike(like),
                WorkOrder.wo_number.ilike(like),
                Product.name.ilike(like),
            ))
        if admin_closed is not None:
            query = query.filter(ProductionBatch.admin_closed == (admin_closed.lower() == 'true'))

        query = query.order_by(ProductionBatch.scheduled_date.desc().nullslast(), ProductionBatch.id.desc())
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)

        items = [{
            'id': b.id,
            'batch_number': b.batch_number,
            'wo_number': b.work_order.wo_number if b.work_order else None,
            'product_name': b.work_order.product.name if b.work_order and b.work_order.product else None,
            'scheduled_date': b.scheduled_date.isoformat() if b.scheduled_date else None,
            'shift_number': b.shift_number,
            'machine_code': b.machine.code if b.machine else None,
            'uom': b.work_order.uom if b.work_order else None,
            'status': b.status,
            'planned_qty': float(b.planned_qty),
            'realized_qty': float(b.realized_qty),
            'admin_closed': b.admin_closed,
            'admin_closed_at': b.admin_closed_at.isoformat() if b.admin_closed_at else None,
        } for b in pagination.items]

        return jsonify({
            'items': items,
            'total': pagination.total,
            'page': page,
            'per_page': per_page,
            'pages': pagination.pages,
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@production_bp.route('/batches/<int:batch_id>/record', methods=['GET'])
@jwt_required()
@require_permission('work_orders.view')
def get_batch_record(batch_id):
    """Consolidated GMP-style Batch Record for one ProductionBatch (Catatan Pengolahan Bets).

    Joins ProductionBatch + WorkOrder/Product/BOM version + WorkOrderBOMItem
    (material actual-vs-planned) + ShiftProduction (operator/shift/output) +
    Inventory QC status (matched by batch_number) into one printable payload.
    """
    try:
        from models.batch_scheduling import ProductionBatch
        from models.production import ShiftProduction

        batch = db.session.get(ProductionBatch, batch_id)
        if not batch:
            return jsonify({'error': 'Batch not found'}), 404

        wo = batch.work_order
        product = wo.product if wo else None
        bom_version = wo.bom.version if wo and wo.bom else None

        # Bahan baku terpakai (planned vs actual), scoped to this batch
        bom_items = WorkOrderBOMItem.query.filter_by(
            work_order_id=batch.work_order_id, production_batch_id=batch_id
        ).order_by(WorkOrderBOMItem.line_number).all()
        materials = [{
            'id': i.id,
            'material_id': i.material_id,
            'item_name': i.item_name,
            'item_code': i.item_code,
            'item_type': i.item_type,
            'uom': i.uom,
            'quantity_planned': float(i.quantity_planned) if i.quantity_planned else 0,
            'quantity_actual': float(i.quantity_actual) if i.quantity_actual is not None else None,
            'variance': float(i.quantity_actual - i.quantity_planned) if (i.quantity_actual is not None and i.quantity_planned is not None) else None,
            'actual_batch_number': i.actual_batch_number,
        } for i in bom_items]

        # Parameter proses & hasil produksi per shift
        shift_records = ShiftProduction.query.filter_by(production_batch_id=batch_id).order_by(ShiftProduction.production_date, ShiftProduction.shift).all()
        if not shift_records:
            # Shift input rarely sets production_batch_id explicitly. Fall
            # back to the WO's shift records ONLY when this WO has exactly
            # one ProductionBatch (unambiguous) - otherwise leave empty
            # rather than misattribute another batch's shift to this one.
            from models.batch_scheduling import ProductionBatch as _PB
            if _PB.query.filter_by(work_order_id=batch.work_order_id).count() == 1:
                shift_records = ShiftProduction.query.filter_by(work_order_id=batch.work_order_id).order_by(ShiftProduction.production_date, ShiftProduction.shift).all()
        shifts = [{
            'id': s.id,
            'production_date': s.production_date.isoformat() if s.production_date else None,
            'shift': s.shift,
            'sub_shift': s.sub_shift,
            'machine_id': s.machine_id,
            'machine_name': s.machine.name if s.machine else None,
            'operator_id': s.operator_id,
            'operator_name': s.operator.full_name if s.operator else None,
            'supervisor_id': s.supervisor_id,
            'supervisor_name': s.supervisor.full_name if s.supervisor else None,
            'shift_start': s.shift_start.isoformat() if s.shift_start else None,
            'shift_end': s.shift_end.isoformat() if s.shift_end else None,
            'target_quantity': float(s.target_quantity) if s.target_quantity else 0,
            'actual_quantity': float(s.actual_quantity) if s.actual_quantity else 0,
            'good_quantity': float(s.good_quantity) if s.good_quantity else 0,
            'reject_quantity': float(s.reject_quantity) if s.reject_quantity else 0,
            'rework_quantity': float(s.rework_quantity) if s.rework_quantity else 0,
            'uom': s.uom,
        } for s in shift_records]

        total_good = sum(s['good_quantity'] for s in shifts)
        total_reject = sum(s['reject_quantity'] for s in shifts)
        total_rework = sum(s['rework_quantity'] for s in shifts)
        total_actual = sum(s['actual_quantity'] for s in shifts)
        yield_percent = round((total_good / total_actual * 100), 2) if total_actual else None

        # Status QC output batch ini - Inventory hasil produksi disimpan per
        # WorkOrder (batch_number=wo_number, lihat auto_receive_finished_goods),
        # bukan per ProductionBatch individual, jadi cocokkan lewat work_order_id
        # + product_id. Catatan: kalau satu WO dipecah jadi beberapa
        # ProductionBatch, baris QC ini mewakili keseluruhan output WO, bukan
        # persis output batch ini saja.
        qc_rows = Inventory.query.filter_by(work_order_id=batch.work_order_id, product_id=product.id).all() if product else []
        qc_status = [{
            'inventory_id': q.id,
            'location': q.location.location_code if q.location else None,
            'quantity_on_hand': float(q.quantity_on_hand),
            'stock_status': q.stock_status,
            'qc_date': q.qc_date.isoformat() if q.qc_date else None,
            'qc_notes': q.qc_notes,
        } for q in qc_rows]

        return jsonify({
            'batch_id': batch.id,
            'batch_number': batch.batch_number,
            'work_order_id': batch.work_order_id,
            'wo_number': wo.wo_number if wo else None,
            'product_id': product.id if product else None,
            'product_name': product.name if product else None,
            'product_code': product.code if product else None,
            'bom_version': bom_version,
            'scheduled_date': batch.scheduled_date.isoformat() if batch.scheduled_date else None,
            'shift_number': batch.shift_number,
            'machine_id': batch.machine_id,
            'machine_name': batch.machine.name if batch.machine else None,
            'planned_qty': float(batch.planned_qty),
            'realized_qty': float(batch.realized_qty),
            'status': batch.status,
            'materials': materials,
            'shifts': shifts,
            'summary': {
                'total_actual': total_actual,
                'total_good': total_good,
                'total_reject': total_reject,
                'total_rework': total_rework,
                'yield_percent': yield_percent,
            },
            'qc_status': qc_status,
            'admin_closed': batch.admin_closed,
            'admin_closed_at': batch.admin_closed_at.isoformat() if batch.admin_closed_at else None,
            'admin_closed_by_name': batch.admin_closed_by and db.session.get(User, batch.admin_closed_by).full_name,
            'approved_by_name': batch.approved_by_user.full_name if batch.approved_by_user else None,
            'approved_at': batch.approved_at.isoformat() if batch.approved_at else None,
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@production_bp.route('/batches/weekly-report', methods=['GET'])
@jwt_required()
@require_permission('work_orders.view')
def get_batch_weekly_report():
    """Weekly roll-up of GMP Batch Records (Catatan Pengolahan Bets) - every
    ProductionBatch scheduled within [start_date, end_date], with per-batch
    Grade A/B/C + yield plus a week-level summary. Each row links to the
    full single-batch record (/batches/<id>/record) for the detailed view.

    Same caveat as get_batch_record(): shift output is only attributed here
    when ShiftProduction.production_batch_id is set directly - shifts only
    linked via work_order_id are NOT included in this listing (unlike the
    single-batch endpoint, which has a safe unambiguous-WO fallback; doing
    that per-batch here would risk double-counting a WO's shifts across
    multiple batches in the same week).
    """
    try:
        from models.batch_scheduling import ProductionBatch
        from models.production import ShiftProduction

        start_date_str = request.args.get('start_date')
        end_date_str = request.args.get('end_date')
        if not start_date_str or not end_date_str:
            return jsonify({'error': 'start_date and end_date are required (YYYY-MM-DD)'}), 400
        try:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
        except ValueError:
            return jsonify({'error': 'Invalid date format, expected YYYY-MM-DD'}), 400
        if end_date < start_date:
            return jsonify({'error': 'end_date must not be before start_date'}), 400
        if (end_date - start_date) > timedelta(days=31):
            return jsonify({'error': 'Range too wide - max 31 days per report'}), 400

        batches = (ProductionBatch.query
                   .join(WorkOrder, ProductionBatch.work_order_id == WorkOrder.id)
                   .join(Product, WorkOrder.product_id == Product.id)
                   .filter(ProductionBatch.scheduled_date >= start_date,
                           ProductionBatch.scheduled_date <= end_date)
                   .order_by(ProductionBatch.scheduled_date, ProductionBatch.id)
                   .all())

        batch_ids = [b.id for b in batches]
        shift_totals: dict = {}
        if batch_ids:
            shift_rows = (ShiftProduction.query
                          .filter(ShiftProduction.production_batch_id.in_(batch_ids))
                          .all())
            for s in shift_rows:
                t = shift_totals.setdefault(s.production_batch_id, {'good': 0.0, 'reject': 0.0, 'rework': 0.0, 'actual': 0.0})
                t['good'] += float(s.good_quantity or 0)
                t['reject'] += float(s.reject_quantity or 0)
                t['rework'] += float(s.rework_quantity or 0)
                t['actual'] += float(s.actual_quantity or 0)

        batch_rows = []
        wk_planned = wk_realized = wk_good = wk_reject = wk_rework = wk_actual = 0.0
        wk_closed = 0
        for b in batches:
            t = shift_totals.get(b.id, {'good': 0.0, 'reject': 0.0, 'rework': 0.0, 'actual': 0.0})
            yield_pct = round((t['good'] / t['actual'] * 100), 2) if t['actual'] else None
            wk_planned += float(b.planned_qty or 0)
            wk_realized += float(b.realized_qty or 0)
            wk_good += t['good']
            wk_reject += t['reject']
            wk_rework += t['rework']
            wk_actual += t['actual']
            if b.admin_closed:
                wk_closed += 1
            batch_rows.append({
                'id': b.id,
                'batch_number': b.batch_number,
                'wo_number': b.work_order.wo_number if b.work_order else None,
                'product_name': b.work_order.product.name if b.work_order and b.work_order.product else None,
                'scheduled_date': b.scheduled_date.isoformat() if b.scheduled_date else None,
                'status': b.status,
                'planned_qty': float(b.planned_qty or 0),
                'realized_qty': float(b.realized_qty or 0),
                'good_quantity': t['good'],
                'reject_quantity': t['reject'],
                'rework_quantity': t['rework'],
                'yield_percent': yield_pct,
                'admin_closed': b.admin_closed,
            })

        wk_yield_pct = round((wk_good / wk_actual * 100), 2) if wk_actual else None

        return jsonify({
            'period': {'start_date': start_date.isoformat(), 'end_date': end_date.isoformat()},
            'summary': {
                'total_batches': len(batches),
                'batches_closed': wk_closed,
                'batches_open': len(batches) - wk_closed,
                'total_planned_qty': wk_planned,
                'total_realized_qty': wk_realized,
                'total_good': wk_good,
                'total_reject': wk_reject,
                'total_rework': wk_rework,
                'yield_percent': wk_yield_pct,
            },
            'batches': batch_rows,
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-orders/<int:wo_id>/bom', methods=['GET'])
@jwt_required()
@require_permission('work_orders.view')
def get_work_order_bom(wo_id):
    """Get BOM items for a work order (WO-specific copy or from master BOM)"""
    try:
        wo = db.session.get(WorkOrder, wo_id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404
        
        # Check if WO has its own BOM items
        wo_bom_items = WorkOrderBOMItem.query.filter_by(work_order_id=wo_id).order_by(WorkOrderBOMItem.line_number).all()
        
        if wo_bom_items:
            # Return WO-specific BOM
            items_json = []
            for item in wo_bom_items:
                suggested_actual, suggested_note = (None, None)
                if item.item_type == 'material' and item.quantity_actual is None and item.material_id:
                    suggested_actual, suggested_note = _suggest_actual_from_material_issue(wo_id, item.material_id, item.uom)
                items_json.append({
                    'id': item.id,
                    'parent_item_id': item.parent_item_id,
                    'depth': item.depth,
                    'line_number': item.line_number,
                    'material_id': item.material_id,
                    'product_id': item.product_id,
                    'item_name': item.item_name,
                    'item_code': item.item_code,
                    'item_type': item.item_type,
                    'quantity_per_unit': float(item.quantity_per_unit) if item.quantity_per_unit else 0,
                    'uom': item.uom,
                    'scrap_percent': float(item.scrap_percent) if item.scrap_percent else 0,
                    'quantity_planned': float(item.quantity_planned) if item.quantity_planned else 0,
                    'quantity_actual': float(item.quantity_actual) if item.quantity_actual is not None else None,
                'actual_batch_number': item.actual_batch_number,
                    'suggested_actual': suggested_actual,
                    'suggested_actual_note': suggested_note,
                    'unit_cost': float(item.unit_cost) if item.unit_cost else 0,
                    'total_cost_planned': float(item.total_cost_planned) if item.total_cost_planned is not None else 0,
                    'total_cost_actual': float(item.total_cost_actual) if item.total_cost_actual is not None else None,
                    'is_modified': item.is_modified,
                    'is_added': item.is_added,
                    'modification_reason': item.modification_reason,
                    'notes': item.notes
                })

            # Cost variance summary (informasional, bukan jurnal GL - sistem
            # ini posting HPP/Persediaan pakai biaya aktual/FIFO riil di
            # Shipping, bukan biaya standar, jadi tidak ada saldo "standard
            # cost" di GL yang perlu direkonsiliasi lewat jurnal selisih.
            # Ini murni laporan selisih biaya aktual vs rencana BOM per SPK
            # untuk kontrol produksi/manajemen - keputusan user 2026-10-16).
            total_planned = sum(float(i.total_cost_planned or 0) for i in wo_bom_items)
            total_actual = sum(float(i.total_cost_actual or 0) for i in wo_bom_items if i.total_cost_actual is not None)
            items_with_actual = sum(1 for i in wo_bom_items if i.total_cost_actual is not None)
            cost_summary = {
                'total_cost_planned': total_planned,
                'total_cost_actual': total_actual if items_with_actual > 0 else None,
                'variance': (total_actual - total_planned) if items_with_actual > 0 else None,
                'variance_percent': round((total_actual - total_planned) / total_planned * 100, 2) if items_with_actual > 0 and total_planned > 0 else None,
                'items_with_actual_cost': items_with_actual,
                'items_total': len(wo_bom_items),
            }

            return jsonify({
                'source': 'work_order',
                'work_order_id': wo_id,
                'wo_number': wo.wo_number,
                'product_id': wo.product_id,
                'bom_items': items_json,
                'cost_summary': cost_summary
            }), 200
        
        # If no WO-specific BOM, find master BOM
        # First check if bom_id is set, otherwise find active BOM by product_id
        bom = None
        if wo.bom_id:
            bom = db.session.get(BillOfMaterials, wo.bom_id)
        
        if not bom and wo.product_id:
            # Find active BOM for this product
            bom = BillOfMaterials.query.filter_by(
                product_id=wo.product_id,
                is_active=True
            ).first()
        
        if bom:
            return jsonify({
                'source': 'master_bom',
                'work_order_id': wo_id,
                'wo_number': wo.wo_number,
                'product_id': wo.product_id,
                'bom_id': bom.id,
                'bom_number': bom.bom_number,
                'pack_per_carton': bom.pack_per_carton or 1,
                'batch_size': float(bom.batch_size) if bom.batch_size else 1,
                'bom_items': [{
                    'id': item.id,
                    'line_number': item.line_number,
                    'material_id': item.material_id,
                    'product_id': item.product_id,
                    'item_name': item.item_name,
                    'item_code': item.item_code,
                    'item_type': item.item_type,
                    'quantity': float(item.quantity) if item.quantity else 0,
                    'uom': item.uom,
                    'scrap_percent': float(item.scrap_percent) if item.scrap_percent else 0,
                    'unit_cost': float(item.unit_cost) if item.unit_cost else 0,
                    'notes': item.notes
                } for item in bom.items]
            }), 200
        
        return jsonify({
            'source': 'none',
            'work_order_id': wo_id,
            'wo_number': wo.wo_number,
                'product_id': wo.product_id,
            'bom_items': [],
            'message': 'No BOM associated with this work order'
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-orders/<int:wo_id>/bom/copy-from-master', methods=['POST'])
@jwt_required()
@require_permission('work_orders.create')
def copy_bom_to_work_order(wo_id):
    """Manual re-copy of BOM items from master BOM to a work order.

    Since 2026-10-16, WO creation snapshots the BOM automatically (see
    utils/bom_snapshot.py) - this endpoint now only matters for a WO
    created before that fix, or one whose BOM items were deliberately
    deleted to re-copy a newer master BOM on purpose."""
    try:
        from utils.bom_snapshot import snapshot_bom_to_work_order

        user_id = get_jwt_identity()
        wo = db.session.get(WorkOrder, wo_id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404

        existing = WorkOrderBOMItem.query.filter_by(work_order_id=wo_id).first()
        if existing:
            return jsonify({'error': 'Work order already has BOM items. Delete them first to re-copy.'}), 400

        bom, items_copied = snapshot_bom_to_work_order(wo)
        if not bom:
            return jsonify({'error': 'No BOM found for this work order'}), 404

        db.session.commit()

        return jsonify({
            'message': f'BOM items copied from {bom.bom_number} to work order',
            'items_copied': items_copied
        }), 201

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-orders/<int:wo_id>/bom/<int:item_id>', methods=['PUT'])
@jwt_required()
@require_permission('work_orders.edit')
def update_work_order_bom_item(wo_id, item_id):
    """Update a WO BOM item (does NOT affect master BOM)"""
    try:
        user_id = get_jwt_identity()
        
        item = WorkOrderBOMItem.query.filter_by(id=item_id, work_order_id=wo_id).first()
        if not item:
            return jsonify({'error': 'BOM item not found'}), 404
        
        data = request.get_json()
        
        # Update fields
        if 'quantity_per_unit' in data:
            item.quantity_per_unit = data['quantity_per_unit']
        if 'scrap_percent' in data:
            item.scrap_percent = data['scrap_percent']
        if 'unit_cost' in data:
            item.unit_cost = data['unit_cost']
        if 'notes' in data:
            item.notes = data['notes']
        if 'modification_reason' in data:
            item.modification_reason = data['modification_reason']
        if 'quantity_actual' in data:
            item.quantity_actual = data['quantity_actual']
        
        # Recalculate planned quantity
        wo = db.session.get(WorkOrder, wo_id)
        if wo:
            wo_quantity = float(wo.quantity) if wo.quantity else 0
            qty_per_unit = float(item.quantity_per_unit) if item.quantity_per_unit else 0
            item.quantity_planned = qty_per_unit * wo_quantity
            
            # Calculate variance if actual is set
            if item.quantity_actual is not None:
                item.quantity_variance = float(item.quantity_actual) - float(item.quantity_planned)
        
        # Mark as modified
        item.is_modified = True
        item.modified_by = user_id
        item.modified_at = datetime.utcnow()
        
        db.session.commit()
        
        return jsonify({
            'message': 'BOM item updated (master BOM unchanged)',
            'item': {
                'id': item.id,
                'item_name': item.item_name,
                'quantity_per_unit': float(item.quantity_per_unit),
                'quantity_planned': float(item.quantity_planned) if item.quantity_planned else 0,
                'is_modified': item.is_modified
            }
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-orders/<int:wo_id>/bom', methods=['POST'])
@jwt_required()
@require_permission('work_orders.create')
def add_work_order_bom_item(wo_id):
    """Add a new BOM item to work order (manual addition)"""
    try:
        user_id = get_jwt_identity()
        
        wo = db.session.get(WorkOrder, wo_id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404
        
        data = request.get_json()
        
        # Get next line number
        max_line = db.session.query(func.max(WorkOrderBOMItem.line_number)).filter_by(work_order_id=wo_id).scalar()
        next_line = (max_line or 0) + 1
        
        # Get item details
        item_name = data.get('item_name', '')
        item_code = data.get('item_code', '')
        item_type = data.get('item_type', '')
        
        # If material_id provided, get details from material
        material_id = data.get('material_id')
        if material_id:
            material = db.session.get(Material, material_id)
            if material:
                item_name = material.name
                item_code = material.code
                item_type = material.material_type
        
        # Calculate planned quantity
        wo_quantity = float(wo.quantity) if wo.quantity else 0
        qty_per_unit = float(data.get('quantity_per_unit', 0))
        qty_planned = qty_per_unit * wo_quantity
        
        item = WorkOrderBOMItem(
            work_order_id=wo_id,
            line_number=next_line,
            material_id=material_id,
            product_id=data.get('product_id'),
            item_name=item_name,
            item_code=item_code,
            item_type=item_type,
            quantity_per_unit=qty_per_unit,
            uom=data.get('uom', 'pcs'),
            scrap_percent=data.get('scrap_percent', 0),
            quantity_planned=qty_planned,
            unit_cost=data.get('unit_cost'),
            is_modified=False,
            is_added=True,  # Mark as manually added
            modified_by=user_id,
            modified_at=datetime.utcnow(),
            modification_reason=data.get('modification_reason', 'Manually added'),
            notes=data.get('notes')
        )
        
        db.session.add(item)
        db.session.commit()
        
        return jsonify({
            'message': 'BOM item added to work order',
            'item': {
                'id': item.id,
                'line_number': item.line_number,
                'item_name': item.item_name,
                'quantity_per_unit': float(item.quantity_per_unit),
                'quantity_planned': float(item.quantity_planned) if item.quantity_planned else 0
            }
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-orders/<int:wo_id>/bom/<int:item_id>', methods=['DELETE'])
@jwt_required()
@require_permission('work_orders.delete')
def delete_work_order_bom_item(wo_id, item_id):
    """Delete a WO BOM item (does NOT affect master BOM)"""
    try:
        item = WorkOrderBOMItem.query.filter_by(id=item_id, work_order_id=wo_id).first()
        if not item:
            return jsonify({'error': 'BOM item not found'}), 404
        
        db.session.delete(item)
        db.session.commit()
        
        return jsonify({'message': 'BOM item deleted from work order (master BOM unchanged)'}), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-orders/<int:wo_id>/bom/actual', methods=['PUT'])
@jwt_required()
@require_permission('work_orders.edit')
def update_work_order_bom_actual(wo_id):
    """Bulk update actual quantities for all WO BOM items after production input"""
    try:
        user_id = int(get_jwt_identity())
        data = request.get_json()
        items_data = data.get('items', [])  # [{item_id, quantity_actual, notes}]

        wo = db.session.get(WorkOrder, wo_id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404

        # Batches already closed via "Tutup Batch" are locked - this endpoint
        # is the only writer of quantity_actual, so the lock has to be
        # enforced here, not just by hiding the edit button in the frontend
        # (a prior gap: this check was missing entirely, letting a closed
        # batch's actuals be silently overwritten through this same endpoint).
        from models.batch_scheduling import ProductionBatch
        closed_batch_ids = {
            b.id for b in ProductionBatch.query.filter_by(work_order_id=wo_id, admin_closed=True).all()
        }

        updated = 0
        locked_skipped = 0
        for entry in items_data:
            item_id = entry.get('item_id')
            qty_actual = entry.get('quantity_actual')
            if item_id is None or qty_actual is None:
                continue
            item = WorkOrderBOMItem.query.filter_by(id=item_id, work_order_id=wo_id).first()
            if not item:
                continue
            if item.production_batch_id and item.production_batch_id in closed_batch_ids:
                locked_skipped += 1
                continue
            item.quantity_actual = float(qty_actual)
            if item.quantity_planned is not None:
                item.quantity_variance = float(qty_actual) - float(item.quantity_planned)

            # Actual cost: real FIFO cost of what was actually issued to this
            # WO/batch for this material (MaterialIssueItem.total_cost),
            # not the frozen BOM unit_cost - that's the whole point of a
            # cost variance (price variance shows up when the material's
            # real cost at issue time differs from what the BOM assumed).
            # Falls back to planned unit_cost x actual qty only when no
            # MaterialIssue exists yet to look up (e.g. actual entered
            # before issuing) so total_cost_actual is never left null.
            if item.material_id:
                from models.material_issue import MaterialIssue, MaterialIssueItem
                issue_q = db.session.query(func.coalesce(func.sum(MaterialIssueItem.total_cost), 0)).join(
                    MaterialIssue, MaterialIssueItem.material_issue_id == MaterialIssue.id
                ).filter(
                    MaterialIssue.work_order_id == wo_id,
                    MaterialIssueItem.material_id == item.material_id,
                )
                if item.production_batch_id:
                    issue_q = issue_q.filter(MaterialIssue.production_batch_id == item.production_batch_id)
                real_cost = float(issue_q.scalar() or 0)
                item.total_cost_actual = real_cost if real_cost > 0 else float(qty_actual) * float(item.unit_cost or 0)
            else:
                item.total_cost_actual = float(qty_actual) * float(item.unit_cost or 0)
            if entry.get('notes') is not None:
                item.notes = entry['notes']
            batch_number = entry.get('batch_number')
            if batch_number:
                # Server-side re-check (2026-09-11) - the frontend only lets
                # the user pick a released batch in the picker modal, but
                # this endpoint must not trust that blindly since the batch
                # could have been quarantined/rejected between then and now.
                from models.warehouse import Inventory
                inv_q = Inventory.query.filter_by(batch_number=batch_number)
                if item.material_id:
                    inv_q = inv_q.filter_by(material_id=item.material_id)
                elif item.product_id:
                    inv_q = inv_q.filter_by(product_id=item.product_id)
                blocked = inv_q.filter(Inventory.stock_status.in_(['quarantine', 'reject'])).first()
                if blocked:
                    return jsonify({
                        'error': f'Batch {batch_number} untuk {item.item_name} berstatus {blocked.stock_status} - tidak bisa dipakai. Hubungi QC untuk release terlebih dahulu.'
                    }), 400
                item.actual_batch_number = batch_number
            item.is_modified = True
            item.modified_by = user_id
            item.modified_at = datetime.utcnow()
            updated += 1

        db.session.commit()
        message = f'{updated} BOM item(s) actual quantity updated'
        if locked_skipped:
            message += f' ({locked_skipped} dilewati karena batch-nya sudah ditutup)'
        return jsonify({'message': message, 'updated': updated, 'locked_skipped': locked_skipped}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-orders/<int:wo_id>/bom/reset', methods=['POST'])
@jwt_required()
@require_permission('work_orders.create')
def reset_work_order_bom(wo_id):
    """Delete all WO BOM items and re-copy from master BOM"""
    try:
        wo = db.session.get(WorkOrder, wo_id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404

        # Delete existing WO BOM items
        WorkOrderBOMItem.query.filter_by(work_order_id=wo_id).delete()
        db.session.commit()

        return jsonify({'message': 'Work order BOM items deleted. You can now copy from master BOM again.'}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


def _materialize_bom_tree(wo_id, product_id, quantity, parent_item_id, depth, line_counter,
                           max_depth=10, _path=None, _material_id_to_product_id=None, production_batch_id=None):
    """Recursively walk a product's active BOM (Barang Jadi -> WIP -> Mixing) and
    persist ONE WorkOrderBOMItem row per line at EVERY level - unlike
    utils/bom_explosion.py::explode_bom_requirements() (which flattens/merges
    materials for shortage-calculation purposes), this always shows the full
    composition at every level with no merging, so each row maps 1:1 to a UI
    tree node the user can input actual consumption against.
    line_counter is a single-element list used as a mutable int (line_number
    must be unique per WO, not just per level).
    Reuses bom_explosion's own material-code-matching: in this production data,
    NO BOMItem row actually uses product_id for a WIP sub-assembly - they're all
    stored as material_id where the Material's code happens to match a Product
    with its own active BOM (confirmed via bom_explosion.py's docstring and via
    live testing on WO id 3)."""
    from utils.bom_explosion import _build_material_code_to_active_bom_map

    _path = _path or []
    if _material_id_to_product_id is None:
        _material_id_to_product_id = _build_material_code_to_active_bom_map()
    if product_id in _path:
        return  # circular BOM - skip rather than crash the whole closing flow
    if depth > max_depth:
        return

    bom = BillOfMaterials.query.filter_by(product_id=product_id, is_active=True).first()
    if not bom:
        return

    for bom_item in bom.items:
        required_qty = float(bom_item.quantity) * quantity
        line_counter[0] += 1

        matched_sub_product_id = None
        if bom_item.material_id and bom_item.material_id in _material_id_to_product_id:
            matched_sub_product_id = _material_id_to_product_id[bom_item.material_id]
        elif bom_item.product_id:
            matched_sub_product_id = bom_item.product_id

        if matched_sub_product_id:
            sub_bom = BillOfMaterials.query.filter_by(product_id=matched_sub_product_id, is_active=True).first()
            sub_name = bom_item.product.name if bom_item.product_id else (bom_item.material.name if bom_item.material else 'Unknown')
            sub_code = bom_item.product.code if bom_item.product_id else (bom_item.material.code if bom_item.material else None)
            row = WorkOrderBOMItem(
                work_order_id=wo_id,
                production_batch_id=production_batch_id,
                parent_item_id=parent_item_id,
                depth=depth,
                line_number=line_counter[0],
                material_id=bom_item.material_id,
                product_id=matched_sub_product_id,
                item_name=sub_name,
                item_code=sub_code,
                item_type='wip_sub_assembly',
                quantity_per_unit=bom_item.quantity,
                uom=bom_item.uom,
                scrap_percent=bom_item.scrap_percent or 0,
                quantity_planned=required_qty,
                unit_cost=bom_item.unit_cost,
            )
            db.session.add(row)
            db.session.flush()  # need row.id as parent_item_id for children

            if sub_bom is not None:
                _materialize_bom_tree(
                    wo_id, matched_sub_product_id, required_qty, row.id, depth + 1,
                    line_counter, max_depth=max_depth, _path=_path + [product_id],
                    _material_id_to_product_id=_material_id_to_product_id,
                    production_batch_id=production_batch_id,
                )

        elif bom_item.material_id:
            row = WorkOrderBOMItem(
                work_order_id=wo_id,
                production_batch_id=production_batch_id,
                parent_item_id=parent_item_id,
                depth=depth,
                line_number=line_counter[0],
                material_id=bom_item.material_id,
                item_name=bom_item.material.name if bom_item.material else 'Unknown',
                item_code=bom_item.material.code if bom_item.material else None,
                item_type='material',
                quantity_per_unit=bom_item.quantity,
                uom=bom_item.uom,
                scrap_percent=bom_item.scrap_percent or 0,
                quantity_planned=required_qty,
                unit_cost=bom_item.unit_cost,
            )
            db.session.add(row)


@production_bp.route('/work-orders/<int:wo_id>/batches/<int:batch_id>/bom/expand-tree', methods=['POST'])
@jwt_required()
@require_permission('work_orders.create')
def expand_batch_bom_tree(wo_id, batch_id):
    """Same as expand_work_order_bom_tree, but scoped to ONE ProductionBatch
    (Tutup Batch / partial closing) - materializes the tree scaled to the
    batch's own planned_qty, not the whole WO's quantity, and tags every row
    with production_batch_id so it never collides with other batches' rows
    or with legacy WO-wide rows (production_batch_id IS NULL) for the same
    WorkOrderBOMItem.line_number unique constraint."""
    try:
        from models.batch_scheduling import ProductionBatch

        wo = db.session.get(WorkOrder, wo_id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404
        if not wo.product_id:
            return jsonify({'error': 'Work order has no product'}), 400

        batch = db.session.get(ProductionBatch, batch_id)
        if not batch or batch.work_order_id != wo_id:
            return jsonify({'error': 'Batch not found for this work order'}), 404

        bom = wo.bom or BillOfMaterials.query.filter_by(product_id=wo.product_id, is_active=True).first()
        if not bom:
            return jsonify({'error': 'Tidak ada BOM untuk produk work order ini'}), 400

        WorkOrderBOMItem.query.filter_by(work_order_id=wo_id, production_batch_id=batch_id).delete()
        db.session.flush()

        # line_number must stay unique across the WHOLE WO (unique_wo_bom_line),
        # not just within this batch - start past whatever the highest
        # existing line_number is (other batches, or legacy WO-wide rows).
        max_line = db.session.query(db.func.max(WorkOrderBOMItem.line_number)).filter_by(work_order_id=wo_id).scalar() or 0
        line_counter = [max_line]
        _materialize_bom_tree(wo_id, wo.product_id, float(batch.planned_qty), None, 1, line_counter, production_batch_id=batch_id)
        db.session.commit()

        count = WorkOrderBOMItem.query.filter_by(work_order_id=wo_id, production_batch_id=batch_id).count()
        return jsonify({'message': f'{count} baris BOM (semua level) berhasil dibuat untuk batch {batch.batch_number}', 'total_rows': count}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@production_bp.route('/work-orders/<int:wo_id>/bom/expand-tree', methods=['POST'])
@jwt_required()
@require_permission('work_orders.create')
def expand_work_order_bom_tree(wo_id):
    """Materialize the FULL multi-level BOM (Barang Jadi -> WIP -> Mixing) as real
    WorkOrderBOMItem rows, so the existing bulk-actual endpoint and the Tutup SPK
    closing gate work at every depth without any changes to their own logic.
    Replaces any prior WO-specific BOM items for this WO (idempotent)."""
    try:
        wo = db.session.get(WorkOrder, wo_id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404
        if not wo.product_id:
            return jsonify({'error': 'Work order has no product'}), 400

        bom = wo.bom or BillOfMaterials.query.filter_by(product_id=wo.product_id, is_active=True).first()
        if not bom:
            return jsonify({'error': 'Tidak ada BOM untuk produk work order ini'}), 400

        WorkOrderBOMItem.query.filter_by(work_order_id=wo_id).delete()
        db.session.flush()

        line_counter = [0]
        _materialize_bom_tree(wo_id, wo.product_id, float(wo.quantity), None, 1, line_counter)
        db.session.commit()

        count = WorkOrderBOMItem.query.filter_by(work_order_id=wo_id).count()
        return jsonify({'message': f'{count} baris BOM (semua level) berhasil dibuat', 'total_rows': count}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500
