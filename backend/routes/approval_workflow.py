"""
Approval Workflow Routes
Handles multi-level approval process with review and edit capabilities
"""
from flask import Blueprint, request, jsonify, abort
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.auth_decorators import require_permission
from models import db
from models.approval_workflow import ApprovalWorkflow, ApprovalHistory, ApprovalConfiguration, PendingJournalEntry
from models.user import User
from models.finance import AccountingEntry
from datetime import datetime
from sqlalchemy import or_, and_
from utils.timezone import get_local_now, get_local_today
from utils.finance_helpers import post_pending_journal, reserve_po_budget_commitment
from utils.sod import langgar_workflow

approval_bp = Blueprint('approval', __name__, url_prefix='/api/approval')

# Document types the approval switch covers (utils/saklar_persetujuan.py).
JENIS_IKUT_SAKLAR = ('purchase_order', 'stock_transfer', 'stock_opname', 'inventory_adjustment')


def apply_workflow_side_effect(workflow, action, user_id):
    """Dispatch the source-document status/side-effect update for a workflow
    transitioning to 'approved' or 'rejected'.

    Bagian 2 part 1 (2026-08-19) fix: previously approve_workflow()/
    reject_workflow() only updated ApprovalWorkflow itself — the source
    document (PurchaseOrder, SalesOrder, StockTransferOrder, StockOpnameOrder)
    never got its status flipped back, so e.g. a PO stayed stuck at
    'pending_approval' forever even after being approved. This hook closes
    that gap for every transaction_type currently routed through the generic
    ApprovalWorkflow system. action is 'approve' or 'reject'.
    """
    if workflow.transaction_type == 'purchase_order':
        from models.purchasing import PurchaseOrder
        po = db.session.get(PurchaseOrder, workflow.transaction_id)
        if po:
            po.status = 'approved' if action == 'approve' else 'rejected'
            if action == 'approve':
                reserve_po_budget_commitment(po)

    elif workflow.transaction_type == 'sales_order':
        from models.sales import SalesOrder
        so = db.session.get(SalesOrder, workflow.transaction_id)
        if so:
            so.status = 'approved' if action == 'approve' else 'rejected'

    elif workflow.transaction_type == 'stock_transfer':
        from models.wms_advanced import StockTransferOrder
        sto = db.session.get(StockTransferOrder, workflow.transaction_id)
        if sto:
            if action == 'approve':
                sto.status = 'approved'
                sto.approved_by = user_id
                sto.approved_at = get_local_now()
            else:
                sto.status = 'draft'

    elif workflow.transaction_type == 'stock_opname':
        from models.stock_opname import StockOpnameOrder
        order = db.session.get(StockOpnameOrder, workflow.transaction_id)
        if order and action == 'approve':
            from routes.stock_opname import apply_stock_opname_adjustments
            apply_stock_opname_adjustments(order, user_id, create_adjustments=True)
        # reject: no inventory side effect, order.status stays 'completed'

    elif workflow.transaction_type == 'inventory_adjustment':
        from models.warehouse_adjustment import InventoryAdjustment
        from models.warehouse import Inventory
        from utils.inventory_helpers import record_inventory_transaction
        adj = db.session.get(InventoryAdjustment, workflow.transaction_id)
        if adj:
            if action == 'approve':
                # Quantity mode only - value-adjustment mode leaves
                # Inventory.quantity_on_hand untouched (cost-only revaluation,
                # the journal entry created by approve_workflow()'s
                # PendingJournalEntry posting is the entire effect).
                if not adj.is_value_adjustment and adj.inventory_id:
                    inv = db.session.get(Inventory, adj.inventory_id)
                    if inv:
                        inv.quantity_on_hand = adj.physical_quantity
                        inv.quantity_available = adj.physical_quantity - inv.quantity_reserved
                        inv.last_stock_check = get_local_now()

                        adj_qty = float(adj.adjustment_quantity)
                        adj_direction = 'in' if adj_qty >= 0 else 'out'  # TODO: verify direction
                        # The journal posts this value; the ledger has to carry it too, because
                        # shipments read their COGS from the last incoming movement of the batch.
                        if adj.total_cost_impact is not None:
                            adj_total = abs(float(adj.total_cost_impact))
                        else:
                            adj_total = abs(adj_qty) * float(adj.unit_cost or 0)
                        adj_unit = adj_total / abs(adj_qty) if adj_qty else 0
                        movement = record_inventory_transaction(
                            transaction_type='adjustment',
                            direction=adj_direction,
                            quantity=abs(adj_qty),
                            product_id=inv.product_id,
                            material_id=inv.material_id,
                            to_location_id=inv.location_id if adj_direction == 'in' else None,
                            from_location_id=inv.location_id if adj_direction == 'out' else None,
                            reference_number=adj.adjustment_number,
                            reference_type='inventory_adjustment',
                            reference_id=adj.id,
                            batch_number=adj.batch_number,
                            unit_cost=round(adj_unit, 4) or None,
                            total_cost=round(adj_total, 2) or None,
                            notes=f'Penyesuaian stok - {adj.adjustment_number}',
                            created_by=user_id
                        )
                adj.status = 'applied'
                adj.approved_by = user_id
                adj.approved_at = get_local_now()
            else:
                adj.status = 'rejected'


