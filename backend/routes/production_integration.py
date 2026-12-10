"""
Production Integration Module
Handles automatic integrations between Production and other modules:
1. Warehouse Auto-Deduction
2. Purchasing Auto-Requisition
3. Quality Gate Integration
4. Shipping Auto-Creation
5. Finance Cost Tracking
"""

from flask import Blueprint, request, jsonify, abort
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.auth_decorators import require_permission
from models import db
from models.production import WorkOrder, ShiftProduction, Machine
from models.warehouse import Inventory
from utils.inventory_helpers import record_inventory_transaction
from models.product import Product, Material
from models.work_order_bom import WorkOrderBOMItem
from datetime import datetime
from sqlalchemy import func
import json
from utils.timezone import get_local_now, get_local_today

production_integration_bp = Blueprint('production_integration', __name__)


# ============= 1. WAREHOUSE AUTO-DEDUCTION =============

# Jalur lama "potong bahan otomatis saat produksi mulai". DITUTUP 2026-12-10.
#
# Yang dikerjakannya: mengambil SELURUH kebutuhan BOM dan memotongnya dari
# `Inventory.query.filter_by(material_id=...).first()` - baris stok mana pun
# yang kebetulan ketemu pertama, gudang mana saja, tanpa gudang menyerahkan apa
# pun dan tanpa jurnal. Lebih longgar dari blok serupa di start_work_order yang
# sudah dicabut sehari sebelumnya; yang ini terlewat karena dipanggil dari
# tempat lain (PUT .../status dan tombol auto-deduct tersendiri).
#
# Kata pemiliknya: "Proses WO/SPK itu harus ngambil stok yang ada di area
# produksi bukan di gudangnya Lisa."
AUTO_DEDUCT_DITUTUP = (
    'Produksi tidak lagi memotong stok gudang sendiri saat SPK dimulai. '
    'Bahannya diminta lewat Permintaan Barang, diserahkan gudang lewat Kirim '
    'Barang ke Area Produksi, lalu produksi mencatat Pemakaian Barang atas yang '
    'benar-benar dipakai - di situlah stok berkurang dan jurnalnya terbentuk.')


def auto_deduct_materials(work_order_id, user_id=None):
    """Tidak memotong apa pun lagi - lihat AUTO_DEDUCT_DITUTUP di atas."""
    return False, AUTO_DEDUCT_DITUTUP, []


