"""Produksi per batch: hasil shift, transfer order barang jadi, tutup batch.

Aturan pemilik (rancangan disetujui 2026-12-22).
Sejak 2026-12-30: 1 SPK (WorkOrder) = banyak WO, 1 WO (ProductionBatch) = 1 batch = 1 mixing.

Hasil shift (catat_hasil)
  Efisiensi diisi terpisah (isi_efisiensi, 2026-12-31): output mesin / (kapasitas
  per jam x TOTAL jam shift), downtime terencana tidak mengurangi pembagi. Karton x isi karton =
  barang jadi yang masuk Staging FG (karantina, nilai 0) dan melahirkan satu
  transfer order ke Gudang Barang Jadi.

Transfer order
  Stok baru pindah setelah gudang menghitung fisik dan mengonfirmasi. Kurang:
  produksi menambah barangnya, TO yang sama dikonfirmasi. Lebih: TO dibatalkan,
  produksi mengoreksi hasil, terbit TO baru.

Tutup batch (tutup)
  teoritis = total FG x BOM per pack; aktual dari hitung fisik, lot wajib.
    waste (aktual > teoritis)     -> kunci beban_waste_produksi
    sisanya dan bahan tambahan    -> persediaan barang jadi
    batch gagal (FG 0)            -> seluruhnya waste
    trial / validasi / development-> seluruhnya kunci beban_development
  Akhir bulan (akhir_bulan) mencatat konsumsi teoritis FG yang sudah jadi pada
  batch yang masih berjalan; penutupan hanya membukukan selisihnya.

Semua fungsi di sini tidak commit.
"""
from datetime import datetime, time
from decimal import Decimal

from models import db

JENIS_SPK = {'produksi': 'Produksi biasa', 'trial': 'Trial', 'validasi': 'Validasi', 'development': 'Development'}
KATEGORI_DOWNTIME = ('Terencana', 'Mesin', 'Operator', 'Material', 'Desain', 'Lainnya')
PESAN_LAYAR_SPK = 'SPK ini dikerjakan per batch. Buka lewat menu Produksi > WO dan Batch.'
TO_TERBUKA = ('menunggu', 'kurang')
JAM_SHIFT = {1: (time(7), time(15)), 2: (time(15), time(23)), 3: (time(23), time(7))}
NOL = Decimal('0')


class HasilError(Exception):
    def __init__(self, pesan, status=400, kode=None):
        super().__init__(pesan)
        self.pesan, self.status, self.kode = pesan, status, kode


def _d(v):
    return Decimal(str(v or 0))


def _angka(v, nama, boleh_kosong=False):
    if v in (None, ''):
        if boleh_kosong:
            return None
        raise HasilError(f'{nama} belum diisi')
    try:
        n = Decimal(str(v))
    except Exception:                                       # noqa: BLE001
        raise HasilError(f'{nama} harus angka')
    if not n.is_finite() or n < 0:
        raise HasilError(f'{nama} tidak boleh negatif')
    return n


def _bulat(v, nama, boleh_kosong=False):
    n = _angka(v, nama, boleh_kosong)
    if n is not None and n != n.to_integral_value():
        raise HasilError(f'{nama} harus bilangan bulat')
    return None if n is None else int(n)


def _tanggal(v, nama, boleh_depan=False):
    from utils.timezone import get_local_today
    try:
        t = datetime.strptime(str(v or '')[:10], '%Y-%m-%d').date()
    except ValueError:
        raise HasilError(f'{nama} belum diisi')
    if not boleh_depan and t > get_local_today():
        raise HasilError(f'{nama} tidak boleh di masa depan')
    return t


# ───────────────────────── pertanyaan sederhana ─────────────────────────
def wo_per_batch(work_order_id):
    from models.production import WorkOrder
    wo = db.session.get(WorkOrder, work_order_id)
    return bool(wo and wo.jenis_spk)


def untuk_development(batch):
    return batch.jenis_spk in ('trial', 'validasi', 'development')


def bernomor(batch):
    """False selama nomor batch masih penanda (nomor SPK-nya)."""
    return batch.batch_number != batch.nomor_spk


def isian_batch(batch_id):
    from models.production import ProductionRecord
    return (ProductionRecord.query.filter_by(production_batch_id=batch_id, status='posted')
            .order_by(ProductionRecord.production_date, ProductionRecord.shift, ProductionRecord.id).all())


def total_fg(batch_id, sampai=None):
    return sum((_d(r.quantity_good) for r in isian_batch(batch_id)
                if sampai is None or r.production_date.date() <= sampai), NOL)


def to_terakhir(record_id):
    from models.spk_batch import FGTransferOrder
    return (FGTransferOrder.query.filter_by(production_record_id=record_id)
            .order_by(FGTransferOrder.id.desc()).first())


def penutupan(batch_id, jenis=None):
    from models.spk_batch import BatchClosing
    q = BatchClosing.query.filter_by(production_batch_id=batch_id, status='posted')
    return (q.filter_by(jenis=jenis) if jenis else q).order_by(BatchClosing.id).all()


def bom_per_pack(product_id, bom_id=None):
    """Baris BOM produk ini (BOM pilihan SPK kalau bom_id diisi, selain itu BOM utama), kebutuhan per 1 pack dalam satuan stok barangnya."""
    from models.production import BillOfMaterials, BOMItem
    from utils.bom_explosion import _convert_to_uom
    bom = db.session.get(BillOfMaterials, bom_id) if bom_id else None
    if not bom:
        bom = (BillOfMaterials.query.filter_by(product_id=product_id, is_active=True)
               .order_by(BillOfMaterials.id.desc()).first())
    if not bom:
        return None, []
    ukuran = _d(bom.batch_packs) or Decimal('1')
    out = {}
    for it in BOMItem.query.filter_by(bom_id=bom.id).order_by(BOMItem.line_number).all():
        if not (it.material_id or it.product_id) or _d(it.quantity) <= 0:
            continue
        barang = it.material if it.material_id else it.product
        pid = None if it.material_id else it.product_id
        uom = getattr(barang, 'primary_uom', None) or it.uom
        per_pack = _d(_convert_to_uom(float(_d(it.quantity) / ukuran), it.uom, uom, it.material_id, pid))
        kunci = f'm{it.material_id}' if it.material_id else f'p{pid}'
        if kunci in out:                                    # bahan yang sama di dua baris BOM
            out[kunci]['per_pack'] += per_pack
            continue
        out[kunci] = {'bom_key': kunci, 'material_id': it.material_id, 'product_id': pid,
                      'nama': getattr(barang, 'name', '') or '-', 'kode': getattr(barang, 'code', '') or '',
                      'uom': uom, 'per_pack': per_pack}
    return bom, list(out.values())


