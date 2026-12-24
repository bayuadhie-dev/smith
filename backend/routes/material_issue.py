from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.auth_decorators import require_permission
from models import db
from models.material_issue import MaterialIssue, MaterialIssueItem, MaterialReturn, MaterialReturnItem
from models.warehouse import Inventory, InventoryMovement, WarehouseLocation
from models.product import Material
from models.production import WorkOrder, BillOfMaterials, BOMItem
from utils.bom_snapshot import bom_for_work_order
from utils.i18n import success_response, error_response
from utils import generate_number, tanggal_dokumen
from datetime import datetime
from sqlalchemy import func
from utils.timezone import get_local_now, get_local_today, utc_to_local

material_issue_bp = Blueprint('material_issue', __name__)

# ============= MATERIAL ISSUE =============

def _barang(it):
    """The item a request line points at: a material, or a semi-finished product
    (own-made fabric and rolls live in the product master)."""
    from models.product import Product
    if it.get('material_id'):
        return db.session.get(Material, it['material_id'])
    p = db.session.get(Product, it['product_id']) if it.get('product_id') else None
    return p if p and (p.material_type or '').lower() == 'wip' else None


def _satuan_isian(it):
    """Baris yang diisi dalam satuan lain (entered_uom) diubah ke satuan dasar
    di sini - jumlah dasarnya dihitung server, bukan dipercaya dari layar.
    Mengembalikan pesan salah, atau None."""
    from utils.satuan_barang import ke_satuan_dasar
    satuan = (it.get('entered_uom') or '').strip()
    if not satuan:
        return None
    m = _barang(it)
    qty = it.get('entered_qty', it.get('required_quantity'))
    try:
        dasar, base, eq, eu = ke_satuan_dasar(m.name, it.get('material_id') or None,
                                              None if it.get('material_id') else it.get('product_id'), qty, satuan)
    except ValueError as e:
        return str(e)
    except Exception:
        return 'jumlah yang diminta tidak terbaca'
    it['required_quantity'], it['uom'] = float(dasar), base
    it['_entered_qty'], it['_entered_uom'] = eq, eu
    return None


def _dikeluarkan_lewat(mi):
    """Dokumen Kirim Barang yang mengeluarkan barang bon ini, dan tanggalnya.

    Kolom "Dikeluarkan oleh" dulu hanya membaca tombol Keluarkan yang lama,
    jadi bon yang dikirim lewat Kirim Barang tampil "Sudah Dikeluarkan" dengan
    pengeluar "-". Yang ditampilkan nomor dokumennya, bukan nama akun - akun
    yang menekan Kirim biasanya admin, bukan petugas gudangnya."""
    from models.stock_transfer import StockTransfer
    kirim = (StockTransfer.query
             .filter(StockTransfer.source_type == 'material_issue', StockTransfer.source_id == mi.id,
                     StockTransfer.status.notin_(('draft', 'cancelled')))
             .order_by(StockTransfer.transfer_date, StockTransfer.id).all())
    if not kirim:
        return {'issued_via': None, 'issued_via_date': None}
    tgl = max((t.transfer_date for t in kirim if t.transfer_date), default=None)
    return {'issued_via': ', '.join(t.transfer_number for t in kirim),
            'issued_via_date': tgl.isoformat() if tgl else None}


def _konfirmasi_terima(mi):
    """Siapa & kapan penerimaan bon ini dikonfirmasi.

    Sejak ada dokumen Terima Barang, penerimaannya ADALAH konfirmasinya. Bon
    yang sudah diterima seluruhnya lewat Terima Barang dulu tetap tampil
    "Menunggu Konfirmasi Diterima" karena layar hanya membaca tombol lama
    (keluhan pemilik 2026-12-14, bon 012/FNI/12/2026). Bon lama dibaca dari
    dokumen penerimaannya - datanya tidak diubah."""
    if mi.received_confirmed_at:
        u = getattr(mi, 'received_confirmed_by_user', None)
        return {'received_confirmed_by': u.username if u else None,
                'received_confirmed_at': mi.received_confirmed_at.isoformat(),
                'received_confirmed_via': None}
    if mi.status == 'issued':
        from models.stock_transfer import StockTransfer, StockTransferReceipt
        from models.user import User
        r = (StockTransferReceipt.query.join(StockTransfer, StockTransfer.id == StockTransferReceipt.transfer_id)
             .filter(StockTransfer.source_type == 'material_issue', StockTransfer.source_id == mi.id,
                     StockTransfer.status.notin_(('cancelled', 'returned')))
             .order_by(StockTransferReceipt.received_at.desc()).first())
        if r:
            u = db.session.get(User, r.received_by)
            return {'received_confirmed_by': (u.full_name or u.username) if u else None,
                    # received_at disimpan UTC; layar membacanya sebagai jam lokal.
                    'received_confirmed_at': utc_to_local(r.received_at).isoformat() if r.received_at else None,
                    'received_confirmed_via': r.receipt_number}
    return {'received_confirmed_by': None, 'received_confirmed_at': None, 'received_confirmed_via': None}


def _bon_harian(from_zone_id, to_zone_id, tanggal):
    """Bon (belum batal) bertanggal `tanggal` untuk pasangan gudang -> area itu."""
    from datetime import time, timedelta
    awal = datetime.combine(tanggal, time.min)
    return (MaterialIssue.query
            .filter(MaterialIssue.from_zone_id == from_zone_id, MaterialIssue.to_zone_id == to_zone_id,
                    MaterialIssue.issue_date >= awal, MaterialIssue.issue_date < awal + timedelta(days=1),
                    MaterialIssue.status != 'cancelled')
            .order_by(MaterialIssue.id).first())


def _sudah_dikirim(issue_id):
    from models.stock_transfer import StockTransfer
    return db.session.query(StockTransfer.id).filter(
        StockTransfer.source_type == 'material_issue', StockTransfer.source_id == issue_id,
        StockTransfer.status != 'cancelled').first() is not None


def _bon_terbuka(mi):
    """Bon menerima baris baru hanya pada HARI tanggalnya (tutup otomatis ganti hari)."""
    if mi.status == 'cancelled':
        return f'Bon {mi.issue_number} sudah dibatalkan'
    if mi.issue_date.date() != get_local_today():
        return (f'Bon {mi.issue_number} bertanggal {mi.issue_date:%d-%m-%Y} sudah tutup - '
                'permintaan hari ini dicatat di bon hari ini')
    return None


@material_issue_bp.route('/material-issues/bon-hari-ini', methods=['GET'])
@jwt_required()
@require_permission('materials.view', 'production.view')
def bon_hari_ini():
    """Bon terbuka hari ini untuk gudang -> area produksi, kalau sudah ada."""
    asal, tujuan = request.args.get('from_zone_id', type=int), request.args.get('to_zone_id', type=int)
    bon = _bon_harian(asal, tujuan, get_local_today()) if asal and tujuan else None
    if not bon:
        return jsonify({'bon': None}), 200
    return jsonify({'bon': {
        'id': bon.id, 'issue_number': bon.issue_number, 'status': bon.status,
        'items': [{'line_number': it.line_number, 'description': it.description,
                   'required_quantity': float(it.required_quantity), 'uom': it.uom,
                   'entered_qty': float(it.entered_qty) if it.entered_qty is not None else None,
                   'entered_uom': it.entered_uom,
                   'issued_quantity': float(it.issued_quantity or 0)}
                  for it in sorted(bon.items, key=lambda x: x.line_number)],
    }}), 200