def _auto_deduct_materials_lama(work_order_id, user_id=None):
    """Isi jalur lama, disimpan sebagai rujukan. Tidak dipanggil dari mana pun."""
    try:
        from utils.opname_lock import check_opname_lock
        
        wo = db.session.get(WorkOrder, work_order_id)
        if not wo:
            return False, "Work order not found", []
        
        if not wo.bom_id:
            return False, "Work order has no BOM attached", []
        
        # Get BOM items for this WO
        bom_items = WorkOrderBOMItem.query.filter_by(work_order_id=work_order_id).all()
        
        if not bom_items:
            return False, "No BOM items found for this work order", []
        
        # Check opname lock for all BOM materials before deducting
        for bom_item in bom_items:
            lock = check_opname_lock(
                material_id=bom_item.material_id,
                product_id=bom_item.product_id
            )
            if lock['locked']:
                return False, lock['message'], []
        
        transactions = []
        insufficient_materials = []
        
        for bom_item in bom_items:
            # Use quantity_planned instead of quantity_required
            required_qty = float(bom_item.quantity_planned) if bom_item.quantity_planned else 0
            
            # Check if material or product
            if bom_item.material_id:
                # Find inventory for this material
                inventory = Inventory.query.filter_by(
                    material_id=bom_item.material_id
                ).first()
                
                if not inventory or float(inventory.quantity_on_hand) < required_qty:
                    mat_name = bom_item.item_name if bom_item.item_name else (bom_item.material.name if bom_item.material else 'Unknown')
                    insufficient_materials.append({
                        'type': 'material',
                        'id': bom_item.material_id,
                        'name': mat_name,
                        'required': required_qty,
                        'available': float(inventory.quantity_on_hand) if inventory else 0
                    })
                    continue
                
                # Create inventory movement (deduction)
                movement = record_inventory_transaction(
                    transaction_type='production_issue',
                    direction='out',
                    quantity=required_qty,
                    material_id=bom_item.material_id,
                    from_location_id=inventory.location_id,
                    reference_type='work_order',
                    reference_id=work_order_id,
                    notes=f'Auto-deduction for WO {wo.wo_number}',
                    created_by=user_id,
                )

                # Update inventory quantity
                inventory.quantity_on_hand = float(inventory.quantity_on_hand) - required_qty
                inventory.quantity_available = float(inventory.quantity_available) - required_qty
                inventory.updated_at = get_local_now()

                mat_name = bom_item.item_name if bom_item.item_name else (bom_item.material.name if bom_item.material else 'Unknown')
                transactions.append({
                    'type': 'material',
                    'id': bom_item.material_id,
                    'name': mat_name,
                    'quantity': required_qty,
                    'movement_id': None  # Will be set after commit
                })
            
            elif bom_item.product_id:
                # Find inventory for this product
                inventory = Inventory.query.filter_by(
                    product_id=bom_item.product_id
                ).first()
                
                if not inventory or float(inventory.quantity_on_hand) < required_qty:
                    prod_name = bom_item.item_name if bom_item.item_name else (bom_item.product.name if bom_item.product else 'Unknown')
                    insufficient_materials.append({
                        'type': 'product',
                        'id': bom_item.product_id,
                        'name': prod_name,
                        'required': required_qty,
                        'available': float(inventory.quantity_on_hand) if inventory else 0
                    })
                    continue
                
                # Create inventory movement (deduction)
                movement = record_inventory_transaction(
                    transaction_type='production_issue',
                    direction='out',
                    quantity=required_qty,
                    product_id=bom_item.product_id,
                    from_location_id=inventory.location_id,
                    reference_type='work_order',
                    reference_id=work_order_id,
                    notes=f'Auto-deduction for WO {wo.wo_number}',
                    created_by=user_id,
                )

                # Update inventory quantity
                inventory.quantity_on_hand = float(inventory.quantity_on_hand) - required_qty
                inventory.quantity_available = float(inventory.quantity_available) - required_qty
                inventory.updated_at = get_local_now()

                prod_name = bom_item.item_name if bom_item.item_name else (bom_item.product.name if bom_item.product else 'Unknown')
                transactions.append({
                    'type': 'product',
                    'id': bom_item.product_id,
                    'name': prod_name,
                    'quantity': required_qty,
                    'movement_id': None
                })
        
        if insufficient_materials:
            return False, f"Insufficient materials: {len(insufficient_materials)} items", insufficient_materials
        
        # Commit all transactions
        db.session.commit()
        
        return True, f"Successfully deducted {len(transactions)} materials", transactions
        
    except Exception as e:
        db.session.rollback()
        import traceback
        traceback.print_exc()
        return False, f"Error: {str(e)}", []


