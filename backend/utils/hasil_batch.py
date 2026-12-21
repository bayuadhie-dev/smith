"""Input hasil produksi per batch (keputusan pemilik 2026-12-21).

1. Grade A masuk Gudang Barang Jadi berstatus KARANTINA, bernomor batch produksi;
   QC melepasnya lewat Ubah Status Batch.
2. Job costing (tenaga kerja/overhead) tidak dihitung.
3. Waste per bahan = pemakaian aktual - pemakaian teoritis, teoritis = Grade A x
   kebutuhan BOM per pack. Ingredient diisi per chemical; layar menampilkan angka
   teoritis sebagai rekomendasi.
4. Pemakaian aktual memotong stok di Area Produksi (dokumen Pemakaian Barang,
   jurnal Dr BDP / Cr Persediaan bahan).
5. Grade C tidak masuk gudang: itu waste berbentuk pack. Biaya batch diserap
   Grade A saja: nilai barang jadi = biaya bahan aktual batch yang belum terserap,
   jurnal Dr Persediaan Barang Jadi / Cr BDP.
"""
from decimal import Decimal

from models import db

STATUS_BOLEH = ('approved', 'in_progress', 'completed')


class HasilError(Exception):
    def __init__(self, pesan, status=400):
        super().__init__(pesan)
        self.pesan, self.status = pesan, status


def _d(v):
    return Decimal(str(v or 0))


def bom_per_pack(product_id):
    """Baris BOM aktif produk ini, kebutuhan per 1 pack."""
    from models.production import BillOfMaterials, BOMItem
    bom = (BillOfMaterials.query.filter_by(product_id=product_id, is_active=True)
           .order_by(BillOfMaterials.id.desc()).first())
    if not bom:
        return None, []
    ukuran = _d(bom.batch_size) or Decimal('1')
    out = []
    for it in BOMItem.query.filter_by(bom_id=bom.id).order_by(BOMItem.line_number).all():
        if not (it.material_id or it.product_id) or _d(it.quantity) <= 0:
            continue
        barang = it.material if it.material_id else it.product
        jenis = (getattr(barang, 'material_type', '') or '') if it.material_id else 'produk'
        out.append({'material_id': it.material_id, 'product_id': it.product_id if not it.material_id else None,
                    'nama': getattr(barang, 'name', '') or '-', 'kode': getattr(barang, 'code', '') or '',
                    'uom': it.uom, 'jenis': jenis, 'per_pack': _d(it.quantity) / ukuran})
    return bom, out


def acuan(batch):
    """Bahan acuan untuk layar input: BOM per pack + stok di Area Produksi + riwayat batch."""
    from models.production import ProductionRecord
    from routes.material_usage import stok_area_produksi
    wo = batch.work_order
    bom, baris = bom_per_pack(wo.product_id)
    for b in baris:
        b['stok_area'] = float(sum((n for _, n in stok_area_produksi(b['material_id'], b['product_id'])), Decimal('0')))
        b['per_pack'] = float(b['per_pack'])
    riwayat = (ProductionRecord.query.filter_by(production_batch_id=batch.id, status='posted')
               .order_by(ProductionRecord.production_date, ProductionRecord.id).all())
    total = {}
    for r in riwayat:
        for m in r.materials:
            k = (m.material_id, m.product_id)
            t = total.setdefault(k, {'nama': m.nama, 'uom': m.uom, 'teoritis': 0.0, 'aktual': 0.0, 'waste': 0.0})
            t['teoritis'] += float(m.teoritis); t['aktual'] += float(m.aktual); t['waste'] += float(m.waste)
    return {
        'batch': {'id': batch.id, 'batch_number': batch.batch_number, 'status': batch.status,
                  'planned_qty': float(batch.planned_qty or 0), 'realized_qty': float(batch.realized_qty or 0),
                  'work_order_id': wo.id, 'wo_number': wo.wo_number,
                  'product_id': wo.product_id, 'product_name': wo.product.name if wo.product else None,
                  'machine_id': batch.machine_id, 'scheduled_date': batch.scheduled_date.isoformat() if batch.scheduled_date else None},
        'bom_number': bom.bom_number if bom else None,
        'bahan': baris,
        'isian': [{'id': r.id, 'tanggal': r.production_date.date().isoformat() if r.production_date else None,
                   'shift': r.shift, 'grade_a': float(r.quantity_good or 0), 'grade_b': float(r.quantity_rework or 0),
                   'grade_c': float(r.quantity_scrap or 0), 'nilai_barang_jadi': float(r.nilai_barang_jadi or 0),
                   'bahan': [m.to_dict() for m in r.materials]} for r in riwayat],
        'total_bahan': list(total.values()),
        'total_grade_a': sum(float(r.quantity_good or 0) for r in riwayat),
    }