@material_issue_bp.route('/material-issues/<int:id>/tambah', methods=['POST'])
@jwt_required()
@require_permission('materials.create')
def tambah_baris(id):
    """Tambah permintaan ke bon hari ini. Baris lama TIDAK disentuh - Opening
    Balance-nya tetap beku dan yang sudah dikirim tidak ikut berubah."""
    try:
        mi = db.session.get(MaterialIssue, id)
        if not mi:
            return error_response('Permintaan tidak ditemukan'), 404
        tutup = _bon_terbuka(mi)
        if tutup:
            return error_response(tutup), 409
        items_data = (request.get_json() or {}).get('items') or []
        if not items_data:
            return error_response('Isi minimal satu barang yang diminta'), 400
        for n, it in enumerate(items_data, 1):
            if not _barang(it):
                return error_response(f'Baris {n}: barangnya belum dipilih atau tidak ditemukan'), 400
            try:
                if float(it.get('required_quantity') or it.get('entered_qty') or 0) <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                return error_response(f'Baris {n}: jumlah yang diminta harus lebih dari 0'), 400
            salah = _satuan_isian(it)
            if salah:
                return error_response(f'Baris {n}: {salah}'), 400

        mulai = max((x.line_number for x in mi.items), default=0)
        sekarang = get_local_now()
        for idx, d in enumerate(items_data, mulai + 1):
            m = _barang(d)
            item = MaterialIssueItem(
                material_issue_id=mi.id, line_number=idx, material_id=d.get('material_id') or None,
                product_id=None if d.get('material_id') else m.id,
                description=(d.get('description') or '').strip() or m.name,
                required_quantity=d['required_quantity'], uom=d.get('uom') or m.primary_uom,
                entered_qty=d.get('_entered_qty'), entered_uom=d.get('_entered_uom'),
                specification=(d.get('specification') or '').strip() or None,
                opening_balance=_stok_di_gudang(mi.from_zone_id, d.get('material_id'), d.get('product_id')) if mi.from_zone_id else None,
                required_date=(tanggal_dokumen(d.get('required_date')) or sekarang).date(),
                unit_cost=getattr(m, 'unit_cost', None), status='pending')
            if item.unit_cost:
                item.total_cost = float(item.unit_cost) * float(item.required_quantity)
            db.session.add(item)
        # Bon yang tadinya sudah terserahkan semua jadi "sebagian" lagi.
        if mi.status == 'issued':
            mi.status = 'partial'
        db.session.commit()
        return success_response(f'{len(items_data)} barang ditambahkan ke {mi.issue_number}',
                                {'id': mi.id, 'issue_number': mi.issue_number}), 201
    except Exception as e:
        db.session.rollback()
        return error_response(str(e)), 500


@material_issue_bp.route('/material-issues/satuan', methods=['GET'])
@jwt_required()
@require_permission('materials.view', 'production.view', 'warehouse.view')
def satuan_barang():
    """Satuan yang boleh dipilih untuk satu barang - hanya yang ada di master-nya."""
    from utils.satuan_barang import pilihan_satuan
    base, opsi = pilihan_satuan(request.args.get('material_id', type=int), request.args.get('product_id', type=int))
    return jsonify({'base': base, 'options': [{'code': k, 'factor': v} for k, v in opsi.items()]}), 200


@material_issue_bp.route('/material-issues', methods=['GET'])
@jwt_required()
@require_permission('materials.view')
def get_material_issues():
    """Get all material issues with filters"""
    try:
        page = request.args.get('page', 1, type=int)
        per_page = min(request.args.get('per_page', 20, type=int), 1000)
        status = request.args.get('status')
        work_order_id = request.args.get('work_order_id', type=int)
        
        query = MaterialIssue.query
        
        if status:
            query = query.filter(MaterialIssue.status == status)
        
        if work_order_id:
            query = query.filter(MaterialIssue.work_order_id == work_order_id)
        
        issues = query.order_by(MaterialIssue.created_at.desc()).paginate(
            page=page, per_page=per_page, error_out=False
        )
        
        return jsonify({
            'material_issues': [{
                'id': mi.id,
                'issue_number': mi.issue_number,
                'work_order_id': mi.work_order_id,
                'wo_number': mi.work_order.wo_number if mi.work_order else None,
                'product_name': mi.work_order.product.name if mi.work_order and mi.work_order.product else None,
                'issue_date': mi.issue_date.isoformat() if mi.issue_date else None,
                'status': mi.status,
                'priority': mi.priority,
                'issue_type': mi.issue_type,
                'total_items': mi.total_items,
                'requested_by': mi.requested_by_user.username if mi.requested_by_user else None,
                'created_at': mi.created_at.isoformat()
            } for mi in issues.items],
            'total': issues.total,
            'pages': issues.pages,
            'current_page': issues.page
        }), 200
        
    except Exception as e:
        return error_response(str(e)), 500