def auto_receive_finished_goods(work_order_id, quantity_produced, user_id=None):
    """
    Automatically receive finished goods to warehouse when production completes
    Uses pure SQL to avoid ORM foreign key validation issues
    Returns: (success: bool, message: str, inventory_id: int)

    Each WO completion gets its OWN batch row (keyed by work_order_id, with
    batch_number=wo_number and production_date set) instead of accumulating
    into an arbitrary pre-existing row for the product - so batches from
    different WOs/dates stay distinguishable for QC (see routes/qc_batch_status.py).
    Idempotent: re-running for the same work_order_id updates that WO's own
    row rather than creating a duplicate.
    """
    from sqlalchemy import text
    from utils.opname_lock import check_opname_lock
    from utils.inventory_helpers import resolve_initial_stock_status
    from models.product import Product

    try:
        # Get WO info using raw SQL (including scheduled_start_date for proper dating)
        result = db.session.execute(text("""
            SELECT id, wo_number, product_id, scheduled_start_date, actual_end_date
            FROM work_orders WHERE id = :wo_id
        """), {'wo_id': work_order_id})
        wo_row = result.fetchone()

        if not wo_row:
            return False, "Work order not found", None

        wo_id, wo_number, product_id, wo_start_date, wo_end_date = wo_row

        # Check opname lock for the finished goods product
        if product_id:
            lock = check_opname_lock(product_id=product_id)
            if lock['locked']:
                return False, lock['message'], None

        # Use WO end date if available, otherwise start date, otherwise today
        movement_date = wo_end_date or wo_start_date or get_local_now().date()
        if hasattr(movement_date, 'date'):
            movement_date = movement_date.date()
        if hasattr(movement_date, 'isoformat'):
            movement_date = movement_date.isoformat()

        if not product_id:
            return False, "Work order has no product", None

        product = db.session.get(Product, product_id)
        initial_status = resolve_initial_stock_status('released', product=product)

        # Idempotency: this WO's own batch row, if auto-receive already ran for it
        result = db.session.execute(text("""
            SELECT id, location_id, quantity_on_hand, quantity_available
            FROM inventory WHERE work_order_id = :work_order_id AND product_id = :product_id LIMIT 1
        """), {'work_order_id': work_order_id, 'product_id': product_id})
        inv_row = result.fetchone()

        if inv_row:
            inventory_id = inv_row[0]
            location_id = inv_row[1]
            current_on_hand = float(inv_row[2] or 0)
            current_available = float(inv_row[3] or 0)
        else:
            # Finished goods land in Area Produksi first (2026-09-11 warehouse
            # restructure) - NOT directly in the finished-goods warehouse.
            # They only move to Gudang Barang Jadi once Tutup SPK/Tutup Batch
            # actually closes the batch (see the transfer step in
            # routes/production.py's batch-close endpoint). This reflects the
            # real physical flow: goods fresh off the line sit in the
            # production area, not yet formally received into the warehouse.
            result = db.session.execute(text("""
                SELECT wl.id FROM warehouse_locations wl
                JOIN warehouse_zones wz ON wl.zone_id = wz.id
                WHERE wz.code = 'PROD-AREA' AND wl.is_active = true LIMIT 1
            """))
            loc_row = result.fetchone()

            if not loc_row:
                # Fallback if the Area Produksi zone/location isn't set up
                # for some reason - never block production completion over
                # a warehouse-config gap.
                result = db.session.execute(text("""
                    SELECT id FROM warehouse_locations WHERE is_active = true LIMIT 1
                """))
                loc_row = result.fetchone()

            if not loc_row:
                return False, "No warehouse location available", None

            location_id = loc_row[0]

            # Create a NEW inventory row for THIS WO's batch (own production_date +
            # batch_number, not merged into another batch of the same product)
            db.session.execute(text("""
                INSERT INTO inventory
                (product_id, location_id, quantity_on_hand, quantity_available,
                 quantity_reserved, min_stock_level, max_stock_level, batch_number,
                 production_date, is_active, stock_status, work_order_id, created_at, updated_at)
                VALUES (:product_id, :location_id, 0, 0, 0, 0, 0, :batch_number,
                        :production_date, true, :stock_status,
                        :work_order_id, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """), {
                'product_id': product_id,
                'location_id': location_id,
                'batch_number': wo_number,
                'production_date': movement_date,
                'stock_status': initial_status,
                'work_order_id': work_order_id
            })

            # Get the new inventory ID (this WO's row, just inserted)
            result = db.session.execute(text("""
                SELECT id FROM inventory WHERE work_order_id = :work_order_id AND product_id = :product_id
                ORDER BY id DESC LIMIT 1
            """), {'work_order_id': work_order_id, 'product_id': product_id})
            inv_row = result.fetchone()
            inventory_id = inv_row[0]
            current_on_hand = 0
            current_available = 0
        
        # 2026-09-21: this used to be a raw-SQL INSERT INTO inventory_movements
        # (the retired table - see the comment at the top of this function,
        # "pure SQL to avoid ORM foreign key validation issues", which only
        # ever applied to the Inventory row itself, not the movement log).
        # That meant FG receipt from a completed Work Order - the single
        # most important stock-in event in the whole app - never made it
        # into the unified InventoryTransaction ledger at all: invisible on
        # the Transaksi Stok page, no movement_type_code, no cost. Switched
        # to the same record_inventory_transaction() helper every other
        # module uses; it only touches InventoryTransaction, not Inventory,
        # so it doesn't run into whatever FK issue prompted raw SQL here
        # (already imported at module level).

        # Cost basis: real material cost already issued to this WO (summed
        # from MaterialIssueItem, filled in at start_work_order as of
        # 2026-09-21) rather than a per-unit guess - this IS the value being
        # transformed from raw material into finished goods for this batch.
        material_cost_total = db.session.execute(text("""
            SELECT COALESCE(SUM(mii.total_cost), 0)
            FROM material_issue_items mii
            JOIN material_issues mi ON mii.material_issue_id = mi.id
            WHERE mi.work_order_id = :work_order_id
        """), {'work_order_id': work_order_id}).scalar()
        material_cost_total = float(material_cost_total or 0)

        # fix_report_3.md Fase 19 (2026-10-02): fg_unit_cost used to be
        # material-only - the FG Inventory's own cost basis (read later by
        # _get_inventory_unit_cost() for COGS at shipping, via this same
        # InventoryTransaction's unit_cost) never reflected the labor+
        # overhead actually spent making it, only raw material. Folded in
        # here, at the source, rather than patched onto the Inventory row
        # afterward - _get_inventory_unit_cost() reads InventoryTransaction.
        # unit_cost, not Inventory.unit_cost, so a later UPDATE on the
        # Inventory row's own column would have been silently ignored by
        # every COGS calculation that reads it back.
        from models.wip_job_costing import WIPBatch
        wip_batch = WIPBatch.query.filter_by(work_order_id=work_order_id).first()
        conversion_cost = float((wip_batch.labor_cost or 0) + (wip_batch.overhead_cost or 0)) if wip_batch else 0.0
        total_manufacturing_cost = material_cost_total + conversion_cost
        fg_unit_cost = (total_manufacturing_cost / quantity_produced) if quantity_produced else 0

        fg_movement = record_inventory_transaction(
            transaction_type='production_receipt',
            direction='in',
            quantity=quantity_produced,
            product_id=product_id,
            to_location_id=location_id,
            reference_type='work_order',
            reference_id=work_order_id,
            reference_number=wo_number,
            work_order_id=work_order_id,
            unit_cost=fg_unit_cost or None,
            total_cost=total_manufacturing_cost or None,
            notes=f'Auto-receipt from WO {wo_number}',
            created_by=user_id,
        )
        db.session.flush()
        
        # Update inventory quantity using raw SQL
        new_on_hand = current_on_hand + quantity_produced
        new_available = current_available + quantity_produced
        
        db.session.execute(text("""
            UPDATE inventory
            SET quantity_on_hand = :qty_on_hand,
                quantity_available = :qty_available,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :inventory_id
        """), {
            'qty_on_hand': new_on_hand,
            'qty_available': new_available,
            'inventory_id': inventory_id
        })

        # Transfer Area Produksi -> Gudang Barang Jadi (2026-09-11 warehouse
        # restructure). complete_work_order() only calls this function once
        # Tutup SPK's own prerequisites (all batches closed, packing list
        # done) are already satisfied, so by this point the goods are ready
        # to formally enter the warehouse - this is the "Tutup SPK moves
        # goods to the warehouse" step. Idempotent: only transfers if the row
        # is still sitting in Area Produksi; a re-run after it already moved
        # is a no-op (never double-transfers or mis-locates a row that was
        # since moved further, e.g. by a real WMS stock transfer).
        cur_loc = db.session.execute(text("""
            SELECT wl.id, wz.code FROM inventory i
            JOIN warehouse_locations wl ON i.location_id = wl.id
            JOIN warehouse_zones wz ON wl.zone_id = wz.id
            WHERE i.id = :inventory_id
        """), {'inventory_id': inventory_id}).fetchone()

        if cur_loc and cur_loc[1] == 'PROD-AREA':
            fg_loc = db.session.execute(text("""
                SELECT wl.id FROM warehouse_locations wl
                JOIN warehouse_zones wz ON wl.zone_id = wz.id
                WHERE wz.code = 'WH-FG' AND wl.is_active = true LIMIT 1
            """)).fetchone()
            if fg_loc:
                prod_area_loc_id = cur_loc[0]
                fg_loc_id = fg_loc[0]
                transfer_unit_cost = (material_cost_total / new_on_hand) if new_on_hand else 0
                record_inventory_transaction(
                    transaction_type='transfer',
                    direction='out',
                    quantity=new_on_hand,
                    product_id=product_id,
                    from_location_id=prod_area_loc_id,
                    to_location_id=fg_loc_id,
                    reference_type='work_order',
                    reference_id=work_order_id,
                    reference_number=wo_number,
                    work_order_id=work_order_id,
                    unit_cost=transfer_unit_cost or None,
                    total_cost=material_cost_total or None,
                    notes=f'Tutup SPK {wo_number} - transfer ke Gudang Barang Jadi',
                    created_by=user_id,
                )
                db.session.execute(text("""
                    UPDATE inventory SET location_id = :fg_loc_id, updated_at = CURRENT_TIMESTAMP
                    WHERE id = :inventory_id
                """), {'fg_loc_id': fg_loc_id, 'inventory_id': inventory_id})

        # 2026-09-21: transformation journal - "inline" production (per
        # 2026-09-21 decision: most products go straight raw-material ->
        # finished-goods with no separate WIP holding account, so this posts
        # ONE journal per WO completion instead of building out a full
        # multi-stage WIP ledger) - Dr Persediaan Barang Jadi / Cr Persediaan
        # Bahan Baku, valued at the real material cost already issued to
        # this WO. Materials have no item-level account override
        # (resolve_account only supports that via product_id), so every
        # material in the BOM resolves to the same category/global
        # akun_persediaan_id regardless of which specific material it is -
        # one credit line for the total is equivalent to summing per-material
        # lines that would all hit the same account anyway.
        if material_cost_total > 0:
            try:
                from utils.finance_helpers import resolve_account
                from models.approval_workflow import PendingJournalEntry
                from utils.finance_helpers import post_pending_journal

                fg_account_id = resolve_account('akun_persediaan_id', product_id=product_id, category_id=None)
                rm_account_id = resolve_account('akun_persediaan_id', product_id=None, category_id=None)

                from utils.finance_helpers import split_wip_vs_raw_material_credit
                from models.finance import GlobalAccountDefault as _GAD
                wip_part, rm_part = split_wip_vs_raw_material_credit(work_order_id, material_cost_total)
                journal_lines = [
                    {'account_id': fg_account_id, 'debit': material_cost_total, 'credit': 0,
                     'description': f'Penerimaan Barang Jadi WO {wo_number}'},
                ]
                if wip_part > 0:
                    journal_lines.append({'account_id': _GAD.query.filter_by(transaction_key='wip_persediaan').first().account_id,
                                          'debit': 0, 'credit': wip_part,
                                          'description': f'Bahan baku WIP jadi barang jadi WO {wo_number}'})
                if rm_part > 0:
                    journal_lines.append({'account_id': rm_account_id, 'debit': 0, 'credit': rm_part,
                                          'description': f'Pemakaian bahan baku WO {wo_number}'})

                pending = PendingJournalEntry(
                    workflow_id=None,
                    entry_date=get_local_now().date(),
                    description=f'Penerimaan Barang Jadi (Transformasi) WO {wo_number}',
                    reference=wo_number,
                    lines=journal_lines,
                    total_debit=material_cost_total,
                    total_credit=material_cost_total,
                    created_by=user_id,
                )
                db.session.add(pending)
                db.session.flush()
                posted_entries = post_pending_journal(pending.id, posted_by_user_id=user_id, reference_type='work_order', reference_id=work_order_id)
                if posted_entries:
                    base_number = posted_entries[0].entry_number.rsplit('-', 1)[0]
                    fg_movement.accounting_entry_number = base_number
                    fg_movement.accounting_entry_status = 'posted'
            except ValueError:
                # akun_persediaan_id not resolvable (no override at any
                # level) - stock effect above still applies, journal is
                # skipped rather than failing WO completion.
                pass

        # fix_report_3.md Fase 19 (2026-10-02, design confirmed with owner,
        # direct follow-on from Fase 18): Fase 18 made each production shift
        # debit Persediaan Barang Dalam Proses (WIP, 1-1300) for labor/
        # overhead absorbed that shift - but nothing ever credited it back
        # out. The material-transformation journal above bypasses WIP
        # entirely (Dr FG / Cr Bahan Baku directly, a 2026-09-21 design
        # decision predating Fase 18), so WIP's balance would otherwise
        # grow every shift, forever, for every WO. The FG Inventory's own
        # cost basis (fg_unit_cost/total_cost, which is what
        # _get_inventory_unit_cost() actually reads back for COGS at
        # shipping - NOT Inventory.unit_cost, a separate unread column)
        # was already folded with conversion_cost above, at
        # record_inventory_transaction() time. This block only closes the
        # GL side: credit WIP for this WO's ENTIRE accumulated
        # labor_cost+overhead_cost, debit the same FG account the material
        # journal used. Idempotency: guarded by checking for an existing
        # posted entry with this reference, same pattern as every other
        # GL-posting site in this codebase.
        from models.finance import AccountingEntry
        if conversion_cost > 0:
            already_transferred = AccountingEntry.query.filter_by(
                reference_type='wip_conversion_to_fg', reference_id=work_order_id
            ).first()
            if not already_transferred:
                try:
                    from utils.finance_helpers import resolve_account, post_pending_journal
                    from models.finance import GlobalAccountDefault
                    from models.approval_workflow import PendingJournalEntry

                    wip_default = GlobalAccountDefault.query.filter_by(transaction_key='wip_persediaan').first()
                    fg_account_id = resolve_account('akun_persediaan_id', product_id=product_id, category_id=None)
                    if wip_default:
                        pending = PendingJournalEntry(
                            workflow_id=None,
                            entry_date=get_local_now().date(),
                            description=f'Transfer biaya konversi (labor+overhead) WIP ke Barang Jadi - {wo_number}',
                            reference=wo_number,
                            lines=[
                                {'account_id': fg_account_id, 'debit': conversion_cost, 'credit': 0,
                                 'description': f'Biaya konversi masuk Barang Jadi - {wo_number}'},
                                {'account_id': wip_default.account_id, 'debit': 0, 'credit': conversion_cost,
                                 'description': f'Transfer keluar WIP - {wo_number}'},
                            ],
                            total_debit=conversion_cost,
                            total_credit=conversion_cost,
                            created_by=user_id,
                        )
                        db.session.add(pending)
                        db.session.flush()
                        post_pending_journal(pending.id, posted_by_user_id=user_id, reference_type='wip_conversion_to_fg', reference_id=work_order_id)
                except ValueError:
                    pass

        db.session.commit()

        return True, f"Successfully received {quantity_produced} units to inventory", inventory_id
        
    except Exception as e:
        db.session.rollback()
        import traceback
        traceback.print_exc()
        return False, f"Error: {str(e)}", None


