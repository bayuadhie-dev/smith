import json
from datetime import date
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.auth_decorators import require_permission
from models import db
from models.warehouse import Inventory
from models.product import Product, Material
from models.settings_extended import AuditLog
from models.user import User

qc_batch_status_bp = Blueprint('qc_batch_status', __name__)

PRODUCT_STATUSES = ('released', 'quarantine', 'reject')
MATERIAL_STATUSES = ('available', 'quarantine', 'reject')


def _self_life_days(item):
    """Product uses self_life_days (or retest_period_days for WIP); Material reuses expiry_days."""
    if isinstance(item, Product):
        return item.retest_period_days if item.material_type == 'wip' else item.self_life_days
    if isinstance(item, Material):
        return item.expiry_days
    return None


def _is_overdue(inv, item):
    days = _self_life_days(item)
    if not days or not inv.production_date:
        return False
    return (date.today() - inv.production_date).days > days


@qc_batch_status_bp.route('/batches', methods=['GET'])
@jwt_required()
@require_permission('quality.view')
def list_batches():
    """Browse batches for the MSC2N-style status change page - not a QC-on-arrival
    queue (that's routes/quality.py), this lists batches ALREADY in the warehouse."""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 50, type=int)
    stock_status = request.args.get('stock_status')
    search = request.args.get('search', '')

    query = Inventory.query.filter(Inventory.is_active == True)
    if stock_status:
        query = query.filter(Inventory.stock_status == stock_status)
    if search:
        query = query.outerjoin(Product, Inventory.product_id == Product.id) \
            .outerjoin(Material, Inventory.material_id == Material.id) \
            .filter(db.or_(
                Inventory.batch_number.ilike(f'%{search}%'),
                Product.code.ilike(f'%{search}%'),
                Product.name.ilike(f'%{search}%'),
                Material.code.ilike(f'%{search}%'),
                Material.name.ilike(f'%{search}%'),
            ))

    paginated = query.order_by(Inventory.id.desc()).paginate(page=page, per_page=per_page, error_out=False)

    results = []
    for inv in paginated.items:
        item = inv.product or inv.material
        results.append({
            'id': inv.id,
            'item_type': 'product' if inv.product_id else 'material',
            'item_code': item.code if item else None,
            'item_name': item.name if item else None,
            'batch_number': inv.batch_number,
            'quantity_on_hand': float(inv.quantity_on_hand) if inv.quantity_on_hand is not None else 0,
            'stock_status': inv.stock_status,
            'production_date': inv.production_date.isoformat() if inv.production_date else None,
            'is_overdue': _is_overdue(inv, item) if item else False,
            'valid_statuses': PRODUCT_STATUSES if inv.product_id else MATERIAL_STATUSES,
        })

    return jsonify({
        'batches': results,
        'total': paginated.total,
        'pages': paginated.pages,
        'current_page': paginated.page,
    }), 200


@qc_batch_status_bp.route('/batches/<int:inventory_id>/status', methods=['PUT'])
@jwt_required()
@require_permission('quality.edit')
def update_batch_status(inventory_id):
    """Free-direction batch status change (MSC2N-style) - release/quarantine/reject
    in any order, with a mandatory reason logged to the generic AuditLog."""
    inv = db.session.get(Inventory, inventory_id)
    if not inv:
        return jsonify({'error': 'Batch not found'}), 404

    data = request.get_json() or {}
    new_status = data.get('new_status')
    reason = (data.get('reason') or '').strip()

    if not new_status:
        return jsonify({'error': 'new_status wajib diisi'}), 400
    if not reason:
        return jsonify({'error': 'Alasan (reason) wajib diisi'}), 400

    valid_statuses = PRODUCT_STATUSES if inv.product_id else MATERIAL_STATUSES
    if new_status not in valid_statuses:
        return jsonify({'error': f"Status tidak valid untuk tipe item ini. Pilihan: {', '.join(valid_statuses)}"}), 400

    old_status = inv.stock_status
    if old_status == new_status:
        return jsonify({'error': 'Status baru sama dengan status saat ini'}), 400
    if new_status not in ('quarantine', 'reject', 'rejected'):
        from utils.hasil_batch import alasan_tolak_release
        tolak = alasan_tolak_release(inv)
        if tolak:
            return jsonify({'error': tolak}), 409

    user_id = get_jwt_identity()
    inv.stock_status = new_status
    inv.qc_notes = reason
    inv.qc_date = db.func.now()

    db.session.add(AuditLog(
        user_id=int(user_id) if str(user_id).isdigit() else None,
        action='update',
        resource_type='inventory_batch',
        resource_id=str(inv.id),
        resource_name=inv.batch_number or f'Inventory #{inv.id}',
        old_values=json.dumps({'stock_status': old_status}),
        new_values=json.dumps({'stock_status': new_status, 'reason': reason}),
        request_method=request.method,
        request_url=request.url,
    ))

    db.session.commit()

    # fix_report_3.md (2026-10-02): this is the REAL point stock newly
    # received becomes usable (erp_approval defaults True, so almost every
    # new batch is born 'quarantine' - see resolve_initial_stock_status())
    # - a MaterialIssueItem stuck at reservation_status='insufficient'
    # waiting on this exact material was never retried here before. The
    # GRN-receipt and approval-workflow paths already call
    # requeue_insufficient_items() after their own stock-increasing events;
    # this was the missing one for the "QC just released it" event. Only
    # worth trying when the batch moved OUT of quarantine/reject (into
    # released/available) - skip for quarantine->reject or other no-op-ish
    # transitions. Best-effort, never blocks the status change itself.
    if old_status in ('quarantine', 'reject', 'rejected') and new_status not in ('quarantine', 'reject', 'rejected'):
        try:
            from utils.auto_reserve import requeue_insufficient_items
            requeue_insufficient_items()
        except Exception:
            pass

    return jsonify({
        'message': 'Status batch berhasil diubah',
        'inventory_id': inv.id,
        'old_status': old_status,
        'new_status': new_status,
    }), 200