@material_issue_bp.route('/material-issues/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('materials.view')
def get_material_issue(id):
    """Get single material issue with items"""
    try:
        mi = db.session.get(MaterialIssue, id)
        if not mi:
            return error_response('Material issue not found'), 404
        
        product_name = mi.work_order.product.name if mi.work_order and mi.work_order.product else None
        if not product_name and mi.sales_order_id and mi.sales_order and mi.sales_order.items:
            first_item = mi.sales_order.items[0]
            product_name = first_item.product.name if first_item.product else None
        if not product_name and mi.production_plan_id and mi.production_plan and mi.production_plan.product:
            product_name = mi.production_plan.product.name

        return jsonify({
            'material_issue': {
                'id': mi.id,
                'issue_number': mi.issue_number,
                'work_order_id': mi.work_order_id,
                'wo_number': mi.work_order.wo_number if mi.work_order else None,
                'sales_order_id': mi.sales_order_id,
                'so_number': mi.sales_order.order_number if mi.sales_order_id and mi.sales_order else None,
                'production_plan_id': mi.production_plan_id,
                'plan_number': mi.production_plan.plan_number if mi.production_plan_id and mi.production_plan else None,
                'trigger_source': mi.trigger_source,
                'from_zone_id': mi.from_zone_id,
                'from_zone_name': mi.from_zone.name if mi.from_zone else None,
                'to_zone_id': mi.to_zone_id,
                'to_zone_name': mi.to_zone.name if mi.to_zone else None,
                'product_name': product_name,
                'issue_date': mi.issue_date.isoformat() if mi.issue_date else None,
                'required_date': mi.required_date.isoformat() if mi.required_date else None,
                'status': mi.status,
                'priority': mi.priority,
                'issue_type': mi.issue_type,
                'department': mi.department,
                'notes': mi.notes,
                'special_instructions': mi.special_instructions,
                'requested_by': mi.requested_by_user.username if mi.requested_by_user else None,
                'approved_by': mi.approved_by_user.username if mi.approved_by_user else None,
                'issued_by': mi.issued_by_user.username if mi.issued_by_user else None,
                **_dikeluarkan_lewat(mi),
                'approved_date': mi.approved_date.isoformat() if mi.approved_date else None,
                'issued_date': mi.issued_date.isoformat() if mi.issued_date else None,
                **_konfirmasi_terima(mi),
                'items': [{
                    'id': item.id,
                    'line_number': item.line_number,
                    'material_id': item.material_id,
                    'product_id': item.product_id,
                    'item_code': getattr(item.material or item.product, 'code', None),
                    'material_code': getattr(item.material or item.product, 'code', None),
                    'material_name': getattr(item.material or item.product, 'name', None),
                    'description': item.description,
                    'specification': item.specification,
                    'required_date': item.required_date.isoformat() if item.required_date else None,
                    **_stok_data(item),
                    'required_quantity': float(item.required_quantity),
                    'issued_quantity': float(item.issued_quantity or 0),
                    'returned_quantity': float(item.returned_quantity or 0),
                    'pending_quantity': float(item.pending_quantity),
                    'received_quantity': float(item.received_quantity) if item.received_quantity is not None else None,
                    'receive_note': item.receive_note,
                    'reservation_status': item.reservation_status,
                    'uom': item.uom,
                    'entered_qty': float(item.entered_qty) if item.entered_qty is not None else None,
                    'entered_uom': item.entered_uom,
                    'warehouse_location_id': item.warehouse_location_id,
                    'location_code': item.warehouse_location.location_code if item.warehouse_location else None,
                    'batch_number': item.batch_number,
                    'status': item.status,
                    'unit_cost': float(item.unit_cost) if item.unit_cost else None,
                    'total_cost': float(item.total_cost) if item.total_cost else None
                } for item in mi.items]
            }
        }), 200
        
    except Exception as e:
        return error_response(str(e)), 500

def _spk_printed(work_order_id):
    """Urutan wajib: Cetak SPK dulu, baru Permintaan Barang."""
    from models.document_management import Document
    return Document.query.filter(Document.reference_type == 'work_order', Document.reference_id == work_order_id,
                                 Document.document_type == 'spk', Document.status != 'cancelled').first() is not None


_SPK_FIRST = 'SPK belum dicetak. Urutannya: Cetak SPK, lalu Permintaan Barang. Cetak SPK dulu dari halaman SPK.'


def _stok_di_gudang(zone_id, material_id, product_id=None):
    """Stok satu barang di seluruh lokasi milik satu gudang."""
    total = (db.session.query(func.coalesce(func.sum(Inventory.quantity_on_hand), 0))
             .join(WarehouseLocation, WarehouseLocation.id == Inventory.location_id)
             .filter(WarehouseLocation.zone_id == zone_id,
                     Inventory.material_id == material_id if material_id else Inventory.product_id == product_id,
                     Inventory.is_active == True).scalar() or 0)  # noqa: E712
    return float(total)


def _stok_data(item):
    """Blok "INVENTORY STOCK DATA" pada bon kertas FRM-PIC-06.

    Opening Balance dibekukan saat permintaan dibuat; yang dikeluarkan datang
    dari Kirim/Terima Barang. Closing = opening - dikeluarkan, persis
    hitungan di kertasnya.
    """
    diminta = float(item.required_quantity or 0)
    keluar = float(item.issued_quantity or 0)
    opening = float(item.opening_balance) if item.opening_balance is not None else None
    return {
        'opening_balance': opening,
        'issued_quantity': keluar,
        'closing_balance': None if opening is None else round(opening - keluar, 2),
        'belum_diberikan': round(max(diminta - keluar, 0.0), 2),
    }


@material_issue_bp.route('/material-issues', methods=['POST'])
@jwt_required()
@require_permission('materials.create')
def create_material_issue():
    """Create material issue for a work order"""
    try:
        data = request.get_json()
        user_id = int(get_jwt_identity())

        work_order_id = data.get('work_order_id')
        sales_order_id = data.get('sales_order_id')
        production_plan_id = data.get('production_plan_id')

        if work_order_id:
            wo = db.session.get(WorkOrder, work_order_id)
            if not wo:
                return error_response('Work order not found'), 404
            if not _spk_printed(work_order_id):
                return jsonify({'error': _SPK_FIRST, 'message': _SPK_FIRST}), 400

        if sales_order_id:
            from models.sales import SalesOrder
            so = db.session.get(SalesOrder, sales_order_id)
            if not so:
                return error_response('Sales order not found'), 404

        if production_plan_id:
            from models.production import ProductionPlan
            plan = db.session.get(ProductionPlan, production_plan_id)
            if not plan:
                return error_response('Production plan not found'), 404

        # Permintaan Barang itu dokumen ANTAR GUDANG: "gudang X, tolong kirimkan
        # barang ini". Yang wajib karena itu gudang asalnya, bukan dokumen
        # sumbernya - SPK boleh kosong (permintaan perawatan, sampel, trial),
        # persis seperti Accurate yang tidak mengenal SPK sama sekali.
        # Penelusuran biaya ke pesanan produksi tidak ikut hilang: yang
        # menempelkan biaya ke SPK adalah Pemakaian Barang, bukan permintaan ini.
        from models.warehouse import WarehouseZone

        dari = data.get('from_zone_id')
        zona_asal = db.session.get(WarehouseZone, dari) if dari else None
        if not zona_asal:
            return error_response('Pilih gudang yang diminta mengirim barangnya'), 400
        if not zona_asal.is_active:
            return error_response(f'{zona_asal.name} sudah tidak aktif'), 400

        tujuan = data.get('to_zone_id')
        zona_tujuan = db.session.get(WarehouseZone, tujuan) if tujuan else None
        if tujuan and not zona_tujuan:
            return error_response('Gudang tujuan tidak ditemukan'), 400
        if zona_tujuan and zona_tujuan.id == zona_asal.id:
            return error_response('Gudang tujuan tidak boleh sama dengan gudang asal'), 400

        # Tanggal dokumennya, bukan tanggal pencatatannya. Formulirnya sudah
        # lama mengirim `issue_date` dan di sini dibuang: permintaan yang
        # dicatat untuk kemarin tetap tersimpan bertanggal hari ini, dan
        # nomornya ikut periode hari ini - nomor yang bertentangan dengan
        # tanggalnya sendiri (masukan Giwa 2026-12-02: "harusnya otomatisnya
        # setelah pilih tanggal mas, buat semua transaksi").
        sekarang = get_local_now()
        tgl = tanggal_dokumen(data.get('issue_date')) or sekarang
        if tgl.date() > sekarang.date():
            return error_response('Tanggal permintaan tidak boleh di masa depan'), 400
        # Bertanggal hari ini tetap memakai jam sekarang, supaya urutan dokumen
        # dalam satu hari tidak tertumpuk di tengah malam semua.
        if tgl.date() == sekarang.date():
            tgl = sekarang

        # Barisnya diperiksa SEBELUM dokumennya dibuat. Dulu baris berbarang
        # tak dikenal dilewati diam-diam (`continue`), jadi permintaan bisa
        # tersimpan dengan baris lebih sedikit dari yang diisi - tanpa sepatah
        # kata pun di layar.
        items_data = data.get('items', [])
        if not items_data:
            return error_response('Isi minimal satu barang yang diminta'), 400
        for n, it in enumerate(items_data, 1):
            if not _barang(it):
                return error_response(f'Baris {n}: barangnya belum dipilih atau '
                                      'tidak ditemukan'), 400
            try:
                if float(it.get('required_quantity') or 0) <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                return error_response(f'Baris {n}: jumlah yang diminta harus lebih dari 0'), 400
            salah = _satuan_isian(it)
            if salah:
                return error_response(f'Baris {n}: {salah}'), 400

        # Satu bon per hari untuk tiap gudang -> Area Produksi (keputusan pemilik
        # 2026-12-14). Produksi meminta berulang sepanjang hari dari banyak
        # mesin; permintaan berikutnya DITAMBAHKAN ke bon hari itu, bukan bon baru.
        if zona_tujuan is not None and zona_tujuan.zone_type == 'production':
            ada = _bon_harian(zona_asal.id, zona_tujuan.id, tgl.date())
            if ada:
                return jsonify({
                    'error': f'Bon {ada.issue_number} untuk {zona_tujuan.name} hari itu sudah ada - '
                             'tambahkan barisnya ke bon itu.',
                    'bon_id': ada.id, 'issue_number': ada.issue_number}), 409

        # Nomornya boleh ditulis sendiri - di Accurate saklar "Nomor #" mematikan
        # penomoran otomatis dan kolomnya jadi bisa diketik. Yang kembar ditolak
        # supaya dua dokumen tidak pernah bernomor sama.
        manual = (data.get('issue_number') or '').strip()
        if manual:
            if MaterialIssue.query.filter_by(issue_number=manual).first():
                return error_response(f'Nomor {manual} sudah dipakai permintaan lain'), 409
            issue_number = manual[:100]
        else:
            issue_number = generate_number('MI', MaterialIssue, 'issue_number', tanggal=tgl)

        # Create material issue
        mi = MaterialIssue(
            issue_number=issue_number,
            work_order_id=work_order_id,
            sales_order_id=sales_order_id,
            production_plan_id=production_plan_id,
            trigger_source=data.get('trigger_source', 'manual'),
            from_zone_id=zona_asal.id,
            to_zone_id=zona_tujuan.id if zona_tujuan else None,
            issue_date=tgl,
            requested_by=user_id,
            status='pending',
            priority=data.get('priority', 'normal'),
            issue_type=data.get('issue_type', 'production'),
            department=data.get('department'),
            notes=data.get('notes'),
            special_instructions=data.get('special_instructions'),
            required_date=datetime.fromisoformat(data['required_date']) if data.get('required_date') else None
        )
        db.session.add(mi)
        db.session.flush()
        
        # Add items
        for idx, item_data in enumerate(items_data, 1):
            material = _barang(item_data)
            item = MaterialIssueItem(
                material_issue_id=mi.id,
                line_number=idx,
                material_id=item_data.get('material_id') or None,
                product_id=None if item_data.get('material_id') else item_data['product_id'],
                description=item_data.get('description', material.name),
                required_quantity=item_data['required_quantity'],
                uom=item_data.get('uom', material.primary_uom),
                entered_qty=item_data.get('_entered_qty'), entered_uom=item_data.get('_entered_uom'),
                specification=(item_data.get('specification') or '').strip() or None,
                # Opening Balance = stok di gudang pengirim SAAT INI, dibekukan
                # sebagai angka permintaan ini (lihat migrasi f1c4b8e26a37).
                opening_balance=_stok_di_gudang(zona_asal.id, item_data.get('material_id'), item_data.get('product_id')),
                required_date=(tanggal_dokumen(item_data.get('required_date')) or tgl).date(),
                warehouse_location_id=item_data.get('warehouse_location_id'),
                batch_number=item_data.get('batch_number'),
                unit_cost=material.unit_cost if hasattr(material, 'unit_cost') else None,
                status='pending'
            )
            
            # Calculate total cost
            if item.unit_cost:
                item.total_cost = float(item.unit_cost) * float(item.required_quantity)
            
            db.session.add(item)
        
        db.session.commit()
        
        return success_response('Material issue created', {
            'id': mi.id,
            'issue_number': mi.issue_number
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return error_response(str(e)), 500

@material_issue_bp.route('/material-issues/<int:id>', methods=['PUT'])
@jwt_required()
@require_permission('materials.edit')
def update_material_issue(id):
    """Ubah permintaan yang masih draft (status 'pending').

    Sampai 2026-12-11 modul ini sama sekali tidak punya endpoint ubah: sekali
    tersimpan, satu angka yang salah ketik hanya bisa dibatalkan lalu diketik
    ulang dari nol - termasuk seluruh barisnya.

    Hanya selagi 'pending'. Begitu di-approve, stoknya sudah dipesan FIFO
    (fifo_reserve_stock), dan mengubah barisnya di situ akan meninggalkan
    pesanan stok yang tidak lagi cocok dengan dokumennya.
    """
    from models.warehouse import WarehouseZone

    try:
        mi = db.session.get(MaterialIssue, id)
        if not mi:
            return error_response('Permintaan tidak ditemukan'), 404
        if mi.status != 'pending':
            return error_response(f'Permintaan {mi.issue_number} sudah {mi.status} - '
                                  'yang bisa diubah hanya yang masih draft'), 409
        # Sudah ada barang yang dikirim atas bon ini: barisnya tidak boleh diubah
        # atau dikurangi lagi (dulu bisa - jumlah diminta turun di bawah yang
        # sudah keluar). Permintaan berikutnya ditambahkan lewat "Tambah".
        if _sudah_dikirim(mi.id):
            return error_response(f'Sebagian barang bon {mi.issue_number} sudah dikirim - '
                                  'barisnya tidak bisa diubah lagi. Permintaan baru '
                                  'ditambahkan lewat tombol Tambah permintaan.'), 409
        # Penjaga kedua: status boleh saja 'pending' sementara barisnya sudah
        # terlanjur dipesan atau dikeluarkan lewat jalur lain.
        for it in mi.items:
            if float(it.issued_quantity or 0) > 0 or (it.reservation_status or 'none') != 'none':
                return error_response(f'Baris {it.description} sudah dipesan/dikeluarkan - '
                                      'batalkan permintaannya kalau mau diubah'), 409

        data = request.get_json() or {}

        dari = data.get('from_zone_id', mi.from_zone_id)
        zona_asal = db.session.get(WarehouseZone, dari) if dari else None
        if not zona_asal:
            return error_response('Pilih gudang yang diminta mengirim barangnya'), 400
        if not zona_asal.is_active:
            return error_response(f'{zona_asal.name} sudah tidak aktif'), 400

        tujuan = data.get('to_zone_id', mi.to_zone_id)
        zona_tujuan = db.session.get(WarehouseZone, tujuan) if tujuan else None
        if tujuan and not zona_tujuan:
            return error_response('Gudang tujuan tidak ditemukan'), 400
        if zona_tujuan and zona_tujuan.id == zona_asal.id:
            return error_response('Gudang tujuan tidak boleh sama dengan gudang asal'), 400

        sekarang = get_local_now()
        tgl = mi.issue_date
        if 'issue_date' in data:
            tgl = tanggal_dokumen(data.get('issue_date')) or mi.issue_date
            if tgl.date() > sekarang.date():
                return error_response('Tanggal permintaan tidak boleh di masa depan'), 400
            if tgl.date() == sekarang.date():
                tgl = sekarang

        items_data = data.get('items')
        if items_data is not None:
            if not items_data:
                return error_response('Isi minimal satu barang yang diminta'), 400
            for n, it in enumerate(items_data, 1):
                if not _barang(it):
                    return error_response(f'Baris {n}: barangnya belum dipilih atau '
                                          'tidak ditemukan'), 400
                try:
                    if float(it.get('required_quantity') or 0) <= 0:
                        raise ValueError
                except (TypeError, ValueError):
                    return error_response(f'Baris {n}: jumlah yang diminta harus lebih dari 0'), 400
                salah = _satuan_isian(it)
                if salah:
                    return error_response(f'Baris {n}: {salah}'), 400

        # Nomor yang diketik sendiri boleh diganti, yang kembar tetap ditolak.
        if 'issue_number' in data:
            manual = (data.get('issue_number') or '').strip()
            if not manual:
                return error_response('Nomor permintaan tidak boleh dikosongkan'), 400
            if manual != mi.issue_number and MaterialIssue.query.filter(
                    MaterialIssue.issue_number == manual, MaterialIssue.id != mi.id).first():
                return error_response(f'Nomor {manual} sudah dipakai permintaan lain'), 409
            mi.issue_number = manual[:100]

        # Nomor otomatis memuat periodenya (MI-202612-00001). Kalau tanggalnya
        # dipindah ke bulan lain, nomor lamanya bertentangan dengan tanggalnya
        # sendiri - persis yang dikeluhkan Giwa 2026-12-02. Yang diketik sendiri
        # tidak diutak-atik: itu nomor dari kertasnya.
        nomor_lama = mi.issue_number
        awalan_lama = f'MI-{mi.issue_date:%Y%m}-'
        if (tgl.strftime('%Y%m') != mi.issue_date.strftime('%Y%m')
                and mi.issue_number.startswith(awalan_lama)):
            mi.issue_number = generate_number('MI', MaterialIssue, 'issue_number', tanggal=tgl)

        mi.issue_date = tgl
        mi.from_zone_id = zona_asal.id
        mi.to_zone_id = zona_tujuan.id if zona_tujuan else None
        for kolom in ('priority', 'issue_type', 'department', 'notes', 'special_instructions'):
            if kolom in data:
                mi.__setattr__(kolom, data.get(kolom) or None)
        if 'required_date' in data:
            mi.required_date = (datetime.fromisoformat(data['required_date'])
                                if data.get('required_date') else None)

        if items_data is not None:
            for it in list(mi.items):
                db.session.delete(it)
            db.session.flush()
            for idx, item_data in enumerate(items_data, 1):
                material = _barang(item_data)
                item = MaterialIssueItem(
                    material_issue_id=mi.id,
                    line_number=idx,
                    material_id=item_data.get('material_id') or None,
                product_id=None if item_data.get('material_id') else item_data['product_id'],
                    description=item_data.get('description', material.name),
                    required_quantity=item_data['required_quantity'],
                    uom=item_data.get('uom', material.primary_uom),
                    entered_qty=item_data.get('_entered_qty'), entered_uom=item_data.get('_entered_uom'),
                    specification=(item_data.get('specification') or '').strip() or None,
                    # Dihitung ulang dari gudang asal yang BERLAKU SEKARANG -
                    # kalau gudangnya diganti, saldo awal gudang lama tidak ada
                    # hubungannya lagi dengan permintaan ini.
                    opening_balance=_stok_di_gudang(zona_asal.id, item_data.get('material_id'), item_data.get('product_id')),
                    required_date=(tanggal_dokumen(item_data.get('required_date')) or tgl).date(),
                    warehouse_location_id=item_data.get('warehouse_location_id'),
                    batch_number=item_data.get('batch_number'),
                    unit_cost=material.unit_cost if hasattr(material, 'unit_cost') else None,
                    status='pending')
                if item.unit_cost:
                    item.total_cost = float(item.unit_cost) * float(item.required_quantity)
                db.session.add(item)

        db.session.commit()
        pesan = f'Permintaan {mi.issue_number} tersimpan'
        if mi.issue_number != nomor_lama:
            pesan += f' (nomor {nomor_lama} diganti mengikuti bulan tanggalnya)'
        return success_response(pesan, {'id': mi.id, 'issue_number': mi.issue_number}), 200

    except Exception as e:
        db.session.rollback()
        return error_response(str(e)), 500


@material_issue_bp.route('/material-issues/next-number', methods=['GET'])
@jwt_required()
@require_permission('materials.view', 'production.view')
def nomor_berikutnya():
    """Nomor yang AKAN dipakai, tanpa memakainya.

    Di Accurate nomor dokumennya kelihatan sejak formulirnya dibuka. Nomornya
    ikut periode tanggal dokumen, jadi ganti tanggal ke bulan lain = nomornya
    ikut berubah; nomor sebenarnya baru terbit saat disimpan.
    """
    from utils.helpers import peek_number

    tgl = tanggal_dokumen(request.args.get('tanggal'))
    return jsonify({'next_number': peek_number('MI', MaterialIssue, 'issue_number',
                                               tanggal=tgl)}), 200


@material_issue_bp.route('/material-issues/pilihan', methods=['GET'])
@jwt_required()
@require_permission('materials.view', 'production.view')
def pilihan_permintaan():
    """Seluruh isi pilihan formulir Permintaan Barang dalam satu panggilan.

    Formulirnya dulu memanggil `/api/materials` tanpa `per_page`, yang bawaannya
    **20 baris** - dari 1.400-an barang Fengsheng, 20 yang muncul. Barang yang
    mau diminta hampir pasti tidak ada di daftarnya, dan tidak ada apa pun di
    layar yang memberi tahu kenapa. Itu sebab terbesar formulirnya terasa tidak
    bisa dipakai (2026-12-10).

    Stok yang ada ikut dikirim, seperti Accurate menampilkan kuantitas gudang di
    sebelah barangnya - supaya yang meminta tahu barangnya ada atau tidak
    sebelum permintaannya disimpan.
    """
    from models.warehouse import WarehouseZone

    stok = {}
    for mid, qty in db.session.query(
            Inventory.material_id,
            func.coalesce(func.sum(Inventory.quantity_available), 0)).filter(
            Inventory.material_id.isnot(None),
            Inventory.is_active == True).group_by(Inventory.material_id).all():  # noqa: E712
        stok[mid] = float(qty or 0)

    bahan = [{
        'id': m.id, 'code': m.code, 'name': m.name, 'uom': m.primary_uom,
        'category': m.category, 'material_type': m.material_type,
        'stock_available': round(stok.get(m.id, 0.0), 4),
    } for m in Material.query.filter(Material.is_active == True)  # noqa: E712
        .order_by(Material.code).all()]

    # Own-made fabric and rolls. A separate key: the return form reads this
    # endpoint too and only knows materials.
    from models.product import Product
    stok_wip = dict(db.session.query(
        Inventory.product_id, func.coalesce(func.sum(Inventory.quantity_available), 0)).filter(
        Inventory.product_id.isnot(None), Inventory.is_active == True).group_by(Inventory.product_id).all())  # noqa: E712
    setengah_jadi = [{
        'id': p.id, 'code': p.code, 'name': p.name, 'uom': p.primary_uom,
        'category': p.category, 'material_type': p.material_type,
        'stock_available': round(float(stok_wip.get(p.id, 0) or 0), 4),
    } for p in Product.query.filter(Product.is_active == True,  # noqa: E712
                                    func.lower(Product.material_type) == 'wip').order_by(Product.code).all()]

    spk = [{
        'id': w.id, 'wo_number': w.wo_number, 'status': w.status,
        'quantity': float(w.quantity or 0), 'uom': w.uom,
        'product_code': getattr(w.product, 'code', None) if w.product else None,
        'product_name': getattr(w.product, 'name', None) if w.product else None,
    } for w in WorkOrder.query.filter(WorkOrder.status.in_(['released', 'in_progress']))
        .order_by(WorkOrder.id.desc()).limit(300).all()]

    lokasi = [{
        'id': l.id, 'location_code': l.location_code, 'zone_name': z.name,
        'zone_type': z.zone_type, 'label': f'{z.name} / {l.location_code}',
    } for l, z in db.session.query(WarehouseLocation, WarehouseZone)
        .join(WarehouseZone, WarehouseZone.id == WarehouseLocation.zone_id)
        .filter(WarehouseLocation.is_active == True,  # noqa: E712
                WarehouseZone.is_active == True)  # noqa: E712
        .order_by(WarehouseZone.name, WarehouseLocation.location_code).all()]

    # GUDANG, bukan lokasi rak: yang diminta mengirim barang itu gudangnya.
    gudang = [{'id': z.id, 'code': z.code, 'name': z.name, 'zone_type': z.zone_type}
              for z in WarehouseZone.query.filter(WarehouseZone.is_active == True)  # noqa: E712
              .order_by(WarehouseZone.name).all()]

    return jsonify({'materials': bahan, 'products': setengah_jadi, 'work_orders': spk, 'locations': lokasi,
                    'zones': gudang}), 200


@material_issue_bp.route('/material-issues/bom-lines/<int:work_order_id>', methods=['GET'])
@jwt_required()
@require_permission('materials.view', 'production.view')
def bom_lines_for_wo(work_order_id):
    """Baris BOM satu SPK, siap diisikan ke formulir Permintaan Barang.

    Cara Accurate: tombol "Ambil" MENGISI formulirnya, lalu yang mengisi masih
    bisa mengubah angkanya sebelum disimpan. Yang sudah ada
    (POST .../from-work-order/<id>) langsung membuat dokumennya di server tanpa
    bisa dilihat dulu, dan menolak kalau sudah ada permintaan yang menggantung -
    jadi tidak bisa dipakai untuk mengisi formulir.

    Yang sudah pernah diminta pada SPK ini ikut dikurangi, supaya menekan
    "Ambil" dua kali tidak melipatgandakan permintaannya. Diminta pemilik
    2026-12-10 ("cara inputnya masih ga sama dengan Accurate").
    """
    wo = db.session.get(WorkOrder, work_order_id)
    if not wo:
        return error_response('SPK tidak ditemukan'), 404

    bom = bom_for_work_order(wo)
    if not bom:
        return jsonify({'lines': [], 'message': 'Produk SPK ini belum punya BOM aktif, jadi '
                                                'barisnya diisi sendiri.'}), 200

    # Sudah diminta pada SPK ini (permintaan yang belum dibatalkan).
    diminta = {}
    for mi in MaterialIssue.query.filter(MaterialIssue.work_order_id == work_order_id,
                                         MaterialIssue.status != 'cancelled').all():
        for it in mi.items:
            if it.material_id:
                diminta[it.material_id] = diminta.get(it.material_id, 0.0) + float(
                    it.required_quantity or 0)

    baris = []
    for idx, bi in enumerate(bom.items, 1):
        if not bi.material_id:
            continue
        # Satuan stok, bukan satuan baris BOM - conversion_factor sudah dipakai,
        # jadi labelnya harus ikut yang sama (sama seperti pembuatan dari BOM).
        butuh = (float(bi.quantity or 0) * bom.batches_for(wo.quantity)
                 * float(bi.conversion_factor or 1))
        sisa = butuh - diminta.get(bi.material_id, 0.0)
        tersedia = float(db.session.query(
            func.coalesce(func.sum(Inventory.quantity_available), 0)).filter(
            Inventory.material_id == bi.material_id,
            Inventory.is_active == True).scalar() or 0)  # noqa: E712
        bahan = bi.material
        baris.append({
            'line_number': idx,
            'material_id': bi.material_id,
            'item_code': getattr(bahan, 'code', None),
            'description': getattr(bahan, 'name', '') or '',
            'uom': getattr(bahan, 'primary_uom', None) or bi.uom,
            'bom_quantity': round(butuh, 4),
            'already_requested': round(diminta.get(bi.material_id, 0.0), 4),
            'required_quantity': round(max(sisa, 0.0), 4),
            'stock_available': round(tersedia, 4),
            'kurang': round(max(sisa - tersedia, 0.0), 4),
        })

    return jsonify({
        'wo_number': wo.wo_number, 'wo_quantity': float(wo.quantity or 0), 'uom': wo.uom,
        'product_name': getattr(wo.product, 'name', None) if wo.product else None,
        'bom_name': getattr(bom, 'name', None) or getattr(bom, 'bom_number', None),
        'lines': baris,
    }), 200


@material_issue_bp.route('/material-issues/from-work-order/<int:work_order_id>', methods=['POST'])
@jwt_required()
@require_permission('materials.create')
def create_material_issue_from_wo(work_order_id):
    """Auto-create material issue from work order BOM"""
    try:
        user_id = int(get_jwt_identity())
        
        wo = db.session.get(WorkOrder, work_order_id)
        if not wo:
            return error_response('Work order not found'), 404
        if not _spk_printed(work_order_id):
            return jsonify({'error': _SPK_FIRST, 'message': _SPK_FIRST}), 400
        
        # Get BOM for the product
        bom = bom_for_work_order(wo)
        if not bom:
            return error_response('No active BOM found for this product'), 404
        
        # Check if material issue already exists for this WO
        existing = MaterialIssue.query.filter_by(
            work_order_id=work_order_id,
            status='pending'
        ).first()
        
        if existing:
            return error_response('Material issue already exists for this work order'), 400
        
        # Generate issue number
        issue_number = generate_number('MI', MaterialIssue, 'issue_number')
        
        # Create material issue
        mi = MaterialIssue(
            issue_number=issue_number,
            work_order_id=work_order_id,
            issue_date=get_local_now(),
            requested_by=user_id,
            status='pending',
            priority='normal',
            issue_type='production',
            notes=f'Auto-generated from Work Order {wo.wo_number}'
        )
        db.session.add(mi)
        db.session.flush()
        
        # Add items from BOM
        # NOTE: Do NOT assign warehouse_location_id or batch_number here.
        # This is just a pending request. The actual batch allocation happens
        # at approve time (fifo_reserve_stock) and issue time (fifo_deduct_stock).
        # Hardcoding a single batch here would be the "Single Batch Trap" —
        # if required_qty > batch.quantity, it would fail at issue time.
        insufficient_warnings = []
        for idx, bom_item in enumerate(bom.items, 1):
            # UOM conversion (2026-10-20): bom_item.quantity is in this BOM
            # line's own uom, not necessarily the material's stock-tracking
            # UOM - see BOMItem.conversion_factor. required_qty below must be
            # in stock UOM since it's compared against Inventory.
            required_qty = float(bom_item.quantity) * bom.batches_for(wo.quantity) * float(bom_item.conversion_factor or 1)
            
            # Check total available across ALL batches (read-only, no lock)
            total_available = db.session.query(
                func.coalesce(func.sum(Inventory.quantity_available), 0)
            ).filter(
                Inventory.material_id == bom_item.material_id,
                Inventory.is_active == True
            ).scalar()
            
            item = MaterialIssueItem(
                material_issue_id=mi.id,
                line_number=idx,
                material_id=bom_item.material_id,
                description=bom_item.material.name if bom_item.material else '',
                required_quantity=required_qty,
                # Stock UOM, not bom_item.uom - required_qty above is already
                # converted, so the label must match (2026-10-20).
                uom=bom_item.material.primary_uom if bom_item.material else bom_item.uom,
                status='pending'
            )
            db.session.add(item)
            
            if float(total_available) < required_qty:
                insufficient_warnings.append({
                    'material': bom_item.material.name if bom_item.material else f'ID {bom_item.material_id}',
                    'required': required_qty,
                    'available': float(total_available),
                    'short': round(required_qty - float(total_available), 4)
                })
        
        db.session.commit()
        
        return success_response('Material issue created from BOM', {
            'id': mi.id,
            'issue_number': mi.issue_number,
            'total_items': len(bom.items),
            'insufficient_warnings': insufficient_warnings
        }), 201
        
    except Exception as e:
        db.session.rollback()
        return error_response(str(e)), 500

@material_issue_bp.route('/material-issues/<int:id>/approve', methods=['PUT'])
@jwt_required()
@require_permission('materials.edit')
def approve_material_issue(id):
    """Approve material issue — reserves materials using FIFO with row-level locking."""
    from utils.material_issue_helper import StokKurang, pesan_bahan
    try:
        user_id = int(get_jwt_identity())
        mi = db.session.get(MaterialIssue, id)
        if not mi:
            return error_response('Material issue not found'), 404
        if mi.status != 'pending':
            return error_response(f'Cannot approve issue with status: {mi.status}'), 400

        try:
            reservation_details = pesan_bahan(mi)
        except StokKurang as e:
            db.session.rollback()
            return error_response(str(e)), 400

        mi.status = 'approved'
        mi.approved_by = user_id
        mi.approved_date = get_local_now()
        db.session.commit()

        return success_response('Material issue approved and materials reserved (FIFO)', {
            'reservations': reservation_details
        }), 200

    except Exception as e:
        db.session.rollback()
        return error_response(str(e)), 500


@material_issue_bp.route('/material-issues/<int:id>/issue', methods=['PUT'])
@jwt_required()
@require_permission('materials.edit')
def issue_materials(id):
    """Tidak dipakai lagi - bahan diserahkan lewat Kirim Barang, bukan di sini.

    Sampai 2026-12-10 tombol ini memotong stok langsung dari gudang
    penyimpanan secara FIFO dan sekaligus menjurnalnya sebagai pemakaian. Dua
    hal keliru di situ: gudang tidak pernah benar-benar menyerahkan apa pun
    (barangnya hilang begitu saja dari sistem, Area Produksi berdiri kosong),
    dan bahan yang baru diantar sudah terlanjur dihitung terpakai padahal
    belum tentu habis.

    Alurnya sekarang - sama dengan Accurate: Permintaan Barang (produksi
    minta) -> Kirim Barang lalu Terima Barang (gudang menyerahkan ke Area
    Produksi; stok pindah lokasi, tanpa jurnal) -> Pemakaian Barang (produksi
    mencatat yang benar-benar dipakai; di situlah Dr BDP / Cr Persediaan).

    Endpoint-nya sengaja dipertahankan supaya yang masih menekan tombol lama
    mendapat kalimat yang memberitahu harus ke mana, bukan diam-diam memotong
    stok lagi.
    """
    mi = db.session.get(MaterialIssue, id)
    if not mi:
        return error_response('Material issue not found'), 404
    return error_response(
        f'Permintaan {mi.issue_number} tidak dikeluarkan dari sini lagi. Bahannya '
        'diserahkan gudang lewat Kirim Barang ke Area Produksi, lalu produksi '
        'mencatat Pemakaian Barang atas yang benar-benar dipakai.'), 409


@material_issue_bp.route('/material-issues/retry-insufficient', methods=['POST'])
@jwt_required()
@require_permission('materials.edit')
def retry_insufficient_material_issues():
    """Manual trigger for requeue_insufficient_items() (utils/auto_reserve.py).

    fix_report_3.md (2026-10-02): the retry logic already existed and was
    already wired into the GRN-receipt and approval-workflow paths, but had
    no on-demand API trigger and was missing from the manual warehouse
    stock-in endpoint (separately fixed at POST /warehouse/inventory/add).
    This gives an operator (or anyone scripting against the API) a direct
    way to retry right now, without needing to wait for/trigger one of
    those other events - useful after a stock correction, stock opname, or
    any other stock-increasing action that doesn't already call it.
    """
    try:
        from utils.auto_reserve import requeue_insufficient_items
        result = requeue_insufficient_items()
        return success_response('Retry reservasi selesai', result), 200
    except Exception as e:
        db.session.rollback()
        return error_response(str(e)), 500

@material_issue_bp.route('/material-issues/<int:id>/cancel', methods=['PUT'])
@jwt_required()
@require_permission('materials.edit')
def cancel_material_issue(id):
    """Cancel material issue and release reserved materials using FIFO helper with locking."""
    try:
        from utils.fifo_helper import fifo_release_reservation
        
        mi = db.session.get(MaterialIssue, id)
        if not mi:
            return error_response('Material issue not found'), 404
        
        if mi.status == 'issued':
            return error_response('Cannot cancel fully issued material issue'), 400
        
        # Release reserved materials via FIFO helper (with row locking)
        if mi.status in ['approved', 'partial']:
            for item in mi.items:
                if not item.material_id:
                    continue
                unreserved_qty = float(item.required_quantity) - float(item.issued_quantity or 0)
                if unreserved_qty > 0:
                    fifo_release_reservation(
                        material_id=item.material_id,
                        quantity_to_release=unreserved_qty
                    )
        
        mi.status = 'cancelled'
        
        db.session.commit()
        
        return success_response('Material issue cancelled'), 200
        
    except Exception as e:
        db.session.rollback()
        return error_response(str(e)), 500

# ============= SHORTAGE REPORT (kebutuhan C) =============

@material_issue_bp.route('/material-issues/shortages', methods=['GET'])
@jwt_required()
@require_permission('materials.view')
def get_material_issue_shortages():
    """Shortage report — read-only, DERIVED from MaterialIssueItem, no new table.

    Lists every MaterialIssueItem with pending_quantity > 0 on a MaterialIssue
    that is 'approved' or 'partial', together with the source document
    (Work Order / Sales Order / Production Plan) it belongs to.

    SPK-sourced items (trigger_source='spk', production_batch_id set) are special-cased
    (2026-08-24, SPK_STAGING_BAHAN_BAKU_RENCANA_TEKNIS.md): per the explicit decision,
    staging (MaterialIssueItem.required_quantity) stays FROZEN at whatever it was when
    the SPK first triggered it — never recalculated in the DB, even if the SPK is later
    edited. But the picklist itself must still show the TRUE current gap, so for these
    items only, shortage_quantity is recomputed live against the SPK's CURRENT
    document_data['quantity'] (BOM-exploded) rather than trusted from the stored
    required_quantity/reservation_status. This can surface an item here even if its
    stored reservation_status is still 'full' (fully covered under the OLD qty) - that's
    intentional, it's exactly the case an SPK qty increase needs to surface. Follow-up
    stays manual either way - this recompute is read-only, nothing is written here."""
    try:
        from models.sales import SalesOrder
        from models.production import ProductionPlan
        from models.document_management import Document
        from utils.auto_reserve import _get_bom_requirements

        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)
        material_id = request.args.get('material_id', type=int)

        # --- Normal path: reservation actually fell short (partial/insufficient) ---
        query = db.session.query(MaterialIssueItem).join(
            MaterialIssue, MaterialIssueItem.material_issue_id == MaterialIssue.id
        ).filter(
            MaterialIssue.status.in_(['approved', 'partial']),
            MaterialIssueItem.reservation_status.in_(['partial', 'insufficient'])
        )
        if material_id:
            query = query.filter(MaterialIssueItem.material_id == material_id)
        query = query.order_by(MaterialIssue.created_at.asc())
        normal_items = query.all()

        # --- SPK-sourced items: recompute live against current SPK qty, regardless of
        # stored reservation_status, to also catch "SPK qty went UP after full reservation" ---
        spk_mi_list = MaterialIssue.query.filter(
            MaterialIssue.status.in_(['approved', 'partial']),
            MaterialIssue.trigger_source == 'spk',
            MaterialIssue.production_batch_id.isnot(None),
        ).all()

        spk_shortage_items = []  # list of (item, recomputed_shortage_qty)
        normal_item_ids = {i.id for i in normal_items}
        for mi in spk_mi_list:
            batch = mi.production_batch
            if not batch or not batch.spk_document_id:
                continue
            spk_doc = db.session.get(Document, batch.spk_document_id)
            if not spk_doc or not spk_doc.document_data:
                continue
            current_qty = spk_doc.document_data.get('quantity')
            if current_qty is None or not batch.recipe:
                continue
            current_requirements = {
                m_id: req_qty for m_id, req_qty, _uom, _name in _get_bom_requirements(batch.recipe.product_id, current_qty)
            }
            for item in mi.items:
                current_required = current_requirements.get(item.material_id, 0)
                recomputed_shortage = max(0, float(current_required) - float(item.issued_quantity or 0))
                if recomputed_shortage <= 0:
                    continue
                if material_id and item.material_id != material_id:
                    continue
                spk_shortage_items.append((item, recomputed_shortage))
                # If already in normal_items, we'll override its shortage_quantity below
                # instead of listing it twice.

        results = []
        seen_item_ids = set()

        def _source_document(mi):
            if mi.work_order_id and mi.work_order:
                return {
                    'type': 'work_order',
                    'id': mi.work_order_id,
                    'number': mi.work_order.wo_number,
                    'product_name': mi.work_order.product.name if mi.work_order.product else None,
                }
            if mi.sales_order_id and mi.sales_order:
                return {
                    'type': 'sales_order',
                    'id': mi.sales_order_id,
                    'number': mi.sales_order.order_number,
                    'customer_name': mi.sales_order.customer.company_name if mi.sales_order.customer else None,
                }
            if mi.production_plan_id and mi.production_plan:
                return {
                    'type': 'production_plan',
                    'id': mi.production_plan_id,
                    'number': mi.production_plan.plan_number,
                    'product_name': mi.production_plan.product.name if mi.production_plan.product else None,
                }
            if mi.production_batch_id and mi.production_batch:
                return {
                    'type': 'production_batch',
                    'id': mi.production_batch_id,
                    'number': mi.production_batch.batch_number,
                    'product_name': mi.production_batch.recipe.product.name if mi.production_batch.recipe and mi.production_batch.recipe.product else None,
                }
            return {}

        spk_recomputed_by_item_id = {item.id: shortage for item, shortage in spk_shortage_items}

        for item in normal_items:
            mi = item.material_issue
            shortage_qty = spk_recomputed_by_item_id.get(item.id, float(item.pending_quantity))
            results.append({
                'material_issue_item_id': item.id,
                'material_issue_id': mi.id,
                'issue_number': mi.issue_number,
                'trigger_source': mi.trigger_source,
                'material_id': item.material_id,
                'material_code': item.material.code if item.material else None,
                'material_name': item.material.name if item.material else (item.description or None),
                'required_quantity': float(item.required_quantity),
                'issued_quantity': float(item.issued_quantity or 0),
                'shortage_quantity': shortage_qty,
                'uom': item.uom,
                'reservation_status': item.reservation_status,
                'issue_status': mi.status,
                'priority': mi.priority,
                'source_document': _source_document(mi),
                'created_at': mi.created_at.isoformat() if mi.created_at else None,
            })
            seen_item_ids.add(item.id)

        for item, shortage_qty in spk_shortage_items:
            if item.id in seen_item_ids:
                continue
            mi = item.material_issue
            results.append({
                'material_issue_item_id': item.id,
                'material_issue_id': mi.id,
                'issue_number': mi.issue_number,
                'trigger_source': mi.trigger_source,
                'material_id': item.material_id,
                'material_code': item.material.code if item.material else None,
                'material_name': item.material.name if item.material else (item.description or None),
                'required_quantity': float(item.required_quantity),
                'issued_quantity': float(item.issued_quantity or 0),
                'shortage_quantity': shortage_qty,
                'uom': item.uom,
                'reservation_status': item.reservation_status,
                'issue_status': mi.status,
                'priority': mi.priority,
                'source_document': _source_document(mi),
                'created_at': mi.created_at.isoformat() if mi.created_at else None,
                'spk_qty_increased': True,  # flag: appears here only because SPK qty went up after full reservation
            })
            seen_item_ids.add(item.id)

        results.sort(key=lambda r: r['created_at'] or '')

        total = len(results)
        start = (page - 1) * per_page
        page_results = results[start:start + per_page]

        return jsonify({
            'shortages': page_results,
            'total': total,
            'pages': (total + per_page - 1) // per_page if per_page else 1,
            'current_page': page
        }), 200

    except Exception as e:
        return error_response(str(e)), 500


# ============= RECEIPT CONFIRMATION (kebutuhan A) =============

@material_issue_bp.route('/material-issues/<int:id>/confirm-receipt', methods=['PUT'])
@jwt_required()
@require_permission('materials.edit')
def confirm_material_issue_receipt(id):
    """Production confirms physical receipt of a Material Issue.

    Fills received_quantity (+ optional receive_note on discrepancy) per item.
    Once ALL items on this document have received_quantity filled, the header's
    received_confirmed_by/received_confirmed_at is set — checklist confirmation
    happens ONLY at this receipt point, per design."""
    try:
        user_id = int(get_jwt_identity())
        data = request.get_json() or {}

        mi = db.session.get(MaterialIssue, id)
        if not mi:
            return error_response('Material issue not found'), 404

        items_data = data.get('items', [])
        if not items_data:
            return error_response('items is required'), 400

        confirmed_count = 0
        for item_data in items_data:
            item = db.session.get(MaterialIssueItem, item_data.get('item_id'))
            if not item or item.material_issue_id != id:
                continue

            if 'received_quantity' not in item_data:
                continue

            received_qty = float(item_data['received_quantity'])
            item.received_quantity = received_qty
            if item_data.get('receive_note'):
                item.receive_note = item_data['receive_note']

            confirmed_count += 1

        # Only set header confirmation once EVERY item on this document has a
        # received_quantity recorded (loop-check all items, per design).
        all_items_confirmed = len(mi.items) > 0 and all(
            item.received_quantity is not None for item in mi.items
        )

        if all_items_confirmed:
            mi.received_confirmed_by = user_id
            mi.received_confirmed_at = get_local_now()

        db.session.commit()

        return success_response('Receipt confirmation recorded', {
            'confirmed_items': confirmed_count,
            'all_items_confirmed': all_items_confirmed,
            'received_confirmed_by': mi.received_confirmed_by,
            'received_confirmed_at': mi.received_confirmed_at.isoformat() if mi.received_confirmed_at else None
        }), 200

    except Exception as e:
        db.session.rollback()
        return error_response(str(e)), 500


# ============= WORK ORDER INTEGRATION =============

@material_issue_bp.route('/work-orders/<int:work_order_id>/material-requirements', methods=['GET'])
@jwt_required()
@require_permission('materials.view')
def get_wo_material_requirements(work_order_id):
    """Get material requirements for a work order based on BOM"""
    try:
        wo = db.session.get(WorkOrder, work_order_id)
        if not wo:
            return error_response('Work order not found'), 404
        
        # Get BOM
        bom = bom_for_work_order(wo)
        if not bom:
            return jsonify({'requirements': [], 'message': 'No BOM found'}), 200
        
        requirements = []
        for bom_item in bom.items:
            required_qty = float(bom_item.quantity) * bom.batches_for(wo.quantity) * float(bom_item.conversion_factor or 1)
            
            # Get available stock
            available_stock = db.session.query(func.sum(Inventory.quantity_available)).filter(
                Inventory.material_id == bom_item.material_id,
                Inventory.is_active == True
            ).scalar() or 0
            
            # Get already issued quantity
            issued_qty = db.session.query(func.sum(MaterialIssueItem.issued_quantity)).join(
                MaterialIssue
            ).filter(
                MaterialIssue.work_order_id == work_order_id,
                MaterialIssueItem.material_id == bom_item.material_id,
                MaterialIssue.status.in_(['approved', 'partial', 'issued'])
            ).scalar() or 0
            
            remaining_to_issue = required_qty - float(issued_qty)
            
            requirements.append({
                'material_id': bom_item.material_id,
                'material_code': bom_item.material.code if bom_item.material else None,
                'material_name': bom_item.material.name if bom_item.material else None,
                'required_quantity': required_qty,
                'issued_quantity': float(issued_qty),
                'remaining_quantity': max(0, remaining_to_issue),
                'available_stock': float(available_stock),
                'uom': bom_item.material.primary_uom if bom_item.material else bom_item.uom,
                'is_sufficient': float(available_stock) >= remaining_to_issue
            })
        
        return jsonify({
            'work_order': {
                'id': wo.id,
                'wo_number': wo.wo_number,
                'product_name': wo.product.name if wo.product else None,
                'quantity': float(wo.quantity)
            },
            'requirements': requirements,
            'all_sufficient': all(r['is_sufficient'] for r in requirements)
        }), 200
        
    except Exception as e:
        return error_response(str(e)), 500

@material_issue_bp.route('/work-orders/<int:work_order_id>/reserve-materials', methods=['POST'])
@jwt_required()
@require_permission('materials.create')
def reserve_materials_for_wo(work_order_id):
    """Reserve materials for a work order using FIFO with row-level locking."""
    try:
        from utils.fifo_helper import fifo_reserve_stock, fifo_release_reservation
        
        user_id = int(get_jwt_identity())
        
        wo = db.session.get(WorkOrder, work_order_id)
        if not wo:
            return error_response('Work order not found'), 404
        
        bom = bom_for_work_order(wo)
        if not bom:
            return error_response('No active BOM found'), 404
        
        reserved_items = []
        insufficient_items = []
        already_reserved = []  # track for rollback if any item fails
        
        for bom_item in bom.items:
            required_qty = float(bom_item.quantity) * bom.batches_for(wo.quantity) * float(bom_item.conversion_factor or 1)

            result = fifo_reserve_stock(
                material_id=bom_item.material_id,
                quantity_needed=required_qty
            )
            
            mat_name = bom_item.material.name if bom_item.material else 'Unknown'
            
            if not result['success']:
                insufficient_items.append({
                    'material_name': mat_name,
                    'required': required_qty,
                    'short': required_qty,
                    'error': result['error']
                })
            else:
                reserved_items.append({
                    'material_name': mat_name,
                    'quantity': required_qty,
                    'batches': len(result['reservations'])
                })
                already_reserved.append({
                    'material_id': bom_item.material_id,
                    'quantity': result['reserved']
                })
        
        # If any item is insufficient, rollback ALL reservations made so far
        if insufficient_items:
            for res in already_reserved:
                fifo_release_reservation(
                    material_id=res['material_id'],
                    quantity_to_release=res['quantity']
                )
            db.session.commit()
            return jsonify({
                'success': False,
                'reserved_items': [],
                'insufficient_items': insufficient_items,
                'message': 'Some materials are insufficient. No reservations were made.'
            }), 200
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'reserved_items': reserved_items,
            'insufficient_items': [],
            'message': 'All materials reserved (FIFO)'
        }), 200
        
    except Exception as e:
        db.session.rollback()
        return error_response(str(e)), 500
