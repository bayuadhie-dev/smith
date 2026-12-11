"""
Expense and Reimbursement API Routes
Enterprise-grade expense management with receipt tracking and approval workflow
"""

from flask import Blueprint, request, jsonify, current_app, send_from_directory
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.auth_decorators import require_permission
from utils.sod import id_user_employee, langgar_sendiri
from werkzeug.utils import secure_filename
from datetime import datetime
import os
from sqlalchemy import func, or_, and_

from models.expense import Expense, Reimbursement
from models.hr import Employee
from models.user import User
from models.finance import Account, AccountingEntry, CostCenter
from models import db

expense_bp = Blueprint('expense', __name__)

# Allowed file extensions for receipts
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'pdf', 'gif'}
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5MB


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def boleh_proses_semua(user_id):
    """Boleh melihat dan memproses pengajuan biaya SEMUA karyawan.

    Sampai 2026-11-26 syaratnya super admin saja. Akibatnya Manager Finance,
    Direktur Keuangan, dan Direktur Utama memegang izin `expense.approve` tapi
    tetap ditolak di sini - jadi seluruh modul biaya hanya bisa dipakai dua akun
    super admin, dan tidak ada satu pun pengajuan yang pernah bisa disetujui.

    Sekarang yang menentukan izinnya: `expense.approve` (penyetuju) atau
    `expense.payment` (bendahara). Pemegang `expense.view` saja tetap hanya
    melihat pengajuannya sendiri - izin itu tersemai ke hampir semua peran, dan
    pengajuan biaya orang lain bukan tontonan satu pabrik.
    """
    try:
        user = db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return False
    if not user:
        return False
    if user.is_super_admin:
        return True
    from utils.auth_decorators import _get_user_permissions
    return bool({'expense.approve', 'expense.payment'} & _get_user_permissions(user))


# ============================================================================
# EXPENSE CRUD
# ============================================================================

