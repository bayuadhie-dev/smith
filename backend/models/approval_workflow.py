"""
Approval Workflow Models
Handles multi-level approval process with review and edit capabilities
"""
from datetime import datetime
from models import db
from sqlalchemy.dialects.postgresql import JSON

class ApprovalWorkflow(db.Model):
    """Main approval workflow tracking"""
    __tablename__ = 'approval_workflows'
    
    id = db.Column(db.Integer, primary_key=True)
    
    # Transaction Reference
    transaction_type = db.Column(db.String(50), nullable=False)  # sales_order, purchase_order, production, etc
    transaction_id = db.Column(db.Integer, nullable=False)
    transaction_number = db.Column(db.String(100))
    
    # Workflow Status
    status = db.Column(db.String(50), default='draft')  # draft, pending_review, pending_approval, approved, rejected
    current_step = db.Column(db.String(50))  # review, approval
    
    # Submitter
    submitted_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    submitted_at = db.Column(db.DateTime)
    
    # Reviewer (Manager Production)
    reviewer_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    reviewed_at = db.Column(db.DateTime)
    review_notes = db.Column(db.Text)
    review_changes = db.Column(JSON)  # Track what was edited during review
    
    # Approver (Finance/Accounting)
    approver_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    approved_at = db.Column(db.DateTime)
    approval_notes = db.Column(db.Text)
    
    # Rejection
    rejected_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    rejected_at = db.Column(db.DateTime)
    rejection_reason = db.Column(db.Text)
    
    # Journal Entry Reference (after approval)
    journal_entry_id = db.Column(db.Integer, db.ForeignKey('accounting_entries.id'), nullable=True)

    # Escalation (2026-10-17): set once check_approval_escalations() has
    # already re-notified for this workflow's current step, so it doesn't
    # repeat the same reminder every hourly run. Reset to NULL whenever the
    # workflow advances to a new step (review->approval) so a fresh step
    # gets its own escalation window.
    escalated_at = db.Column(db.DateTime, nullable=True)

    # Metadata
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    submitter = db.relationship('User', foreign_keys=[submitted_by], backref='submitted_workflows')
    reviewer = db.relationship('User', foreign_keys=[reviewer_id], backref='reviewed_workflows')
    approver = db.relationship('User', foreign_keys=[approver_id], backref='approved_workflows')
    rejector = db.relationship('User', foreign_keys=[rejected_by], backref='rejected_workflows')
    history = db.relationship('ApprovalHistory', backref='workflow', lazy='dynamic', cascade='all, delete-orphan')
    
    def __repr__(self):
        return f'<ApprovalWorkflow {self.transaction_type}:{self.transaction_number} - {self.status}>'


class ApprovalHistory(db.Model):
    """Track all approval actions and changes"""
    __tablename__ = 'approval_history'
    
    id = db.Column(db.Integer, primary_key=True)
    workflow_id = db.Column(db.Integer, db.ForeignKey('approval_workflows.id'), nullable=False)
    
    # Action Details
    action = db.Column(db.String(50), nullable=False)  # submit, review, edit, approve, reject, return
    action_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    action_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Previous and New Status
    old_status = db.Column(db.String(50))
    new_status = db.Column(db.String(50))
    
    # Notes and Changes
    notes = db.Column(db.Text)
    changes = db.Column(JSON)  # What was changed (for edit actions)
    
    # Relationships
    actor = db.relationship('User', foreign_keys=[action_by])
    
    def __repr__(self):
        return f'<ApprovalHistory {self.action} by {self.action_by}>'