def satuan_barang(material_id, product_id, uom):
    """[{uom, faktor}] satuan input barang ini; 1 uom = faktor satuan stok."""
    from models.uom import UnitOfMeasure, UoMConversion
    out = [{'uom': uom, 'faktor': 1.0}]
    ke = UnitOfMeasure.query.filter(db.func.upper(UnitOfMeasure.code) == (uom or '').strip().upper()).first()
    if not ke:
        return out
    q = UoMConversion.query.filter_by(to_uom_id=ke.id, is_active=True)
    q = q.filter(UoMConversion.material_id == material_id if material_id else UoMConversion.product_id == product_id)
    for k in q.all():
        if k.from_uom and k.from_uom_id != ke.id and float(k.conversion_factor or 0) > 0:
            out.append({'uom': k.from_uom.code, 'faktor': float(k.conversion_factor)})
    return out


# ───────────────────────── lokasi & stok barang jadi ─────────────────────────
def lokasi_barang_jadi():
    from models.warehouse import WarehouseLocation, WarehouseZone
    q = (WarehouseLocation.query.join(WarehouseZone, WarehouseZone.id == WarehouseLocation.zone_id)
         .filter(WarehouseZone.is_active.is_(True), WarehouseLocation.is_active.is_(True),
                 WarehouseZone.zone_type == 'storage', WarehouseZone.material_type == 'finished_goods'))
    lok = q.filter(WarehouseZone.code == 'WH-FG').first() or q.order_by(WarehouseLocation.id).first()
    if not lok:
        raise HasilError('Gudang Barang Jadi (zona penyimpanan finished goods) belum ada')
    return lok


def lokasi_staging():
    """Staging FG: tempat hasil produksi menunggu dihitung gudang. Dibuat saat pertama dipakai."""
    from models.warehouse import WarehouseLocation, WarehouseZone
    lok = WarehouseLocation.query.filter_by(location_code='STG-FG-01').first()
    if lok:
        return lok
    zona = WarehouseZone.query.filter_by(code='STG-FG').first()
    if not zona:
        zona = WarehouseZone(code='STG-FG', name='Staging FG', zone_type='staging', material_type='finished_goods',
                             description='Hasil produksi menunggu dihitung dan dikonfirmasi gudang')
        db.session.add(zona)
        db.session.flush()
    lok = WarehouseLocation(zone_id=zona.id, location_code='STG-FG-01', rack='STG', level='1', position='1',
                            capacity=0, capacity_uom='PCK')
    db.session.add(lok)
    db.session.flush()
    return lok


def _nilai_satuan(batch_id):
    p = penutupan(batch_id)
    return _d(p[-1].nilai_satuan) if p else NOL


def _gerak_fg(batch, lok, qty, arah, jenis, ref_type, ref_id, ref_no, user_id, catatan):
    """Tambah/kurangi stok karantina batch ini di satu lokasi, dengan mutasinya."""
    from models.warehouse import Inventory
    from utils.inventory_helpers import record_inventory_transaction
    from utils.timezone import get_local_today
    pid, nomor = batch.work_order.product_id, batch.batch_number
    inv = (Inventory.query.filter_by(product_id=pid, location_id=lok.id, batch_number=nomor,
                                     stock_status='quarantine', is_active=True).with_for_update().first())
    if arah == 'out':
        ada = _d(inv.quantity_available) if inv else NOL
        if ada < qty:
            raise HasilError(f'Stok karantina batch {nomor} di {lok.zone.name} tinggal {float(ada):g}, perlu '
                             f'{float(qty):g}. Kalau sudah direlease atau dikirim, batalkan itu dulu.', 409)
    elif not inv:
        inv = Inventory(product_id=pid, location_id=lok.id, batch_number=nomor, quantity_on_hand=0,
                        quantity_available=0, quantity_reserved=0, stock_status='quarantine', is_active=True,
                        work_order_id=batch.work_order_id, production_date=get_local_today(),
                        expiry_date=batch.expiry_date, created_by=user_id)
        db.session.add(inv)
    tanda = 1 if arah == 'in' else -1
    inv.quantity_on_hand = _d(inv.quantity_on_hand) + tanda * qty
    inv.quantity_available = _d(inv.quantity_available) + tanda * qty
    satuan = float(_nilai_satuan(batch.id))
    record_inventory_transaction(
        transaction_type=jenis, direction=arah, quantity=float(qty), product_id=pid,
        batch_number=nomor, work_order_id=batch.work_order_id,
        **{'to_location_id' if arah == 'in' else 'from_location_id': lok.id},
        reference_type=ref_type, reference_id=ref_id, reference_number=ref_no,
        unit_cost=satuan, total_cost=round(satuan * float(qty), 2), created_by=user_id, notes=catatan[:255])
    db.session.flush()


def _nilai_ulang(batch, satuan):
    """Samakan nilai semua mutasi barang jadi batch ini setelah biayanya diketahui."""
    from models.wms_advanced import InventoryTransaction
    for r in InventoryTransaction.query.filter_by(product_id=batch.work_order.product_id,
                                                  batch_number=batch.batch_number).filter(
            InventoryTransaction.reference_type.in_(('production_record', 'fg_transfer_order'))).all():
        r.unit_cost = round(float(satuan), 4)
        r.total_cost = round(float(satuan) * float(r.quantity or 0), 2)


# ───────────────────────── nomor batch ─────────────────────────
def usulan_nomor_batch(batch, tanggal, shift):
    """711 22L 26 = mesin 7, batch ke-1, shift 1, tanggal 22 bulan L(12) 2026."""
    from models.batch_scheduling import ProductionBatch
    from utils.batch_scheduling_algorithm import _batch_number
    if not batch.machine or not batch.machine.machine_number:
        return None
    for urut in range(1, 100):
        nomor = _batch_number(batch.machine.machine_number, urut, shift, tanggal)
        if not ProductionBatch.query.filter(ProductionBatch.batch_number == nomor,
                                            ProductionBatch.id != batch.id).first():
            return nomor
    return None


def _atur_nomor(batch, nomor):
    from models.batch_scheduling import ProductionBatch
    from models.production import ShiftProduction
    from models.warehouse import Inventory
    from models.wms_advanced import InventoryTransaction
    nomor = (nomor or '').strip()
    if not nomor:
        raise HasilError('Nomor batch belum diisi')
    if len(nomor) > 50:
        raise HasilError('Nomor batch paling panjang 50 huruf')
    if nomor == batch.batch_number:
        return
    if ProductionBatch.query.filter(ProductionBatch.batch_number == nomor, ProductionBatch.id != batch.id).first():
        raise HasilError(f'Nomor batch {nomor} sudah dipakai WO lain', 409)
    lama, batch.batch_number = batch.batch_number, nomor
    if lama == batch.nomor_spk:
        return
    # Nomor diganti setelah ada hasil: stok dan mutasinya ikut.
    for model in (Inventory, InventoryTransaction):
        model.query.filter_by(product_id=batch.work_order.product_id, batch_number=lama).update(
            {'batch_number': nomor}, synchronize_session='fetch')
    ShiftProduction.query.filter_by(production_batch_id=batch.id).update(
        {'batch_number': nomor}, synchronize_session='fetch')


def tambah_bulan(tgl, n):
    import calendar
    b = tgl.month - 1 + int(n)
    th, bl = tgl.year + b // 12, b % 12 + 1
    return tgl.replace(year=th, month=bl, day=min(tgl.day, calendar.monthrange(th, bl)[1]))