def _journal_lines_unbalanced(lines):
    """Pesan error kalau baris jurnal tidak seimbang / kosong, else None."""
    if not lines:
        return 'Jurnal minimal berisi satu baris'
    debit = round(sum(float(l.get('debit') or 0) for l in lines), 2)
    credit = round(sum(float(l.get('credit') or 0) for l in lines), 2)
    if abs(debit - credit) > 0.01:
        return f'Jurnal tidak seimbang: debit {debit:,.2f} vs kredit {credit:,.2f}'
    return None


def get_user_roles(user):
    """Return a set of lowercase role names for the user from the RBAC relationship.

    The User model has no scalar ``role`` column; roles are stored via the
    ``user.roles`` (UserRole) relationship plus the ``is_super_admin`` flag.

    is_admin intentionally does NOT grant the 'admin' wildcard here (see
    auth_decorators.py's require_permission comment) - it used to let any
    department admin review/approve workflow steps (PO, stock adjustment, etc)
    regardless of the transaction type's configured reviewer/approver roles.
    """
    names = set()
    if not user:
        return names
    if getattr(user, 'is_super_admin', False):
        names.add('admin')
    try:
        for user_role in user.roles:
            if user_role.role and user_role.role.name:
                names.add(user_role.role.name.strip().lower())
    except Exception:
        pass
    return names


def user_has_any_role(user, role_names):
    """True if the user has at least one of the given role names (or is an admin)."""
    user_roles = get_user_roles(user)
    if 'admin' in user_roles:
        return True
    return bool(user_roles & {r.lower() for r in role_names})


REVIEWER_ROLES = ['production_manager', 'warehouse_manager']
APPROVER_ROLES = ['finance', 'accounting', 'finance_manager']


def my_task_filter(user, current_user_id):
    """Kondisi "tugas saya": dokumen yang memang masih menunggu orang ini.

    Hanya yang belum selesai. Yang sudah disetujui/ditolak bukan tugas lagi,
    walaupun orang ini yang dulu meninjaunya. Dokumen yang sudah dipegang
    orang lain juga tidak dihitung.
    """
    clauses = []
    if user_has_any_role(user, REVIEWER_ROLES):
        clauses.append(and_(
            ApprovalWorkflow.status == 'pending_review',
            or_(ApprovalWorkflow.reviewer_id == None,  # noqa: E711
                ApprovalWorkflow.reviewer_id == current_user_id),
        ))
    if user_has_any_role(user, APPROVER_ROLES):
        clauses.append(and_(
            ApprovalWorkflow.status == 'pending_approval',
            or_(ApprovalWorkflow.approver_id == None,  # noqa: E711
                ApprovalWorkflow.approver_id == current_user_id),
        ))
    if not clauses:
        return None
    return or_(*clauses) if len(clauses) > 1 else clauses[0]


def user_can_act_on(user, workflow, step):
    """Check whether ``user`` is allowed to review/approve ``workflow``.

    Reads the role list for the given ``step`` ('review' or 'approval') from
    ``ApprovalConfiguration.reviewer_roles`` / ``approver_roles`` for the
    workflow's ``transaction_type`` - there is no hardcoded role list here.

    Returns (allowed: bool, error_message: str | None). ``error_message`` is
    only set when ``allowed`` is False, and distinguishes "no configuration
    exists for this transaction type" (safe-fail closed) from "role not in
    the configured list" so callers can return a clear message. Admin/
    super_admin users are always allowed, matching the existing project
    convention (``user_has_any_role`` already treats 'admin' as a wildcard).
    """
    user_roles = get_user_roles(user)
    if 'admin' in user_roles:
        return True, None

    config = ApprovalConfiguration.query.filter_by(
        transaction_type=workflow.transaction_type, is_active=True
    ).first()

    if not config:
        return False, (
            f"Belum ada konfigurasi approval untuk jenis transaksi "
            f"'{workflow.transaction_type}'. Hubungi admin untuk mengatur "
            f"ApprovalConfiguration terlebih dahulu."
        )

    configured_roles = config.reviewer_roles if step == 'review' else config.approver_roles
    if not configured_roles:
        return False, (
            f"Konfigurasi approval untuk '{workflow.transaction_type}' tidak "
            f"memiliki daftar role untuk tahap {step}."
        )

    allowed_roles = {r.lower() for r in configured_roles}
    if user_roles & allowed_roles:
        return True, None

    return False, (
        f"Unauthorized - role yang diizinkan untuk tahap {step} pada "
        f"'{workflow.transaction_type}': {', '.join(configured_roles)}"
    )


