VALID_STOCK_STATUSES = {'available', 'released', 'quarantine', 'reject'}


def derive_movement_type_code(txn):
    """Map an InventoryTransaction's (transaction_type, reference_type,
    direction) onto a SAP-style 3-digit movement type code.

    Originally a read-time-only presentation mapping (routes/wms_advanced.py,
    see plan.md section 2). Moved here (fix_report_3.md movement-type
    persistence item, 2026-10-05) so record_inventory_transaction() below
    can call it at WRITE time and persist the result onto
    InventoryTransaction.movement_type, instead of recomputing it on every
    read. routes/wms_advanced.py's enrich_transaction_dict() still calls this
    as a fallback for any row where the stored column is NULL (historical
    rows from before this column existed, or any write path that doesn't go
    through record_inventory_transaction())."""
    t = (txn.transaction_type or '').lower()
    ref = (txn.reference_type or '').lower()
    direction = txn.direction

    if t == 'stock_in' and ref == 'purchase_order':
        return '101', 'Penerimaan Barang dari Vendor'
    if ref in ('wo_cancellation_reversal', 'batch_confirmation_cancel', 'fg_conversion') and direction == 'in':
        return '131', 'Penerimaan Barang Jadi Produksi'
    if ref == 'material_issue' and direction == 'out':
        return '261', 'Pengeluaran Bahan Baku ke SPK'
    if ref == 'material_usage' and direction == 'out':
        # Pemakaian Barang (2026-12-10) adalah pengeluaran bahan ke SPK yang
        # sebenarnya - tanpa baris ini seluruhnya tersimpan '999 - Lainnya' dan
        # tidak bisa disaring sebagai pemakaian bahan di layar Mutasi.
        return '261', 'Pengeluaran Bahan Baku ke SPK'
    if ref == 'material_usage_cancel' and direction == 'in':
        return '262', 'Pembatalan Pengeluaran Bahan Baku'
    if t in ('transfer', 'transfer_out', 'transfer_in', 'transfer_return'):
        # Pemindahan Barang menulis DUA baris ('transfer_out' lalu 'transfer_in'),
        # dan pengembalian kiriman yang tidak sampai menulis 'transfer_return'.
        # Hanya 'transfer' gaya lama yang dikenali di sini, jadi semua pemindahan
        # lewat layar Pemindahan Barang tersimpan sebagai '999 - Lainnya' dan
        # tidak bisa disaring sebagai transfer di layar Mutasi (2026-12-09).
        return '311', 'Transfer Antar Gudang/Lokasi'
    if t == 'qc_disposition_out':
        return '321', 'Ubah Status Batch (keluar)'
    if t == 'qc_disposition' and direction == 'out':
        return '551', 'Barang Rusak / Reject / QC Disposition'
    if ref == 'shift_production_reject' and direction == 'in':
        # fix_report_3.md Fase 20: found live while verifying the screenshot
        # chain - this was falling through to the generic 'adjustment' ->
        # 701 "Penyesuaian Opname (Lebih)" branch below, mislabeling a real
        # production reject (Fase 15's landing into reject stock) as a
        # stock-opname count correction. Different business event, needs
        # its own code, checked before the adjustment catch-all.
        return '552', 'Reject dari Produksi'
    if ref == 'sales_order' and direction == 'out':
        return '601', 'Pengiriman ke Pelanggan'
    if t == 'adjustment':
        return ('701', 'Penyesuaian Opname (Lebih)') if direction == 'in' else ('702', 'Penyesuaian Opname (Kurang)')
    return '999', txn.transaction_type or 'Lainnya'