# ───────────────────────── hasil shift ─────────────────────────
def kapasitas_mesin(batch):
    """Pack per jam: setelan produk di mesin ini, kalau kosong kapasitas mesinnya."""
    n = _d(batch.recipe.rate_per_hour) if batch.recipe else NOL
    return n or (_d(batch.machine.capacity_per_hour) if batch.machine else NOL)


def _cek_terbuka(batch):
    if not batch.jenis_spk:
        raise HasilError('Batch ini bukan WO per batch')
    if batch.admin_closed:
        raise HasilError(f'Batch {batch.batch_number} sudah ditutup. Buka lewat Koreksi dulu.', 409)
    if batch.status not in ('approved', 'in_progress'):
        raise HasilError(f'WO {batch.nomor_spk} belum diterbitkan atau sudah dibatalkan', 409)


def _downtime(baris, jam):
    out, total = [], 0
    for b in baris or []:
        menit = _bulat(b.get('menit'), 'Total waktu downtime')
        if not menit:
            continue
        kat = b.get('kategori')
        if kat not in KATEGORI_DOWNTIME:
            raise HasilError('Kategori downtime belum dipilih')
        out.append({'kategori': kat, 'keterangan': (b.get('keterangan') or '').strip()[:255],
                    'frekuensi': _bulat(b.get('frekuensi') or 1, 'Frekuensi downtime'), 'menit': menit,
                    'no_wo': (b.get('no_wo') or '').strip()[:50]})
        total += menit
    if total > jam * 60:
        raise HasilError(f'Total downtime {total} menit melebihi jam shift ({float(jam):g} jam)')
    return out, total


def _isi_record(rec, batch, data):
    """Salin isian layar ke ProductionRecord. Mengembalikan jumlah FG (pack)."""
    tgl = _tanggal(data.get('tanggal'), 'Tanggal produksi')
    shift = _bulat(data.get('shift'), 'Shift')
    if shift not in JAM_SHIFT:
        raise HasilError('Shift harus 1, 2, atau 3')
    karton = _bulat(data.get('karton') or 0, 'Jumlah karton')
    if karton and untuk_development(batch):
        raise HasilError(f'WO {JENIS_SPK[batch.jenis_spk]} tidak menghasilkan barang jadi, isi karton dengan 0')
    fg = Decimal(karton * (batch.isi_karton or 1))
    rec.production_date = datetime.combine(tgl, time())
    rec.shift = str(shift)
    rec.karton, rec.quantity_good, rec.quantity_produced = karton, fg, fg
    rec.shift_leader = (data.get('shift_leader') or '').strip()[:150] or None
    rec.operator_nama = (data.get('operator') or '').strip()[:300] or None
    rec.notes = (data.get('catatan') or '').strip() or None
    return fg


def efisiensi_batch(batch_id):
    from models.efisiensi_mesin import MachineEfficiency
    return MachineEfficiency.query.filter_by(production_batch_id=batch_id).order_by(
        MachineEfficiency.tanggal, MachineEfficiency.shift).all()


def segarkan_shift(batch, tanggal, shift, user_id):
    """ShiftProduction feeds the dashboards and older reports: output from the shift result, the rest from the
    efficiency report. Either may come first; without both the row goes away."""
    from models.efisiensi_mesin import MachineEfficiency
    from models.ews import EWSPrediction
    from models.production import ProductionRecord, ShiftProduction
    db.session.flush()
    shift = int(shift)
    rec = ProductionRecord.query.filter_by(production_batch_id=batch.id, status='posted', shift=str(shift),
                                           production_date=datetime.combine(tanggal, time())).all()
    ef = MachineEfficiency.query.filter_by(production_batch_id=batch.id, tanggal=tanggal, shift=shift).first()
    sp = ShiftProduction.query.filter_by(production_batch_id=batch.id, production_date=tanggal,
                                         shift=f'shift_{shift}').first()
    if not rec and not ef:
        if sp:
            EWSPrediction.query.filter_by(shift_production_id=sp.id).delete()
            db.session.delete(sp)
            db.session.flush()
        return
    baru = sp is None
    sp = sp or ShiftProduction(created_by=user_id)
    fg = sum((_d(r.quantity_good) for r in rec), NOL)
    jam, rinci = _d(ef.jam_shift) if ef else Decimal(8), (ef.downtime_rinci or []) if ef else []
    henti, efisien = (ef.downtime_menit, _d(ef.efisiensi)) if ef else (0, NOL)
    menit = int(jam * 60)
    per = {k: sum(d['menit'] for d in rinci if d['kategori'] == k) for k in KATEGORI_DOWNTIME}
    mulai, selesai = JAM_SHIFT[shift]
    pakai = lambda n: min(round(n / menit * 100, 2), 999) if menit else 0       # noqa: E731
    nilai = dict(
        production_date=tanggal, shift=f'shift_{shift}', shift_start=mulai, shift_end=selesai,
        machine_id=ef.machine_id if ef else batch.machine_id, product_id=batch.work_order.product_id,
        work_order_id=batch.work_order_id, batch_number=batch.batch_number, production_batch_id=batch.id,
        target_quantity=(_d(ef.kapasitas_per_jam) * jam if ef else NOL) or batch.planned_qty,
        actual_quantity=ef.output_mesin if ef else fg, good_quantity=fg, uom=batch.work_order.uom,
        planned_runtime=menit, actual_runtime=menit - henti, downtime_minutes=henti,
        machine_speed=int(_d(ef.speed)) if ef else 0, downtime_mesin=per['Mesin'], downtime_operator=per['Operator'],
        downtime_material=per['Material'], downtime_design=per['Desain'], downtime_others=per['Lainnya'],
        idle_time=per['Terencana'], loss_mesin=pakai(per['Mesin']), loss_operator=pakai(per['Operator']),
        loss_material=pakai(per['Material']), loss_design=pakai(per['Desain']), loss_others=pakai(per['Lainnya']),
        efficiency_rate=min(efisien, Decimal('999')), quality_rate=100, oee_score=min(efisien, Decimal('999')),
        pack_per_carton=batch.isi_karton or 0,
        issues='; '.join(f"{d['keterangan'] or d['kategori']} {d['menit']} menit" for d in rinci) or None,
        notes='\n'.join(x for x in [*(r.notes for r in rec), ef.catatan if ef else None] if x) or None,
        status='completed')
    for k, v in nilai.items():
        setattr(sp, k, v)
    if baru:
        db.session.add(sp)
    db.session.flush()