def _lokasi_barang_jadi():
    from models.warehouse import WarehouseLocation, WarehouseZone
    q = (WarehouseLocation.query.join(WarehouseZone, WarehouseZone.id == WarehouseLocation.zone_id)
         .filter(WarehouseZone.is_active.is_(True), WarehouseLocation.is_active.is_(True),
                 WarehouseZone.zone_type == 'storage', WarehouseZone.material_type == 'finished_goods'))
    lok = q.filter(WarehouseZone.code == 'WH-FG').first() or q.order_by(WarehouseLocation.id).first()
    if not lok:
        raise HasilError('Gudang Barang Jadi (zona penyimpanan finished goods) belum ada')
    return lok


def _jurnal_barang_jadi(record, product, nilai, tanggal, user_id):
    from models.approval_workflow import PendingJournalEntry
    from models.finance import GlobalAccountDefault
    from utils.finance_helpers import post_pending_journal, resolve_account
    wip = GlobalAccountDefault.query.filter_by(transaction_key='wip_persediaan').first()
    if not wip:
        raise HasilError('Akun Persediaan Barang Dalam Proses (wip_persediaan) belum diatur')
    try:
        akun = resolve_account('akun_persediaan_id', product_id=product.id, material_id=None, category_id=None)
    except ValueError:
        akun = None
    if not akun:
        raise HasilError(f'Akun persediaan untuk {product.name} belum diatur')
    ket = f'Barang jadi batch {record._batch_number} (karantina)'
    pending = PendingJournalEntry(
        workflow_id=None, entry_date=tanggal, description=ket, reference=record._batch_number,
        lines=[{'account_id': akun, 'debit': nilai, 'credit': 0, 'description': ket},
               {'account_id': wip.account_id, 'debit': 0, 'credit': nilai, 'description': ket}],
        total_debit=nilai, total_credit=nilai, created_by=user_id)
    db.session.add(pending)
    db.session.flush()
    post_pending_journal(pending.id, posted_by_user_id=user_id, reference_type='production_record',
                         reference_id=record.id)