def _satuan_barang(product_id, material_id):
    """Satuan dasar barang, untuk dicatat bersama mutasinya."""
    from models import db

    if material_id:
        from models.product import Material
        m = db.session.get(Material, material_id)
        return m.primary_uom if m else None
    if product_id:
        from models.product import Product
        p = db.session.get(Product, product_id)
        return p.primary_uom if p else None
    return None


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
    from sqlalchemy import case, func

    from models import db
    from models.wms_advanced import InventoryTransaction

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
    from models import db
    from models.warehouse import WarehouseLocation, WarehouseZone
    rows = (db.session.query(WarehouseLocation.id, WarehouseZone.name, WarehouseLocation.location_code)
            .outerjoin(WarehouseZone, WarehouseLocation.zone_id == WarehouseZone.id)
            .filter(WarehouseLocation.id.in_(ids)).all())
    return {i: (nama or kode) for i, nama, kode in rows}


def record_inventory_transaction(
    transaction_type, direction, quantity,
    product_id=None, material_id=None,
    from_location_id=None, to_location_id=None,
    batch_number=None, lot_number=None,
    reference_type=None, reference_id=None, reference_number=None,
    work_order_id=None, machine_id=None, shift=None, production_record_id=None,
    unit_cost=None, total_cost=None,
    balance_before=None, balance_after=None,
    status='completed', notes=None, created_by=None,
    accounting_entry_number=None, accounting_entry_status=None,
    transaction_date=None,
):
    """Single entry point for writing to InventoryTransaction - the unified
    stock ledger (2026-09-21 migration, replaces the old per-module
    InventoryMovement() constructor calls scattered across 18 files).

    direction must be 'in' or 'out'. transaction_type is free text (the
    column has no DB-level enum constraint) - use a value that describes the
    actual business action (e.g. 'goods_receipt', 'material_issue',
    'transfer', 'qc_disposition', 'wo_cancellation_reversal') rather than
    forcing everything into the handful of types the model docstring lists.

    accounting_entry_number/status (Fase 2, 2026-09-21): ONLY pass these when
    the caller posted (or queued) the real journal entry for this SAME
    business event in the SAME function call, and therefore actually knows
    the number - never guess or backfill it from reference_number matching
    (proven unreliable, see plan.md). Leave both None (the default) for
    every call site where the journal posts later from a separate document -
    that's the normal case for most of this app's stock movements.

    Returns the created (uncommitted) InventoryTransaction - caller adds it
    to the session (this function does that) and commits as part of its own
    transaction, same contract as apply_qc_disposition_splits() below.
    """
    from models import db
    from models.wms_advanced import InventoryTransaction
    from utils.helpers import generate_number
    from utils.batch_internal import BOLEH_KELUAR, BatchError, menunggu, pesan_tunggu
    from utils.timezone import get_local_now

    if direction == 'out' and menunggu(batch_number) and reference_type not in BOLEH_KELUAR:
        raise BatchError(pesan_tunggu())
    txn = InventoryTransaction(
        # Satuan diambil dari master barangnya, bukan diminta ke pemanggil:
        # tidak ada satu pun dari 17 pemanggil yang mengisinya, sehingga
        # SELURUH baris mutasi tersimpan tanpa satuan dan kolom Qty di layar
        # cuma berupa angka telanjang (ditemukan 2026-12-02).
        uom=_satuan_barang(product_id, material_id),
        transaction_number=generate_number('TXN', InventoryTransaction, 'transaction_number'),
        transaction_type=transaction_type,
        # Tanggal boleh diisi pemanggil untuk pencatatan yang menyusul kejadiannya
        # (mis. kartu stok manual gudang yang baru dimasukkan ke sistem). Tanpa ini
        # semua mutasi lama tercatat bertanggal hari pemasukan datanya, dan kartu
        # stok sistem tidak akan pernah cocok dengan buku gudang.
        transaction_date=transaction_date or get_local_now(),
        product_id=product_id,
        material_id=material_id,
        quantity=quantity,
        direction=direction,
        from_location_id=from_location_id,
        to_location_id=to_location_id,
        batch_number=batch_number,
        lot_number=lot_number,
        reference_type=reference_type,
        reference_id=reference_id,
        reference_number=reference_number,
        work_order_id=work_order_id,
        machine_id=machine_id,
        shift=shift,
        production_record_id=production_record_id,
        unit_cost=unit_cost,
        total_cost=total_cost,
        balance_before=balance_before,
        balance_after=balance_after,
        status=status,
        notes=notes,
        created_by=created_by,
        accounting_entry_number=accounting_entry_number,
        accounting_entry_status=accounting_entry_status,
    )
    txn.movement_type, _ = derive_movement_type_code(txn)
    db.session.add(txn)
    return txn