def isi_efisiensi(ef, batch, data, user_id):
    """Fill one efficiency row. It stands apart from output and stock, so a closed batch may still get one."""
    from models.efisiensi_mesin import MachineEfficiency
    if batch.status in ('draft', 'cancelled'):
        raise HasilError(f'WO {batch.nomor_spk} belum diterbitkan atau sudah dibatalkan', 409)
    tgl, shift = _tanggal(data.get('tanggal'), 'Tanggal'), _bulat(data.get('shift'), 'Shift')
    if shift not in JAM_SHIFT:
        raise HasilError('Shift harus 1, 2, atau 3')
    jam = _angka(data.get('jam_shift') or 8, 'Jam shift')
    if not 0 < jam <= 24:
        raise HasilError('Jam shift harus antara 1 dan 24')
    mesin = _angka(data.get('output_mesin'), 'Output mesin')
    rinci, menit = _downtime(data.get('downtime'), jam)
    lain = MachineEfficiency.query.filter(MachineEfficiency.id != (ef.id or 0), MachineEfficiency.tanggal == tgl,
                                          MachineEfficiency.shift == shift)
    if lain.filter(MachineEfficiency.production_batch_id == batch.id).first():
        raise HasilError(f'Efisiensi {batch.nomor_spk} shift {shift} tanggal {tgl:%d/%m/%Y} sudah diisi. '
                         'Ubah isian yang ada.', 409)
    # Two WOs may share a shift, but then they also share its hours.
    bersama = lain.filter(MachineEfficiency.machine_id == batch.machine_id).all() if batch.machine_id else []
    terpakai = sum((_d(x.jam_shift) for x in bersama), NOL)
    if bersama and terpakai + jam > 12:
        raise HasilError(f'Mesin ini sudah terisi {float(terpakai):g} jam di shift itu untuk '
                         f'{", ".join(x.batch.nomor_spk for x in bersama)}. Bagi jam shift-nya antar WO.', 409)
    kapasitas = kapasitas_mesin(batch)
    efisien = round(mesin / (kapasitas * jam) * 100, 2) if kapasitas else None
    if efisien is not None and efisien > 1000:
        raise HasilError(f'Efisiensi {float(efisien):.0f}% tidak masuk akal. Periksa output mesin atau kapasitas mesin '
                         'di Setelan Produksi.')
    lama = (ef.tanggal, ef.shift) if ef.id else None
    ef.tanggal, ef.shift, ef.production_batch_id, ef.machine_id = tgl, shift, batch.id, batch.machine_id
    ef.jam_shift, ef.output_mesin, ef.speed = jam, mesin, _angka(data.get('speed'), 'Speed', True)
    ef.kapasitas_per_jam, ef.efisiensi = kapasitas or None, efisien
    ef.jumlah_orang = _bulat(data.get('jumlah_orang'), 'Jumlah orang', True)
    ef.downtime_rinci, ef.downtime_menit = rinci, menit
    ef.catatan = (data.get('catatan') or '').strip() or None
    ef.updated_by = user_id
    if not ef.id:
        ef.created_by = user_id
        db.session.add(ef)
    segarkan_shift(batch, tgl, shift, user_id)
    if lama and lama != (tgl, shift):
        segarkan_shift(batch, *lama, user_id)


def _buat_to(rec, batch, user_id):
    from models.spk_batch import FGTransferOrder
    from utils.helpers import generate_number
    to = FGTransferOrder(
        nomor=generate_number('TO-FG', FGTransferOrder, 'nomor', style='ringkas', tanggal=rec.production_date.date()),
        production_record_id=rec.id, production_batch_id=batch.id, product_id=batch.work_order.product_id,
        quantity=rec.quantity_good, karton=rec.karton, status='menunggu', from_location_id=lokasi_staging().id,
        to_location_id=lokasi_barang_jadi().id, created_by=user_id)
    db.session.add(to)
    db.session.flush()
    return to


def _segarkan(batch):
    """Jumlah berjalan di batch dan SPK induknya, dihitung ulang dari isian."""
    db.session.flush()
    isian = isian_batch(batch.id)
    batch.realized_qty = sum((_d(r.quantity_good) for r in isian), NOL)
    if not batch.admin_closed:
        batch.status = 'in_progress' if isian else 'approved'
    _segarkan_wo(batch.work_order)


def _segarkan_wo(wo):
    from models.batch_scheduling import ProductionBatch
    from models.production import ProductionRecord
    db.session.flush()
    semua = ProductionRecord.query.filter_by(work_order_id=wo.id, status='posted').all()
    wo.quantity_good = sum((_d(r.quantity_good) for r in semua), NOL)
    wo.quantity_produced = sum((_d(r.quantity_produced) for r in semua), NOL)
    db.session.flush()
    aktif = ProductionBatch.query.filter(ProductionBatch.work_order_id == wo.id,
                                         ProductionBatch.status != 'cancelled').all()
    lama = wo.status
    # Closing every WO finishes the SPK only when they cover it; the rest may still get a WO.
    cukup = _d(wo.quantity) * (1 - _d(pengaturan()['toleransi']) / 100)
    if aktif and all(b.admin_closed for b in aktif) and sum(_d(b.planned_qty) for b in aktif) >= cukup:
        wo.status = 'completed'
        wo.actual_end_date = wo.actual_end_date or datetime.utcnow()
    elif semua or any(b.admin_closed for b in aktif):
        wo.status = 'in_progress'
        wo.actual_start_date = wo.actual_start_date or datetime.utcnow()
        wo.actual_end_date = None
    else:
        wo.status = 'released'          # without WO too: cancelling an SPK is a decision of its own
    if lama != wo.status:
        db.session.flush()


def _nomor_dan_ed(batch, data):
    _atur_nomor(batch, data.get('batch_number'))
    ed = data.get('expiry_date')
    batch.expiry_date = _tanggal(ed, 'ED', boleh_depan=True) if ed else None
    from models.warehouse import Inventory
    Inventory.query.filter_by(product_id=batch.work_order.product_id, batch_number=batch.batch_number).update(
        {'expiry_date': batch.expiry_date}, synchronize_session='fetch')


def catat_hasil(batch, data, user_id):
    from models.production import ProductionRecord
    _cek_terbuka(batch)
    rec = ProductionRecord(work_order_id=batch.work_order_id, product_id=batch.work_order.product_id,
                           machine_id=batch.machine_id, production_batch_id=batch.id, uom=batch.work_order.uom,
                           quantity_scrap=0, quantity_rework=0, status='posted', created_by=user_id)
    fg = _isi_record(rec, batch, data)
    for ada in ProductionRecord.query.filter_by(production_batch_id=batch.id, status='posted', shift=rec.shift,
                                                production_date=rec.production_date).all():
        # Yang TO-nya sudah diterima gudang tidak bisa ditambah, jadi susulannya isian baru.
        to = to_terakhir(ada.id)
        if not to or to.status != 'dikonfirmasi':
            raise HasilError(f'Shift {rec.shift} tanggal {rec.production_date:%d/%m/%Y} sudah diisi untuk batch ini. '
                             'Ubah isian yang ada.', 409)
    _nomor_dan_ed(batch, data)
    db.session.add(rec)
    segarkan_shift(batch, rec.production_date.date(), rec.shift, user_id)
    to = None
    if fg > 0:
        _gerak_fg(batch, lokasi_staging(), fg, 'in', 'stock_in', 'production_record', rec.id, batch.batch_number,
                  user_id, f'Hasil produksi {batch.nomor_spk} shift {rec.shift}, menunggu gudang')
        to = _buat_to(rec, batch, user_id)
    _segarkan(batch)
    return rec, to


