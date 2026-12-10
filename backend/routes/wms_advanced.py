"""
WMS Advanced Routes — Warehouse Management System
Full integration with Production, Materials, WIP, and Finished Goods.
"""
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.auth_decorators import require_permission
from models import (
    db, Inventory, InventoryMovement, WarehouseZone, WarehouseLocation,
    Product, Material, WorkOrder, ProductionRecord, Machine,
    BillOfMaterials, BOMItem, WIPStock, WIPStockMovement, PackingList,
    WorkOrderBOMItem
)
from models.wms_advanced import (
    MaterialConsumption, InventoryTransaction, PickList, PickListItem,
    StockTransferOrder, StockTransferItem, CycleCountSchedule
)
from models.warehouse_adjustment import InventoryAdjustment
from models.user_table_preference import UserTablePreference
from utils.inventory_helpers import derive_movement_type_code
from sqlalchemy import func, or_, and_, desc, asc, case
from sqlalchemy.orm import joinedload
from datetime import datetime, date, timedelta
from utils.timezone import get_local_now, get_local_today
import math

wms_advanced_bp = Blueprint('wms_advanced', __name__, url_prefix='/api/wms')


# ============================================================
# HELPER
# ============================================================
_txn_counter = 0

def generate_txn_number(prefix='TXN'):
    global _txn_counter
    _txn_counter += 1
    return f"{prefix}-{get_local_now().strftime('%Y%m%d%H%M%S')}-{_txn_counter:04d}"


def resolve_account_for_transaction(txn):
    """Best-effort GL account resolution for display alongside a stock
    movement row - NOT a stored/actual posted journal link (see plan.md's
    2026-09-21 revision note: reference_number does not reliably correlate
    InventoryTransaction to AccountingEntry across the codebase). Reuses the
    same item -> category -> global fallback already used for real postings
    (utils/finance_helpers.py:resolve_account), so what's shown here matches
    what the system would actually use going forward once postings are made
    for this item."""
    from models.finance import Account, CategoryAccountDefault, GlobalAccountDefault
    from models.product import Product

    slot = 'akun_persediaan_id'
    if (txn.direction == 'out') and (txn.transaction_type or '') in ('stock_out', 'material_issue'):
        slot = 'akun_beban_id'

    account_id = None
    source = 'unresolved'

    # Level 1: item override (product only - materials have no per-item slot)
    if txn.product_id:
        product = db.session.get(Product, txn.product_id)
        if product:
            account_id = getattr(product, slot, None)
            if account_id:
                source = 'item_override'
            category_id = product.category_id if account_id is None else None
        else:
            category_id = None
    else:
        category_id = None

    # Level 2: category default
    if not account_id and category_id:
        cat_default = CategoryAccountDefault.query.filter_by(category_id=category_id).first()
        if cat_default:
            account_id = getattr(cat_default, slot, None)
            if account_id:
                source = 'category_default'

    # Level 3: global default
    if not account_id:
        global_default = GlobalAccountDefault.query.filter_by(transaction_key=slot).first()
        if global_default:
            account_id = global_default.account_id
            source = 'global_default'

    if not account_id:
        return {'code': None, 'name': None, 'source': 'unresolved'}

    account = db.session.get(Account, account_id)
    if not account:
        return {'code': None, 'name': None, 'source': 'unresolved'}

    return {'code': account.account_code, 'name': account.account_name, 'source': source}


def get_running_balances(txn_ids):
    """Saldo berjalan per baris, dihitung ulang saat dibaca (2026-09-27, MB51).

    InventoryTransaction.balance_before/balance_after cuma diisi ~3 dari 17
    pemanggil record_inventory_transaction(), jadi tidak bisa dipercaya untuk
    laporan. Di sini saldonya disusun ulang: jumlah bertanda berjalan (masuk +,
    keluar -) lewat window function di atas SELURUH tabel - harus seluruh
    riwayat supaya angkanya benar, walau yang diambil kembali hanya baris yang
    sedang ditampilkan.

    Saldonya PER GUDANG, bukan gabungan semua gudang (2026-12-01). Kartu stok
    tulis tangan memang per gudang: gudang bahan baku mencatat 3.066,7 lalu
    turun 8 kg jadi 3.058,7, turun 50 kg jadi 3.008,7. Dua percobaan sebelumnya
    salah karena memaksakan satu saldo untuk semua gudang: dihitung penuh,
    pemindahan terbaca sebagai barang hilang; dinolkan, dua pengambilan
    berturut-turut jadi bersaldo sama dan terbaca seolah dirapel jadi satu
    ("yang lihat stoknya bingung", gudang 2026-12-01).

    Gudang yang dipakai: gudang asal untuk baris keluar, gudang tujuan untuk
    baris masuk - jadi satu pemindahan muncul sebagai pengurangan di kartu
    gudang asal dan penambahan di kartu gudang tujuan, persis seperti bukunya.
    Baris tanpa gudang sama sekali (mis. penyesuaian lama) berkumpul di
    kartunya sendiri; itu memang apa adanya, bukan dicampur ke gudang mana pun.
    """
    if not txn_ids:
        return {}
    gudang = case((InventoryTransaction.direction == 'in', InventoryTransaction.to_location_id),
                  else_=InventoryTransaction.from_location_id)
    signed_qty = case((InventoryTransaction.direction == 'in', InventoryTransaction.quantity),
                      else_=-InventoryTransaction.quantity)
    running_balance_subq = db.session.query(
        InventoryTransaction.id,
        func.sum(signed_qty).over(
            partition_by=[InventoryTransaction.product_id, InventoryTransaction.material_id, gudang],
            order_by=[InventoryTransaction.transaction_date, InventoryTransaction.id],
        ).label('running_balance'),
        gudang.label('location_id'),
    ).subquery()

    rows = db.session.query(running_balance_subq.c.id, running_balance_subq.c.running_balance,
                            running_balance_subq.c.location_id).filter(
        running_balance_subq.c.id.in_(txn_ids)
    ).all()
    return {row.id: (float(row.running_balance) if row.running_balance is not None else None,
                     row.location_id) for row in rows}


def _nama_gudang_banyak(location_ids):
    """Nama gudang untuk kolom saldo, satu query untuk seluruh halaman - tanpa
    ini saldo per gudang tidak terbaca milik gudang yang mana, apalagi kalau
    kolom Lokasi sedang disembunyikan."""
    ids = {i for i in location_ids if i}
    if not ids:
        return {}
    from models.warehouse import WarehouseLocation, WarehouseZone
    rows = (db.session.query(WarehouseLocation.id, WarehouseZone.name, WarehouseLocation.location_code)
            .outerjoin(WarehouseZone, WarehouseLocation.zone_id == WarehouseZone.id)
            .filter(WarehouseLocation.id.in_(ids)).all())
    return {i: (nama or kode) for i, nama, kode in rows}


PEMINDAHAN = ('transfer', 'transfer_in', 'transfer_out')


def _kunci_jejak(t):
    """Barang ini mendarat di gudang mana - kunci penelusuran lanjutannya."""
    gudang = t.to_location_id if t.direction == 'in' else t.to_location_id
    if not gudang or not t.batch_number:
        return None
    return (t.product_id, t.material_id, t.batch_number, gudang)


def tempel_jejak(txns, baris):
    """Tempel ringkas "dipakai berapa, sisa berapa" ke tiap baris daftar.

    Jejak lengkapnya ada di rincian baris, tapi harus kelihatan juga dari
    daftarnya - kalau harus diklik satu per satu, yang masih bersisa tidak
    akan pernah ketahuan (permintaan Finance 2026-12-02).

    Dua query untuk seluruh halaman, bukan satu per baris.
    """
    from models.warehouse import Inventory

    kunci = {}
    for t in baris:
        k = _kunci_jejak(t)
        if k:
            kunci.setdefault(k, []).append(t)
    if not kunci:
        for d in txns:
            d['jejak_sisa'] = None
            d['jejak_terpakai'] = None
        return txns

    batch = {k[2] for k in kunci}
    gudang = {k[3] for k in kunci}
    semua = (InventoryTransaction.query
             .filter(InventoryTransaction.batch_number.in_(batch),
                     db.or_(InventoryTransaction.from_location_id.in_(gudang),
                            InventoryTransaction.to_location_id.in_(gudang)))
             .order_by(InventoryTransaction.transaction_date, InventoryTransaction.id).all())

    sisa = {}
    for row in (db.session.query(Inventory.product_id, Inventory.material_id,
                                 Inventory.batch_number, Inventory.location_id,
                                 db.func.sum(Inventory.quantity_on_hand))
                .filter(Inventory.batch_number.in_(batch), Inventory.location_id.in_(gudang),
                        Inventory.is_active.is_(True))
                .group_by(Inventory.product_id, Inventory.material_id,
                          Inventory.batch_number, Inventory.location_id).all()):
        sisa[(row[0], row[1], row[2], row[3])] = float(row[4] or 0)

    keluar_sesudah = {}
    for k, daftar in kunci.items():
        pid, mid, bno, lok = k
        relevan = [x for x in semua
                   if x.product_id == pid and x.material_id == mid and x.batch_number == bno
                   and x.from_location_id == lok]
        for t in daftar:
            keluar_sesudah[t.id] = round(sum(
                float(x.quantity or 0) for x in relevan
                if (x.transaction_date, x.id) > (t.transaction_date, t.id)), 3)

    for d, t in zip(txns, baris):
        k = _kunci_jejak(t)
        d['jejak_terpakai'] = keluar_sesudah.get(t.id) if k else None
        d['jejak_sisa'] = sisa.get(k, 0.0) if k else None
    return txns



def _kunci_pasangan(t):
    """Penanda yang menyatukan dua kaki satu pemindahan.

    Dipakai (reference_type, reference_id), BUKAN reference_number: pada
    pemindahan lewat Pemindahan Barang, kaki keluar membawa nomor pemindahan
    sementara kaki masuk membawa nomor terima barang - nomornya berbeda, yang
    sama cuma dokumen asalnya. Tanpa penanda ini kedua baris berdiri
    sendiri-sendiri di layar dan tidak terbaca sepasang (keluhan 2026-12-02).
    """
    if t.transaction_type not in PEMINDAHAN or not t.reference_id:
        return None
    return f'{t.reference_type or "-"}:{t.reference_id}'


def tempel_saldo(txns, baris, saldo):
    """Saldo + nama gudangnya ke tiap baris hasil."""
    nama = _nama_gudang_banyak([lok for _, lok in saldo.values()])
    for txn_dict, t in zip(txns, baris):
        nilai, lokasi = saldo.get(t.id, (None, None))
        txn_dict['running_balance'] = nilai
        txn_dict['running_balance_location'] = nama.get(lokasi)
        txn_dict['pasangan'] = _kunci_pasangan(t)
    return txns