@expense_bp.route('', methods=['GET'])
@jwt_required()
@require_permission('expense.view')
def get_expenses():
    """Get list of expenses with filtering"""
    try:
        user_id = get_jwt_identity()

        # Check permission - TODO: Re-enable later
        # if not check_permission('expense.view'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        # Query parameters
        page = request.args.get('page', 1, type=int)
        per_page = min(request.args.get('per_page', 20, type=int), 1000)
        status = request.args.get('status')
        employee_id = request.args.get('employee_id', type=int)
        category = request.args.get('category')
        date_from = request.args.get('date_from')
        date_to = request.args.get('date_to')
        search = request.args.get('search', '')
        
        # Build query
        query = Expense.query
        
        # Filter by employee (admins see all, others see only their own expenses)
        if not boleh_proses_semua(user_id):
            employee = Employee.query.filter_by(user_id=user_id).first()
            # Akun yang belum ditautkan ke data karyawan memang belum punya
            # pengajuan - daftarnya kosong, bukan 404. Sebelumnya seluruh
            # halaman gagal dibuka hanya karena tautannya belum dibuat.
            query = query.filter_by(employee_id=employee.id) if employee else query.filter(db.false())

        if employee_id:
            query = query.filter_by(employee_id=employee_id)
        
        # Apply filters
        if status:
            query = query.filter_by(status=status)
        if category:
            query = query.filter(Expense.expense_category == category)
        if date_from:
            query = query.filter(Expense.expense_date >= date_from)
        if date_to:
            query = query.filter(Expense.expense_date <= date_to)
        if search:
            query = query.filter(or_(
                Expense.expense_number.ilike(f'%{search}%'),
                Expense.description.ilike(f'%{search}%'),
                Expense.vendor_name.ilike(f'%{search}%'),
                Expense.reference_number.ilike(f'%{search}%')
            ))
        
        # Pagination
        query = query.order_by(Expense.created_at.desc())
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)
        
        # Serialize
        expenses = []
        for exp in pagination.items:
            expenses.append({
                'id': exp.id,
                'expense_number': exp.expense_number,
                'employee_id': exp.employee_id,
                'employee_name': exp.employee_name,
                'expense_date': exp.expense_date.isoformat() if exp.expense_date else None,
                'expense_category': exp.expense_category,
                'expense_type': exp.expense_type,
                'description': exp.description,
                'amount': float(exp.amount) if exp.amount else 0,
                'currency': exp.currency,
                'amount_base': float(exp.amount_base) if exp.amount_base else 0,
                'receipt_file_name': exp.receipt_file_name,
                'reference_number': exp.reference_number,
                'vendor_name': exp.vendor_name,
                'status': exp.status,
                'status_display': exp.status_display,
                'manager_status': exp.manager_status,
                'required_manager_id': exp.required_manager_id,
                'submitted_at': exp.submitted_at.isoformat() if exp.submitted_at else None,
                'approved_at': exp.approved_at.isoformat() if exp.approved_at else None,
                'reimbursement_id': exp.reimbursement_id,
                'reimbursement_number': exp.reimbursement.reimbursement_number if exp.reimbursement else None,
                'reimbursement_status_display': exp.reimbursement.status_display if exp.reimbursement else None,
                'created_at': exp.created_at.isoformat() if exp.created_at else None,
            })
        
        return jsonify({
            'success': True,
            'expenses': expenses,
            'pagination': {
                'page': page,
                'per_page': per_page,
                'total': pagination.total,
                'pages': pagination.pages
            }
        }), 200
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@expense_bp.route('/<int:expense_id>', methods=['GET'])
@jwt_required()
@require_permission('expense.view')
def get_expense(expense_id):
    """Get expense detail"""
    try:
        user_id = get_jwt_identity()
        
        # Check permission
        # if not check_permission('expense.view'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        expense = Expense.query.get_or_404(expense_id)
        
        # Check access (admins see all, others see only their own expenses)
        if not boleh_proses_semua(user_id):
            employee = Employee.query.filter_by(user_id=user_id).first()
            if not employee or expense.employee_id != employee.id:
                return jsonify({'success': False, 'error': 'Access denied'}), 403
        
        return jsonify({
            'success': True,
            'expense': {
                'id': expense.id,
                'expense_number': expense.expense_number,
                'employee_id': expense.employee_id,
                'employee_name': expense.employee_name,
                'expense_date': expense.expense_date.isoformat() if expense.expense_date else None,
                'expense_category': expense.expense_category,
                'expense_type': expense.expense_type,
                'description': expense.description,
                'amount': float(expense.amount) if expense.amount else 0,
                'currency': expense.currency,
                'exchange_rate': float(expense.exchange_rate) if expense.exchange_rate else 1.0,
                'amount_base': float(expense.amount_base) if expense.amount_base else 0,
                'receipt_file_path': expense.receipt_file_path,
                'receipt_file_name': expense.receipt_file_name,
                'receipt_file_type': expense.receipt_file_type,
                'receipt_file_size': expense.receipt_file_size,
                'receipt_uploaded_at': expense.receipt_uploaded_at.isoformat() if expense.receipt_uploaded_at else None,
                'reference_number': expense.reference_number,
                'vendor_name': expense.vendor_name,
                'status': expense.status,
                'status_display': expense.status_display,
                'manager_status': expense.manager_status,
                'required_manager_id': expense.required_manager_id,
                'required_manager_name': expense.required_manager.full_name if expense.required_manager else None,
                'manager_approved_at': expense.manager_approved_at.isoformat() if expense.manager_approved_at else None,
                'submitted_at': expense.submitted_at.isoformat() if expense.submitted_at else None,
                'submitted_by': expense.submitted_by,
                'approved_by': expense.approved_by,
                'approved_at': expense.approved_at.isoformat() if expense.approved_at else None,
                'approval_notes': expense.approval_notes,
                'rejected_by': expense.rejected_by,
                'rejected_at': expense.rejected_at.isoformat() if expense.rejected_at else None,
                'rejection_reason': expense.rejection_reason,
                'reimbursement_id': expense.reimbursement_id,
                'reimbursement_number': expense.reimbursement.reimbursement_number if expense.reimbursement else None,
                'reimbursed_at': expense.reimbursed_at.isoformat() if expense.reimbursed_at else None,
                'cost_center_id': expense.cost_center_id,
                'account_id': expense.account_id,
                'journal_entry_id': expense.journal_entry_id,
                'posted_to_gl': expense.posted_to_gl,
                'gl_posted_at': expense.gl_posted_at.isoformat() if expense.gl_posted_at else None,
                'notes': expense.notes,
                'created_by': expense.created_by,
                'created_at': expense.created_at.isoformat() if expense.created_at else None,
                'updated_at': expense.updated_at.isoformat() if expense.updated_at else None,
            }
        }), 200
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@expense_bp.route('', methods=['POST'])
@jwt_required()
@require_permission('expense.create')
def create_expense():
    """Create new expense"""
    try:
        user_id = get_jwt_identity()
        
        # Check permission
        # if not check_permission('expense.create'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        data = request.get_json()
        
        # Get employee info
        employee = Employee.query.get_or_404(data.get('employee_id'))
        
        # Calculate base currency amount
        amount = float(data.get('amount', 0))
        exchange_rate = float(data.get('exchange_rate', 1.0))
        if amount <= 0:
            return jsonify({'success': False, 'error': 'Amount harus lebih besar dari 0'}), 400
        amount_base = amount * exchange_rate

        expense = Expense(
            employee_id=employee.id,
            employee_name=employee.full_name,
            expense_date=datetime.strptime(data.get('expense_date'), '%Y-%m-%d').date(),
            expense_category=data.get('expense_category'),
            expense_type=data.get('expense_type'),
            description=data.get('description'),
            amount=amount,
            currency=data.get('currency', 'IDR'),
            exchange_rate=exchange_rate,
            amount_base=amount_base,
            reference_number=data.get('reference_number'),
            vendor_name=data.get('vendor_name'),
            cost_center_id=data.get('cost_center_id'),
            account_id=data.get('account_id'),
            notes=data.get('notes'),
            created_by=user_id,
            status='draft'
        )
        
        db.session.add(expense)
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Expense created successfully',
            'expense': {
                'id': expense.id,
                'expense_number': expense.expense_number
            }
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