def ubah_hasil(rec, data, user_id):
    """Koreksi isian shift. FG hanya bisa berubah selama belum diterima gudang."""
    from models.batch_scheduling import ProductionBatch
    from models.production import ProductionRecord
    batch = db.session.get(ProductionBatch, rec.production_batch_id)
    _cek_terbuka(batch)
    lama, to = _d(rec.quantity_good), to_terakhir(rec.id)
    kapan = (rec.production_date, rec.shift)
    fg = _isi_record(rec, batch, data)
    if kapan != (rec.production_date, rec.shift) and ProductionRecord.query.filter(
            ProductionRecord.id != rec.id, ProductionRecord.production_batch_id == batch.id,
            ProductionRecord.status == 'posted', ProductionRecord.shift == rec.shift,
            ProductionRecord.production_date == rec.production_date).first():
        raise HasilError(f'Shift {rec.shift} tanggal {rec.production_date:%d/%m/%Y} sudah diisi untuk batch ini', 409)
    if to and to.status == 'dikonfirmasi' and fg != lama:
        raise HasilError(f'{to.nomor} sudah dikonfirmasi gudang. Hasil lebih sedikit: gudang membatalkan TO-nya dulu. '
                         'Hasil lebih banyak: simpan tambahannya sebagai isian baru.', 409)
    _nomor_dan_ed(batch, data)
    if fg != lama:
        _gerak_fg(batch, lokasi_staging(), abs(fg - lama), 'in' if fg > lama else 'out', 'adjustment',
                  'production_record', rec.id, batch.batch_number, user_id,
                  f'Koreksi hasil {batch.nomor_spk} shift {rec.shift}')
    if to and to.status in TO_TERBUKA:
        if fg > 0:
            if fg != lama:
                to.quantity, to.karton, to.status, to.fisik_karton = fg, rec.karton, 'menunggu', None
        else:
            to.status, to.catatan = 'dibatalkan', 'Hasil dikoreksi menjadi 0'
    elif fg > 0 and not (to and to.status == 'dikonfirmasi'):
        to = _buat_to(rec, batch, user_id)
    segarkan_shift(batch, rec.production_date.date(), rec.shift, user_id)
    if kapan != (rec.production_date, rec.shift):
        segarkan_shift(batch, kapan[0].date(), kapan[1], user_id)
    _segarkan(batch)
    return rec, to


def batalkan_hasil(rec, alasan, user_id):
    from models.batch_scheduling import ProductionBatch
    batch = db.session.get(ProductionBatch, rec.production_batch_id)
    _cek_terbuka(batch)
    if not alasan:
        raise HasilError('Tulis alasan pembatalannya')
    to = to_terakhir(rec.id)
    if to and to.status == 'dikonfirmasi':
        raise HasilError(f'{to.nomor} sudah dikonfirmasi gudang. Gudang perlu membatalkan TO itu dulu.', 409)
    if _d(rec.quantity_good) > 0:
        _gerak_fg(batch, lokasi_staging(), _d(rec.quantity_good), 'out', 'adjustment', 'production_record', rec.id,
                  batch.batch_number, user_id, f'Pembatalan hasil {batch.nomor_spk}: {alasan}')
    if to and to.status in TO_TERBUKA:
        to.status, to.catatan = 'dibatalkan', alasan
    rec.status = 'cancelled'
    segarkan_shift(batch, rec.production_date.date(), rec.shift, user_id)
    rec.notes = f'{rec.notes or ""}\n[DIBATALKAN] {alasan}'.strip()
    _segarkan(batch)
    return batch


# ───────────────────────── transfer order ─────────────────────────
def konfirmasi_to(to, fisik, user_id):
    from models.warehouse import WarehouseLocation
    if to.status not in TO_TERBUKA:
        raise HasilError(f'{to.nomor} sudah {to.status}', 409)
    fisik = _bulat(fisik, 'Hitung fisik')
    if fisik < to.karton:
        raise HasilError(f'Fisik {fisik} karton, kurang {to.karton - fisik}. Minta produksi menambah, lalu konfirmasi '
                         'setelah jumlahnya pas.')
    if fisik > to.karton:
        raise HasilError(f'Fisik {fisik} karton, lebih {fisik - to.karton}. Batalkan TO supaya produksi mengoreksi '
                         'hasilnya.')
    asal, tujuan = (db.session.get(WarehouseLocation, i) for i in (to.from_location_id, to.to_location_id))
    ket = f'{to.nomor} dikonfirmasi gudang'
    _gerak_fg(to.batch, asal, _d(to.quantity), 'out', 'transfer', 'fg_transfer_order', to.id, to.nomor, user_id, ket)
    _gerak_fg(to.batch, tujuan, _d(to.quantity), 'in', 'transfer', 'fg_transfer_order', to.id, to.nomor, user_id, ket)
    to.status, to.fisik_karton = 'dikonfirmasi', fisik
    to.confirmed_by, to.confirmed_at = user_id, datetime.utcnow()


def minta_tambah(to, fisik, catatan):
    if to.status not in TO_TERBUKA:
        raise HasilError(f'{to.nomor} sudah {to.status}', 409)
    fisik = _bulat(fisik, 'Hitung fisik')
    if fisik >= to.karton:
        raise HasilError('Minta tambah hanya kalau hitungan fisiknya kurang dari jumlah TO')
    to.status, to.fisik_karton, to.catatan = 'kurang', fisik, (catatan or '').strip() or None


def batal_to(to, alasan, user_id, fisik=None):
    """Kembali ke staging; produksi mengoreksi hasil shift-nya lalu terbit TO baru."""
    from models.warehouse import WarehouseLocation
    if to.status == 'dibatalkan':
        raise HasilError(f'{to.nomor} sudah dibatalkan', 409)
    if not alasan:
        raise HasilError('Tulis alasan pembatalannya')
    if to.batch.admin_closed:
        raise HasilError(f'Batch {to.batch.batch_number} sudah ditutup. Admin produksi perlu membukanya lewat Koreksi '
                         'dulu.', 409)
    if to.status == 'dikonfirmasi':
        asal, tujuan = (db.session.get(WarehouseLocation, i) for i in (to.to_location_id, to.from_location_id))
        ket = f'{to.nomor} dibatalkan: {alasan}'
        for lok, arah in ((asal, 'out'), (tujuan, 'in')):
            _gerak_fg(to.batch, lok, _d(to.quantity), arah, 'transfer', 'fg_transfer_order', to.id, to.nomor,
                      user_id, ket)
    to.status, to.catatan = 'dibatalkan', alasan
    if fisik not in (None, ''):
        to.fisik_karton = _bulat(fisik, 'Hitung fisik')


def perlu_koreksi(batch_id):
    """Isian yang TO-nya dibatalkan gudang dan belum dikoreksi produksi."""
    out = []
    for r in isian_batch(batch_id):
        to = to_terakhir(r.id)
        if to and to.status == 'dibatalkan' and _d(r.quantity_good) > 0:
            out.append(r)
    return out