def apply_qc_disposition_splits(inventory_id, splits, user_id, reference_type=None, reference_id=None, notes=None):
    """Move part or all of a batch's quantity from its current stock_status to
    one or more destination statuses - the MB1A/MB1B-style partial QC
    disposition pattern (2026-09-11), replacing the earlier whole-row status
    flip. E.g. a 10,000pcs quarantined batch can be split into 9,900 released
    + 100 rejected in one call, each split logged as its own InventoryMovement
    with quantity + status_before/status_after, rather than one all-or-nothing
    status change losing the fact that only part of the batch was bad.

    Args:
        inventory_id: source Inventory.id (the row currently holding the
            quantity to be dispositioned - its own stock_status is
            status_before for every split).
        splits: list of {'status': str, 'quantity': float}. status must be one
            of VALID_STOCK_STATUSES. Sum of quantities must not exceed the
            source row's quantity_on_hand.
        user_id: acting user, stamped on each InventoryMovement.
        reference_type/reference_id: e.g. 'qc_inspection'/inspection.id, for
            traceability from the movement back to what triggered it.
        notes: optional free-text, applied to every resulting movement.

    Returns:
        list of created InventoryMovement objects (not yet committed - caller
        commits as part of its own transaction).

    Raises:
        ValueError: invalid split status, non-positive quantity, or total
            requested quantity exceeds what's actually on hand.
    """
    from models import db
    from models.warehouse import Inventory
    from utils.timezone import get_local_now

    source = db.session.get(Inventory, inventory_id)
    if not source:
        raise ValueError(f'Inventory {inventory_id} not found')

    if not splits:
        raise ValueError('No disposition splits provided')

    if any(s.get('status') not in ('quarantine', 'reject', 'rejected') for s in splits):
        from utils.hasil_batch import alasan_tolak_release
        tolak = alasan_tolak_release(source)
        if tolak:
            raise ValueError(tolak)

    total_requested = 0.0
    for split in splits:
        status = split.get('status')
        quantity = float(split.get('quantity') or 0)
        if status not in VALID_STOCK_STATUSES:
            raise ValueError(f"Invalid disposition status '{status}'")
        if quantity <= 0:
            raise ValueError('Disposition quantity must be greater than 0')
        total_requested += quantity

    available_on_hand = float(source.quantity_on_hand or 0)
    if total_requested > available_on_hand + 0.001:
        raise ValueError(
            f'Total disposisi ({total_requested}) melebihi quantity_on_hand batch ini ({available_on_hand})'
        )

    status_before = source.stock_status
    movements = []

    # Cost continuity fix (2026-10-19): record_inventory_transaction() below
    # was called with no unit_cost, so each split's 'in' transaction landed
    # with unit_cost=NULL. _get_inventory_unit_cost() (fifo_helper.py) picks
    # the MOST RECENT 'in' transaction for a batch/location to price it - a
    # costless disposition transaction therefore silently erased the real
    # GRN receipt cost for every later FIFO deduction/job-costing of that
    # batch (job costing WIP would land at Rp0 for any batch that ever went
    # through a partial QC release, which is the normal path for any
    # erp_approval material). Look the source batch's real cost up once,
    # before its own 'in' history is complicated by this split, and stamp
    # it on every resulting transaction so cost basis survives the split.
    from utils.fifo_helper import _get_inventory_unit_cost
    source_unit_cost = _get_inventory_unit_cost(source)

    for split in splits:
        status = split['status']
        quantity = float(split['quantity'])

        # Deduct from the source row.
        source.quantity_on_hand = float(source.quantity_on_hand or 0) - quantity
        source.quantity_available = max(0.0, float(source.quantity_available or 0) - quantity)
        source.updated_at = get_local_now()

        # Find-or-create the destination row for this batch/status at the
        # same location - never merge across locations or batch numbers.
        dest = Inventory.query.filter_by(
            material_id=source.material_id,
            product_id=source.product_id,
            location_id=source.location_id,
            batch_number=source.batch_number,
            stock_status=status,
        ).first()
        if dest and dest.id != source.id:
            dest.quantity_on_hand = float(dest.quantity_on_hand or 0) + quantity
            if status in ('available', 'released'):
                dest.quantity_available = float(dest.quantity_available or 0) + quantity
            dest.updated_at = get_local_now()
        elif dest is None:
            dest = Inventory(
                material_id=source.material_id,
                product_id=source.product_id,
                location_id=source.location_id,
                batch_number=source.batch_number,
                quantity_on_hand=quantity,
                quantity_available=quantity if status in ('available', 'released') else 0,
                stock_status=status,
                is_active=True,
            )
            db.session.add(dest)
            db.session.flush()
        # else: dest is source itself (status unchanged) - no row movement
        # needed, quantity simply isn't deducted/re-added (net zero), but we
        # still log the movement below for audit purposes if a caller ever
        # passes a same-status split (harmless no-op on Inventory, real
        # record in history).

        movement = record_inventory_transaction(
            transaction_type='qc_disposition',
            direction='out' if status == 'reject' else 'in',
            quantity=quantity,
            product_id=source.product_id,
            material_id=source.material_id,
            from_location_id=source.location_id,
            to_location_id=source.location_id,
            batch_number=source.batch_number,
            reference_type=reference_type,
            reference_id=reference_id,
            notes=notes or f'QC disposition: {status_before} -> {status}',
            created_by=user_id,
            unit_cost=source_unit_cost,
            total_cost=round(quantity * source_unit_cost, 2) if source_unit_cost else None,
        )
        movements.append(movement)
        if status != 'reject':
            # Ubah status hanya memindahkan qty antar status, jadi di buku mutasi harus netral: pasangkan dengan keluar bernilai sama.
            movements.append(record_inventory_transaction(
                transaction_type='qc_disposition_out', direction='out', quantity=quantity,
                product_id=source.product_id, material_id=source.material_id,
                from_location_id=source.location_id, to_location_id=source.location_id, batch_number=source.batch_number,
                reference_type=reference_type, reference_id=reference_id,
                notes=f'Status {status_before} keluar (pindah ke {status})', created_by=user_id,
                unit_cost=source_unit_cost, total_cost=round(quantity * source_unit_cost, 2) if source_unit_cost else None,
            ))

    return movements


def resolve_initial_stock_status(requested_status, product=None, material=None):
    """If the item (Product/Material) has erp_approval=True, a newly created batch
    must be born 'quarantine' - it needs manual QC release before it's usable.

    QC is also now MANDATORY for every finished-goods Product regardless of
    erp_approval (2026-09-09 decision) - previously a finished-goods batch
    could reach 'released' (sellable) the moment it opted out of the
    erp_approval flag, meaning a WO's auto-received output skipped QC
    entirely whenever that one boolean on the product's master data wasn't
    set. Material-type items and non-finished-goods products are unaffected -
    only the erp_approval check still applies to them.

    Otherwise, use whatever status the caller requested (normally 'released' for
    products / 'available' for materials, per each call site's own convention)."""
    item = product or material
    if item is not None and getattr(item, 'erp_approval', False):
        return 'quarantine'
    if product is not None and (getattr(product, 'material_type', '') or '').strip().lower() == 'finished_goods':
        return 'quarantine'
    return requested_status