@expense_bp.route('/<int:expense_id>', methods=['PUT'])
@jwt_required()
@require_permission('expense.edit')
def update_expense(expense_id):
    """Update expense"""
    try:
        user_id = get_jwt_identity()
        
        # Check permission
        # if not check_permission('expense.edit'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        expense = Expense.query.get_or_404(expense_id)
        
        # Only draft expenses can be edited
        if expense.status != 'draft':
            return jsonify({'success': False, 'error': 'Only draft expenses can be edited'}), 400
        
        data = request.get_json()
        
        # Update fields
        if 'expense_date' in data:
            expense.expense_date = datetime.strptime(data['expense_date'], '%Y-%m-%d').date()
        if 'expense_category' in data:
            expense.expense_category = data['expense_category']
        if 'expense_type' in data:
            expense.expense_type = data['expense_type']
        if 'description' in data:
            expense.description = data['description']
        if 'amount' in data:
            expense.amount = float(data['amount'])
            expense.amount_base = expense.amount * expense.exchange_rate
        if 'currency' in data:
            expense.currency = data['currency']
        if 'exchange_rate' in data:
            expense.exchange_rate = float(data['exchange_rate'])
            expense.amount_base = expense.amount * expense.exchange_rate
        if 'reference_number' in data:
            expense.reference_number = data['reference_number']
        if 'vendor_name' in data:
            expense.vendor_name = data['vendor_name']
        if 'cost_center_id' in data:
            expense.cost_center_id = data['cost_center_id']
        if 'account_id' in data:
            expense.account_id = data['account_id']
        if 'notes' in data:
            expense.notes = data['notes']
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Expense updated successfully'
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


def _boleh_hapus_biaya_orang_lain(user):
    """Siapa yang boleh menghapus draf biaya ORANG LAIN.

    Hanya bendahara - yang memegang `expense.payment` - plus super admin.
    Sebelum ini siapa pun yang punya `expense.delete` bisa menghapus draf siapa
    pun, dan izin itu tersemai ke hampir semua peran (38 dari 39, termasuk
    Helper Gudang dan Viewer; ketahuan 2026-11-26). Hak hapusnya sendiri tetap
    luas supaya orang bisa membereskan drafnya sendiri yang salah ketik.
    """
    if getattr(user, 'is_super_admin', False):
        return True
    from utils.auth_decorators import _get_user_permissions
    return 'expense.payment' in _get_user_permissions(user)


@expense_bp.route('/<int:expense_id>', methods=['DELETE'])
@jwt_required()
@require_permission('expense.delete')
def delete_expense(expense_id):
    """Delete expense"""
    try:
        user_id = get_jwt_identity()
        
        expense = Expense.query.get_or_404(expense_id)
        
        # Only draft or rejected expenses can be deleted
        if expense.status not in ['draft', 'rejected']:
            return jsonify({'success': False, 'error': 'Only draft or rejected expenses can be deleted'}), 400

        milik_sendiri = user_id and str(user_id) in (str(expense.created_by), str(expense.submitted_by))
        if not milik_sendiri:
            user = db.session.get(User, user_id)
            if not user or not _boleh_hapus_biaya_orang_lain(user):
                return jsonify({'success': False,
                                'error': 'Biaya ini diajukan orang lain. Hanya bagian keuangan yang bisa menghapusnya.'}), 403
        
        # Delete receipt file if exists
        if expense.receipt_file_path and os.path.exists(expense.receipt_file_path):
            os.remove(expense.receipt_file_path)
        
        db.session.delete(expense)
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Expense deleted successfully'
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


# ============================================================================
# RECEIPT UPLOAD
# ============================================================================

@expense_bp.route('/<int:expense_id>/upload-receipt', methods=['POST'])
@jwt_required()
@require_permission('expense.create')
def upload_receipt(expense_id):
    """Upload receipt file for expense"""
    try:
        user_id = get_jwt_identity()
        
        # Check permission
        # if not check_permission('expense.edit'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        expense = Expense.query.get_or_404(expense_id)
        
        # Only draft expenses can have receipts uploaded
        if expense.status != 'draft':
            return jsonify({'success': False, 'error': 'Only draft expenses can have receipts uploaded'}), 400
        
        if 'file' not in request.files:
            return jsonify({'success': False, 'error': 'No file provided'}), 400
        
        file = request.files['file']
        
        if file.filename == '':
            return jsonify({'success': False, 'error': 'No file selected'}), 400
        
        if not allowed_file(file.filename):
            return jsonify({'success': False, 'error': 'Invalid file type. Allowed: png, jpg, jpeg, pdf, gif'}), 400
        
        # Check file size
        file.seek(0, os.SEEK_END)
        file_size = file.tell()
        file.seek(0)
        
        if file_size > MAX_FILE_SIZE:
            return jsonify({'success': False, 'error': f'File too large. Max size: {MAX_FILE_SIZE // (1024*1024)}MB'}), 400
        
        # Save file
        filename = secure_filename(file.filename)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        new_filename = f"{expense.expense_number}_{timestamp}_{filename}"
        
        upload_dir = os.path.join(current_app.root_path, 'uploads', 'expenses')
        os.makedirs(upload_dir, exist_ok=True)
        
        file_path = os.path.join(upload_dir, new_filename)
        file.save(file_path)
        
        # Update expense
        expense.receipt_file_path = file_path
        expense.receipt_file_name = filename
        expense.receipt_file_type = file.content_type
        expense.receipt_file_size = file_size
        expense.receipt_uploaded_at = datetime.utcnow()
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Receipt uploaded successfully',
            'receipt': {
                'file_name': filename,
                'file_type': file.content_type,
                'file_size': file_size,
                'uploaded_at': expense.receipt_uploaded_at.isoformat()
            }
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