# ───────────────────────── konsumsi & tutup batch ─────────────────────────
def pengaturan():
    from utils.helpers import get_setting_value
    return {'toleransi': float(get_setting_value('produksi.toleransi_tutup_spk', 10)),
            'batas_waste': float(get_setting_value('produksi.batas_waste', 2))}


def _kunci(b):
    return f"m{b['material_id']}" if b.get('material_id') else f"p{b.get('product_id')}"


def _tercatat(batch_id):
    """Yang sudah dibukukan pencatatan akhir bulan: {kunci: (qty, nilai)}, nilai FG."""
    per, fg = {}, NOL
    for p in penutupan(batch_id, 'akhir_bulan'):
        fg += _d(p.nilai_fg)
        for i in p.items:
            q, n = per.get(_kunci({'material_id': i.material_id, 'product_id': i.product_id}), (NOL, NOL))
            per[_kunci({'material_id': i.material_id, 'product_id': i.product_id})] = (q + _d(i.aktual), n + _d(i.nilai))
    return per, fg


def usulan_lot(material_id, product_id, qty):
    """Lot paling lama dulu sampai cukup. (lots, kekurangan)"""
    from routes.material_usage import lot_siap_pakai
    sisa, out = qty, []
    for s in lot_siap_pakai(material_id, product_id):
        if sisa <= 0:
            break
        if not s['lot']:
            continue
        ambil = min(sisa, s['tersedia'])
        out.append({'location_id': s['location_id'], 'lot': s['lot'], 'qty': float(ambil)})
        sisa -= ambil
    return out, max(sisa, NOL)


def acuan_tutup(batch):
    """Isi awal layar tutup batch: teoritis, usulan aktual, lot, dan draft yang tersimpan."""
    from routes.material_usage import bahan_kimia
    bom, baris = bom_per_pack(batch.work_order.product_id, batch.work_order.bom_id)
    fg, dev = total_fg(batch.id), untuk_development(batch)
    sudah, _ = _tercatat(batch.id)
    # Larutan selalu dibuat satu tangki penuh walaupun kartonnya dibulatkan ke bawah.
    setangki = (_d(batch.larutan) / _d(batch.larutan_per_karton) * (batch.isi_karton or 1)
                if batch.larutan and _d(batch.larutan_per_karton) > 0 else None)
    out = []
    for b in baris:
        teoritis = NOL if dev else (fg * b['per_pack']).quantize(Decimal('0.0001'))
        kimia = bahan_kimia(b['material_id'])
        saran = (setangki * b['per_pack']).quantize(Decimal('0.0001')) if kimia and setangki else teoritis
        q = sudah.get(b['bom_key'], (NOL, NOL))[0]
        saran = max(saran, q)
        out.append({**b, 'per_pack': float(b['per_pack']), 'teoritis': float(teoritis), 'saran': float(saran),
                    'larutan': bool(kimia), 'sudah_dicatat': float(q),
                    'sumber': 'Area Produksi + Gudang Chemical' if kimia else 'Area Produksi',
                    'lots': usulan_lot(b['material_id'], b['product_id'], saran - q)[0]})
    return {'bom_number': bom.bom_number if bom else None, 'bahan': out, 'draft': batch.draft_konsumsi}


def _baca_baris(batch, masuk, fg):
    """Validasi isian konsumsi; tiap baris BOM harus terisi (atau diganti bahan lain)."""
    from models.product import Material, Product
    dev = untuk_development(batch)
    _, bom = bom_per_pack(batch.work_order.product_id, batch.work_order.bom_id)
    if not bom and not dev:
        raise HasilError('Produk SPK ini belum punya BOM aktif, pemakaian teoritisnya tidak bisa dihitung')
    per_bom = {b['bom_key']: b for b in bom}
    sudah, _ = _tercatat(batch.id)
    rows, terisi, lihat = [], set(), set()
    for p in masuk or []:
        mid, pid = p.get('material_id') or None, p.get('product_id') or None
        barang = db.session.get(Material, mid) if mid else db.session.get(Product, pid) if pid else None
        if not barang:
            raise HasilError('Ada baris bahan yang barangnya belum dipilih')
        k = _kunci({'material_id': mid, 'product_id': pid})
        if k in lihat:
            raise HasilError(f'{barang.name} tertulis dua kali. Gabungkan di satu baris, lotnya boleh lebih dari satu.')
        lihat.add(k)
        bk = p.get('bom_key') or None
        if bk and (bk not in per_bom or bk in terisi):
            raise HasilError(f'{barang.name}: baris BOM-nya tidak dikenali, muat ulang halaman')
        if bk:
            terisi.add(bk)
        aktual = _angka(p.get('aktual'), f'Aktual {barang.name}').quantize(Decimal('0.0001'))
        q_lalu, n_lalu = sudah.pop(k, (NOL, NOL))
        if aktual < q_lalu:
            raise HasilError(f'{barang.name}: aktual {float(aktual):g} lebih kecil dari yang sudah dicatat akhir bulan '
                             f'({float(q_lalu):g})')
        lots = []
        for l in p.get('lots') or []:
            q = _angka(l.get('qty') or 0, f'Jumlah lot {barang.name}').quantize(Decimal('0.0001'))
            if q > 0:
                if not (l.get('lot') or '').strip() or not l.get('location_id'):
                    raise HasilError(f'{barang.name}: nomor lot belum dipilih')
                lots.append({'location_id': int(l['location_id']), 'lot': l['lot'].strip(), 'qty': float(q)})
        jumlah = sum((_d(l['qty']) for l in lots), NOL)
        if aktual > q_lalu and not lots:
            raise HasilError(f'{barang.name} belum punya nomor lot. Batch baru bisa ditutup setelah semua lot dipilih.')
        if jumlah != aktual - q_lalu:
            raise HasilError(f'{barang.name}: jumlah lot {float(jumlah):g}, seharusnya {float(aktual - q_lalu):g}')
        teoritis = (fg * per_bom[bk]['per_pack']).quantize(Decimal('0.0001')) if bk and not dev else NOL
        rows.append({'material_id': mid, 'product_id': pid, 'item_name': barang.name, 'uom': barang.primary_uom,
                     'bom_key': bk, 'teoritis': teoritis, 'aktual': aktual, 'baru': aktual - q_lalu,
                     'nilai_lalu': n_lalu, 'lots': lots})
    kosong = [b['nama'] for b in bom if b['bom_key'] not in terisi]
    if kosong and not dev:
        raise HasilError('Aktual belum diisi untuk: ' + ', '.join(kosong) + '. Isi 0 kalau memang tidak terpakai.')
    if sudah:
        raise HasilError('Bahan yang sudah dicatat akhir bulan tidak boleh dihapus dari daftar')
    return rows


def _akun_global(kunci, nama):
    from models.finance import GlobalAccountDefault
    g = GlobalAccountDefault.query.filter_by(transaction_key=kunci).first()
    if not g or not g.account_id:
        raise HasilError(f'Akun {nama} belum diatur. Minta Finance menyetel "{kunci}" di Pengaturan Akun.')
    return g.account_id