def catat(record, wo, batch, pemakaian, grade_a, tanggal, user_id):
    """Pemakaian aktual + barang jadi karantina untuk satu isian. Tanpa commit."""
    from models.material_usage import MaterialUsage
    from models.production import ProductionRecord, ProductionRecordMaterial
    from models.warehouse import Inventory
    from routes.material_usage import PakaiError, buat_pemakaian_area_produksi
    from utils.inventory_helpers import record_inventory_transaction

    if batch.status not in STATUS_BOLEH:
        raise HasilError(f'Batch {batch.batch_number} berstatus {batch.status}; hasil hanya bisa diinput '
                         'untuk batch yang sudah disetujui')
    _, bom = bom_per_pack(wo.product_id)
    if not bom:
        raise HasilError('Produk SPK ini belum punya BOM aktif, pemakaian teoritisnya tidak bisa dihitung')
    masuk = {}
    for p in pemakaian or []:
        k = (p.get('material_id') or None, p.get('product_id') or None)
        try:
            n = _d(p.get('aktual'))
        except Exception:                                   # noqa: BLE001
            raise HasilError('Pemakaian aktual harus angka')
        if n < 0:
            raise HasilError('Pemakaian aktual tidak boleh negatif')
        masuk[k] = n
    kosong = [b['nama'] for b in bom if (b['material_id'], b['product_id']) not in masuk]
    if kosong:
        raise HasilError('Pemakaian aktual belum diisi untuk: ' + ', '.join(kosong)
                         + '. Isi 0 kalau memang tidak terpakai.')

    ga = _d(grade_a)
    rinci, baris_potong = [], []
    for b in bom:
        aktual = masuk[(b['material_id'], b['product_id'])]
        teoritis = (ga * b['per_pack']).quantize(Decimal('0.0001'))
        rinci.append((b, teoritis, aktual))
        if aktual > 0:
            baris_potong.append({'material_id': b['material_id'], 'product_id': b['product_id'],
                                 'quantity': aktual, 'item_name': b['nama'], 'uom': b['uom']})

    record._batch_number = batch.batch_number
    try:
        u = buat_pemakaian_area_produksi(
            baris_potong, user_id, tanggal, work_order_id=wo.id, production_batch_id=batch.id,
            catatan=f'Input produksi batch {batch.batch_number} shift {record.shift}')
    except PakaiError as e:
        raise HasilError(str(e), getattr(e, 'status', 400))
    biaya = iter(getattr(u, '_biaya_baris', []) if u else [])
    for b, teoritis, aktual in rinci:
        db.session.add(ProductionRecordMaterial(
            production_record_id=record.id, material_id=b['material_id'], product_id=b['product_id'],
            nama=b['nama'][:255], uom=b['uom'], per_pack=b['per_pack'], teoritis=teoritis, aktual=aktual,
            waste=aktual - teoritis, biaya=next(biaya) if aktual > 0 else 0))
    record.material_usage_id = u.id if u else None
    record.production_batch_id = batch.id

    # Biaya bahan batch yang belum terserap barang jadi -> Grade A isian ini.
    biaya_batch = float(db.session.query(db.func.coalesce(db.func.sum(MaterialUsage.total_cost), 0))
                        .filter(MaterialUsage.production_batch_id == batch.id,
                                MaterialUsage.status != 'cancelled').scalar() or 0)
    terserap = float(db.session.query(db.func.coalesce(db.func.sum(ProductionRecord.nilai_barang_jadi), 0))
                     .filter(ProductionRecord.production_batch_id == batch.id, ProductionRecord.status == 'posted',
                             ProductionRecord.id != record.id).scalar() or 0)
    nilai = round(biaya_batch - terserap, 2) if ga > 0 else 0.0
    record.nilai_barang_jadi = max(nilai, 0.0)

    if ga > 0:
        lok = _lokasi_barang_jadi()
        inv = Inventory.query.filter_by(product_id=wo.product_id, location_id=lok.id,
                                        batch_number=batch.batch_number, stock_status='quarantine',
                                        is_active=True).with_for_update().first()
        if not inv:
            inv = Inventory(product_id=wo.product_id, location_id=lok.id, batch_number=batch.batch_number,
                            quantity_on_hand=0, quantity_available=0, quantity_reserved=0,
                            stock_status='quarantine', is_active=True, created_by=user_id)
            db.session.add(inv)
            db.session.flush()
        inv.quantity_on_hand = _d(inv.quantity_on_hand) + ga
        inv.quantity_available = _d(inv.quantity_available) + ga
        satuan = (record.nilai_barang_jadi / float(ga)) if record.nilai_barang_jadi else 0
        record_inventory_transaction(
            transaction_type='stock_in', direction='in', quantity=float(ga), product_id=wo.product_id,
            to_location_id=lok.id, batch_number=batch.batch_number,
            reference_type='production_record', reference_id=record.id, reference_number=batch.batch_number,
            work_order_id=wo.id, unit_cost=satuan, total_cost=record.nilai_barang_jadi,
            created_by=user_id, notes=f'Hasil produksi batch {batch.batch_number} shift {record.shift} (karantina)')
        if record.nilai_barang_jadi > 0:
            _jurnal_barang_jadi(record, wo.product, record.nilai_barang_jadi, tanggal, user_id)
    return {'pemakaian': u.usage_number if u else None, 'nilai_barang_jadi': record.nilai_barang_jadi,
            'lokasi_barang_jadi': _lokasi_barang_jadi().location_code if ga > 0 else None}