class ApprovalConfiguration(db.Model):
    """Configuration for approval workflows per transaction type"""
    __tablename__ = 'approval_configurations'
    
    id = db.Column(db.Integer, primary_key=True)
    
    # Transaction Type
    transaction_type = db.Column(db.String(50), unique=True, nullable=False)
    
    # Approval Settings
    require_review = db.Column(db.Boolean, default=True)
    require_approval = db.Column(db.Boolean, default=True)
    allow_reviewer_edit = db.Column(db.Boolean, default=True)
    allow_approver_edit = db.Column(db.Boolean, default=False)
    
    # Role Requirements
    reviewer_roles = db.Column(JSON)  # ['production_manager', 'warehouse_manager']
    approver_roles = db.Column(JSON)  # ['finance', 'accounting', 'finance_manager']
    
    # Auto-create Journal Entry
    auto_create_journal = db.Column(db.Boolean, default=True)
    
    # Thresholds (optional)
    amount_threshold = db.Column(db.Numeric(15, 2))  # Require approval if amount > threshold

    # Escalation (2026-10-17): hours a workflow of this transaction_type may
    # sit in its current step (pending_review/pending_approval) before
    # utils/scheduled_jobs.py's check_approval_escalations() re-notifies the
    # configured reviewer_roles/approver_roles as an overdue reminder. NULL
    # (the default) = escalation disabled for this type - opt-in, not forced.
    escalation_hours = db.Column(db.Integer, nullable=True)

    # Pemisahan tugas (2026-12-11): secara bawaan yang me-review tidak boleh
    # menyetujui - itu inti SoD-nya. Dinyalakan hanya untuk jenis transaksi
    # yang orangnya memang cuma satu. Pengaju tidak boleh menyetujui
    # dokumennya sendiri TIDAK punya saklar: itu berlaku di mana saja.
    allow_reviewer_as_approver = db.Column(db.Boolean, default=False,
                                           nullable=False, server_default='0')

    # Active Status
    is_active = db.Column(db.Boolean, default=True)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    def __repr__(self):
        return f'<ApprovalConfiguration {self.transaction_type}>'


class PendingJournalEntry(db.Model):
    """Temporary storage for journal entries pending approval.

    Note: workflow_id is nullable=True, unlike other workflow_id columns
    in this file - many rows here (Purchasing, Sales, Expense, Fixed
    Asset, Recurring Payment, and monthly depreciation journals, built
    2026-08-15/16) are created directly by GL-posting code outside the
    approval workflow system entirely, so workflow_id is genuinely absent
    for them, not just temporarily unset.
    """
    __tablename__ = 'pending_journal_entries'
    
    id = db.Column(db.Integer, primary_key=True)
    workflow_id = db.Column(db.Integer, db.ForeignKey('approval_workflows.id'), nullable=True)
    
    # Journal Entry Data (will be created after approval)
    entry_date = db.Column(db.Date, nullable=False)
    description = db.Column(db.Text)
    reference = db.Column(db.String(100))
    
    # Journal Lines
    lines = db.Column(JSON, nullable=False)  # Array of {account_id, debit, credit, description}
    
    # Totals
    total_debit = db.Column(db.Numeric(15, 2), default=0)
    total_credit = db.Column(db.Numeric(15, 2), default=0)
    
    # Metadata
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    # Idempotency guard (2026-10-17): set once post_pending_journal() has
    # actually run for this row - see approve_workflow()'s use of this. NULL
    # means "not posted yet".
    posted_at = db.Column(db.DateTime, nullable=True)

    # Relationships
    workflow = db.relationship('ApprovalWorkflow', backref='pending_journal')
    creator = db.relationship('User')
    
    def __repr__(self):
        return f'<PendingJournalEntry for Workflow {self.workflow_id}>'


class ApprovalEmailToken(db.Model):
    """Tautan approve/reject sekali pakai yang dikirim lewat email (hanya hash token yang disimpan)."""
    __tablename__ = 'approval_email_tokens'

    id = db.Column(db.Integer, primary_key=True)
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    workflow_id = db.Column(db.Integer, db.ForeignKey('approval_workflows.id', ondelete='CASCADE'), nullable=True, index=True)
    reimbursement_approval_id = db.Column(db.Integer, db.ForeignKey('reimbursement_approvals.id', ondelete='CASCADE'), nullable=True, index=True)
    pr_approval_id = db.Column(db.Integer, db.ForeignKey('pr_approvals.id', ondelete='CASCADE'), nullable=True, index=True)   # langkah persetujuan PR
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    step = db.Column(db.String(20), nullable=False)  # review / approval
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