def enrich_transaction_dict(txn):
    """Attach display-only movement_type_code/label + resolved_account to a
    to_dict() payload, swallowing any resolution error per-row so one bad
    item never 500s the whole list (see plan.md Langkah 1)."""
    data = txn.to_dict()
    if txn.movement_type:
        # Persisted at write time (see utils.inventory_helpers.
        # record_inventory_transaction) - label still derived fresh since
        # only the 3-digit code is stored, not its Indonesian description.
        code = txn.movement_type
        _, label = derive_movement_type_code(txn)
    else:
        # Legacy row predating the movement_type column, or written by a
        # path that doesn't go through record_inventory_transaction() -
        # fall back to deriving both at read time.
        code, label = derive_movement_type_code(txn)
    data['movement_type_code'] = code
    data['movement_type_label'] = label
    try:
        data['resolved_account'] = resolve_account_for_transaction(txn)
    except Exception:
        data['resolved_account'] = {'code': None, 'name': None, 'source': 'unresolved'}
    return data


# ============================================================
# 1. WMS DASHBOARD
# ============================================================
@wms_advanced_bp.route('/dashboard', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def wms_dashboard():
    """WMS Dashboard - aggregated KPIs"""
    try:
        today = get_local_today()

        # Total inventory value
        inv_summary = db.session.query(
            func.count(Inventory.id).label('total_items'),
            func.sum(Inventory.quantity_on_hand).label('total_qty'),
        ).filter(Inventory.is_active == True).first()

        # Zone summary
        zones = db.session.query(
            WarehouseZone.name,
            WarehouseZone.material_type,
            func.count(WarehouseLocation.id).label('location_count'),
            func.sum(WarehouseLocation.capacity).label('total_capacity'),
            func.sum(WarehouseLocation.occupied).label('total_occupied'),
        ).outerjoin(WarehouseLocation, WarehouseZone.id == WarehouseLocation.zone_id)\
         .filter(WarehouseZone.is_active == True)\
         .group_by(WarehouseZone.id).all()

        zone_data = []
        for z in zones:
            cap = float(z.total_capacity or 0)
            occ = float(z.total_occupied or 0)
            zone_data.append({
                'name': z.name,
                'material_type': z.material_type,
                'location_count': z.location_count,
                'total_capacity': cap,
                'total_occupied': occ,
                'utilization': round(occ / cap * 100, 1) if cap > 0 else 0,
            })

        # Low stock alerts
        low_stock = db.session.query(func.count(Inventory.id)).filter(
            Inventory.is_active == True,
            Inventory.quantity_on_hand > 0,
            Inventory.quantity_on_hand <= Inventory.min_stock_level,
            Inventory.min_stock_level > 0
        ).scalar() or 0

        # Pending transfers
        pending_transfers = db.session.query(func.count(StockTransferOrder.id)).filter(
            StockTransferOrder.status.in_(['draft', 'approved'])
        ).scalar() or 0

        # Active pick lists
        active_picks = db.session.query(func.count(PickList.id)).filter(
            PickList.status.in_(['assigned', 'in_progress'])
        ).scalar() or 0

        # Recent transactions (today)
        today_txns = db.session.query(func.count(InventoryTransaction.id)).filter(
            func.date(InventoryTransaction.transaction_date) == today
        ).scalar() or 0

        # Material consumption variance - try WMS table first, fallback to WO BOM
        variance_data = db.session.query(
            func.count(MaterialConsumption.id).label('total'),
            func.sum(case(
                (MaterialConsumption.variance > 0, 1), else_=0
            )).label('over_consumed'),
        ).filter(MaterialConsumption.status.in_(['issued', 'completed'])).first()

        # Fallback: if no WMS consumption data, get from work_order_bom_items then master BOM
        mc_total = variance_data.total if variance_data else 0
        mc_over = int(variance_data.over_consumed or 0) if variance_data else 0
        if mc_total == 0:
            bom_variance = db.session.query(
                func.count(WorkOrderBOMItem.id).label('total'),
                func.sum(case(
                    (WorkOrderBOMItem.quantity_actual > WorkOrderBOMItem.quantity_planned, 1), else_=0
                )).label('over_consumed'),
            ).filter(
                WorkOrderBOMItem.quantity_actual.isnot(None),
                WorkOrderBOMItem.quantity_actual > 0
            ).first()
            mc_total = bom_variance.total if bom_variance else 0
            mc_over = int(bom_variance.over_consumed or 0) if bom_variance else 0

        # Fallback 2: count from master BOM items linked to WOs (via bom_id OR product_id)
        if mc_total == 0:
            mc_total = db.session.query(func.count(BOMItem.id)).join(
                BillOfMaterials, BOMItem.bom_id == BillOfMaterials.id
            ).join(
                WorkOrder, or_(
                    WorkOrder.bom_id == BillOfMaterials.id,
                    and_(WorkOrder.bom_id.is_(None), WorkOrder.product_id == BillOfMaterials.product_id)
                )
            ).scalar() or 0

        # WIP stock summary
        wip_total = db.session.query(
            func.count(WIPStock.id).label('products'),
            func.sum(WIPStock.quantity_carton).label('cartons'),
        ).filter(WIPStock.quantity_carton > 0).first()

        return jsonify({
            'inventory': {
                'total_items': inv_summary.total_items or 0,
                'total_quantity': float(inv_summary.total_qty or 0),
            },
            'zones': zone_data,
            'alerts': {
                'low_stock': low_stock,
                'pending_transfers': pending_transfers,
                'active_picks': active_picks,
            },
            'today': {
                'transactions': today_txns,
            },
            'material_consumption': {
                'total_tracked': mc_total,
                'over_consumed': mc_over,
            },
            'wip': {
                'products': wip_total.products if wip_total else 0,
                'total_cartons': int(wip_total.cartons or 0) if wip_total else 0,
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================================
# 2. STOCK BY WORK ORDER
# ============================================================
@wms_advanced_bp.route('/stock-by-wo', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def stock_by_work_order():
    """Get inventory grouped by Work Order — shows output per WO"""
    try:
        wo_number = request.args.get('wo_number', '')
        status = request.args.get('status', '')
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 20, type=int)

        query = db.session.query(
            WorkOrder.id,
            WorkOrder.wo_number,
            WorkOrder.status,
            Product.name.label('product_name'),
            Product.code.label('product_code'),
            WorkOrder.quantity.label('wo_quantity'),
            func.coalesce(func.sum(Inventory.quantity_on_hand), 0).label('fg_stock'),
            Machine.name.label('machine_name'),
        ).join(Product, WorkOrder.product_id == Product.id)\
         .outerjoin(Machine, WorkOrder.machine_id == Machine.id)\
         .outerjoin(Inventory, and_(
             Inventory.work_order_id == WorkOrder.id,
             Inventory.is_active == True
         ))

        if wo_number:
            query = query.filter(WorkOrder.wo_number.ilike(f'%{wo_number}%'))
        if status:
            query = query.filter(WorkOrder.status == status)

        query = query.group_by(
            WorkOrder.id, WorkOrder.wo_number, WorkOrder.status,
            Product.name, Product.code, WorkOrder.quantity, Machine.name
        ).order_by(desc(WorkOrder.id))

        total = query.count()
        items = query.offset((page - 1) * per_page).limit(per_page).all()

        results = []
        for item in items:
            # Get WIP stock for this product
            wip = WIPStock.query.join(Product).filter(
                Product.code == item.product_code
            ).first()

            # Get material consumption - try WMS table first
            consumption = db.session.query(
                func.count(MaterialConsumption.id).label('materials_count'),
                func.sum(MaterialConsumption.quantity_planned).label('planned'),
                func.sum(MaterialConsumption.quantity_actual).label('actual'),
            ).filter(MaterialConsumption.work_order_id == item.id).first()

            mat_count = consumption.materials_count if consumption else 0
            mat_planned = float(consumption.planned or 0) if consumption else 0
            mat_actual = float(consumption.actual or 0) if consumption else 0

            # Fallback 1: work_order_bom_items
            if mat_count == 0:
                bom_consumption = db.session.query(
                    func.count(WorkOrderBOMItem.id).label('materials_count'),
                    func.sum(WorkOrderBOMItem.quantity_planned).label('planned'),
                    func.sum(WorkOrderBOMItem.quantity_actual).label('actual'),
                ).filter(WorkOrderBOMItem.work_order_id == item.id).first()
                mat_count = bom_consumption.materials_count if bom_consumption else 0
                mat_planned = float(bom_consumption.planned or 0) if bom_consumption else 0
                mat_actual = float(bom_consumption.actual or 0) if bom_consumption else 0

            # Fallback 2: master BOM (bom_items via bom_id or product_id)
            if mat_count == 0:
                wo_obj = db.session.get(WorkOrder, item.id)
                if wo_obj:
                    bom = None
                    if wo_obj.bom_id:
                        bom = db.session.get(BillOfMaterials, wo_obj.bom_id)
                    if not bom and wo_obj.product_id:
                        bom = BillOfMaterials.query.filter_by(
                            product_id=wo_obj.product_id, is_active=True
                        ).first()
                    if bom:
                        wo_qty = float(item.wo_quantity or 0)
                        bom_ppc = float(bom.pack_per_carton) if bom.pack_per_carton else float(wo_obj.pack_per_carton or 1)
                        total_cartons = math.ceil(wo_qty / bom_ppc) if bom_ppc > 0 else 0
                        master_items = BOMItem.query.filter_by(bom_id=bom.id).all()
                        mat_count = len(master_items)
                        mat_planned = sum(float(bi.quantity or 0) * total_cartons for bi in master_items)
                        mat_actual = 0

            results.append({
                'wo_id': item.id,
                'wo_number': item.wo_number,
                'status': item.status,
                'product_name': item.product_name,
                'product_code': item.product_code,
                'wo_quantity': float(item.wo_quantity or 0),
                'fg_stock': float(item.fg_stock or 0),
                'wip_cartons': wip.quantity_carton if wip else 0,
                'wip_pcs': wip.quantity_pcs if wip else 0,
                'machine_name': item.machine_name,
                'materials_count': mat_count,
                'material_planned': mat_planned,
                'material_actual': mat_actual,
            })

        return jsonify({
            'work_orders': results,
            'pagination': {
                'page': page, 'per_page': per_page,
                'total': total, 'pages': math.ceil(total / per_page) if per_page else 0,
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/stock-by-wo/<int:wo_id>', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def stock_by_wo_detail(wo_id):
    """Detailed stock breakdown for a specific Work Order"""
    try:
        wo = db.session.get(WorkOrder, wo_id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404

        # FG inventory linked to this WO
        fg_items = Inventory.query.filter_by(
            work_order_id=wo_id, is_active=True
        ).all()

        # Material consumption from WMS table
        consumptions = MaterialConsumption.query.filter_by(
            work_order_id=wo_id
        ).all()

        # Fallback 1: work_order_bom_items
        consumption_data = [c.to_dict() for c in consumptions]
        if not consumption_data:
            wo_bom_items = WorkOrderBOMItem.query.filter_by(
                work_order_id=wo_id
            ).order_by(WorkOrderBOMItem.line_number).all()
            consumption_data = [{
                'id': bi.id,
                'work_order_id': bi.work_order_id,
                'material_id': bi.material_id,
                'material_code': bi.item_code,
                'material_name': bi.item_name,
                'material_uom': bi.uom,
                'quantity_planned': float(bi.quantity_planned or 0),
                'quantity_actual': float(bi.quantity_actual or 0),
                'variance': float(bi.quantity_variance or 0),
                'variance_percentage': round(
                    ((float(bi.quantity_actual or 0) - float(bi.quantity_planned or 0)) / float(bi.quantity_planned) * 100), 1
                ) if bi.quantity_planned and float(bi.quantity_planned) > 0 else 0,
                'from_batch_number': None,
                'from_location': None,
                'status': 'completed' if bi.quantity_actual and float(bi.quantity_actual) > 0 else 'planned',
                'issued_by': None,
                'issued_at': None,
                'notes': bi.notes,
                'created_at': bi.created_at.isoformat() if bi.created_at else None,
                'source': 'wo_bom_items',
            } for bi in wo_bom_items]

        # Fallback 2: master BOM (bom_items via bom_id or product_id)
        if not consumption_data:
            bom = None
            if wo.bom_id:
                bom = db.session.get(BillOfMaterials, wo.bom_id)
            if not bom and wo.product_id:
                bom = BillOfMaterials.query.filter_by(
                    product_id=wo.product_id, is_active=True
                ).first()

            if bom:
                wo_qty = float(wo.quantity or 0)
                bom_ppc = float(bom.pack_per_carton) if bom.pack_per_carton else float(wo.pack_per_carton or 1)
                total_cartons = math.ceil(wo_qty / bom_ppc) if bom_ppc > 0 else 0

                master_items = BOMItem.query.filter_by(bom_id=bom.id).order_by(BOMItem.line_number).all()
                consumption_data = [{
                    'id': bi.id,
                    'work_order_id': wo_id,
                    'material_id': bi.material_id,
                    'material_code': bi.item_code,
                    'material_name': bi.item_name,
                    'material_uom': bi.uom,
                    'quantity_planned': round(float(bi.quantity or 0) * total_cartons, 2),
                    'quantity_actual': 0,
                    'variance': 0,
                    'variance_percentage': 0,
                    'from_batch_number': None,
                    'from_location': None,
                    'status': 'planned',
                    'issued_by': None,
                    'issued_at': None,
                    'notes': bi.notes,
                    'created_at': bi.created_at.isoformat() if bi.created_at else None,
                    'source': 'master_bom',
                } for bi in master_items]

        # Production records
        records = ProductionRecord.query.filter_by(
            work_order_id=wo_id
        ).order_by(ProductionRecord.production_date.desc()).all()

        # WIP movements for this WO
        wip_movements = WIPStockMovement.query.filter_by(
            reference_type='work_order', reference_id=wo_id
        ).order_by(WIPStockMovement.created_at.desc()).all()

        # Inventory transactions - try WMS table first, fallback to inventory_movements
        txns = InventoryTransaction.query.filter_by(
            work_order_id=wo_id
        ).order_by(InventoryTransaction.transaction_date.desc()).limit(50).all()
        txn_data = [t.to_dict() for t in txns]

        if not txn_data:
            legacy_mvs = InventoryMovement.query.filter_by(
                reference_type='work_order', reference_id=wo_id
            ).order_by(InventoryMovement.created_at.desc()).limit(50).all()
            txn_data = [{
                'id': mv.id,
                'transaction_number': mv.reference_number or f'MV-{mv.id:06d}',
                'transaction_type': mv.movement_type,
                'transaction_date': mv.created_at.isoformat() if mv.created_at else None,
                'item_type': 'product' if mv.product_id else 'material',
                'item_code': '',
                'item_name': (mv.product.name if mv.product else (mv.material.name if mv.material else '')),
                'product_id': mv.product_id,
                'material_id': mv.material_id,
                'quantity': float(mv.quantity or 0),
                'uom': None,
                'direction': 'out' if mv.movement_type in ('stock_out', 'issue') else 'in',
                'from_location': None,
                'to_location': None,
                'batch_number': mv.batch_number,
                'lot_number': mv.lot_number,
                'reference_type': mv.reference_type,
                'reference_id': mv.reference_id,
                'reference_number': mv.reference_number,
                'work_order_id': mv.reference_id if mv.reference_type == 'work_order' else None,
                'wo_number': wo.wo_number,
                'machine_name': None,
                'shift': None,
                'unit_cost': float(mv.unit_cost) if mv.unit_cost else None,
                'total_cost': float(mv.total_cost) if mv.total_cost else None,
                'balance_before': float(mv.quantity_before) if mv.quantity_before is not None else None,
                'balance_after': float(mv.quantity_after) if mv.quantity_after is not None else None,
                'status': 'completed',
                'notes': mv.notes,
                'created_by': mv.created_by_user.full_name if mv.created_by_user else None,
                'created_at': mv.created_at.isoformat() if mv.created_at else None,
                'source': 'inventory_movements',
            } for mv in legacy_mvs]

        product = db.session.get(Product, wo.product_id) if wo.product_id else None

        return jsonify({
            'work_order': {
                'id': wo.id,
                'wo_number': wo.wo_number,
                'status': wo.status,
                'product_name': product.name if product else None,
                'product_code': product.code if product else None,
                'quantity': float(wo.quantity or 0),
                'quantity_produced': float(wo.quantity_produced or 0),
                'quantity_good': float(wo.quantity_good or 0),
                'quantity_scrap': float(wo.quantity_scrap or 0),
                'machine': wo.machine.name if wo.machine_id and wo.machine else None,
            },
            'fg_inventory': [{
                'id': inv.id,
                'location': inv.location.location_code if inv.location else None,
                'quantity': float(inv.quantity_on_hand or 0),
                'batch_number': inv.batch_number,
                'stock_status': inv.stock_status,
                'production_date': inv.production_date.isoformat() if inv.production_date else None,
            } for inv in fg_items],
            'material_consumption': consumption_data,
            'production_records': [{
                'id': r.id,
                'production_date': r.production_date.isoformat() if r.production_date else None,
                'shift': r.shift,
                'quantity_good': float(r.quantity_good or 0),
                'quantity_reject': float(r.quantity_scrap or 0),
                'machine': r.machine.name if r.machine_id and r.machine else None,
            } for r in records],
            'wip_movements': [m.to_dict() for m in wip_movements],
            'transactions': txn_data,
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================================
# 3. MATERIAL CONSUMPTION TRACKING
# ============================================================
@wms_advanced_bp.route('/material-consumption', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_material_consumptions():
    """List material consumptions with filters"""
    try:
        wo_id = request.args.get('work_order_id', type=int)
        material_id = request.args.get('material_id', type=int)
        status = request.args.get('status')
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)

        query = MaterialConsumption.query

        if wo_id:
            query = query.filter_by(work_order_id=wo_id)
        if material_id:
            query = query.filter_by(material_id=material_id)
        if status:
            query = query.filter_by(status=status)

        query = query.order_by(desc(MaterialConsumption.created_at))
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)

        consumptions = [c.to_dict() for c in pagination.items]
        total_count = pagination.total

        # Fallback 1: work_order_bom_items
        if total_count == 0:
            bom_query = db.session.query(
                WorkOrderBOMItem,
                WorkOrder.wo_number
            ).join(WorkOrder, WorkOrderBOMItem.work_order_id == WorkOrder.id)

            if wo_id:
                bom_query = bom_query.filter(WorkOrderBOMItem.work_order_id == wo_id)

            bom_query = bom_query.order_by(desc(WorkOrderBOMItem.created_at))
            total_count = bom_query.count()
            bom_items = bom_query.offset((page - 1) * per_page).limit(per_page).all()

            consumptions = [{
                'id': bi.WorkOrderBOMItem.id,
                'work_order_id': bi.WorkOrderBOMItem.work_order_id,
                'wo_number': bi.wo_number,
                'material_id': bi.WorkOrderBOMItem.material_id,
                'material_code': bi.WorkOrderBOMItem.item_code,
                'material_name': bi.WorkOrderBOMItem.item_name,
                'material_uom': bi.WorkOrderBOMItem.uom,
                'quantity_planned': float(bi.WorkOrderBOMItem.quantity_planned or 0),
                'quantity_actual': float(bi.WorkOrderBOMItem.quantity_actual or 0),
                'variance': float(bi.WorkOrderBOMItem.quantity_variance or 0),
                'variance_percentage': round(
                    ((float(bi.WorkOrderBOMItem.quantity_actual or 0) - float(bi.WorkOrderBOMItem.quantity_planned or 0))
                     / float(bi.WorkOrderBOMItem.quantity_planned) * 100), 1
                ) if bi.WorkOrderBOMItem.quantity_planned and float(bi.WorkOrderBOMItem.quantity_planned) > 0 else 0,
                'from_batch_number': None,
                'from_location': None,
                'status': 'completed' if bi.WorkOrderBOMItem.quantity_actual and float(bi.WorkOrderBOMItem.quantity_actual) > 0 else 'planned',
                'issued_by': None,
                'issued_at': None,
                'notes': bi.WorkOrderBOMItem.notes,
                'created_at': bi.WorkOrderBOMItem.created_at.isoformat() if bi.WorkOrderBOMItem.created_at else None,
                'source': 'wo_bom_items',
            } for bi in bom_items]

        # Fallback 2: master BOM (bom_items via bom_id or product_id)
        if total_count == 0:
            wo_query = WorkOrder.query
            if wo_id:
                wo_query = wo_query.filter_by(id=wo_id)
            wo_query = wo_query.order_by(desc(WorkOrder.id))

            all_items = []
            for w in wo_query.all():
                bom_obj = None
                if w.bom_id:
                    bom_obj = db.session.get(BillOfMaterials, w.bom_id)
                if not bom_obj and w.product_id:
                    bom_obj = BillOfMaterials.query.filter_by(
                        product_id=w.product_id, is_active=True
                    ).first()
                if not bom_obj:
                    continue
                bom_ppc = float(bom_obj.pack_per_carton) if bom_obj.pack_per_carton else float(w.pack_per_carton or 1)
                wo_qty = float(w.quantity or 0)
                total_cartons = math.ceil(wo_qty / bom_ppc) if bom_ppc > 0 else 0

                for bi in bom_obj.items:
                    all_items.append({
                        'id': bi.id,
                        'work_order_id': w.id,
                        'wo_number': w.wo_number,
                        'material_id': bi.material_id,
                        'material_code': bi.item_code,
                        'material_name': bi.item_name,
                        'material_uom': bi.uom,
                        'quantity_planned': round(float(bi.quantity or 0) * total_cartons, 2),
                        'quantity_actual': 0,
                        'variance': 0,
                        'variance_percentage': 0,
                        'from_batch_number': None,
                        'from_location': None,
                        'status': 'planned',
                        'issued_by': None,
                        'issued_at': None,
                        'notes': bi.notes,
                        'created_at': bi.created_at.isoformat() if bi.created_at else None,
                        'source': 'master_bom',
                    })

            total_count = len(all_items)
            start = (page - 1) * per_page
            consumptions = all_items[start:start + per_page]

        return jsonify({
            'consumptions': consumptions,
            'pagination': {
                'page': page, 'per_page': per_page,
                'total': total_count,
                'pages': math.ceil(total_count / per_page) if per_page else 0,
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/material-consumption/generate/<int:wo_id>', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create')
def generate_material_consumption(wo_id):
    """DEPRECATED — replaced by MaterialIssue, see WAREHOUSE_FOLLOW_THE_GOODS_DESIGN.md.
    MaterialConsumption has no FIFO reservation/locking (unlike MaterialIssue +
    fifo_helper.py) and 0 frontend callers for this endpoint as of Bagian 1.
    Left in place for backward compatibility only — do not build new features on it.
    Generate planned material consumption from BOM for a Work Order"""
    try:
        wo = db.session.get(WorkOrder, wo_id)
        if not wo:
            return jsonify({'error': 'Work order not found'}), 404

        # Check if already generated
        existing = MaterialConsumption.query.filter_by(work_order_id=wo_id).count()
        if existing > 0:
            return jsonify({'error': 'Material consumption already generated for this WO', 'count': existing}), 400

        # Get BOM for this product
        bom = BillOfMaterials.query.filter_by(
            product_id=wo.product_id, is_active=True
        ).first()
        if not bom:
            return jsonify({'error': 'No active BOM found for this product'}), 404

        wo_qty = float(wo.quantity or 0)
        bom_ppc = float(bom.pack_per_carton) if bom.pack_per_carton else 1
        total_cartons = math.ceil(wo_qty / bom_ppc) if bom_ppc > 0 else 0

        created = []
        for item in bom.items:
            qty_per_ctn = float(item.quantity) if item.quantity else 0
            qty_planned = qty_per_ctn * total_cartons

            mc = MaterialConsumption(
                work_order_id=wo_id,
                material_id=item.material_id,
                bom_item_id=item.id,
                quantity_planned=qty_planned,
                uom=item.uom if hasattr(item, 'uom') else None,
                status='planned',
            )
            db.session.add(mc)
            created.append(mc)

        db.session.commit()
        return jsonify({
            'message': f'Generated {len(created)} material consumption records',
            'count': len(created),
            'consumptions': [c.to_dict() for c in created]
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/material-consumption/<int:mc_id>/issue', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create')
def issue_material(mc_id):
    """DEPRECATED — replaced by MaterialIssue, see WAREHOUSE_FOLLOW_THE_GOODS_DESIGN.md.
    Directly mutates quantity_actual without touching Inventory.quantity_reserved/
    quantity_available and without row-locking (unlike fifo_deduct_stock). 0
    frontend callers for this endpoint as of Bagian 1. Left in place for backward
    compatibility only — do not build new features on it.
    Issue material - update actual quantity consumed"""
    try:
        mc = db.session.get(MaterialConsumption, mc_id)
        if not mc:
            return jsonify({'error': 'Consumption record not found'}), 404

        data = request.get_json()
        quantity = float(data.get('quantity', 0))
        if quantity <= 0:
            return jsonify({'error': 'Quantity must be > 0'}), 400

        user_id = get_jwt_identity()

        mc.quantity_actual += quantity
        mc.compute_variance()
        mc.issued_by = user_id
        mc.issued_at = get_local_now()
        mc.from_batch_number = data.get('batch_number')
        mc.from_location_id = data.get('location_id')
        mc.notes = data.get('notes')

        if mc.quantity_actual >= mc.quantity_planned:
            mc.status = 'completed'
        else:
            mc.status = 'partial'

        # Record inventory transaction
        txn = InventoryTransaction(
            transaction_number=generate_txn_number('MI'),
            transaction_type='material_issue',
            transaction_date=get_local_now(),
            material_id=mc.material_id,
            quantity=quantity,
            direction='out',
            from_location_id=data.get('location_id'),
            batch_number=data.get('batch_number'),
            reference_type='work_order',
            reference_id=mc.work_order_id,
            reference_number=mc.work_order.wo_number if mc.work_order else None,
            work_order_id=mc.work_order_id,
            status='completed',
            notes=f'Material issue for WO',
            created_by=user_id,
        )
        txn.movement_type, _ = derive_movement_type_code(txn)
        db.session.add(txn)
        db.session.commit()

        return jsonify({
            'message': 'Material issued successfully',
            'consumption': mc.to_dict()
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============================================================
# 4. INVENTORY TRANSACTIONS (Unified Log)
# ============================================================
def _end_of_day_filter_bound(end_date_str):
    """Date-only picker (no time component) sent from the frontend for
    end_date - a plain <= comparison truncates to 00:00:00 that day,
    silently excluding every transaction recorded later the SAME day
    (found via live E2E verification: WO completion events at 06:48-06:53
    were missing from a "this month" search whose end_date was today).
    Shared by GET /transactions and GET /transactions/summary, which
    filter the same InventoryTransaction.transaction_date column."""
    end_dt = datetime.fromisoformat(end_date_str)
    if end_dt.time() == datetime.min.time():
        end_dt = end_dt + timedelta(days=1) - timedelta(microseconds=1)
    return end_dt


@wms_advanced_bp.route('/transactions', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_transactions():
    """Get inventory transactions with full filtering"""
    try:
        txn_type = request.args.get('type')
        movement_type = request.args.get('movement_type')
        wo_id = request.args.get('work_order_id', type=int)
        product_id = request.args.get('product_id', type=int)
        material_id = request.args.get('material_id', type=int)
        location_id = request.args.get('location_id', type=int)
        zone_id = request.args.get('zone_id', type=int)
        reference_type = request.args.get('reference_type')
        batch_number = request.args.get('batch_number')
        direction = request.args.get('direction')
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')
        search = request.args.get('search', '')
        account_code = request.args.get('account_code')
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)

        query = InventoryTransaction.query

        if txn_type:
            # Selection-screen multi-select (MB51-style): comma-separated
            # list of transaction_type values, e.g. 'stock_in,transfer'.
            types = [t.strip() for t in txn_type.split(',') if t.strip()]
            query = query.filter(InventoryTransaction.transaction_type.in_(types)) if len(types) > 1 else query.filter_by(transaction_type=types[0])
        if movement_type:
            # MB51 selection-screen style: comma-separated SAP movement type
            # codes, e.g. 'movement_type=261,601'. Filters on the persisted
            # column only - legacy rows with a NULL movement_type (written
            # before this column existed, or by a path not yet backfilled)
            # won't match here even though enrich_transaction_dict() would
            # still show a derived code for them on read; run the one-off
            # backfill script if old data needs to be included in this filter.
            codes = [c.strip() for c in movement_type.split(',') if c.strip()]
            query = query.filter(InventoryTransaction.movement_type.in_(codes)) if len(codes) > 1 else query.filter_by(movement_type=codes[0])
        if wo_id:
            query = query.filter_by(work_order_id=wo_id)
        if product_id:
            query = query.filter_by(product_id=product_id)
        if material_id:
            query = query.filter_by(material_id=material_id)
        if location_id:
            query = query.filter(or_(
                InventoryTransaction.from_location_id == location_id,
                InventoryTransaction.to_location_id == location_id,
            ))
        if zone_id:
            # Per GUDANG, bukan per lokasi rak. Di Fengsheng satu gudang punya
            # beberapa lokasi, jadi "mutasi Gudang Bahan Baku" dulu cuma bisa
            # dilihat sebagai beberapa pencarian terpisah - yang membacanya harus
            # hafal lokasi mana milik gudang mana (diminta pemilik 2026-12-10).
            from models.warehouse import WarehouseLocation
            lokasi_zona = [l.id for l in WarehouseLocation.query.filter_by(zone_id=zone_id).all()]
            query = query.filter(or_(
                InventoryTransaction.from_location_id.in_(lokasi_zona or [-1]),
                InventoryTransaction.to_location_id.in_(lokasi_zona or [-1]),
            ))
        if reference_type:
            query = query.filter_by(reference_type=reference_type)
        if batch_number:
            query = query.filter(InventoryTransaction.batch_number.ilike(f'%{batch_number}%'))
        if direction:
            query = query.filter_by(direction=direction)
        if start_date:
            query = query.filter(InventoryTransaction.transaction_date >= datetime.fromisoformat(start_date))
        if end_date:
            query = query.filter(InventoryTransaction.transaction_date <= _end_of_day_filter_bound(end_date))
        if search:
            query = query.filter(or_(
                InventoryTransaction.transaction_number.ilike(f'%{search}%'),
                InventoryTransaction.reference_number.ilike(f'%{search}%'),
                InventoryTransaction.batch_number.ilike(f'%{search}%'),
            ))

        # ALV-style sortable columns: click a header to sort by it.
        sort_by = request.args.get('sort_by', 'transaction_date')
        sort_dir = request.args.get('sort_dir', 'desc')
        sortable_columns = {
            'transaction_date': InventoryTransaction.transaction_date,
            'transaction_number': InventoryTransaction.transaction_number,
            'quantity': InventoryTransaction.quantity,
            'total_cost': InventoryTransaction.total_cost,
            'transaction_type': InventoryTransaction.transaction_type,
            'batch_number': InventoryTransaction.batch_number,
            'movement_type': InventoryTransaction.movement_type,
        }
        sort_col = sortable_columns.get(sort_by, InventoryTransaction.transaction_date)
        # Urutan kedua lewat id WAJIB ada. Mutasi manual (kartu stok, opname,
        # pemindahan sehari penuh) semuanya bertanggal tengah malam, jadi
        # puluhan baris punya transaction_date yang persis sama. Tanpa pemecah
        # seri, urutan baris yang sama tanggal diserahkan ke database - sedangkan
        # kolom Saldo Berjalan dihitung get_running_balances() dengan urutan
        # (transaction_date, id). Dua urutan yang berbeda membuat saldo di layar
        # terlihat melompat-lompat dan baris teratas bukan baris terakhir -
        # gudang membaca 2.308,7 sebagai saldo akhir padahal 2.368,7
        # (dilaporkan 2026-12-01).
        arah = asc if sort_dir == 'asc' else desc
        query = query.order_by(arah(sort_col), arah(InventoryTransaction.id))

        if account_code:
            # Akun COA filter (MB51 selection screen): resolved_account isn't
            # a DB column - it's computed per row the same way as GET
            # /transactions/<id> (item override -> category -> global), so
            # this can't be pushed down as SQL. Enrich a bounded batch
            # (capped, not the whole table) then filter/paginate in Python.
            # Acceptable for this app's actual data volume (low hundreds to
            # low thousands of rows); revisit with a real SQL-side resolution
            # if the ledger grows past that.
            candidates = query.limit(5000).all()
            matched = [t for t in candidates if (enrich_transaction_dict(t).get('resolved_account') or {}).get('code') == account_code]
            total = len(matched)
            start = (page - 1) * per_page
            page_items = matched[start:start + per_page]
            pages = max(1, (total + per_page - 1) // per_page)
            balances = get_running_balances([t.id for t in page_items])
            txns = [enrich_transaction_dict(t) for t in page_items]
            tempel_saldo(txns, page_items, balances)
            tempel_jejak(txns, page_items)
            return jsonify({
                'transactions': txns,
                'pagination': {'page': page, 'per_page': per_page, 'total': total, 'pages': pages},
            }), 200

        pagination = query.paginate(page=page, per_page=per_page, error_out=False)

        balances = get_running_balances([t.id for t in pagination.items])
        txns = [enrich_transaction_dict(t) for t in pagination.items]
        tempel_saldo(txns, pagination.items, balances)
        tempel_jejak(txns, pagination.items)

        return jsonify({
            'transactions': txns,
            'pagination': {
                'page': pagination.page, 'per_page': pagination.per_page,
                'total': pagination.total, 'pages': pagination.pages,
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/transactions/<int:txn_id>', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_transaction_detail(txn_id):
    """Get single transaction detail"""
    try:
        txn = db.session.get(InventoryTransaction, txn_id)
        if not txn:
            return jsonify({'error': 'Transaction not found'}), 404

        data = enrich_transaction_dict(txn)
        tempel_saldo([data], [txn], get_running_balances([txn.id]))

        # Enrich with extra detail
        if txn.work_order_id:
            wo = db.session.get(WorkOrder, txn.work_order_id)
            if wo:
                data['wo_number'] = wo.wo_number
                data['wo_status'] = wo.status
                data['wo_quantity'] = float(wo.quantity or 0)

        if txn.product_id:
            product = db.session.get(Product, txn.product_id)
            if product:
                data['product_name'] = product.name
                data['product_code'] = product.code if hasattr(product, 'code') else ''

        if txn.material_id:
            mat = db.session.get(Material, txn.material_id)
            if mat:
                data['material_name'] = mat.name
                data['material_code'] = mat.code

        # Document flow - best-effort resolve of the source document this
        # movement references, using the reference_type/reference_id pair
        # that's been accurate since the InventoryMovement migration (see
        # plan.md). Only the two document types this file already imports
        # models for are resolved by id; everything else falls back to
        # showing the raw reference_number/type as recorded on the row -
        # still useful, just without a clickable/looked-up target.
        document_flow = {
            'reference_type': txn.reference_type,
            'reference_id': txn.reference_id,
            'reference_number': txn.reference_number,
            'resolved': False,
        }
        try:
            if txn.reference_type == 'work_order' and txn.reference_id:
                wo = db.session.get(WorkOrder, txn.reference_id)
                if wo:
                    document_flow.update({'resolved': True, 'label': f'SPK {wo.wo_number}', 'status': wo.status})
            elif txn.reference_type == 'transfer_order' and txn.reference_id:
                sto = db.session.get(StockTransferOrder, txn.reference_id)
                if sto:
                    document_flow.update({'resolved': True, 'label': f'Transfer {sto.transfer_number}', 'status': sto.status})
        except Exception:
            pass
        data['document_flow'] = document_flow
        data['jejak'] = _jejak_barang(txn)

        return jsonify({'transaction': data}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


def _jejak_barang(txn, batas=50):
    """Sesudah mutasi ini, barangnya ke mana.

    Pertanyaan gudang dan Finance 2026-12-02: "pindah dari gudang bahan baku ke
    spunlace itu tidak mungkin habis - harus bisa dilacak dipakai untuk apa".
    Tab Document Flow yang lama hanya menjawab arah sebaliknya (dokumen apa
    yang MENYEBABKAN mutasi ini), bukan apa yang terjadi SESUDAHNYA.

    Ditelusuri per (barang, nomor batch, gudang tempat barangnya mendarat):
    baris mutasi berikutnya di gudang itu, lalu sisa yang masih ada. Kalau
    nomor batchnya kosong, penelusuran per batch tidak bisa dipertanggungjawabkan
    - lebih baik mengaku tidak bisa daripada menampilkan mutasi batch lain.
    """
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    gudang_id = txn.to_location_id if txn.direction == 'in' else (txn.to_location_id or txn.from_location_id)
    if txn.direction == 'out' and not txn.to_location_id:
        # Keluar untuk dipakai/dikirim: barangnya tidak mendarat di gudang lain,
        # jadi yang bisa dilacak cuma dokumen tujuannya (sudah di document_flow).
        gudang_id = None

    hasil = {'batch': txn.batch_number, 'gudang': None, 'gudang_id': gudang_id,
             'jumlah_masuk': float(txn.quantity or 0), 'sesudahnya': [], 'sisa': None,
             'catatan': None}

    if not gudang_id:
        hasil['catatan'] = ('Mutasi ini mengeluarkan barang dari gudang, bukan memindahkannya '
                            'ke gudang lain. Tujuannya ada di Dokumen Sumber.')
        return hasil
    if not txn.batch_number:
        hasil['catatan'] = ('Baris ini tidak punya nomor batch, jadi pemakaiannya tidak bisa '
                            'ditelusuri terpisah dari batch lain di gudang yang sama.')
        return hasil

    lok = db.session.get(WarehouseLocation, gudang_id)
    zona = getattr(lok, 'zone', None) if lok else None
    hasil['gudang'] = (getattr(zona, 'name', None) or (lok.location_code if lok else None))

    berikutnya = (InventoryTransaction.query
                  .filter(InventoryTransaction.id != txn.id,
                          InventoryTransaction.batch_number == txn.batch_number,
                          InventoryTransaction.product_id == txn.product_id,
                          InventoryTransaction.material_id == txn.material_id,
                          db.or_(InventoryTransaction.from_location_id == gudang_id,
                                 InventoryTransaction.to_location_id == gudang_id),
                          db.or_(InventoryTransaction.transaction_date > txn.transaction_date,
                                 db.and_(InventoryTransaction.transaction_date == txn.transaction_date,
                                         InventoryTransaction.id > txn.id)))
                  .order_by(InventoryTransaction.transaction_date, InventoryTransaction.id)
                  .limit(batas).all())

    terpakai = 0.0
    for t in berikutnya:
        keluar = t.from_location_id == gudang_id
        if keluar:
            terpakai += float(t.quantity or 0)
        hasil['sesudahnya'].append({
            'id': t.id, 'nomor': t.transaction_number,
            'tanggal': t.transaction_date.isoformat() if t.transaction_date else None,
            'jenis': t.transaction_type, 'arah': 'keluar' if keluar else 'masuk',
            'jumlah': float(t.quantity or 0), 'uom': t.uom,
            'dokumen': t.reference_number, 'jenis_dokumen': t.reference_type,
            'catatan': t.notes,
        })

    sisa = (db.session.query(db.func.coalesce(db.func.sum(Inventory.quantity_on_hand), 0))
            .filter(Inventory.batch_number == txn.batch_number,
                    Inventory.location_id == gudang_id,
                    Inventory.product_id == txn.product_id,
                    Inventory.material_id == txn.material_id,
                    Inventory.is_active.is_(True)).scalar())
    hasil['sisa'] = round(float(sisa or 0), 3)
    hasil['terpakai'] = round(terpakai, 3)
    if not berikutnya:
        hasil['catatan'] = 'Belum ada mutasi lanjutan - barangnya masih utuh di gudang ini.'
    return hasil


@wms_advanced_bp.route('/transactions', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create')
def create_transaction():
    """Create manual inventory transaction"""
    try:
        data = request.get_json()
        user_id = get_jwt_identity()

        txn = InventoryTransaction(
            transaction_number=generate_txn_number('MAN'),
            transaction_type=data.get('transaction_type', 'adjustment'),
            transaction_date=get_local_now(),
            product_id=data.get('product_id'),
            material_id=data.get('material_id'),
            quantity=data['quantity'],
            uom=data.get('uom'),
            direction=data.get('direction', 'in'),
            from_location_id=data.get('from_location_id'),
            to_location_id=data.get('to_location_id'),
            batch_number=data.get('batch_number'),
            lot_number=data.get('lot_number'),
            reference_type=data.get('reference_type', 'manual'),
            reference_number=data.get('reference_number'),
            work_order_id=data.get('work_order_id'),
            notes=data.get('notes'),
            created_by=user_id,
        )
        txn.movement_type, _ = derive_movement_type_code(txn)
        db.session.add(txn)
        db.session.commit()

        return jsonify({
            'message': 'Transaction created',
            'transaction': txn.to_dict()
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============================================================
# 5. PICK LISTS
# ============================================================
@wms_advanced_bp.route('/pick-lists', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_pick_lists():
    """List all pick lists"""
    try:
        status = request.args.get('status')
        pick_type = request.args.get('type')
        page = request.args.get('page', 1, type=int)
        per_page = min(request.args.get('per_page', 20, type=int), 1000)

        query = PickList.query
        if status:
            query = query.filter_by(status=status)
        if pick_type:
            query = query.filter_by(pick_type=pick_type)

        query = query.order_by(desc(PickList.created_at))
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)

        return jsonify({
            'pick_lists': [p.to_dict() for p in pagination.items],
            'pagination': {
                'page': pagination.page, 'per_page': pagination.per_page,
                'total': pagination.total, 'pages': pagination.pages,
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/pick-lists', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create')
def create_pick_list():
    """Create a new pick list"""
    try:
        data = request.get_json()
        user_id = get_jwt_identity()

        pl = PickList(
            pick_number=generate_txn_number('PL'),
            pick_type=data.get('pick_type', 'material_issue'),
            reference_type=data.get('reference_type'),
            reference_id=data.get('reference_id'),
            reference_number=data.get('reference_number'),
            assigned_to=data.get('assigned_to'),
            priority=data.get('priority', 'normal'),
            pick_date=get_local_now(),
            notes=data.get('notes'),
            created_by=user_id,
        )
        db.session.add(pl)
        db.session.flush()

        # Add items
        items = data.get('items', [])
        for idx, item_data in enumerate(items):
            pli = PickListItem(
                pick_list_id=pl.id,
                product_id=item_data.get('product_id'),
                material_id=item_data.get('material_id'),
                quantity_requested=item_data['quantity'],
                uom=item_data.get('uom'),
                location_id=item_data.get('location_id'),
                batch_number=item_data.get('batch_number'),
                sequence=idx + 1,
            )
            db.session.add(pli)

        pl.total_items = len(items)
        pl.status = 'assigned' if pl.assigned_to else 'draft'
        db.session.commit()

        return jsonify({
            'message': 'Pick list created',
            'pick_list': pl.to_dict(include_items=True)
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/pick-lists/<int:pl_id>', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_pick_list_detail(pl_id):
    """Get pick list detail with items"""
    try:
        pl = db.session.get(PickList, pl_id)
        if not pl:
            return jsonify({'error': 'Pick list not found'}), 404
        return jsonify(pl.to_dict(include_items=True)), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/pick-lists/<int:pl_id>/pick-item/<int:item_id>', methods=['PUT'])
@jwt_required()
@require_permission('warehouse.edit')
def pick_item(pl_id, item_id):
    """Mark a pick list item as picked"""
    try:
        pli = PickListItem.query.filter_by(id=item_id, pick_list_id=pl_id).first()
        if not pli:
            return jsonify({'error': 'Pick list item not found'}), 404

        data = request.get_json()
        user_id = get_jwt_identity()

        pli.quantity_picked = data.get('quantity_picked', pli.quantity_requested)
        pli.picked_by = user_id
        pli.picked_at = get_local_now()
        pli.status = 'picked' if float(pli.quantity_picked) >= float(pli.quantity_requested) else 'short'
        pli.notes = data.get('notes')

        # Update pick list progress
        pl = db.session.get(PickList, pl_id)
        if pl:
            picked = PickListItem.query.filter(
                PickListItem.pick_list_id == pl_id,
                PickListItem.status.in_(['picked', 'short'])
            ).count()
            pl.picked_items = picked
            if pl.status == 'assigned':
                pl.status = 'in_progress'
                pl.started_at = get_local_now()
            if picked >= pl.total_items:
                pl.status = 'completed'
                pl.completed_at = get_local_now()

        db.session.commit()
        return jsonify({'message': 'Item picked', 'item': pli.to_dict()}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============================================================
# 6. STOCK TRANSFERS
# ============================================================
@wms_advanced_bp.route('/transfers', methods=['GET'])
@jwt_required()
@require_permission('warehouse.transfer')
def get_transfers():
    """List stock transfer orders"""
    try:
        status = request.args.get('status')
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 20, type=int)

        query = StockTransferOrder.query
        if status:
            query = query.filter_by(status=status)
        query = query.order_by(desc(StockTransferOrder.created_at))
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)

        return jsonify({
            'transfers': [t.to_dict() for t in pagination.items],
            'pagination': {
                'page': pagination.page, 'per_page': pagination.per_page,
                'total': pagination.total, 'pages': pagination.pages,
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/transfers', methods=['POST'])
@jwt_required()
@require_permission('warehouse.transfer')
def create_transfer():
    """Create stock transfer order"""
    try:
        data = request.get_json()
        user_id = get_jwt_identity()

        # Fase 7 audit fix (fix_report_2.md, 2026-10-01): no validation
        # existed for a self-transfer (source == destination location) or
        # for negative item quantities - both silently got accepted. Found
        # while triaging test_warehouse_transfer_validation.
        from_location_id = data.get('from_location_id')
        to_location_id = data.get('to_location_id')
        if from_location_id and to_location_id and from_location_id == to_location_id:
            return jsonify({'error': 'from_location_id dan to_location_id tidak boleh sama (self-transfer)'}), 400

        for item_data in data.get('items', []):
            qty = item_data.get('quantity')
            if qty is not None and float(qty) < 0:
                return jsonify({'error': 'quantity item transfer tidak boleh negatif'}), 400

        sto = StockTransferOrder(
            transfer_number=generate_txn_number('STO'),
            from_zone_id=data['from_zone_id'],
            to_zone_id=data['to_zone_id'],
            from_location_id=from_location_id,
            to_location_id=to_location_id,
            reason=data.get('reason', 'relocation'),
            priority=data.get('priority', 'normal'),
            requested_by=user_id,
            notes=data.get('notes'),
        )
        db.session.add(sto)
        db.session.flush()

        items = data.get('items', [])
        for item_data in items:
            sti = StockTransferItem(
                transfer_order_id=sto.id,
                product_id=item_data.get('product_id'),
                material_id=item_data.get('material_id'),
                quantity=item_data['quantity'],
                uom=item_data.get('uom'),
                batch_number=item_data.get('batch_number'),
            )
            db.session.add(sti)

        sto.total_items = len(items)
        db.session.commit()

        return jsonify({
            'message': 'Transfer order created',
            'transfer': sto.to_dict(include_items=True)
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# NOTE (Bagian 2 part 1, 2026-08-19; corrected 2026-08-19 after frontend
# wiring audit): approve_transfer() below is NOT dead code — it was
# mislabeled as such when submit_transfer_for_approval() was added. In
# reality frontend/src/pages/WMS/TransferOrderPage.tsx's handleApprove()
# still calls THIS endpoint exclusively; the newer
# POST /transfers/<id>/submit-approval (which routes through the generic
# ApprovalWorkflow system, see routes/approval_workflow.py) is not yet
# wired to any UI. Keep this endpoint working as-is until the frontend is
# switched over to submit-approval — see WAREHOUSE_FRONTEND_WIRING_AUDIT.md
# item 3 for the migration plan. Do not remove this route.
@wms_advanced_bp.route('/transfers/<int:sto_id>/approve', methods=['POST'])
@jwt_required()
@require_permission('warehouse.transfer')
def approve_transfer(sto_id):
    """Approve a stock transfer order"""
    try:
        sto = db.session.get(StockTransferOrder, sto_id)
        if not sto:
            return jsonify({'error': 'Transfer not found'}), 404
        if sto.status != 'draft':
            return jsonify({'error': f'Cannot approve transfer with status: {sto.status}'}), 400

        user_id = get_jwt_identity()
        sto.status = 'approved'
        sto.approved_by = user_id
        sto.approved_at = get_local_now()
        db.session.commit()

        return jsonify({'message': 'Transfer approved', 'transfer': sto.to_dict()}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/transfers/<int:sto_id>/submit-approval', methods=['POST'])
@jwt_required()
@require_permission('warehouse.transfer')
def submit_transfer_for_approval(sto_id):
    """Submit a stock transfer order for approval via the generic ApprovalWorkflow
    system. Pattern mirrors routes/purchasing.py submit_for_approval()."""
    try:
        user_id = get_jwt_identity()

        sto = db.session.get(StockTransferOrder, sto_id)
        if not sto:
            return jsonify({'error': 'Transfer not found'}), 404
        if sto.status != 'draft':
            return jsonify({'error': f'Cannot submit transfer with status: {sto.status}'}), 400

        from models.approval_workflow import ApprovalWorkflow, ApprovalHistory

        workflow = ApprovalWorkflow(
            transaction_type='stock_transfer',
            transaction_id=sto.id,
            transaction_number=sto.transfer_number,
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
            notes=f'Transfer stok {sto.transfer_number} diajukan untuk ditinjau'
        )
        db.session.add(history)

        sto.status = 'pending_approval'
        db.session.commit()

        try:
            from utils.notify_events import notify_pending_async
            notify_pending_async(workflow.id)
        except Exception:
            pass

        return jsonify({'message': 'Transfer submitted for approval', 'workflow_id': workflow.id}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/transfers/<int:sto_id>/execute', methods=['POST'])
@jwt_required()
@require_permission('warehouse.transfer')
def execute_transfer(sto_id):
    """Execute an approved stock transfer"""
    try:
        sto = db.session.get(StockTransferOrder, sto_id)
        if not sto:
            return jsonify({'error': 'Transfer not found'}), 404
        if sto.status != 'approved':
            return jsonify({'error': 'Transfer must be approved first'}), 400

        user_id = get_jwt_identity()

        for item in sto.items.all():
            item.quantity_transferred = item.quantity
            item.status = 'transferred'
            qty = float(item.quantity)

            # --- Update Inventory.quantity_on_hand (source: kurangi, tujuan: tambah/buat) ---
            # Row-level lock (with_for_update) untuk hindari race condition,
            # pola sama seperti utils/fifo_helper.py.
            #
            # batch_number filter hanya diterapkan kalau item transfer benar-benar
            # menyebutkan batch tertentu. Sebelumnya filter ini selalu jalan
            # (Inventory.batch_number == None saat item tidak isi batch), padahal
            # baris Inventory sumber yang sesungguhnya nyaris selalu punya
            # batch_number terisi (dari GRN/produksi) - jadi source_inv selalu
            # None secara diam-diam, stok sumber tidak pernah berkurang, sementara
            # baris tujuan tetap dibuat dengan qty penuh: transfer "menciptakan"
            # stok dari udara alih-alih memindahkannya.
            source_query = Inventory.query.filter(
                Inventory.location_id == sto.from_location_id,
            )
            if item.batch_number:
                source_query = source_query.filter(Inventory.batch_number == item.batch_number)
            if item.product_id:
                source_query = source_query.filter(Inventory.product_id == item.product_id)
            else:
                source_query = source_query.filter(Inventory.material_id == item.material_id)
            source_inv = source_query.with_for_update().first()

            source_row_missing = source_inv is None
            if source_inv:
                source_inv.quantity_on_hand = float(source_inv.quantity_on_hand or 0) - qty
                source_inv.quantity_available = float(source_inv.quantity_on_hand) - float(source_inv.quantity_reserved or 0)
            # else: no source Inventory row found — nothing to deduct (data
            # inconsistency should not silently pass, but we don't hard-fail
            # the transfer here since the transaction log itself is still
            # valid; flagged in txn.notes below - see source_row_missing -
            # 2026-09-28: this comment used to say "logged via txn.notes
            # below" but nothing actually did that, so the exact same
            # phantom-stock symptom the batch-mismatch fix above closed
            # could still happen here silently, just from a different root
            # cause (no source row at all vs. a batch-number mismatch).
            # Now genuinely logged so scripts/reconcile_stock_accuracy.py
            # can find every occurrence directly instead of needing a full
            # ledger reconstruction.

            # Carry the real source batch forward when the transfer item itself
            # didn't specify one - same reasoning as the source-lookup fix above.
            effective_batch = item.batch_number or (source_inv.batch_number if source_inv else None)
            dest_query = Inventory.query.filter(
                Inventory.location_id == sto.to_location_id,
                Inventory.batch_number == effective_batch,
            )
            if item.product_id:
                dest_query = dest_query.filter(Inventory.product_id == item.product_id)
            else:
                dest_query = dest_query.filter(Inventory.material_id == item.material_id)
            dest_inv = dest_query.with_for_update().first()

            if dest_inv:
                dest_inv.quantity_on_hand = float(dest_inv.quantity_on_hand or 0) + qty
                dest_inv.quantity_available = float(dest_inv.quantity_on_hand) - float(dest_inv.quantity_reserved or 0)
            else:
                # Inherit stock_status from source when transferring an existing batch
                # (preserves quarantine/reject across locations); only resolve a fresh
                # initial status via erp_approval in the edge case where there's no
                # source inventory to inherit from.
                if source_inv:
                    dest_status = source_inv.stock_status
                else:
                    from utils.inventory_helpers import resolve_initial_stock_status
                    dest_status = resolve_initial_stock_status(
                        'available',
                        product=db.session.get(Product, item.product_id) if item.product_id else None,
                        material=db.session.get(Material, item.material_id) if item.material_id else None,
                    )
                dest_inv = Inventory(
                    product_id=item.product_id,
                    material_id=item.material_id,
                    location_id=sto.to_location_id,
                    quantity_on_hand=qty,
                    quantity_reserved=0,
                    quantity_available=qty,
                    batch_number=effective_batch,
                    lot_number=source_inv.lot_number if source_inv else None,
                    production_date=source_inv.production_date if source_inv else None,
                    expiry_date=source_inv.expiry_date if source_inv else None,
                    stock_status=dest_status,
                    is_active=True,
                    created_by=user_id,
                )
                db.session.add(dest_inv)

            # Record transaction
            txn = InventoryTransaction(
                transaction_number=generate_txn_number('TRF'),
                transaction_type='transfer',
                transaction_date=get_local_now(),
                product_id=item.product_id,
                material_id=item.material_id,
                quantity=float(item.quantity),
                direction='out',
                from_location_id=sto.from_location_id,
                to_location_id=sto.to_location_id,
                batch_number=item.batch_number,
                reference_type='transfer_order',
                reference_id=sto.id,
                reference_number=sto.transfer_number,
                status='completed',
                notes=(
                    f'Transfer: {sto.reason}'
                    + (' [PERINGATAN: tidak ada baris Inventory sumber ditemukan - stok tujuan dibuat TANPA pengurangan stok sumber, kemungkinan phantom stock]' if source_row_missing else '')
                ),
                created_by=user_id,
            )
            txn.movement_type, _ = derive_movement_type_code(txn)
            db.session.add(txn)

        sto.status = 'completed'
        sto.transferred_by = user_id
        sto.transferred_at = get_local_now()
        db.session.commit()

        return jsonify({'message': 'Transfer executed', 'transfer': sto.to_dict()}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============================================================
# 7. CYCLE COUNT
# ============================================================
@wms_advanced_bp.route('/cycle-counts', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_cycle_counts():
    """List cycle count schedules"""
    try:
        status = request.args.get('status')
        query = CycleCountSchedule.query
        if status:
            query = query.filter_by(status=status)
        query = query.order_by(CycleCountSchedule.next_count_date.asc())
        schedules = query.all()
        return jsonify({
            'schedules': [s.to_dict() for s in schedules]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/cycle-counts', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create')
def create_cycle_count():
    """Create a cycle count schedule"""
    try:
        data = request.get_json()
        user_id = get_jwt_identity()

        cc = CycleCountSchedule(
            schedule_number=generate_txn_number('CC'),
            zone_id=data.get('zone_id'),
            location_id=data.get('location_id'),
            abc_category=data.get('abc_category'),
            frequency=data.get('frequency', 'monthly'),
            next_count_date=datetime.fromisoformat(data['next_count_date']).date() if data.get('next_count_date') else get_local_today(),
            assigned_to=data.get('assigned_to'),
            notes=data.get('notes'),
            created_by=user_id,
        )
        db.session.add(cc)
        db.session.commit()

        return jsonify({
            'message': 'Cycle count schedule created',
            'schedule': cc.to_dict()
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============================================================
# 8. REPORTS
# ============================================================
@wms_advanced_bp.route('/reports/material-variance', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def material_variance_report():
    """Material variance report - planned vs actual consumption"""
    try:
        wo_id = request.args.get('work_order_id', type=int)
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')

        query = db.session.query(
            MaterialConsumption.material_id,
            Material.code.label('material_code'),
            Material.name.label('material_name'),
            func.sum(MaterialConsumption.quantity_planned).label('total_planned'),
            func.sum(MaterialConsumption.quantity_actual).label('total_actual'),
            func.sum(MaterialConsumption.variance).label('total_variance'),
            func.count(MaterialConsumption.id).label('wo_count'),
        ).join(Material, MaterialConsumption.material_id == Material.id)

        if wo_id:
            query = query.filter(MaterialConsumption.work_order_id == wo_id)
        if start_date:
            query = query.filter(MaterialConsumption.created_at >= datetime.fromisoformat(start_date))
        if end_date:
            query = query.filter(MaterialConsumption.created_at <= datetime.fromisoformat(end_date))

        query = query.group_by(
            MaterialConsumption.material_id, Material.code, Material.name
        ).order_by(desc(func.abs(func.sum(MaterialConsumption.variance))))

        results = query.all()

        return jsonify({
            'report': [{
                'material_id': r.material_id,
                'material_code': r.material_code,
                'material_name': r.material_name,
                'total_planned': float(r.total_planned or 0),
                'total_actual': float(r.total_actual or 0),
                'total_variance': float(r.total_variance or 0),
                'variance_pct': round(float(r.total_variance or 0) / float(r.total_planned) * 100, 2) if float(r.total_planned or 0) > 0 else 0,
                'wo_count': r.wo_count,
            } for r in results],
            'total_records': len(results),
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/reports/stock-movement-summary', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def stock_movement_summary():
    """Stock movement summary report"""
    try:
        days = request.args.get('days', 30, type=int)
        start = get_local_today() - timedelta(days=days)

        summary = db.session.query(
            InventoryTransaction.transaction_type,
            InventoryTransaction.direction,
            func.count(InventoryTransaction.id).label('count'),
            func.sum(InventoryTransaction.quantity).label('total_qty'),
            func.sum(InventoryTransaction.total_cost).label('total_cost'),
        ).filter(
            InventoryTransaction.transaction_date >= start
        ).group_by(
            InventoryTransaction.transaction_type,
            InventoryTransaction.direction
        ).all()

        return jsonify({
            'period_days': days,
            'start_date': start.isoformat(),
            'summary': [{
                'type': s.transaction_type,
                'direction': s.direction,
                'count': s.count,
                'total_quantity': float(s.total_qty or 0),
                'total_cost': float(s.total_cost or 0) if s.total_cost else 0,
            } for s in summary],
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/reports/batch-traceability/<batch_number>', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def batch_traceability(batch_number):
    """Trace a batch number across all transactions"""
    try:
        # Inventory records
        inv_items = Inventory.query.filter_by(batch_number=batch_number, is_active=True).all()

        # Transactions
        txns = InventoryTransaction.query.filter_by(batch_number=batch_number)\
            .order_by(InventoryTransaction.transaction_date.asc(), InventoryTransaction.id.asc()).all()

        # Material consumption
        consumptions = MaterialConsumption.query.filter_by(from_batch_number=batch_number).all()

        # WIP movements
        wip_mvs = WIPStockMovement.query.filter_by(reference_number=batch_number).all()

        return jsonify({
            'batch_number': batch_number,
            'inventory': [{
                'id': inv.id,
                'item_type': 'product' if inv.product_id else 'material',
                'item_name': inv.product.name if inv.product else (inv.material.name if inv.material else ''),
                'location': inv.location.location_code if inv.location else None,
                'quantity': float(inv.quantity_on_hand or 0),
                'stock_status': inv.stock_status,
            } for inv in inv_items],
            'transactions': [t.to_dict() for t in txns],
            'material_consumptions': [c.to_dict() for c in consumptions],
            'wip_movements': [m.to_dict() for m in wip_mvs],
            'total_records': len(inv_items) + len(txns) + len(consumptions) + len(wip_mvs),
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================================
# 8. INVENTORY ADJUSTMENT — Bagian 2 part 2 (2026-08-19)
# Accurate Online pattern: system_quantity auto from Inventory, physical_quantity
# user-entered, akun_penyesuaian_id mandatory and must differ from the item's
# inventory account. Approval routed through the generic ApprovalWorkflow
# system (same as stock_transfer/stock_opname in Bagian 2 part 1) since this
# is the one warehouse document that auto-creates a GL journal entry.
# ============================================================

def _resolve_adjustment_inventory(data):
    """Resolve the Inventory row an adjustment targets, from either an
    explicit inventory_id or a (product_id|material_id, location_id) pair."""
    inventory_id = data.get('inventory_id')
    if inventory_id:
        inv = db.session.get(Inventory, inventory_id)
        if not inv:
            raise ValueError(f'Inventory {inventory_id} not found')
        return inv

    location_id = data.get('location_id')
    product_id = data.get('product_id')
    material_id = data.get('material_id')
    if not location_id or not (product_id or material_id):
        raise ValueError('inventory_id, or (product_id|material_id + location_id), is required')

    query = Inventory.query.filter_by(location_id=location_id)
    query = query.filter_by(product_id=product_id) if product_id else query.filter_by(material_id=material_id)
    inv = query.first()
    if not inv:
        raise ValueError('No matching Inventory row found for the given item/location')
    return inv


@wms_advanced_bp.route('/adjustments', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_adjustments():
    """List inventory adjustments"""
    try:
        status = request.args.get('status')
        query = InventoryAdjustment.query
        if status:
            query = query.filter_by(status=status)
        query = query.order_by(InventoryAdjustment.created_at.desc())
        adjustments = query.limit(1000).all()
        return jsonify({'adjustments': [a.to_dict() for a in adjustments]}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/adjustments/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_adjustment_detail(id):
    """Get a single inventory adjustment"""
    adj = db.session.get(InventoryAdjustment, id)
    if not adj:
        return jsonify({'error': 'Adjustment not found'}), 404
    return jsonify({'adjustment': adj.to_dict()}), 200


@wms_advanced_bp.route('/adjustments', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create')
def create_adjustment():
    """Create a draft inventory adjustment. system_quantity is always taken
    from Inventory.quantity_on_hand at creation time - not user-editable.

    Quantity mode (is_value_adjustment=False, default): body must include
    physical_quantity; adjustment_quantity = physical - system, and this is
    what gets applied to Inventory on approval.

    Value mode (is_value_adjustment=True): quantity is untouched on approval;
    body must include total_cost_impact directly (a pure cost/value revaluation,
    e.g. a landed-cost correction), physical_quantity mirrors system_quantity.
    """
    try:
        from utils import generate_number
        user_id = get_jwt_identity()
        data = request.get_json()

        inv = _resolve_adjustment_inventory(data)
        is_value_adjustment = bool(data.get('is_value_adjustment', False))
        reason = data.get('reason')
        if not reason:
            return jsonify({'error': 'reason is required'}), 400

        system_quantity = inv.quantity_on_hand

        if is_value_adjustment:
            total_cost_impact = data.get('total_cost_impact')
            if total_cost_impact is None:
                return jsonify({'error': 'total_cost_impact is required when is_value_adjustment=true'}), 400
            physical_quantity = system_quantity
            adjustment_quantity = 0
            unit_cost = data.get('unit_cost')
            adjustment_type = 'positive' if float(total_cost_impact) > 0 else 'negative'
        else:
            physical_quantity = data.get('physical_quantity')
            if physical_quantity is None:
                return jsonify({'error': 'physical_quantity is required'}), 400
            adjustment_quantity = float(physical_quantity) - float(system_quantity)
            unit_cost = data.get('unit_cost')
            total_cost_impact = (adjustment_quantity * float(unit_cost)) if unit_cost is not None else None
            adjustment_type = 'positive' if adjustment_quantity > 0 else ('negative' if adjustment_quantity < 0 else 'recount')

        adjustment_number = generate_number('ADJ', InventoryAdjustment, 'adjustment_number')

        adj = InventoryAdjustment(
            adjustment_number=adjustment_number,
            product_id=inv.product_id,
            material_id=inv.material_id,
            inventory_id=inv.id,
            location_id=inv.location_id,
            adjustment_type=adjustment_type,
            reason=reason,
            is_value_adjustment=is_value_adjustment,
            system_quantity=system_quantity,
            physical_quantity=physical_quantity,
            adjustment_quantity=adjustment_quantity,
            akun_penyesuaian_id=data.get('akun_penyesuaian_id'),
            batch_number=inv.batch_number,
            lot_number=inv.lot_number,
            serial_number=inv.serial_number,
            unit_cost=unit_cost,
            total_cost_impact=total_cost_impact,
            status='pending',
            requested_by=user_id,
            notes=data.get('notes'),
            reference_document=data.get('reference_document'),
        )
        db.session.add(adj)
        db.session.commit()

        return jsonify({'message': 'Adjustment created', 'adjustment': adj.to_dict()}), 201
    except ValueError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/adjustments/<int:id>/submit-approval', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create')
def submit_adjustment_for_approval(id):
    """Submit an inventory adjustment for approval via the generic
    ApprovalWorkflow system. Resolves and validates akun_penyesuaian_id
    up front (must differ from the item's inventory account, Accurate's
    rule) and builds the PendingJournalEntry that gets auto-posted when
    the workflow is approved (see routes/approval_workflow.py approve_workflow()).
    """
    try:
        from utils.finance_helpers import resolve_account
        from models.finance import InventoryAccountSettings, Account
        from models.approval_workflow import ApprovalWorkflow, ApprovalHistory, PendingJournalEntry

        user_id = get_jwt_identity()
        adj = db.session.get(InventoryAdjustment, id)
        if not adj:
            return jsonify({'error': 'Adjustment not found'}), 404
        if adj.status != 'pending':
            return jsonify({'error': f'Cannot submit adjustment with status: {adj.status}'}), 400

        # Resolve akun_penyesuaian_id: per-row override first, else the
        # global InventoryAccountSettings singleton.
        akun_penyesuaian_id = adj.akun_penyesuaian_id
        if not akun_penyesuaian_id:
            settings = InventoryAccountSettings.query.first()
            akun_penyesuaian_id = settings.akun_penyesuaian_id if settings else None
        if not akun_penyesuaian_id:
            return jsonify({'error': (
                'Akun Penyesuaian Stok belum diatur - isi dulu di Pengaturan > '
                'Preferensi Akun > Inventory, atau isi akun_penyesuaian_id manual '
                'saat membuat adjustment ini.'
            )}), 400

        # Resolve the item's inventory account (same slot used elsewhere for
        # GL posting, e.g. purchasing/material issue).
        try:
            akun_persediaan_id = resolve_account('akun_persediaan_id', product_id=adj.product_id,
                                                material_id=getattr(adj, 'material_id', None))
        except ValueError as e:
            return jsonify({'error': str(e)}), 400

        # Accurate's rule: adjustment account must differ from the inventory
        # account itself, or the "adjustment" is a no-op journal-wise.
        if akun_penyesuaian_id == akun_persediaan_id:
            return jsonify({'error': (
                'Akun Penyesuaian Stok tidak boleh sama dengan akun Persediaan '
                'barang ini - pilih akun lain untuk Akun Penyesuaian.'
            )}), 400

        amount = None
        if adj.total_cost_impact is not None:
            amount = abs(float(adj.total_cost_impact))
        elif adj.unit_cost is not None:
            amount = abs(float(adj.adjustment_quantity) * float(adj.unit_cost))
        if not amount:
            return jsonify({'error': (
                'unit_cost atau total_cost_impact wajib diisi pada adjustment ini '
                'agar jurnal bisa dibuat.'
            )}), 400

        adj.akun_penyesuaian_id = akun_penyesuaian_id

        is_gain = (float(adj.total_cost_impact) if adj.total_cost_impact is not None
                   else float(adj.adjustment_quantity)) > 0

        persediaan_acc = db.session.get(Account, akun_persediaan_id)
        penyesuaian_acc = db.session.get(Account, akun_penyesuaian_id)

        if is_gain:
            lines = [
                {'account_id': akun_persediaan_id, 'debit': amount, 'credit': 0,
                 'description': f'Penyesuaian stok (naik) - {adj.adjustment_number}'},
                {'account_id': akun_penyesuaian_id, 'debit': 0, 'credit': amount,
                 'description': f'Penyesuaian stok (naik) - {adj.adjustment_number}'},
            ]
        else:
            lines = [
                {'account_id': akun_penyesuaian_id, 'debit': amount, 'credit': 0,
                 'description': f'Penyesuaian stok (turun) - {adj.adjustment_number}'},
                {'account_id': akun_persediaan_id, 'debit': 0, 'credit': amount,
                 'description': f'Penyesuaian stok (turun) - {adj.adjustment_number}'},
            ]

        workflow = ApprovalWorkflow(
            transaction_type='inventory_adjustment',
            transaction_id=adj.id,
            transaction_number=adj.adjustment_number,
            status='pending_review',
            current_step='review',
            submitted_by=user_id,
            submitted_at=get_local_now()
        )
        db.session.add(workflow)
        db.session.flush()

        pending_journal = PendingJournalEntry(
            workflow_id=workflow.id,
            entry_date=get_local_today(),
            description=f'Penyesuaian Stok {adj.adjustment_number} ({persediaan_acc.account_name if persediaan_acc else ""} vs {penyesuaian_acc.account_name if penyesuaian_acc else ""})',
            reference=adj.adjustment_number,
            lines=lines,
            total_debit=amount,
            total_credit=amount,
            created_by=user_id,
        )
        db.session.add(pending_journal)

        history = ApprovalHistory(
            workflow_id=workflow.id,
            action='submit',
            action_by=user_id,
            old_status='pending',
            new_status='pending_review',
            notes=f'Penyesuaian stok {adj.adjustment_number} diajukan untuk ditinjau'
        )
        db.session.add(history)

        adj.status = 'pending_approval'
        db.session.commit()

        try:
            from utils.notify_events import notify_pending_async
            notify_pending_async(workflow.id)
        except Exception:
            pass

        return jsonify({'message': 'Adjustment submitted for approval', 'workflow_id': workflow.id}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============================================================
# TRANSACTIONS SUMMARY (aggregate strip for the existing Transaksi Stok page)
# ============================================================
@wms_advanced_bp.route('/transactions/summary', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_transactions_summary():
    """Aggregate quantity in/out per transaction_type, for the same filters
    accepted by GET /transactions (minus pagination), to drive a summary
    strip above that page's detail table."""
    try:
        txn_type = request.args.get('type')
        product_id = request.args.get('product_id', type=int)
        material_id = request.args.get('material_id', type=int)
        location_id = request.args.get('location_id', type=int)
        zone_id = request.args.get('zone_id', type=int)
        reference_type = request.args.get('reference_type')
        batch_number = request.args.get('batch_number')
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')

        query = db.session.query(
            InventoryTransaction.transaction_type,
            InventoryTransaction.direction,
            InventoryTransaction.uom,
            func.sum(InventoryTransaction.quantity).label('total_qty'),
            func.sum(InventoryTransaction.total_cost).label('total_amount'),
            func.count(InventoryTransaction.id).label('count'),
            func.count(InventoryTransaction.total_cost).label('count_bernilai'),
        )

        if txn_type:
            types = [t.strip() for t in txn_type.split(',') if t.strip()]
            query = query.filter(InventoryTransaction.transaction_type.in_(types)) if len(types) > 1 else query.filter(InventoryTransaction.transaction_type == types[0])
        if product_id:
            query = query.filter(InventoryTransaction.product_id == product_id)
        if material_id:
            query = query.filter(InventoryTransaction.material_id == material_id)
        if location_id:
            query = query.filter(or_(
                InventoryTransaction.from_location_id == location_id,
                InventoryTransaction.to_location_id == location_id,
            ))
        if zone_id:
            # Per GUDANG, bukan per lokasi rak. Di Fengsheng satu gudang punya
            # beberapa lokasi, jadi "mutasi Gudang Bahan Baku" dulu cuma bisa
            # dilihat sebagai beberapa pencarian terpisah - yang membacanya harus
            # hafal lokasi mana milik gudang mana (diminta pemilik 2026-12-10).
            from models.warehouse import WarehouseLocation
            lokasi_zona = [l.id for l in WarehouseLocation.query.filter_by(zone_id=zone_id).all()]
            query = query.filter(or_(
                InventoryTransaction.from_location_id.in_(lokasi_zona or [-1]),
                InventoryTransaction.to_location_id.in_(lokasi_zona or [-1]),
            ))
        if reference_type:
            query = query.filter(InventoryTransaction.reference_type == reference_type)
        if batch_number:
            query = query.filter(InventoryTransaction.batch_number.ilike(f'%{batch_number}%'))
        if start_date:
            query = query.filter(InventoryTransaction.transaction_date >= datetime.fromisoformat(start_date))
        if end_date:
            query = query.filter(InventoryTransaction.transaction_date <= _end_of_day_filter_bound(end_date))

        rows = query.group_by(
            InventoryTransaction.transaction_type, InventoryTransaction.direction,
            InventoryTransaction.uom,
        ).all()

        total_in = sum(float(r.total_qty or 0) for r in rows if r.direction == 'in')
        total_out = sum(float(r.total_qty or 0) for r in rows if r.direction == 'out')
        total_amount_in = sum(float(r.total_amount or 0) for r in rows if r.direction == 'in')
        total_amount_out = sum(float(r.total_amount or 0) for r in rows if r.direction == 'out')

        # Jumlah per SATUAN, bukan satu angka gabungan: kilogram, pcs, dan liter
        # tidak bisa dijumlahkan jadi satu bilangan yang berarti (2026-12-02).
        per_satuan = {}
        for r in rows:
            u = r.uom or '-'
            s_ = per_satuan.setdefault(u, {'uom': u, 'masuk': 0.0, 'keluar': 0.0})
            s_['masuk' if r.direction == 'in' else 'keluar'] += float(r.total_qty or 0)
        qty_per_satuan = sorted(
            ({**v, 'net': round(v['masuk'] - v['keluar'], 3)} for v in per_satuan.values()),
            key=lambda v: -(abs(v['masuk']) + abs(v['keluar'])))

        # Nilai hanya terisi pada mutasi yang membawa harga dari dokumennya
        # (keputusan Finance 2026-12-02: pemindahan dan pemakaian memang tidak
        # punya nilai transaksi, dibiarkan kosong). Jumlah barisnya ikut
        # dikirim supaya di layar jelas totalnya mewakili berapa baris.
        baris_total = sum(r.count for r in rows)
        baris_bernilai = sum(r.count_bernilai for r in rows)

        return jsonify({
            'total_in': total_in,
            'total_out': total_out,
            'net': total_in - total_out,
            'qty_per_satuan': qty_per_satuan,
            'baris_total': baris_total,
            'baris_bernilai': baris_bernilai,
            'total_amount_in': total_amount_in,
            'total_amount_out': total_amount_out,
            'net_amount': total_amount_in - total_amount_out,
            # ALV-style subtotal row (sum across ALL matched rows regardless
            # of direction) - Qty/Nilai footer at the bottom of the grid.
            'grand_total_qty': total_in + total_out,
            'grand_total_amount': total_amount_in + total_amount_out,
            'by_type': [
                {
                    'transaction_type': r.transaction_type,
                    'direction': r.direction,
                    'uom': r.uom,
                    'quantity': float(r.total_qty or 0),
                    'amount': float(r.total_amount or 0),
                    'count': r.count,
                }
                for r in rows
            ],
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================================
# TABLE COLUMN PREFERENCES (Field Catalog persistence, per user)
# ============================================================
@wms_advanced_bp.route('/table-preferences/<string:view_key>', methods=['GET'])
@jwt_required()
def get_table_preference(view_key):
    """Fetch this user's saved column selection/order for a given table
    view (e.g. 'wms_transactions'). 404 means the user never saved one -
    the frontend falls back to its own default column set."""
    try:
        user_id = get_jwt_identity()
        pref = UserTablePreference.query.filter_by(user_id=user_id, view_key=view_key).first()
        if not pref:
            return jsonify({'error': 'Not found'}), 404
        return jsonify(pref.to_dict()), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@wms_advanced_bp.route('/table-preferences/<string:view_key>', methods=['PUT'])
@jwt_required()
def set_table_preference(view_key):
    """Save/replace this user's column selection/order for a table view."""
    try:
        user_id = get_jwt_identity()
        data = request.get_json() or {}
        visible_columns = data.get('visible_columns')
        if not isinstance(visible_columns, list):
            return jsonify({'error': 'visible_columns wajib berupa array'}), 400

        pref = UserTablePreference.query.filter_by(user_id=user_id, view_key=view_key).first()
        if not pref:
            pref = UserTablePreference(user_id=user_id, view_key=view_key, visible_columns=visible_columns)
            db.session.add(pref)
        else:
            pref.visible_columns = visible_columns
        db.session.commit()
        return jsonify(pref.to_dict()), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500