def batalkan(record, user_id, alasan):
    """Batalkan satu isian per batch. Tanpa commit.

    Barang jadinya harus masih di karantina sebanyak Grade A isian ini; kalau QC
    sudah melepasnya atau sudah terpakai, pembatalan ditolak.
    """
    from models.material_usage import MaterialUsage
    from models.production import ShiftProduction
    from models.spk import SPKWarehouseStageLog
    from models.warehouse import Inventory
    from routes.material_usage import PakaiError, batalkan_pemakaian
    from utils.finance_helpers import reverse_accounting_entries
    from utils.inventory_helpers import record_inventory_transaction
    from utils.timezone import get_local_today

    if not alasan:
        raise HasilError('Tulis alasan pembatalannya')
    if not record.production_batch_id:
        raise HasilError('Isian ini bukan isian per batch')
    from models.batch_scheduling import ProductionBatch
    batch = db.session.get(ProductionBatch, record.production_batch_id)
    wo = record.work_order
    ga = _d(record.quantity_good)
    if ga > 0:
        lok = _lokasi_barang_jadi()
        inv = Inventory.query.filter_by(product_id=wo.product_id, location_id=lok.id,
                                        batch_number=batch.batch_number, stock_status='quarantine',
                                        is_active=True).with_for_update().first()
        if not inv or _d(inv.quantity_available) < ga:
            raise HasilError(f'Barang jadi batch {batch.batch_number} di karantina tinggal '
                             f'{float(_d(inv.quantity_available) if inv else 0):g} pack, kurang dari Grade A isian ini '
                             f'({float(ga):g}). Sudah dilepas QC atau terpakai, jadi isiannya tidak bisa dibatalkan.', 409)
        inv.quantity_on_hand = _d(inv.quantity_on_hand) - ga
        inv.quantity_available = _d(inv.quantity_available) - ga
        nilai = float(record.nilai_barang_jadi or 0)
        record_inventory_transaction(
            transaction_type='adjustment', direction='out', quantity=float(ga), product_id=wo.product_id,
            from_location_id=lok.id, batch_number=batch.batch_number,
            reference_type='production_record_cancel', reference_id=record.id, reference_number=batch.batch_number,
            work_order_id=wo.id, unit_cost=(nilai / float(ga)) if nilai else 0, total_cost=nilai,
            created_by=user_id, notes=f'Pembatalan input produksi batch {batch.batch_number}: {alasan}'[:255])
        if nilai > 0:
            reverse_accounting_entries('production_record', record.id, get_local_today(), user_id,
                                       description=f'Pembatalan barang jadi batch {batch.batch_number}')
    if record.material_usage_id:
        u = db.session.get(MaterialUsage, record.material_usage_id)
        try:
            batalkan_pemakaian(u, user_id, f'Input produksi batch {batch.batch_number} dibatalkan: {alasan}')
        except PakaiError as e:
            raise HasilError(str(e), getattr(e, 'status', 400))

    wo.quantity_produced = float(wo.quantity_produced or 0) - float(record.quantity_produced or 0)
    wo.quantity_good = float(wo.quantity_good or 0) - float(ga)
    wo.quantity_scrap = float(wo.quantity_scrap or 0) - float(record.quantity_scrap or 0)
    if record.shift_production_id:
        sp = db.session.get(ShiftProduction, record.shift_production_id)
        if sp:
            db.session.delete(sp)
    SPKWarehouseStageLog.query.filter_by(source_type='shift_input', source_id=record.id).delete()
    record.status = 'cancelled'
    record.notes = f'{record.notes or ""}\n\n[DIBATALKAN] {alasan}'.strip()
    return batch.id