@expense_bp.route('/<int:expense_id>/receipt', methods=['GET'])
@jwt_required()
@require_permission('expense.view')
def get_receipt(expense_id):
    """Download receipt file"""
    try:
        user_id = get_jwt_identity()
        
        # Check permission
        # if not check_permission('expense.view'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        expense = Expense.query.get_or_404(expense_id)
        
        if not expense.receipt_file_path or not os.path.exists(expense.receipt_file_path):
            return jsonify({'success': False, 'error': 'Receipt file not found'}), 404
        
        return send_from_directory(
            os.path.dirname(expense.receipt_file_path),
            os.path.basename(expense.receipt_file_path),
            as_attachment=True,
            download_name=expense.receipt_file_name
        )
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# ============================================================================
# EXPENSE WORKFLOW
# ============================================================================

@expense_bp.route('/<int:expense_id>/submit', methods=['POST'])
@jwt_required()
@require_permission('expense.submit')
def submit_expense(expense_id):
    """Submit expense for approval"""
    try:
        user_id = get_jwt_identity()
        
        # Check permission
        # if not check_permission('expense.submit'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        expense = Expense.query.get_or_404(expense_id)
        
        if expense.status != 'draft':
            return jsonify({'success': False, 'error': 'Only draft expenses can be submitted'}), 400
        
        # Check if employee is submitting their own expense
        employee = Employee.query.filter_by(user_id=user_id).first()
        if not employee or expense.employee_id != employee.id:
            return jsonify({'success': False, 'error': 'You can only submit your own expenses'}), 403
        
        expense.status = 'submitted'
        expense.submitted_at = datetime.utcnow()
        expense.submitted_by = user_id

        # Multi-level approval routing (2026-09-14) - route to the employee's
        # department manager first, same pattern as Leave.manager_status. Skipped
        # (auto-pass) when no manager is configured or the employee IS the manager.
        expense.required_manager_id = None
        expense.manager_status = 'skipped'
        if employee.department and employee.department.manager_id and employee.department.manager_id != employee.id:
            expense.required_manager_id = employee.department.manager_id
            expense.manager_status = 'pending'

        db.session.commit()

        return jsonify({
            'success': True,
            'message': 'Expense submitted for approval'
        }), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