@qc_batch_status_bp.route('/barang-masuk', methods=['GET'])
@jwt_required()
@require_permission('quality.view')
def batch_barang_masuk():
    """Received lines waiting for their internal batch number, oldest first, or the ones already filled in."""
    from models.purchasing import GRNItem, GoodsReceivedNote
    from routes.purchasing import _display_qty
    from utils.batch_internal import MENUNGGU, TERISI
    terisi = request.args.get('status') == TERISI
    q = GRNItem.query.join(GoodsReceivedNote).filter(GRNItem.status_batch == (TERISI if terisi else MENUNGGU))
    q = q.order_by(GRNItem.batch_pada.desc()).limit(200) if terisi else q.order_by(GoodsReceivedNote.receipt_date, GRNItem.id)
    baris = q.all()
    orang = {u.id: u.full_name or u.username for u in User.query.filter(
        User.id.in_({i.batch_oleh for i in baris if i.batch_oleh})).all()}
    hasil = []
    for i in baris:
        g, barang, (qty, uom, _) = i.grn, i.material or i.product, _display_qty(i)
        hasil.append({
            'id': i.id, 'grn_id': g.id, 'grn_number': g.grn_number, 'tanggal': g.receipt_date.date().isoformat(),
            'hari': (date.today() - g.receipt_date.date()).days, 'pemasok': g.supplier.company_name if g.supplier else None,
            'kode': barang.code, 'nama': barang.name, 'quantity': float(qty), 'uom': uom,
            'gudang': i.location.zone.name if i.location and i.location.zone else None,
            'batch_pemasok': i.batch_pemasok, 'expiry_date': i.expiry_date.isoformat() if i.expiry_date else None,
            'batch_internal': i.batch_number if terisi else None,
            'oleh': orang.get(i.batch_oleh), 'pada': i.batch_pada.isoformat() if i.batch_pada else None})
    return jsonify({'baris': hasil, 'menunggu': GRNItem.query.filter_by(status_batch=MENUNGGU).count()}), 200


@qc_batch_status_bp.route('/barang-masuk', methods=['PUT'])
@jwt_required()
@require_permission('quality.edit')
def isi_batch_barang_masuk():
    """Save internal batch numbers; all of them or none."""
    from models.purchasing import GRNItem
    from utils import batch_internal
    items = (request.get_json(silent=True) or {}).get('items') or []
    if not items:
        return jsonify({'error': 'Isi minimal satu nomor batch'}), 400
    uid = int(get_jwt_identity())
    try:
        for x in items:
            i = db.session.get(GRNItem, int(x.get('id') or 0))
            if not i:
                raise batch_internal.BatchError('Baris penerimaan tidak ditemukan')
            lama = i.batch_number
            batch_internal.isi(i, x.get('batch_number'), uid)
            if i.batch_number != lama:
                db.session.add(AuditLog(
                    user_id=uid, action='update', resource_type='grn_item_batch', resource_id=str(i.id),
                    resource_name=i.batch_number, old_values=json.dumps({'batch_number': lama}),
                    new_values=json.dumps({'batch_number': i.batch_number, 'batch_pemasok': i.batch_pemasok}),
                    request_method=request.method, request_url=request.url))
    except batch_internal.BatchError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 409
    db.session.commit()
    try:
        from utils.auto_reserve import requeue_insufficient_items
        requeue_insufficient_items()
    except Exception:
        db.session.rollback()
    return jsonify({'jumlah': len(items)}), 200