def _akun_produk(batch, slot, nama):
    from utils.finance_helpers import resolve_account
    try:
        akun = resolve_account(slot, product_id=batch.work_order.product_id, material_id=None, category_id=None)
    except ValueError:
        akun = None
    if not akun:
        raise HasilError(f'Akun {nama} untuk {batch.work_order.product.name} belum diatur')
    return akun


def _jurnal(doc, batch, baris, user_id):
    """baris: [(akun, nilai, keterangan)] positif = debit; lawannya Barang Dalam Proses."""
    from models.approval_workflow import PendingJournalEntry
    from utils.finance_helpers import is_period_locked, post_pending_journal
    if is_period_locked(doc.tanggal, transaction_type='journal_entry'):
        raise HasilError(f'Periode {doc.tanggal:%Y-%m} sudah ditutup Finance', 409)
    baris = [(a, round(_d(n), 2), k) for a, n, k in baris if round(_d(n), 2) != 0]
    if not baris:
        return
    total = sum(n for _, n, _ in baris)
    if total:
        baris.append((_akun_global('wip_persediaan', 'Persediaan Barang Dalam Proses'), -total, 'Keluar dari BDP'))
    ref = batch.nomor_spk
    lines = [{'account_id': a, 'debit': float(max(n, 0)), 'credit': float(max(-n, 0)),
              'description': f'{k} - {ref} ({batch.batch_number})'} for a, n, k in baris]
    debit = sum(l['debit'] for l in lines)
    judul = 'Tutup batch' if doc.jenis == 'tutup' else 'Konsumsi akhir bulan'
    p = PendingJournalEntry(workflow_id=None, entry_date=doc.tanggal, description=f'{judul} {ref}', reference=ref,
                            lines=lines, total_debit=debit, total_credit=debit, created_by=user_id)
    db.session.add(p)
    db.session.flush()
    post_pending_journal(p.id, posted_by_user_id=user_id, reference_type='batch_closing', reference_id=doc.id)


def _bukukan(batch, jenis, rows, fg, tanggal, user_id):
    """Potong lot, hitung biaya FG / waste / development, jurnal, dan nilai stok barang jadi."""
    from models.spk_batch import BatchClosing, BatchClosingItem
    from models.warehouse import Inventory
    from routes.material_usage import PakaiError, buat_pemakaian_lot
    dev = untuk_development(batch)
    doc = BatchClosing(production_batch_id=batch.id, jenis=jenis, tanggal=tanggal, total_fg=fg, created_by=user_id)
    try:
        u, biaya = buat_pemakaian_lot(rows, user_id, tanggal, batch.work_order_id, batch.id,
                                      f'{"Tutup batch" if jenis == "tutup" else "Akhir bulan"} {batch.nomor_spk}')
    except PakaiError as e:
        raise HasilError(str(e), getattr(e, 'status', 400))
    doc.material_usage_id = u.id if u else None
    _, fg_lalu = _tercatat(batch.id)
    lama = (BatchClosing.query.filter_by(production_batch_id=batch.id, jenis='tutup', status='cancelled')
            .order_by(BatchClosing.id.desc()).first())

    total = waste = NOL
    for r, n in zip(rows, biaya):
        nilai = _d(n)
        semua = nilai + r['nilai_lalu']
        total += semua
        lebih = max(r['aktual'] - r['teoritis'], NOL) if r['bom_key'] and not dev else NOL
        nw = (semua * lebih / r['aktual']).quantize(Decimal('0.01')) if lebih else NOL
        if fg <= 0 and not dev:
            nw = semua                                      # batch gagal, tidak ada FG yang menanggung
        waste += nw
        doc.items.append(BatchClosingItem(
            material_id=r['material_id'], product_id=r['product_id'], nama=r['item_name'][:255], uom=r['uom'],
            bom_key=r['bom_key'], teoritis=r['teoritis'], aktual=r['baru'],
            waste=(r['aktual'] - r['teoritis']) if r['bom_key'] and not dev else 0, nilai=nilai, nilai_waste=nw,
            lots=r['lots']))
    db.session.add(doc)
    db.session.flush()

    if dev:
        doc.nilai_development = total
        _jurnal(doc, batch, [(_akun_global('beban_development', 'beban development (R&D)'), total,
                              f'SPK {JENIS_SPK[batch.jenis_spk]}')] if total else [], user_id)
        return doc
    nilai_fg = total - waste
    doc.nilai_fg, doc.nilai_waste = nilai_fg - fg_lalu, waste
    doc.nilai_satuan = nilai_fg / fg if fg > 0 else 0
    baris = []
    if doc.nilai_fg:
        baris.append((_akun_produk(batch, 'akun_persediaan_id', 'persediaan'), doc.nilai_fg, 'Barang jadi'))
    if waste:
        baris.append((_akun_global('beban_waste_produksi', 'biaya waste produksi'), waste, 'Waste bahan'))
    # Koreksi setelah sebagian barang terkirim: HPP kiriman itu memakai nilai lama,
    # selisihnya dipindah dari persediaan ke HPP.
    if lama and fg > 0 and _d(lama.nilai_satuan):
        ada = db.session.query(db.func.coalesce(db.func.sum(Inventory.quantity_on_hand), 0)).filter_by(
            product_id=batch.work_order.product_id, batch_number=batch.batch_number, is_active=True).scalar()
        geser = ((fg - _d(ada)) * (_d(doc.nilai_satuan) - _d(lama.nilai_satuan))).quantize(Decimal('0.01'))
        if fg > _d(ada) and geser:
            baris += [(_akun_produk(batch, 'akun_hpp_id', 'HPP'), geser, 'Penyesuaian HPP barang terkirim'),
                      (_akun_produk(batch, 'akun_persediaan_id', 'persediaan'), -geser, 'Penyesuaian HPP barang terkirim')]
    _jurnal(doc, batch, baris, user_id)
    _nilai_ulang(batch, doc.nilai_satuan)
    return doc


def tutup(batch, masuk, tanggal, user_id, abaikan_toleransi=False):
    _cek_terbuka(batch)
    koreksi = perlu_koreksi(batch.id)
    if koreksi:
        raise HasilError('Hasil shift ' + ', '.join(f'{r.shift} ({r.production_date:%d/%m})' for r in koreksi)
                         + ' dibatalkan gudang dan belum dikoreksi. Koreksi dulu sebelum menutup batch.', 409)
    isian = isian_batch(batch.id)
    tgl = _tanggal(tanggal, 'Tanggal tutup')
    if isian and tgl < isian[-1].production_date.date():
        raise HasilError('Tanggal tutup tidak boleh sebelum tanggal hasil produksi terakhir')
    fg, target = total_fg(batch.id), _d(batch.planned_qty)
    rows = _baca_baris(batch, masuk, fg)
    if target > 0 and not untuk_development(batch) and not abaikan_toleransi:
        selisih, batas = float((fg - target) / target * 100), pengaturan()['toleransi']
        if abs(selisih) > batas:
            q = lambda v: f'{float(v):,.0f}'.replace(',', '.')       # noqa: E731
            d = lambda v: f'{v:g}'.replace('.', ',')                 # noqa: E731
            raise HasilError(f'Total FG {q(fg)} dari target {q(target)}, {"lebih" if selisih > 0 else "kurang"} '
                             f'{d(round(abs(selisih), 1))}%. Batas toleransinya {d(batas)}%.', 409, 'toleransi')
    doc = _bukukan(batch, 'tutup', rows, fg, tgl, user_id)
    batch.draft_konsumsi = None
    batch.status, batch.admin_closed = 'completed', True
    batch.admin_closed_at, batch.admin_closed_by = datetime.utcnow(), user_id
    _segarkan(batch)
    return doc