@expense_bp.route('/<int:expense_id>/manager-approve', methods=['POST'])
@jwt_required()
def manager_approve_expense(expense_id):
    """First step of the multi-level approval chain (2026-09-14) - only the
    employee's actual department manager (required_manager_id, resolved from
    Department.manager_id at submit time) or an admin may act here."""
    try:
        user_id = get_jwt_identity()
        expense = Expense.query.get_or_404(expense_id)

        if expense.manager_status != 'pending':
            return jsonify({'success': False, 'error': 'Expense ini tidak sedang menunggu approval manager'}), 400

        manager_employee = db.session.get(Employee, expense.required_manager_id) if expense.required_manager_id else None
        is_the_manager = manager_employee and manager_employee.user_id == int(user_id)
        if not (is_the_manager or boleh_proses_semua(user_id)):
            return jsonify({'success': False, 'error': 'Hanya manager departemen karyawan ini yang bisa approve'}), 403

        data = request.get_json() or {}
        decision = data.get('decision', 'approved')
        expense.manager_status = 'approved' if decision == 'approved' else 'rejected'
        expense.manager_approved_at = datetime.utcnow()
        if expense.manager_status == 'rejected':
            expense.status = 'rejected'
            expense.rejected_by = user_id
            expense.rejected_at = datetime.utcnow()
            expense.rejection_reason = data.get('reason', 'Ditolak oleh manager')

        db.session.commit()
        return jsonify({'success': True}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


@expense_bp.route('/<int:expense_id>/approve', methods=['POST'])
@jwt_required()
@require_permission('expense.approve')
def approve_expense(expense_id):
    """Approve expense"""
    try:
        user_id = get_jwt_identity()

        # Check permission
        # if not check_permission('expense.approve'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403

        # Only admins may approve expenses
        if not boleh_proses_semua(user_id):
            return jsonify({'success': False, 'error': 'Permission denied'}), 403

        expense = Expense.query.get_or_404(expense_id)

        # Pemisahan tugas - pengajunya tercatat dua tempat (submitted_by dan
        # employee_id), cukup salah satunya cocok. Berlaku juga untuk admin.
        pelanggaran = langgar_sendiri(
            user_id, [expense.submitted_by, id_user_employee(expense.employee_id)],
            f'Biaya {expense.expense_number}')
        if pelanggaran:
            return jsonify({'success': False, 'error': pelanggaran}), 403

        from utils.finance_helpers import is_period_locked
        if is_period_locked(expense.expense_date, transaction_type='expense'):
            return jsonify({'success': False, 'error': f'Periode {expense.expense_date.strftime("%Y-%m")} sudah ditutup (period-close). Tidak bisa approve expense di periode ini.'}), 400

        if expense.status != 'submitted':
            return jsonify({'success': False, 'error': 'Only submitted expenses can be approved'}), 400
        if expense.manager_status not in ('approved', 'skipped'):
            return jsonify({'success': False, 'error': 'Menunggu approval manager terlebih dahulu'}), 400

        data = request.get_json() or {}
        
        expense.status = 'approved'
        expense.approved_by = user_id
        expense.approved_at = datetime.utcnow()
        expense.approval_notes = data.get('approval_notes')
        db.session.flush()

        # GL posting: Debit Beban Operasional (single global account for all
        # expense categories, per Bayu's 2026-08-16 decision to keep this
        # simple rather than per-category), Credit Kas (if expense_type is
        # Cash - already paid) or Hutang Karyawan (if Credit Card/Company
        # Card - reimbursement owed to the employee, paid later via
        # pay_reimbursement()).
        from models.finance import GlobalAccountDefault
        from models.approval_workflow import PendingJournalEntry
        from utils.finance_helpers import post_pending_journal

        beban_default = GlobalAccountDefault.query.filter_by(transaction_key='beban_operasional').first()
        if not beban_default:
            db.session.rollback()
            return jsonify({'success': False, 'error': 'Akun Beban Operasional belum diatur di Preferensi Akun'}), 400

        amount = float(expense.amount_base or expense.amount)
        is_cash = (expense.expense_type or '').lower() == 'cash'
        credit_key = 'cash' if is_cash else 'hutang_karyawan'
        credit_default = GlobalAccountDefault.query.filter_by(transaction_key=credit_key).first()
        if not credit_default:
            db.session.rollback()
            return jsonify({'success': False, 'error': f'Akun untuk {credit_key} belum diatur di Preferensi Akun'}), 400

        journal_lines = [
            {
                'account_id': beban_default.account_id,
                'debit': amount,
                'credit': 0,
                'description': f'{expense.expense_category} - {expense.expense_number}',
            },
            {
                'account_id': credit_default.account_id,
                'debit': 0,
                'credit': amount,
                'description': f'{expense.expense_number}',
            },
        ]

        pending = PendingJournalEntry(
            workflow_id=None,
            entry_date=expense.expense_date,
            description=f'Expense {expense.expense_number} - {expense.employee_name}',
            reference=expense.expense_number,
            lines=journal_lines,
            total_debit=amount,
            total_credit=amount,
            created_by=user_id,
        )
        db.session.add(pending)
        db.session.flush()
        post_pending_journal(pending.id, posted_by_user_id=user_id, reference_type='expense', reference_id=expense.id)

        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Expense approved successfully'
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


@expense_bp.route('/<int:expense_id>/reject', methods=['POST'])
@jwt_required()
@require_permission('expense.approve')
def reject_expense(expense_id):
    """Reject expense"""
    try:
        user_id = get_jwt_identity()
        
        # Check permission
        # if not check_permission('expense.approve'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        # Only admins may reject expenses
        if not boleh_proses_semua(user_id):
            return jsonify({'success': False, 'error': 'Permission denied'}), 403

        expense = Expense.query.get_or_404(expense_id)
        
        if expense.status != 'submitted':
            return jsonify({'success': False, 'error': 'Only submitted expenses can be rejected'}), 400
        
        data = request.get_json() or {}
        
        if not data.get('rejection_reason'):
            return jsonify({'success': False, 'error': 'Rejection reason is required'}), 400
        
        expense.status = 'rejected'
        expense.rejected_by = user_id
        expense.rejected_at = datetime.utcnow()
        expense.rejection_reason = data.get('rejection_reason')
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Expense rejected successfully'
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


# ============================================================================
# REIMBURSEMENT
# ============================================================================

@expense_bp.route('/reimbursements', methods=['GET'])
@jwt_required()
@require_permission('expense.view')
def get_reimbursements():
    """Get list of reimbursements"""
    try:
        user_id = get_jwt_identity()
        
        # Check permission
        # if not check_permission('expense.view'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        page = request.args.get('page', 1, type=int)
        per_page = min(request.args.get('per_page', 20, type=int), 1000)
        status = request.args.get('status')
        employee_id = request.args.get('employee_id', type=int)
        
        query = Reimbursement.query
        
        # Filter by employee (admins see all, others see only their own)
        if not boleh_proses_semua(user_id):
            employee = Employee.query.filter_by(user_id=user_id).first()
            query = query.filter_by(employee_id=employee.id) if employee else query.filter(db.false())

        if employee_id:
            query = query.filter_by(employee_id=employee_id)
        
        if status:
            query = query.filter_by(status=status)
        
        query = query.order_by(Reimbursement.created_at.desc())
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)
        
        reimbursements = []
        for reimb in pagination.items:
            reimbursements.append({
                'id': reimb.id,
                'reimbursement_number': reimb.reimbursement_number,
                'employee_id': reimb.employee_id,
                'employee_name': reimb.employee_name,
                'total_amount': float(reimb.total_amount) if reimb.total_amount else 0,
                'currency': reimb.currency,
                'payment_method': reimb.payment_method,
                'status': reimb.status,
                'status_display': reimb.status_display,
                'has_steps': bool(reimb.approval_steps),
                'assigned_user_id': next((st.assigned_user_id for st in reimb.approval_steps if st.status == 'pending'), None),
                'expense_count': reimb.expense_count,
                'submitted_at': reimb.submitted_at.isoformat() if reimb.submitted_at else None,
                'approved_at': reimb.approved_at.isoformat() if reimb.approved_at else None,
                'paid_at': reimb.paid_at.isoformat() if reimb.paid_at else None,
                'created_at': reimb.created_at.isoformat() if reimb.created_at else None,
            })
        
        return jsonify({
            'success': True,
            'reimbursements': reimbursements,
            'pagination': {
                'page': page,
                'per_page': per_page,
                'total': pagination.total,
                'pages': pagination.pages
            }
        }), 200
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@expense_bp.route('/reimbursements', methods=['POST'])
@jwt_required()
@require_permission('expense.create')
def create_reimbursement():
    """Create new reimbursement batch"""
    try:
        user_id = get_jwt_identity()
        
        # Check permission
        # if not check_permission('expense.create'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        data = request.get_json()
        
        expense_ids = data.get('expense_ids', [])
        if not expense_ids:
            return jsonify({'success': False, 'error': 'No expenses provided'}), 400
        
        # Validate expenses
        expenses = Expense.query.filter(Expense.id.in_(expense_ids)).all()
        if len(expenses) != len(expense_ids):
            return jsonify({'success': False, 'error': 'Some expenses not found'}), 404
        
        # Check if all expenses are approved and not yet reimbursed
        for exp in expenses:
            if exp.status != 'approved':
                return jsonify({'success': False, 'error': f'Expense {exp.expense_number} is not approved'}), 400
            if exp.reimbursement_id:
                return jsonify({'success': False, 'error': f'Expense {exp.expense_number} is already reimbursed'}), 400
        
        # Check all expenses belong to same employee
        employee_id = expenses[0].employee_id
        if not all(exp.employee_id == employee_id for exp in expenses):
            return jsonify({'success': False, 'error': 'All expenses must belong to the same employee'}), 400
        
        employee = Employee.query.get(employee_id)
        
        # Calculate total
        total_amount = sum(exp.amount_base for exp in expenses)
        if total_amount <= 0:
            return jsonify({'success': False, 'error': 'Total reimbursement harus lebih besar dari 0'}), 400

        reimbursement = Reimbursement(
            employee_id=employee.id,
            employee_name=employee.full_name,
            total_amount=total_amount,
            currency='IDR',
            payment_method=data.get('payment_method'),
            bank_account_number=data.get('bank_account_number'),
            bank_account_name=data.get('bank_account_name'),
            bank_name=data.get('bank_name'),
            reimbursement_period_start=datetime.strptime(data.get('period_start'), '%Y-%m-%d').date() if data.get('period_start') else None,
            reimbursement_period_end=datetime.strptime(data.get('period_end'), '%Y-%m-%d').date() if data.get('period_end') else None,
            notes=data.get('notes'),
            created_by=user_id,
            status='pending'
        )
        
        db.session.add(reimbursement)
        db.session.flush()
        
        # Link expenses to reimbursement
        for exp in expenses:
            exp.reimbursement_id = reimbursement.id

        from utils.reimb_approval import create_steps, after_change_async
        n_steps = create_steps(reimbursement)
        reimbursement.submitted_at = datetime.utcnow()
        reimbursement.submitted_by = user_id
        
        db.session.commit()
        if n_steps:
            after_change_async(reimbursement.id)
        
        return jsonify({
            'success': True,
            'message': 'Reimbursement created successfully',
            'reimbursement': {
                'id': reimbursement.id,
                'reimbursement_number': reimbursement.reimbursement_number
            }
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


@expense_bp.route('/reimbursements/<int:reimbursement_id>/approve', methods=['POST'])
@jwt_required()
@require_permission('expense.approve')
def approve_reimbursement(reimbursement_id):
    """Approve reimbursement"""
    try:
        user_id = get_jwt_identity()
        
        # Check permission
        # if not check_permission('expense.approve'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        # Only admins may approve reimbursements
        if not boleh_proses_semua(user_id):
            return jsonify({'success': False, 'error': 'Permission denied'}), 403

        reimbursement = Reimbursement.query.get_or_404(reimbursement_id)
        if reimbursement.approval_steps:
            return jsonify({'success': False, 'error': 'Reimbursement ini memakai persetujuan berjenjang (Mengetahui lalu Menyetujui). Proses lewat halaman detail.'}), 400
        
        if reimbursement.status != 'pending':
            return jsonify({'success': False, 'error': 'Only pending reimbursements can be approved'}), 400

        pelanggaran = langgar_sendiri(
            user_id, [reimbursement.submitted_by, id_user_employee(reimbursement.employee_id)],
            f'Reimbursement {reimbursement.reimbursement_number}')
        if pelanggaran:
            return jsonify({'success': False, 'error': pelanggaran}), 403
        
        reimbursement.status = 'approved'
        reimbursement.approved_by = user_id
        reimbursement.approved_at = datetime.utcnow()

        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Reimbursement approved successfully'
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


@expense_bp.route('/reimbursements/<int:reimbursement_id>/approval-steps/<int:level>/action', methods=['POST'])
@jwt_required()
@require_permission('expense.approve', 'expense.view')
def act_on_reimbursement_step(reimbursement_id, level):
    try:
        from utils import reimb_approval as ra
        data = request.get_json() or {}
        action = data.get('action', 'approve')
        if action == 'reject' and not (data.get('comments') or '').strip():
            return jsonify({'success': False, 'error': 'Alasan penolakan wajib diisi'}), 400
        resp, status = ra.step_action(reimbursement_id, level, int(get_jwt_identity()), action, data.get('comments'))
        if status != 200:
            db.session.rollback()
            return jsonify({'success': False, 'error': resp['error']}), status
        db.session.commit()
        ra.after_change_async(reimbursement_id)
        return jsonify({'success': True, 'message': resp['message']}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


@expense_bp.route('/reimbursements/<int:reimbursement_id>/pay', methods=['POST'])
@jwt_required()
def pay_reimbursement(reimbursement_id):
    """Mark reimbursement as paid"""
    try:
        user_id = get_jwt_identity()
        
        # Check permission
        # if not check_permission('expense.payment'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        reimbursement = Reimbursement.query.get_or_404(reimbursement_id)
        # Super admin, atau pihak Mengetahui (Finance) pada rantai persetujuan reimbursement ini.
        is_finance = any(st.kind == 'mengetahui' and st.assigned_user_id == int(user_id) for st in reimbursement.approval_steps)
        if not boleh_proses_semua(user_id) and not is_finance:
            from utils.auth_decorators import _get_user_permissions
            if 'expense.payment' not in _get_user_permissions(db.session.get(User, int(user_id))):
                return jsonify({'success': False, 'error': 'Permission denied'}), 403

        from utils.finance_helpers import is_period_locked
        today = datetime.utcnow().date()
        if is_period_locked(today, transaction_type='reimbursement'):
            return jsonify({'success': False, 'error': f'Periode {today.strftime("%Y-%m")} sudah ditutup (period-close). Tidak bisa memproses pembayaran reimbursement hari ini.'}), 400

        if reimbursement.status != 'approved':
            return jsonify({'success': False, 'error': 'Only approved reimbursements can be paid'}), 400
        
        data = request.get_json() or {}

        # Akun Kas/Bank sumber: wajib dipilih, supaya uang keluar tercatat di buku bank (bukan kas bawaan).
        from models.finance import Account
        bank_id = data.get('bank_account_id')
        bank = db.session.get(Account, int(bank_id)) if bank_id else None
        if not bank or not bank.is_cash_bank or bank.is_header or not bank.is_active:
            return jsonify({'success': False, 'error': 'Pilih akun Kas/Bank sumber pembayaran'}), 400
        if (bank.currency or 'IDR').upper() != 'IDR':
            return jsonify({'success': False, 'error': 'Reimbursement dibayar dari akun Rupiah'}), 400
        try:
            pay_date = datetime.strptime(data['payment_date'], '%Y-%m-%d').date() if data.get('payment_date') else datetime.utcnow().date()
        except ValueError:
            return jsonify({'success': False, 'error': 'Tanggal pembayaran tidak valid'}), 400
        if is_period_locked(pay_date, transaction_type='reimbursement'):
            return jsonify({'success': False, 'error': f'Periode {pay_date.strftime("%Y-%m")} sudah ditutup (period-close). Tidak bisa membayar di periode ini.'}), 400
        reimbursement.paid_from_account_id = bank.id
        reimbursement.paid_date = pay_date
        
        reimbursement.status = 'paid'
        reimbursement.processed_by = user_id
        reimbursement.processed_at = datetime.utcnow()
        reimbursement.paid_by = user_id
        reimbursement.paid_at = datetime.utcnow()
        reimbursement.payment_reference = data.get('payment_reference')

        # Mark the underlying expenses as paid now that cash has actually gone out
        for exp in reimbursement.expenses:
            exp.status = 'paid'
            exp.reimbursed_at = datetime.utcnow()

        db.session.flush()

        # GL posting: Debit Hutang Karyawan (clears the liability booked
        # when the underlying expense(s) were approved), Credit Kas (cash
        # actually goes out now).
        from models.finance import GlobalAccountDefault
        from models.approval_workflow import PendingJournalEntry
        from utils.finance_helpers import post_pending_journal

        hutang_default = GlobalAccountDefault.query.filter_by(transaction_key='hutang_karyawan').first()
        if not hutang_default:
            db.session.rollback()
            return jsonify({'success': False, 'error': 'Akun Hutang Karyawan belum diatur di Preferensi Akun'}), 400

        amount = float(reimbursement.total_amount or 0)
        journal_lines = [
            {
                'account_id': hutang_default.account_id,
                'debit': amount,
                'credit': 0,
                'description': f'Pelunasan reimbursement {reimbursement.reimbursement_number}',
            },
            {
                'account_id': bank.id,
                'debit': 0,
                'credit': amount,
                'description': f'Pelunasan reimbursement {reimbursement.reimbursement_number}',
            },
        ]

        pending = PendingJournalEntry(
            workflow_id=None,
            entry_date=pay_date,
            description=f'Payment for Reimbursement {reimbursement.reimbursement_number}',
            reference=reimbursement.reimbursement_number,
            lines=journal_lines,
            total_debit=amount,
            total_credit=amount,
            created_by=user_id,
        )
        db.session.add(pending)
        db.session.flush()
        post_pending_journal(pending.id, posted_by_user_id=user_id, reference_type='reimbursement', reference_id=reimbursement.id)

        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Reimbursement marked as paid'
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


# ============================================================================
# DASHBOARD & SUMMARY
# ============================================================================

@expense_bp.route('/dashboard', methods=['GET'])
@jwt_required()
@require_permission('expense.view')
def get_expense_dashboard():
    """Get expense dashboard summary"""
    try:
        user_id = get_jwt_identity()
        
        # Check permission
        # if not check_permission('expense.view'):
        #     return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        # Filter by employee (admins see all, others see only their own)
        employee_filter = []
        if not boleh_proses_semua(user_id):
            employee = Employee.query.filter_by(user_id=user_id).first()
            # Tanpa penyaring, akun yang belum ditautkan ke data karyawan justru
            # melihat REKAP SELURUH PABRIK di dasbor - kebalikan dari maksudnya.
            employee_filter = [Expense.employee_id == employee.id] if employee else [db.false()]
        
        # Get summary (exclude draft/rejected - not real committed cost yet)
        counted_status = Expense.status.notin_(['draft', 'rejected'])
        total_expenses = db.session.query(func.sum(Expense.amount_base)).filter(
            *employee_filter, counted_status
        ).scalar() or 0
        pending_expenses = db.session.query(func.count(Expense.id)).filter(
            *employee_filter,
            Expense.status == 'submitted'
        ).scalar() or 0
        approved_expenses = db.session.query(func.count(Expense.id)).filter(
            *employee_filter,
            Expense.status == 'approved'
        ).scalar() or 0

        # This month's expenses
        from datetime import date
        this_month = date.today().replace(day=1)
        monthly_expenses = db.session.query(func.sum(Expense.amount_base)).filter(
            *employee_filter,
            counted_status,
            Expense.expense_date >= this_month
        ).scalar() or 0

        # By category
        category_breakdown = db.session.query(
            Expense.expense_category,
            func.sum(Expense.amount_base)
        ).filter(*employee_filter, counted_status).group_by(Expense.expense_category).all()
        
        return jsonify({
            'success': True,
            'dashboard': {
                'total_expenses': float(total_expenses),
                'pending_expenses': pending_expenses,
                'approved_expenses': approved_expenses,
                'monthly_expenses': float(monthly_expenses),
                'category_breakdown': [
                    {'category': cat, 'amount': float(amt)}
                    for cat, amt in category_breakdown
                ]
            }
        }), 200
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@expense_bp.route('/reimbursements/<int:reimbursement_id>', methods=['GET'])
@jwt_required()
@require_permission('expense.view')
def get_reimbursement_detail(reimbursement_id):
    """
    Single-record detail for a Reimbursement, powering both a standalone
    detail page and the account-drill-down link (reference_type=
    'reimbursement' in AccountingManagement.tsx's getReferenceLink()).
    """
    try:
        reimbursement = Reimbursement.query.get_or_404(reimbursement_id)

        return jsonify({
            'id': reimbursement.id,
            'reimbursement_number': reimbursement.reimbursement_number,
            'employee_name': reimbursement.employee_name,
            'total_amount': float(reimbursement.total_amount or 0),
            'currency': reimbursement.currency,
            'payment_method': reimbursement.payment_method,
            'bank_account_number': reimbursement.bank_account_number,
            'bank_account_name': reimbursement.bank_account_name,
            'bank_name': reimbursement.bank_name,
            'status': reimbursement.status,
            'submitted_at': reimbursement.submitted_at.isoformat() if reimbursement.submitted_at else None,
            'approved_at': reimbursement.approved_at.isoformat() if reimbursement.approved_at else None,
            'approval_steps': [{'level': st.approval_level, 'kind': st.kind, 'status': st.status, 'assigned_user_id': st.assigned_user_id,
                                'assigned_user_name': (st.assigned_user.full_name or st.assigned_user.username) if st.assigned_user else None,
                                'approver_name': (st.approver.full_name or st.approver.username) if st.approver else None,
                                'approved_at': st.approved_at.isoformat() if st.approved_at else None, 'comments': st.comments}
                               for st in reimbursement.approval_steps],
            'paid_at': reimbursement.paid_at.isoformat() if reimbursement.paid_at else None,
            'paid_date': reimbursement.paid_date.isoformat() if reimbursement.paid_date else None,
            'payment_reference': reimbursement.payment_reference,
            'paid_from_account': (lambda a: f'{a.account_code} - {a.account_name}' if a else None)(db.session.get(Account, reimbursement.paid_from_account_id)) if reimbursement.paid_from_account_id else None,
            'expenses': [{
                'id': exp.id,
                'expense_number': exp.expense_number,
                'expense_date': exp.expense_date.isoformat() if exp.expense_date else None,
                'expense_category': exp.expense_category,
                'description': exp.description,
                'amount': float(exp.amount or 0),
            } for exp in reimbursement.expenses],
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500
