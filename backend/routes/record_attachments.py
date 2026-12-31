import os
import re
import uuid

from flask import Blueprint, request, jsonify, send_file, current_app
from flask_jwt_extended import jwt_required, get_jwt_identity

from models import db
from models.record_attachment import RecordAttachment
from models.user import User

record_attachments_bp = Blueprint('record_attachments', __name__)

MAX_SIZE = 10 * 1024 * 1024
ALLOWED_EXT = {'pdf', 'png', 'jpg', 'jpeg', 'gif', 'webp', 'doc', 'docx', 'xls', 'xlsx', 'csv', 'txt'}


# Document -> (submenus that show it, permissions that may see it, permissions that may delete files)
_BELI = ('purchasing.view', 'finance.view')
DOKUMEN = {
    'grn': (('purchasing/grn',), ('purchasing.view', 'warehouse.view', 'finance.view'), ('purchasing.edit', 'warehouse.edit')),
    'purchase_order': (('purchasing/orders', 'purchasing/grn'), _BELI + ('purchase_orders.view',), ('purchasing.edit', 'purchase_orders.edit')),
    'purchase_request': (('purchasing/requisitions', 'purchasing/orders'), _BELI, ('purchasing.edit',)),
    'purchase_return': (('purchasing/returns',), _BELI, ('purchasing.edit',)),
    'purchase_down_payment': (('purchasing/down-payments',), _BELI, ('purchasing.edit', 'finance.edit')),
    'purchase_invoice': (('purchasing/invoices', 'finance/invoices'), _BELI, ('purchasing.edit', 'finance.edit')),
    'sales_order': (('sales/orders', 'shipping/orders'), ('sales.view', 'sales_orders.view', 'shipping.view', 'finance.view'), ('sales_orders.edit',)),
    'sales_invoice': (('finance/invoices?scope=sales', 'finance/invoices'), ('invoices.view', 'finance.view'), ('invoices.edit', 'finance.edit')),
    'payment': (('finance/pembayaran', 'finance/penerimaan', 'finance/pembayaran-pembelian', 'finance/penerimaan-penjualan'),
                ('finance.view',), ('finance.edit',)),
    'expense': (('finance/expenses',), ('expense.view', 'finance.view'), ('expense.edit',)),
    'reimbursement': (('finance/expenses',), ('expense.view', 'finance.view'), ('expense.edit',)),
    'petty_cash': (('hr/petty-cash',), ('petty_cash.view',), ('petty_cash.create', 'petty_cash.manage')),
}


def _tolak(jenis, pengunggah=None):
    """403 when this user may not see the document (or, given an uploader, delete its file), else None."""
    from utils.akses import di_luar_jam, hak_user, model_baru
    from utils.auth_decorators import _get_user_permissions
    user = db.session.get(User, int(get_jwt_identity()))
    if user and user.is_active and user.is_super_admin:
        return None
    submenu, lihat, ubah = DOKUMEN.get(jenis, ((), (), ()))
    if not user or not user.is_active or di_luar_jam(user):
        boleh = False
    elif model_baru(user):
        hak = {h for k, h in hak_user(user) if k in submenu}
        boleh = bool(hak) and (pengunggah in (None, user.id) or bool(hak & {'ubah', 'hapus'}))
    else:
        izin = _get_user_permissions(user)
        boleh = bool(izin & set(lihat)) and (pengunggah in (None, user.id) or bool(izin & set(ubah)))
    return None if boleh else (jsonify({'error': 'Anda tidak punya akses ke lampiran dokumen ini'}), 403)


def _folder():
    base = current_app.config.get('UPLOAD_FOLDER', 'uploads')
    path = os.path.join(base if os.path.isabs(base) else os.path.join(current_app.root_path, base), 'record_attachments')
    os.makedirs(path, exist_ok=True)
    return path


@record_attachments_bp.route('', methods=['GET'])
@jwt_required()
def list_attachments():
    et = request.args.get('entity_type', '')
    eid = request.args.get('entity_id', type=int)
    if not et or not eid:
        return jsonify({'error': 'entity_type dan entity_id wajib'}), 400
    tolak = _tolak(et)
    if tolak:
        return tolak
    rows = RecordAttachment.query.filter_by(entity_type=et, entity_id=eid).order_by(RecordAttachment.id.desc()).all()
    return jsonify({'attachments': [r.to_dict() for r in rows]})


@record_attachments_bp.route('', methods=['POST'])
@jwt_required()
def upload_attachment():
    et = (request.form.get('entity_type') or '').strip()
    eid = request.form.get('entity_id', type=int)
    f = request.files.get('file')
    if not et or not re.fullmatch(r'[a-z_]{1,50}', et) or not eid or not f:
        return jsonify({'error': 'entity_type, entity_id, dan file wajib'}), 400
    tolak = _tolak(et)
    if tolak:
        return tolak
    name = os.path.basename(f.filename or '')
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if ext not in ALLOWED_EXT:
        return jsonify({'error': 'Tipe file tidak diizinkan (boleh: ' + ', '.join(sorted(ALLOWED_EXT)) + ')'}), 400
    data = f.read()
    if len(data) > MAX_SIZE:
        return jsonify({'error': 'Ukuran file maksimal 10 MB'}), 400
    stored = f'{uuid.uuid4().hex}.{ext}'
    with open(os.path.join(_folder(), stored), 'wb') as fh:
        fh.write(data)
    uid = get_jwt_identity()
    row = RecordAttachment(entity_type=et, entity_id=eid, filename=name, stored_name=stored,
                           mime_type=f.mimetype, file_size=len(data),
                           description=(request.form.get('description') or None),
                           uploaded_by=int(uid) if uid is not None and str(uid).isdigit() else None)
    db.session.add(row)
    db.session.commit()
    return jsonify(row.to_dict()), 201


@record_attachments_bp.route('/<int:att_id>/file', methods=['GET'])
@jwt_required()
def download_attachment(att_id):
    row = db.session.get(RecordAttachment, att_id)
    if not row:
        return jsonify({'error': 'Lampiran tidak ditemukan'}), 404
    tolak = _tolak(row.entity_type)
    if tolak:
        return tolak
    path = os.path.join(_folder(), row.stored_name)
    if not os.path.isfile(path):
        return jsonify({'error': 'File tidak ada di server'}), 404
    return send_file(path, mimetype=row.mime_type, download_name=row.filename, as_attachment=request.args.get('download') == '1')


@record_attachments_bp.route('/<int:att_id>', methods=['DELETE'])
@jwt_required()
def delete_attachment(att_id):
    row = db.session.get(RecordAttachment, att_id)
    if not row:
        return jsonify({'error': 'Lampiran tidak ditemukan'}), 404
    tolak = _tolak(row.entity_type, pengunggah=row.uploaded_by or 0)
    if tolak:
        return tolak
    try:
        os.remove(os.path.join(_folder(), row.stored_name))
    except OSError:
        pass
    db.session.delete(row)
    db.session.commit()
    return jsonify({'message': 'Lampiran dihapus'})