@approval_bp.route('/workflows', methods=['GET'])
@jwt_required()
@require_permission('approval.view')
def get_workflows():
    """Get approval workflows with filtering"""
    try:
        current_user_id = get_jwt_identity()
        user = db.session.get(User, current_user_id)
        
        # Query parameters
        status = request.args.get('status')
        transaction_type = request.args.get('transaction_type')
        my_tasks = request.args.get('my_tasks', 'false').lower() == 'true'
        
        query = ApprovalWorkflow.query
        
        # Filter by status
        if status:
            query = query.filter_by(status=status)
        
        # Filter by transaction type
        if transaction_type:
            query = query.filter_by(transaction_type=transaction_type)
        
        # Filter by user's tasks
        if my_tasks:
            cond = my_task_filter(user, current_user_id)
            if cond is None:
                # Tanpa peran peninjau/penyetuju tidak ada tugas - jangan
                # diam-diam menampilkan semua dokumen.
                return jsonify({'workflows': []}), 200
            query = query.filter(cond)
        
        workflows = query.order_by(ApprovalWorkflow.created_at.desc()).all()
        
        return jsonify({
            'workflows': [{
                'id': w.id,
                'transaction_type': w.transaction_type,
                'transaction_id': w.transaction_id,
                'transaction_number': w.transaction_number,
                'status': w.status,
                'current_step': w.current_step,
                'submitted_by': w.submitter.username if w.submitter else None,
                'submitted_at': w.submitted_at.isoformat() if w.submitted_at else None,
                'reviewer': w.reviewer.username if w.reviewer else None,
                'reviewed_at': w.reviewed_at.isoformat() if w.reviewed_at else None,
                'approver': w.approver.username if w.approver else None,
                'approved_at': w.approved_at.isoformat() if w.approved_at else None,
                'created_at': w.created_at.isoformat()
            } for w in workflows]
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@approval_bp.route('/workflows/<int:workflow_id>', methods=['GET'])
@jwt_required()
@require_permission('approval.view')
def get_workflow_detail(workflow_id):
    """Get workflow detail with history"""
    try:
        workflow = db.session.get(ApprovalWorkflow, workflow_id) or abort(404)
        
        # Get history
        history = ApprovalHistory.query.filter_by(workflow_id=workflow_id).order_by(ApprovalHistory.action_at.desc()).all()
        
        # Get pending journal entry if exists
        pending_journal = PendingJournalEntry.query.filter_by(workflow_id=workflow_id).first()
        
        return jsonify({
            'workflow': {
                'id': workflow.id,
                'transaction_type': workflow.transaction_type,
                'transaction_id': workflow.transaction_id,
                'transaction_number': workflow.transaction_number,
                'status': workflow.status,
                'current_step': workflow.current_step,
                'submitted_by': workflow.submitter.username if workflow.submitter else None,
                'submitted_at': workflow.submitted_at.isoformat() if workflow.submitted_at else None,
                'reviewer_id': workflow.reviewer_id,
                'reviewer': workflow.reviewer.username if workflow.reviewer else None,
                'reviewed_at': workflow.reviewed_at.isoformat() if workflow.reviewed_at else None,
                'review_notes': workflow.review_notes,
                'review_changes': workflow.review_changes,
                'approver_id': workflow.approver_id,
                'approver': workflow.approver.username if workflow.approver else None,
                'approved_at': workflow.approved_at.isoformat() if workflow.approved_at else None,
                'approval_notes': workflow.approval_notes,
                'rejected_by': workflow.rejector.username if workflow.rejector else None,
                'rejected_at': workflow.rejected_at.isoformat() if workflow.rejected_at else None,
                'rejection_reason': workflow.rejection_reason,
                'journal_entry_id': workflow.journal_entry_id,
                'created_at': workflow.created_at.isoformat()
            },
            'history': [{
                'id': h.id,
                'action': h.action,
                'action_by': h.actor.username if h.actor else None,
                'action_at': h.action_at.isoformat(),
                'old_status': h.old_status,
                'new_status': h.new_status,
                'notes': h.notes,
                'changes': h.changes
            } for h in history],
            'pending_journal': {
                'entry_date': pending_journal.entry_date.isoformat() if pending_journal else None,
                'description': pending_journal.description if pending_journal else None,
                'lines': pending_journal.lines if pending_journal else None,
                'total_debit': float(pending_journal.total_debit) if pending_journal else 0,
                'total_credit': float(pending_journal.total_credit) if pending_journal else 0
            } if pending_journal else None
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@approval_bp.route('/workflows', methods=['POST'])
@jwt_required()
@require_permission('approval.view')
def create_workflow():
    """Create new approval workflow"""
    try:
        current_user_id = get_jwt_identity()
        data = request.get_json()
        
        # Create workflow
        workflow = ApprovalWorkflow(
            transaction_type=data['transaction_type'],
            transaction_id=data['transaction_id'],
            transaction_number=data.get('transaction_number'),
            status='draft',
            submitted_by=current_user_id
        )
        
        db.session.add(workflow)
        db.session.flush()
        
        # Create history entry
        history = ApprovalHistory(
            workflow_id=workflow.id,
            action='create',
            action_by=current_user_id,
            old_status=None,
            new_status='draft',
            notes='Workflow created'
        )
        db.session.add(history)
        
        # Create pending journal entry if provided
        if 'journal_entry' in data:
            je_data = data['journal_entry']
            je_error = _journal_lines_unbalanced(je_data.get('lines'))
            if je_error:
                return jsonify({'error': je_error}), 400
            pending_journal = PendingJournalEntry(
                workflow_id=workflow.id,
                entry_date=datetime.strptime(je_data['entry_date'], '%Y-%m-%d').date(),
                description=je_data.get('description'),
                reference=je_data.get('reference'),
                lines=je_data['lines'],
                total_debit=sum(line.get('debit', 0) for line in je_data['lines']),
                total_credit=sum(line.get('credit', 0) for line in je_data['lines']),
                created_by=current_user_id
            )
            db.session.add(pending_journal)
        
        db.session.commit()
        
        return jsonify({
            'message': 'Workflow created successfully',
            'workflow_id': workflow.id
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@approval_bp.route('/workflows/<int:workflow_id>/submit', methods=['POST'])
@jwt_required()
@require_permission('approval.view')
def submit_for_review(workflow_id):
    """Submit workflow for review"""
    try:
        current_user_id = get_jwt_identity()
        workflow = db.session.get(ApprovalWorkflow, workflow_id) or abort(404)
        
        # Check if user is the submitter
        if str(workflow.submitted_by) != str(current_user_id):
            return jsonify({'error': 'Unauthorized'}), 403
        
        # Update workflow
        old_status = workflow.status
        workflow.status = 'pending_review'
        workflow.current_step = 'review'
        workflow.submitted_at = get_local_now()
        
        # Create history
        history = ApprovalHistory(
            workflow_id=workflow_id,
            action='submit',
            action_by=current_user_id,
            old_status=old_status,
            new_status='pending_review',
            notes='Submitted for review'
        )
        db.session.add(history)

        from utils.saklar_persetujuan import setujui_otomatis
        if workflow.transaction_type in JENIS_IKUT_SAKLAR and setujui_otomatis(workflow, current_user_id):
            db.session.commit()
            return jsonify({'message': 'Disetujui otomatis', 'auto_approved': True}), 200

        db.session.commit()
        
        try:
            from utils.notify_events import notify_pending_async
            notify_pending_async(workflow_id)
        except Exception:
            pass

        return jsonify({'message': 'Workflow submitted for review'}), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@approval_bp.route('/workflows/<int:workflow_id>/review', methods=['POST'])
@jwt_required()
@require_permission('approval.view')
def review_workflow(workflow_id):
    """Review workflow (Manager Production) - can edit data"""
    return review_core(workflow_id, get_jwt_identity(), request.get_json() or {})


def review_core(workflow_id, current_user_id, data):
    """Logika review bersama (dipakai route aplikasi dan tautan email)."""
    try:
        user = db.session.get(User, current_user_id)

        # Idempotency (2026-10-17): row-locked so a genuinely concurrent
        # duplicate request (double-click firing two XHRs, a network retry)
        # blocks on this SELECT until the first request's transaction
        # commits, then re-reads the now-updated status and correctly fails
        # the guard below - a plain (unlocked) read here let both requests
        # see 'pending_review' simultaneously and both proceed.
        workflow = db.session.get(ApprovalWorkflow, workflow_id, with_for_update=True) or abort(404)

        # Check if user has reviewer role for this transaction_type, per ApprovalConfiguration
        allowed, error_message = user_can_act_on(user, workflow, 'review')
        if not allowed:
            return jsonify({'error': error_message}), 403

        # Pemisahan tugas - BERLAKU JUGA UNTUK ADMIN (2026-12-11), yang di
        # user_can_act_on() di atas dilewatkan begitu saja.
        pelanggaran = langgar_workflow(workflow, int(current_user_id), 'review')
        if pelanggaran:
            return jsonify({'error': pelanggaran}), 403

        # Check if workflow is in pending_review status
        if workflow.status != 'pending_review':
            return jsonify({'error': 'Workflow is not pending review'}), 400
        
        # Update workflow
        old_status = workflow.status
        workflow.reviewer_id = current_user_id
        workflow.reviewed_at = get_local_now()
        workflow.review_notes = data.get('notes')
        workflow.review_changes = data.get('changes')  # Track what was edited
        workflow.status = 'pending_approval'
        workflow.current_step = 'approval'
        workflow.escalated_at = None  # fresh escalation window for the new step

        # Create history
        history = ApprovalHistory(
            workflow_id=workflow_id,
            action='review',
            action_by=current_user_id,
            old_status=old_status,
            new_status='pending_approval',
            notes=data.get('notes'),
            changes=data.get('changes')
        )
        db.session.add(history)
        
        # Update pending journal entry if changes provided
        if 'journal_changes' in data:
            pending_journal = PendingJournalEntry.query.filter_by(workflow_id=workflow_id).first()
            if pending_journal:
                je_changes = data['journal_changes']
                if 'lines' in je_changes:
                    je_error = _journal_lines_unbalanced(je_changes['lines'])
                    if je_error:
                        db.session.rollback()
                        return jsonify({'error': je_error}), 400
                    pending_journal.lines = je_changes['lines']
                    pending_journal.total_debit = sum(line.get('debit', 0) for line in je_changes['lines'])
                    pending_journal.total_credit = sum(line.get('credit', 0) for line in je_changes['lines'])
                if 'description' in je_changes:
                    pending_journal.description = je_changes['description']
        
        db.session.commit()

        try:
            from utils.approval_email import send_workflow_emails_async
            send_workflow_emails_async(workflow_id)
        except Exception:
            pass

        return jsonify({'message': 'Workflow reviewed and submitted for approval'}), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


class PeriodeDitutup(ValueError):
    """The journal of the document falls in a closed accounting period."""


def selesaikan_persetujuan(workflow, current_user_id, notes=None, otomatis=False):
    """Mark a workflow approved and apply everything approval entails.

    Shared by the Approve button and the automatic approval used while the
    approval switch is off. Permission checks belong to the caller. Does not
    commit; raises PeriodeDitutup (after a rollback) for a closed period.
    """
    # Update workflow
    old_status = workflow.status
    workflow.approver_id = None if otomatis else current_user_id
    workflow.approved_at = get_local_now()
    workflow.approval_notes = notes
    workflow.status = 'approved'
    workflow.current_step = 'completed'

    # Apply the side effect on the source document (PO/SO status flip,
    # stock transfer approval, stock opname inventory adjustment, etc.)
    apply_workflow_side_effect(workflow, 'approve', current_user_id)

    # Create journal entries from pending (one AccountingEntry row per line).
    # Locked + posted_at-guarded (2026-10-17): the workflow row lock above
    # already blocks a concurrent duplicate from reaching here, but this
    # is a second, independent guard specifically for the GL side effect -
    # if this PendingJournalEntry was somehow already posted (e.g. a
    # future code path posts it through a different route), skip rather
    # than double-post.
    pending_journal = PendingJournalEntry.query.filter_by(workflow_id=workflow.id).with_for_update().first()
    if pending_journal and pending_journal.posted_at:
        pending_journal = None  # already posted elsewhere - do not re-post
    if pending_journal:
        # Closing Period backstop (2026-09-28, gap ditemukan saat
        # verifikasi fitur Closing Period): post_pending_journal() TIDAK
        # PERNAH cek is_period_locked() sendiri - tanggung jawab ada di
        # tiap caller. Kebanyakan modul lain yang lewat generic workflow
        # approval INI (bukan posting langsung) memberi entry_date yang
        # sudah ditentukan saat pending journal dibuat, bisa saja tanggal
        # bisnis asli (bukan hari ini) - dicek di sini sebagai satu titik
        # backstop untuk SEMUA flow yang lewat generic approval workflow,
        # bukan di-duplikasi ke tiap route pemanggil workflow ini.
        from utils.finance_helpers import is_period_locked
        if is_period_locked(pending_journal.entry_date, transaction_type=workflow.transaction_type):
            # workflow.status/approver_id di atas + apply_workflow_side_effect()
            # sudah mengubah session ini tapi belum di-commit - rollback
            # eksplisit di sini (bukan cuma andalkan teardown) supaya
            # approve yang ditolak benar-benar tidak meninggalkan efek
            # samping separuh jalan (mis. stok sudah disesuaikan tapi
            # jurnal tidak pernah dibuat).
            pesan = (f'Periode akuntansi untuk {pending_journal.entry_date.strftime("%B %Y")} sudah ditutup (Closing Period). '
                     'Tidak bisa approve transaksi yang jurnalnya bertanggal periode tersebut.')
            db.session.rollback()
            raise PeriodeDitutup(pesan)
        created_entries = post_pending_journal(pending_journal.id, posted_by_user_id=current_user_id)
        pending_journal.posted_at = get_local_now()
        db.session.flush()

        # journal_entry_id historically pointed at a single AccountingEntry;
        # keep it pointing at the first line's row so existing readers of
        # workflow.journal_entry_id still resolve to a real row.
        if created_entries:
            workflow.journal_entry_id = created_entries[0].id

    # Create history
    history = ApprovalHistory(
        workflow_id=workflow.id,
        action='approve',
        action_by=current_user_id,
        old_status=old_status,
        new_status='approved',
        notes=notes
    )
    db.session.add(history)


@approval_bp.route('/workflows/<int:workflow_id>/approve', methods=['POST'])
@jwt_required()
@require_permission('approval.approve')
def approve_workflow(workflow_id):
    """Approve workflow (Finance/Accounting) - creates journal entry"""
    return approve_core(workflow_id, get_jwt_identity(), request.get_json() or {})


def approve_core(workflow_id, current_user_id, data):
    """Logika approve bersama (dipakai route aplikasi dan tautan email)."""
    try:
        user = db.session.get(User, current_user_id)

        # Idempotency (2026-10-17): row-locked - see review_workflow()'s
        # comment. Here the stakes are higher: a double-approve without
        # this lock would double-reserve PO budget, double-adjust stock
        # (stock_opname/inventory_adjustment), and double-post the GL
        # journal (see the PendingJournalEntry.posted_at guard below).
        workflow = db.session.get(ApprovalWorkflow, workflow_id, with_for_update=True) or abort(404)

        # Check if user has approver role for this transaction_type, per ApprovalConfiguration
        allowed, error_message = user_can_act_on(user, workflow, 'approval')
        if not allowed:
            return jsonify({'error': error_message}), 403

        # Pemisahan tugas - dua aturan: bukan pengajunya, dan bukan yang
        # me-review (kecuali jenis transaksi ini menyalakan saklarnya).
        # Berlaku juga untuk admin.
        config_sod = ApprovalConfiguration.query.filter_by(
            transaction_type=workflow.transaction_type, is_active=True).first()
        pelanggaran = langgar_workflow(workflow, int(current_user_id), 'approval', config_sod)
        if pelanggaran:
            return jsonify({'error': pelanggaran}), 403

        # Check if workflow is in pending_approval status
        if workflow.status != 'pending_approval':
            return jsonify({'error': 'Workflow is not pending approval'}), 400
        
        try:
            selesaikan_persetujuan(workflow, current_user_id, data.get('notes'))
        except PeriodeDitutup as e:
            return jsonify({'error': str(e)}), 400

        db.session.commit()

        # Stock actually increased for these two types (opname variance / adjustment
        # approval) - retry any MaterialIssueItem stuck at reservation_status=
        # 'insufficient' now that new stock may cover it. Called AFTER commit
        # (own commits per MaterialIssue, must not be nested inside this
        # transaction) and best-effort - never blocks the approval response.
        if workflow.transaction_type in ('stock_opname', 'inventory_adjustment'):
            try:
                from utils.auto_reserve import requeue_insufficient_items
                requeue_insufficient_items()
            except Exception:
                pass

        try:
            from utils.notify_events import notify_workflow_result
            notify_workflow_result(workflow_id, 'approve')
        except Exception:
            pass

        return jsonify({
            'message': 'Workflow approved and journal entry created',
            'journal_entry_id': workflow.journal_entry_id
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@approval_bp.route('/workflows/<int:workflow_id>/reject', methods=['POST'])
@jwt_required()
@require_permission('approval.reject')
def reject_workflow(workflow_id):
    """Reject workflow"""
    return reject_core(workflow_id, get_jwt_identity(), request.get_json() or {})


def reject_core(workflow_id, current_user_id, data):
    """Logika reject bersama (dipakai route aplikasi dan tautan email)."""
    try:
        user = db.session.get(User, current_user_id)
        
        # Idempotency (2026-10-17): row-locked, see review_workflow()'s comment.
        workflow = db.session.get(ApprovalWorkflow, workflow_id, with_for_update=True) or abort(404)

        # Status guard (2026-10-17): this endpoint previously had NONE at all -
        # a workflow already 'approved'/'rejected' could be "rejected" again,
        # re-running apply_workflow_side_effect('reject') on a source document
        # that had already been approved (e.g. flipping an approved PO's
        # budget-reserved status back to draft after the fact).
        if workflow.status not in ('pending_review', 'pending_approval'):
            return jsonify({'error': f'Workflow is not pending (current status: {workflow.status})'}), 400

        # Check authorization - same reviewer/approver role config as review/approve
        if workflow.status == 'pending_review':
            allowed, error_message = user_can_act_on(user, workflow, 'review')
            if not allowed:
                return jsonify({'error': error_message}), 403
        elif workflow.status == 'pending_approval':
            allowed, error_message = user_can_act_on(user, workflow, 'approval')
            if not allowed:
                return jsonify({'error': error_message}), 403

        # Update workflow
        old_status = workflow.status
        workflow.rejected_by = current_user_id
        workflow.rejected_at = get_local_now()
        workflow.rejection_reason = data.get('reason')
        workflow.status = 'rejected'

        # Apply the side effect on the source document (PO/SO status flip,
        # stock transfer sent back to draft, etc.)
        apply_workflow_side_effect(workflow, 'reject', current_user_id)

        # Create history
        history = ApprovalHistory(
            workflow_id=workflow_id,
            action='reject',
            action_by=current_user_id,
            old_status=old_status,
            new_status='rejected',
            notes=data.get('reason')
        )
        db.session.add(history)
        
        db.session.commit()
        
        try:
            from utils.notify_events import notify_workflow_result
            notify_workflow_result(workflow_id, 'reject')
        except Exception:
            pass

        return jsonify({'message': 'Workflow rejected'}), 200
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@approval_bp.route('/saklar', methods=['GET'])
@jwt_required()
def get_saklar():
    from utils.saklar_persetujuan import status_saklar
    return jsonify(status_saklar()), 200


@approval_bp.route('/saklar', methods=['PUT'])
@jwt_required()
def put_saklar():
    """Turn document approvals on or off - super admin only."""
    from utils.saklar_persetujuan import status_saklar, ubah_saklar
    user = db.session.get(User, int(get_jwt_identity()))
    if not user or not user.is_super_admin:
        return jsonify({'error': 'Hanya super admin yang boleh mengubah saklar persetujuan'}), 403
    data = request.get_json(silent=True) or {}
    if not isinstance(data.get('aktif'), bool):
        return jsonify({'error': 'Isi aktif dengan true atau false'}), 400
    try:
        ubah_saklar(data['aktif'], user, (data.get('alasan') or '').strip())
        db.session.commit()
        return jsonify(status_saklar()), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@approval_bp.route('/configurations', methods=['GET'])
@jwt_required()
@require_permission('approval.view')
def get_configurations():
    """Get approval configurations"""
    try:
        q = ApprovalConfiguration.query
        if request.args.get('aktif', 'ya') != 'semua':
            q = q.filter_by(is_active=True)
        configs = q.order_by(ApprovalConfiguration.transaction_type).all()

        return jsonify({
            'configurations': [_config_dict(c) for c in configs]
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


JENIS_TRANSAKSI = (
    # Jenis yang benar-benar dipakai submit_workflow() di sistem ini. Disebut
    # di sini supaya layarnya tidak memaksa orang mengetik kodenya dari ingatan
    # - kode yang salah ketik membuat konfigurasinya tidak pernah terpakai dan
    # tidak ada yang tahu kenapa.
    ('purchase_order', 'Purchase Order'),
    ('purchase_requisition', 'Permintaan Pembelian'),
    ('sales_order', 'Sales Order'),
    ('expense', 'Biaya'),
    ('reimbursement', 'Reimbursement'),
    ('journal_entry', 'Jurnal Manual'),
    ('inventory_adjustment', 'Penyesuaian Stok'),
    ('stock_opname', 'Stok Opname'),
    ('production', 'Produksi'),
    ('payment', 'Pembayaran'),
)


def _config_dict(c):
    return {
        'id': c.id,
        'transaction_type': c.transaction_type,
        'require_review': c.require_review,
        'require_approval': c.require_approval,
        'allow_reviewer_edit': c.allow_reviewer_edit,
        'allow_approver_edit': c.allow_approver_edit,
        'reviewer_roles': c.reviewer_roles or [],
        'approver_roles': c.approver_roles or [],
        'auto_create_journal': c.auto_create_journal,
        'amount_threshold': float(c.amount_threshold) if c.amount_threshold else None,
        'escalation_hours': c.escalation_hours,
        'allow_reviewer_as_approver': bool(c.allow_reviewer_as_approver),
        'is_active': c.is_active,
    }


def _isi_config(c, data):
    """Terapkan isian ke satu konfigurasi. Memulangkan pesan error atau None."""
    from models.user import Role

    jenis = (data.get('transaction_type') or c.transaction_type or '').strip()
    if not jenis:
        return 'Jenis transaksi wajib dipilih'
    c.transaction_type = jenis

    for kolom in ('require_review', 'require_approval', 'allow_reviewer_edit',
                  'allow_approver_edit', 'auto_create_journal', 'is_active',
                  'allow_reviewer_as_approver'):
        if kolom in data:
            setattr(c, kolom, bool(data[kolom]))

    # Role yang tidak ada diterima tanpa suara akan membuat gerbangnya menolak
    # semua orang, dan pesannya cuma menyebut daftar role yang mustahil cocok.
    nama_role = {r.name for r in Role.query.all()}
    for kolom in ('reviewer_roles', 'approver_roles'):
        if kolom not in data:
            continue
        isi = data.get(kolom) or []
        if not isinstance(isi, list):
            return f'{kolom} harus berupa daftar'
        isi = [str(x).strip() for x in isi if str(x).strip()]
        asing = [x for x in isi if x not in nama_role and x != 'admin']
        if asing:
            return f'Role tidak dikenal: {", ".join(asing)}'
        setattr(c, kolom, isi)

    if c.require_review and not (c.reviewer_roles or []):
        return ('Tahap review dinyalakan tapi daftar role reviewer kosong - '
                'tidak akan ada yang bisa me-review.')
    if c.require_approval and not (c.approver_roles or []):
        return ('Tahap approval dinyalakan tapi daftar role approver kosong - '
                'tidak akan ada yang bisa menyetujui.')

    if 'amount_threshold' in data:
        nilai = data.get('amount_threshold')
        c.amount_threshold = None if nilai in (None, '') else nilai
    if 'escalation_hours' in data:
        jam = data.get('escalation_hours')
        if jam in (None, ''):
            c.escalation_hours = None
        else:
            try:
                jam = int(jam)
            except (TypeError, ValueError):
                return 'Jam eskalasi harus angka'
            if jam < 1:
                return 'Jam eskalasi minimal 1'
            c.escalation_hours = jam
    return None


@approval_bp.route('/configurations/options', methods=['GET'])
@jwt_required()
@require_permission('approval.view')
def get_configuration_options():
    """Jenis transaksi dan role yang tersedia untuk layar konfigurasi."""
    from models.user import Role

    return jsonify({
        'transaction_types': [{'code': k, 'label': v} for k, v in JENIS_TRANSAKSI],
        'roles': sorted(r.name for r in Role.query.all()),
    }), 200


@approval_bp.route('/configurations', methods=['POST'])
@jwt_required()
@require_permission('settings.edit')
def create_configuration():
    """Buat konfigurasi approval untuk satu jenis transaksi."""
    data = request.get_json() or {}
    jenis = (data.get('transaction_type') or '').strip()
    if jenis and ApprovalConfiguration.query.filter_by(transaction_type=jenis).first():
        return jsonify({'error': f'Konfigurasi untuk "{jenis}" sudah ada - ubah yang itu.'}), 409

    c = ApprovalConfiguration()
    pesan = _isi_config(c, data)
    if pesan:
        return jsonify({'error': pesan}), 400
    db.session.add(c)
    db.session.commit()
    return jsonify(_config_dict(c)), 201


@approval_bp.route('/configurations/<int:config_id>', methods=['PUT'])
@jwt_required()
@require_permission('settings.edit')
def update_configuration(config_id):
    c = db.session.get(ApprovalConfiguration, config_id)
    if not c:
        return jsonify({'error': 'Konfigurasi tidak ditemukan'}), 404
    data = request.get_json() or {}
    if (data.get('transaction_type') or c.transaction_type) != c.transaction_type:
        lain = ApprovalConfiguration.query.filter(
            ApprovalConfiguration.transaction_type == data['transaction_type'],
            ApprovalConfiguration.id != c.id).first()
        if lain:
            return jsonify({'error': f'Konfigurasi untuk "{data["transaction_type"]}" sudah ada.'}), 409
    pesan = _isi_config(c, data)
    if pesan:
        db.session.rollback()
        return jsonify({'error': pesan}), 400
    db.session.commit()
    return jsonify(_config_dict(c)), 200


@approval_bp.route('/dashboard', methods=['GET'])
@jwt_required()
@require_permission('approval.view')
def get_dashboard():
    """Get approval dashboard statistics"""
    try:
        current_user_id = get_jwt_identity()
        user = db.session.get(User, current_user_id)
        
        # Count workflows by status
        pending_review = ApprovalWorkflow.query.filter_by(status='pending_review').count()
        pending_approval = ApprovalWorkflow.query.filter_by(status='pending_approval').count()
        approved = ApprovalWorkflow.query.filter_by(status='approved').count()
        rejected = ApprovalWorkflow.query.filter_by(status='rejected').count()
        
        # My pending tasks
        my_cond = my_task_filter(user, current_user_id)
        my_pending = ApprovalWorkflow.query.filter(my_cond).count() if my_cond is not None else 0
        
        return jsonify({
            'statistics': {
                'pending_review': pending_review,
                'pending_approval': pending_approval,
                'approved': approved,
                'rejected': rejected,
                'my_pending': my_pending
            }
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500