def buka(batch, alasan, user_id):
    """Koreksi batch tertutup, hanya di bulan yang sama. Isian lamanya jadi draft."""
    from routes.material_usage import PakaiError, batalkan_pemakaian
    from utils.finance_helpers import is_period_locked, reverse_accounting_entries
    from utils.timezone import get_local_today
    doc = next(iter(penutupan(batch.id, 'tutup')), None)
    if not batch.admin_closed or not doc:
        raise HasilError('Batch ini belum ditutup', 409)
    if not alasan:
        raise HasilError('Tulis alasan koreksinya')
    hari_ini = get_local_today()
    if (doc.tanggal.year, doc.tanggal.month) != (hari_ini.year, hari_ini.month):
        raise HasilError(f'Batch ini ditutup {doc.tanggal:%d/%m/%Y}. Koreksi hanya untuk bulan yang sama.', 409)
    if is_period_locked(doc.tanggal, transaction_type='journal_entry'):
        raise HasilError(f'Periode {doc.tanggal:%Y-%m} sudah ditutup Finance', 409)
    reverse_accounting_entries('batch_closing', doc.id, doc.tanggal, user_id,
                               description=f'Koreksi tutup batch {batch.nomor_spk}')
    if doc.material_usage:
        try:
            batalkan_pemakaian(doc.material_usage, user_id, f'Koreksi {batch.nomor_spk}: {alasan}')
        except PakaiError as e:
            raise HasilError(str(e), getattr(e, 'status', 400))
    sudah, _ = _tercatat(batch.id)
    batch.draft_konsumsi = [
        {'material_id': i.material_id, 'product_id': i.product_id, 'nama': i.nama, 'uom': i.uom, 'bom_key': i.bom_key,
         'aktual': float(_d(i.aktual) + sudah.get(_kunci({'material_id': i.material_id, 'product_id': i.product_id}),
                                                  (NOL, NOL))[0]), 'lots': i.lots or []} for i in doc.items]
    doc.status, doc.alasan_batal = 'cancelled', alasan
    batch.admin_closed, batch.admin_closed_at, batch.admin_closed_by = False, None, None
    _segarkan(batch)


def akhir_bulan(tanggal, user_id, simpan=False):
    """Konsumsi teoritis untuk FG yang sudah jadi pada batch yang masih berjalan.

    simpan=False hanya menghitung. Lot diambil yang paling lama; batch yang
    stoknya kurang dilewati dan dilaporkan.
    """
    from models.batch_scheduling import ProductionBatch
    tgl = _tanggal(tanggal, 'Tanggal')
    hasil = []
    for batch in ProductionBatch.query.filter_by(jenis_spk='produksi', status='in_progress',
                                                 admin_closed=False).order_by(ProductionBatch.id).all():
        fg = total_fg(batch.id, tgl)
        lalu = penutupan(batch.id, 'akhir_bulan')
        if fg <= 0 or (lalu and _d(lalu[-1].total_fg) >= fg):
            continue
        info = {'batch_id': batch.id, 'nomor_spk': batch.nomor_spk, 'batch_number': batch.batch_number,
                'product_name': batch.work_order.product.name, 'total_fg': float(fg), 'uom': batch.work_order.uom,
                'masalah': None, 'tersimpan': False}
        hasil.append(info)
        _, bom = bom_per_pack(batch.work_order.product_id, batch.work_order.bom_id)
        if not bom:
            info['masalah'] = 'Belum ada BOM aktif'
            continue
        sudah, _ = _tercatat(batch.id)
        rows, kurang = [], []
        for b in bom:
            q_lalu, n_lalu = sudah.get(b['bom_key'], (NOL, NOL))
            teoritis = (fg * b['per_pack']).quantize(Decimal('0.0001'))
            aktual = max(teoritis, q_lalu)
            lots, sisa = usulan_lot(b['material_id'], b['product_id'], aktual - q_lalu)
            if sisa > 0:
                kurang.append(f"{b['nama']} kurang {float(sisa):g} {b['uom'] or ''}".rstrip())
            rows.append({'material_id': b['material_id'], 'product_id': b['product_id'], 'item_name': b['nama'],
                         'uom': b['uom'], 'bom_key': b['bom_key'], 'teoritis': teoritis, 'aktual': aktual,
                         'baru': aktual - q_lalu, 'nilai_lalu': n_lalu, 'lots': lots})
        if kurang:
            info['masalah'] = '; '.join(kurang)
        elif simpan:
            try:
                with db.session.begin_nested():
                    _bukukan(batch, 'akhir_bulan', rows, fg, tgl, user_id)
                info['tersimpan'] = True
            except HasilError as e:
                info['masalah'] = e.pesan
    return hasil


# ───────────────────────── release QC ─────────────────────────
def alasan_tolak_release(inv):
    """Pesan penolakan release untuk stok batch SPK, atau None kalau boleh.

    Batch harus sudah ditutup dan seluruh hasilnya sudah diterima gudang;
    sebagian batch tidak boleh dirilis (pemilik 2026-12-21).
    """
    from models.batch_scheduling import ProductionBatch
    from models.spk_batch import FGTransferOrder
    from utils.batch_internal import menunggu
    if inv and menunggu(inv.batch_number):
        return 'Isi nomor batch internal di menu QC > Batch Barang Masuk. Stoknya lepas sendiri setelah itu.'
    if not inv or not inv.product_id or not inv.batch_number:
        return None
    b = ProductionBatch.query.filter_by(batch_number=inv.batch_number).first()
    if not b or not b.jenis_spk or b.work_order.product_id != inv.product_id:
        return None
    sebab = []
    if not b.admin_closed:
        sebab.append('batch belum ditutup')
    tunggu = FGTransferOrder.query.filter(FGTransferOrder.production_batch_id == b.id,
                                          FGTransferOrder.status.in_(TO_TERBUKA)).order_by(FGTransferOrder.id).all()
    if tunggu:
        sebab.append(', '.join(t.nomor for t in tunggu) + ' belum dikonfirmasi gudang')
    zona = getattr(getattr(inv, 'location', None), 'zone', None)
    if zona is not None and zona.zone_type == 'staging' and not tunggu:
        sebab.append('stoknya masih di Staging FG')
    return f'{b.batch_number} belum bisa direlease: ' + ' dan '.join(sebab) + '.' if sebab else None