@production_integration_bp.route('/api/production/work-orders/<int:wo_id>/auto-deduct', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def trigger_auto_deduct(wo_id):
    """Manual trigger for material auto-deduction"""
    try:
        user_id = get_jwt_identity()
        success, message, data = auto_deduct_materials(wo_id, user_id)
        if not success and message == AUTO_DEDUCT_DITUTUP:
            return jsonify({'success': False, 'error': message, 'message': message}), 409
        
        if success:
            return jsonify({
                'success': True,
                'message': message,
                'transactions': data
            }), 200
        else:
            return jsonify({
                'success': False,
                'message': message,
                'insufficient_materials': data
            }), 400
            
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@production_integration_bp.route('/api/production/work-orders/<int:wo_id>/auto-receive', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def trigger_auto_receive(wo_id):
    """Manual trigger for finished goods auto-receiving"""
    try:
        user_id = get_jwt_identity()
        data = request.get_json()
        quantity = data.get('quantity', 0)
        
        if quantity <= 0:
            return jsonify({'error': 'Invalid quantity'}), 400
        
        success, message, inventory_id = auto_receive_finished_goods(wo_id, quantity, user_id)
        
        if success:
            return jsonify({
                'success': True,
                'message': message,
                'inventory_id': inventory_id
            }), 200
        else:
            return jsonify({
                'success': False,
                'message': message
            }), 400
            
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@production_integration_bp.route('/api/production/work-orders/<int:wo_id>/material-availability', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def check_material_availability(wo_id):
    """Check if all materials are available for production"""
    try:
        wo = db.session.get(WorkOrder, wo_id) or abort(404)
        
        if not wo.bom_id:
            return jsonify({
                'available': False,
                'message': 'No BOM attached',
                'items': []
            }), 200
        
        bom_items = WorkOrderBOMItem.query.filter_by(work_order_id=wo_id).all()
        
        availability_check = []
        all_available = True
        
        for bom_item in bom_items:
            required_qty = float(bom_item.quantity_required) if bom_item.quantity_required else 0
            
            if bom_item.material_id:
                inventory = Inventory.query.filter_by(material_id=bom_item.material_id).first()
                available_qty = float(inventory.quantity_on_hand) if inventory else 0
                
                item_available = available_qty >= required_qty
                if not item_available:
                    all_available = False
                
                # Get material name from item_name field or material relationship
                mat_name = bom_item.item_name if bom_item.item_name else (bom_item.material.name if bom_item.material else 'Unknown')
                
                availability_check.append({
                    'type': 'material',
                    'id': bom_item.material_id,
                    'name': mat_name,
                    'required': required_qty,
                    'available': available_qty,
                    'sufficient': item_available,
                    'shortage': max(0, required_qty - available_qty)
                })
            
            elif bom_item.product_id:
                inventory = Inventory.query.filter_by(product_id=bom_item.product_id).first()
                available_qty = float(inventory.quantity_on_hand) if inventory else 0
                
                item_available = available_qty >= required_qty
                if not item_available:
                    all_available = False
                
                # Get product name from item_name field or product relationship
                prod_name = bom_item.item_name if bom_item.item_name else (bom_item.product.name if bom_item.product else 'Unknown')
                
                availability_check.append({
                    'type': 'product',
                    'id': bom_item.product_id,
                    'name': prod_name,
                    'required': required_qty,
                    'available': available_qty,
                    'sufficient': item_available,
                    'shortage': max(0, required_qty - available_qty)
                })
        
        return jsonify({
            'available': all_available,
            'message': 'All materials available' if all_available else 'Some materials insufficient',
            'items': availability_check,
            'total_items': len(availability_check),
            'insufficient_count': len([i for i in availability_check if not i['sufficient']])
        }), 200
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# ============= 2. PURCHASING AUTO-REQUISITION =============
# To be implemented in next phase

# ============= 3. QUALITY GATE INTEGRATION =============
# To be implemented in next phase

# ============= 4. SHIPPING AUTO-CREATION =============
# To be implemented in next phase

# ============= 5. FINANCE COST TRACKING =============
# To be implemented in next phase
