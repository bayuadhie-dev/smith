"""SPK per batch: setelan, terbit SPK, hasil shift, tutup batch, terima barang jadi, release, laporan.

Aturannya di utils/hasil_batch.py; di sini hanya bentuk permintaan dan jawabannya.
"""
import math
import re
from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO

from flask import Blueprint, jsonify, request, send_file
from flask_jwt_extended import get_jwt_identity, jwt_required

from models import db
from models.batch_scheduling import ProductionBatch, ProductionRecipe
from models.product import Material, Product
from models.production import Machine, ProductionRecord, WorkOrder
from models.spk_batch import FGTransferOrder, MixingTank, ProductProductionSetting
from utils import hasil_batch as hb
from utils.auth_decorators import require_permission
from utils.hasil_batch import HasilError, _angka, _bulat, _d, _tanggal

spk_batch_bp = Blueprint('spk_batch', __name__)

KODE_BAGIAN = ('EPD', 'CVT')
PPIC = ('work_orders.release',)
ADMIN = ('work_orders.complete', 'work_orders.edit')
LIHAT = ('work_orders.view', 'production.view')


@spk_batch_bp.errorhandler(HasilError)
def _tangani(e):
    db.session.rollback()
    return jsonify({'error': e.pesan, 'kode': e.kode}), e.status


def _uid():
    return int(get_jwt_identity())


def _isi():
    return request.get_json(silent=True) or {}


def _batch(bid, kunci=False):
    q = ProductionBatch.query.filter_by(id=bid)
    b = (q.with_for_update().populate_existing() if kunci else q).first()
    if not b or not b.jenis_spk:
        raise HasilError('SPK tidak ditemukan', 404)
    return b


def _iso(t):
    return t.isoformat()[:10] if t else None


def _f(v):
    return None if v is None else float(v)


# ───────────────────────── setelan ─────────────────────────
@spk_batch_bp.route('/setelan', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def setelan():
    per = {s.product_id: s for s in ProductProductionSetting.query.all()}
    resep = {}
    for r in ProductionRecipe.query.filter_by(is_active=True).order_by(ProductionRecipe.id).all():
        resep.setdefault(r.product_id, {})[r.machine_id] = r
    produk = Product.query.filter(Product.is_active.is_(True), Product.material_type == 'finished_goods').order_by(
        Product.name).all()
    return jsonify({
        **hb.pengaturan(),
        'tangki': [{'id': t.id, 'nama': t.nama, 'volume': _f(t.volume)} for t in
                   MixingTank.query.filter_by(is_active=True).order_by(MixingTank.id).all()],
        'mesin': [{'id': m.id, 'nama': m.name, 'kode': m.code, 'nomor': m.machine_number}
                  for m in Machine.query.filter_by(is_active=True).order_by(Machine.id).all()],
        'produk': [{
            'product_id': p.id, 'kode': p.code, 'nama': p.name, 'uom': p.primary_uom,
            'isi_karton': s.isi_karton if s and s.isi_karton else _isi_karton_master(p),
            'larutan_per_karton': _f(s.larutan_per_karton) if s else None, 'tank_id': s.tank_id if s else None,
            'umur_simpan_bulan': s.umur_simpan_bulan if s else None,
            'mesin': [{'machine_id': r.machine_id, 'kapasitas': _f(r.rate_per_hour), 'utama': bool(r.is_default)}
                      for r in resep.get(p.id, {}).values()],
        } for p in produk for s in [per.get(p.id)]]}), 200


def _isi_karton_master(p):
    m = re.fullmatch(r'\s*(\d+)(?:\.0+)?\s*', str(p.pack_per_karton or ''))
    return int(m.group(1)) if m and int(m.group(1)) > 0 else None


def _simpan_setting(kunci, nama, nilai, user_id):
    from models.settings import SystemSetting
    s = SystemSetting.query.filter_by(setting_key=kunci).first()
    if not s:
        s = SystemSetting(setting_key=kunci, setting_category='production', setting_name=nama, data_type='float')
        db.session.add(s)
    s.setting_value, s.updated_by = str(float(nilai)), user_id


def _resep(product_id, machine_id):
    return (ProductionRecipe.query.filter_by(product_id=product_id, machine_id=machine_id, is_active=True)
            .order_by(ProductionRecipe.is_default.desc(), ProductionRecipe.id.desc()).first())


@spk_batch_bp.route('/setelan', methods=['PUT'])
@jwt_required()
@require_permission(*PPIC)
def simpan_setelan():
    """Hanya baris yang dikirim yang berubah; tangki yang tidak dikirim tetap."""
    d, uid = _isi(), _uid()
    for kunci, k, nama in (('produksi.toleransi_tutup_spk', 'toleransi', 'Toleransi tutup SPK (%)'),
                           ('produksi.batas_waste', 'batas_waste', 'Batas waste per bahan (%)')):
        if k in d:
            n = _angka(d[k], nama)
            if n > 100:
                raise HasilError(f'{nama} paling besar 100')
            _simpan_setting(kunci, nama, n, uid)
    for t in d.get('tangki') or []:
        obj = db.session.get(MixingTank, t['id']) if t.get('id') else MixingTank()
        if not obj:
            raise HasilError('Tangki tidak ditemukan', 404)
        nama = (t.get('nama') or '').strip()
        if not nama:
            raise HasilError('Nama tangki belum diisi')
        obj.nama, obj.volume = nama[:100], _angka(t.get('volume'), f'Volume {nama}', True)
        obj.is_active = not t.get('hapus')
        db.session.add(obj)
    db.session.flush()
    for p in d.get('produk') or []:
        produk = db.session.get(Product, p.get('product_id'))
        if not produk:
            raise HasilError('Produk tidak ditemukan', 404)
        s = ProductProductionSetting.query.filter_by(product_id=produk.id).first() or ProductProductionSetting(
            product_id=produk.id)
        s.isi_karton = _bulat(p.get('isi_karton'), f'Isi karton {produk.name}', True) or None
        s.larutan_per_karton = _angka(p.get('larutan_per_karton'), f'Larutan per karton {produk.name}', True) or None
        s.umur_simpan_bulan = _bulat(p.get('umur_simpan_bulan'), f'Umur simpan {produk.name}', True) or None
        s.tank_id, s.updated_by = p.get('tank_id') or None, uid
        db.session.add(s)
        if 'mesin' not in p:
            continue
        kirim = {}
        for m in p['mesin']:
            if m.get('machine_id'):
                kirim[int(m['machine_id'])] = _angka(m.get('kapasitas'), f'Kapasitas {produk.name}', True) or 0
        for r in ProductionRecipe.query.filter_by(product_id=produk.id, is_active=True).all():
            if r.machine_id not in kirim:
                r.is_active, r.is_default = False, False
        for i, (mid, kap) in enumerate(kirim.items()):
            r = _resep(produk.id, mid)
            if not r:
                r = ProductionRecipe(product_id=produk.id, machine_id=mid, batch_size=0, is_default=False,
                                     is_active=True, created_by=uid)
                db.session.add(r)
            r.rate_per_hour, r.is_default = kap, i == 0
    db.session.commit()
    return setelan()


# ───────────────────────── terbitkan SPK ─────────────────────────
@spk_batch_bp.route('/pilihan', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def pilihan():
    from models.sales import SalesOrder
    so = (SalesOrder.query.filter(SalesOrder.status.in_(('confirmed', 'in_production', 'ready', 'partial')))
          .order_by(SalesOrder.id.desc()).limit(300).all())
    return jsonify({'jenis': [{'kode': k, 'nama': v} for k, v in hb.JENIS_SPK.items()], 'bagian': list(KODE_BAGIAN),
                    'sales_orders': [{
                        'id': s.id, 'nomor': s.order_number,
                        'customer': getattr(s.customer, 'company_name', None) if s.customer else None,
                        'items': [{'product_id': i.product_id, 'quantity': float(i.quantity or 0), 'uom': i.uom}
                                  for i in s.items]} for s in so]}), 200


@spk_batch_bp.route('/bom', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def pilihan_bom():
    """BOM yang bisa dipakai SPK produk ini: BOM utama dulu, lalu alternatifnya."""
    from models.production import BillOfMaterials as B
    rows = (B.query.filter(B.product_id == request.args.get('product_id', type=int),
                           db.or_(B.is_active.is_(True), B.is_alternate.is_(True)))
            .order_by(B.is_active.desc(), B.alternate_name).all())
    return jsonify({'bom': [{'id': b.id, 'nama': 'BOM utama' if b.is_active else b.alternate_name, 'utama': b.is_active,
                             'versi': b.version, 'nomor': b.bom_number, 'keterangan': b.notes} for b in rows]}), 200


def _bom_pilihan(produk, bom_id):
    """BOM alternatif yang dipilih PPIC; None = BOM utama."""
    from models.production import BillOfMaterials
    if not bom_id:
        return None
    b = db.session.get(BillOfMaterials, bom_id)
    if not b or b.product_id != produk.id or not (b.is_active or b.is_alternate):
        raise HasilError('BOM yang dipilih sudah tidak berlaku untuk produk ini. Pilih ulang BOM-nya.')
    return None if b.is_active else b


def _hari_kerja(machine_id, tgl):
    """Tanggal kerja berikutnya mulai dari tgl. Kalender kosong: semua hari dianggap kerja."""
    from models.batch_scheduling import GlobalCalendar
    from routes.batch_scheduling import resolve_effective_calendar
    if not GlobalCalendar.query.first():
        return tgl
    for n in range(60):
        t = tgl + timedelta(days=n)
        if resolve_effective_calendar(machine_id, t)['is_working_day']:
            return t
    return tgl


def _wo_induk(produk, jenis, bagian, mulai, qty, isi, so_id, mesin, user_id, bom=None):
    """SPK induk: satu nomor per produk per BOM per bagian per bulan, dipakai lagi oleh SO berikutnya."""
    from utils.bom_snapshot import snapshot_bom_to_work_order
    from utils.helpers import generate_number
    from models.production import BillOfMaterials
    pola = f'WO/{bagian}/{mulai:%y%m}%'
    utama = db.session.query(BillOfMaterials.id).filter_by(product_id=produk.id, is_active=True)
    sama_bom = WorkOrder.bom_id == bom.id if bom else db.or_(WorkOrder.bom_id.is_(None), WorkOrder.bom_id.in_(utama))
    wo = (WorkOrder.query.filter(WorkOrder.product_id == produk.id, WorkOrder.jenis_spk == jenis,
                                 WorkOrder.kode_bagian == bagian, WorkOrder.wo_number.like(pola), sama_bom)
          .order_by(WorkOrder.id).with_for_update().first())
    if wo:
        wo.quantity = _d(wo.quantity) + qty
        return wo
    wo = WorkOrder(wo_number=generate_number(f'WO/{bagian}', WorkOrder, 'wo_number', style='spk', tanggal=mulai),
                   product_id=produk.id, bom_id=bom.id if bom else None, quantity=qty, uom=produk.primary_uom,
                   pack_per_carton=isi, status='planned',
                   source_type='manual', sales_order_id=so_id, machine_id=mesin.id, kode_bagian=bagian,
                   jenis_spk=jenis, scheduled_start_date=datetime.combine(mulai, datetime.min.time()),
                   created_by=user_id)
    db.session.add(wo)
    db.session.flush()
    snapshot_bom_to_work_order(wo)
    return wo


def _urut_terakhir(wo):
    n = 0
    for (nomor,) in db.session.query(ProductionBatch.nomor_spk).filter_by(work_order_id=wo.id).all():
        m = re.search(r'-(\d+)$', nomor or '')
        n = max(n, int(m.group(1)) if m else 0)
    return n


@spk_batch_bp.route('', methods=['POST'])
@jwt_required()
@require_permission(*PPIC)
def terbitkan():
    """mode: simulasi (hitung saja) / draft / terbit."""
    from models.sales import SalesOrder
    d, uid = _isi(), _uid()
    mode = d.get('mode') or 'simulasi'
    produk = db.session.get(Product, d.get('product_id') or 0)
    mesin = db.session.get(Machine, d.get('machine_id') or 0)
    jenis, bagian = d.get('jenis') or 'produksi', d.get('kode_bagian')
    if not produk:
        raise HasilError('Produk belum dipilih')
    if jenis not in hb.JENIS_SPK:
        raise HasilError('Jenis SPK tidak dikenal')
    if bagian not in KODE_BAGIAN:
        raise HasilError('Bagian belum dipilih')
    if not mesin:
        raise HasilError('Mesin belum dipilih')
    so = db.session.get(SalesOrder, d['sales_order_id']) if d.get('sales_order_id') else None
    bom = _bom_pilihan(produk, d.get('bom_id'))
    if jenis == 'produksi' and not hb.bom_per_pack(produk.id, bom.id if bom else None)[1]:
        raise HasilError(f'{produk.name} belum punya BOM aktif, SPK produksi belum bisa diterbitkan')
    mulai = _tanggal(d.get('mulai'), 'Rencana mulai', boleh_depan=True)

    s = ProductProductionSetting.query.filter_by(product_id=produk.id).first()
    isi = (s.isi_karton if s else None) or _isi_karton_master(produk)
    per_karton = _d(s.larutan_per_karton) if s else Decimal('0')
    volume = _d(s.tank.volume) if s and s.tank else Decimal('0')
    dari_tangki = int(volume / per_karton) if volume and per_karton else None
    dev = jenis != 'produksi'
    qty = _angka(d.get('quantity') or 0, 'Jumlah pesanan')
    if dev:
        baris_in = d.get('baris') or [{'karton': 0}]
        karton = 0
    else:
        if not isi:
            raise HasilError(f'Isi karton {produk.name} belum diisi di Setelan Produksi')
        karton = _bulat(d.get('karton_per_batch'), 'Ukuran batch', True) or dari_tangki
        if not karton:
            raise HasilError('Ukuran batch belum bisa dihitung: volume tangki atau larutan per karton belum diisi di '
                             'Setelan Produksi. Isi ukuran batch langsung kalau perlu.')
        if qty <= 0:
            raise HasilError('Jumlah pesanan belum diisi')
        jumlah = math.ceil(qty / (karton * isi))
        if jumlah > 200:
            raise HasilError(f'Pesanan ini menjadi {jumlah} SPK. Periksa jumlah pesanan atau ukuran batch.')
        baris_in = d.get('baris') or [{} for _ in range(jumlah)]
    # Baris tanpa isian memakai bawaan: karton penuh, satu batch per hari kerja.
    wo = _wo_induk(produk, jenis, bagian, mulai, qty, isi, so.id if so else None, mesin, uid, bom)
    resep = _resep(produk.id, mesin.id)
    if not resep:
        resep = ProductionRecipe(product_id=produk.id, machine_id=mesin.id, batch_size=0, rate_per_hour=0,
                                 is_default=False, is_active=True, created_by=uid)
        db.session.add(resep)
        db.session.flush()
    urut, tgl, dibuat = _urut_terakhir(wo), mulai, []
    for n, b in enumerate(baris_in, 1):
        k = 0 if dev else (_bulat(b.get('karton'), f'Karton SPK ke-{n}', True) or karton)
        t = _tanggal(b['tanggal'], f'Tanggal SPK ke-{n}', True) if b.get('tanggal') else _hari_kerja(mesin.id, tgl)
        tgl = t + timedelta(days=1)
        nomor = f'{wo.wo_number}-{urut + n}'
        batch = ProductionBatch(
            batch_number=nomor, nomor_spk=nomor, jenis_spk=jenis, work_order_id=wo.id, machine_id=mesin.id,
            recipe_id=resep.id, sales_order_id=so.id if so else None, scheduled_date=t, isi_karton=isi, karton=k,
            planned_qty=k * (isi or 1), realized_qty=0, larutan=volume or None, larutan_per_karton=per_karton or None,
            status='approved' if mode == 'terbit' else 'draft', created_by=uid,
            approved_by=uid if mode == 'terbit' else None, approved_at=datetime.utcnow() if mode == 'terbit' else None)
        db.session.add(batch)
        dibuat.append(batch)
    db.session.flush()
    if mode == 'terbit':
        wo.status = 'released' if wo.status == 'planned' else wo.status
        hb._segarkan(dibuat[0])
    total = sum(_d(b.planned_qty) for b in dibuat)
    hasil = {
        'isi_karton': isi, 'uom': produk.primary_uom, 'volume_tangki': _f(volume) or None,
        'tangki': s.tank.nama if s and s.tank else None, 'larutan_per_karton': _f(per_karton) or None,
        'karton_dari_tangki': dari_tangki, 'karton_per_batch': karton, 'jumlah_spk': len(dibuat),
        'total_karton': sum(b.karton for b in dibuat), 'total_fg': float(total),
        'selisih_pesanan': float(total - qty) if not dev else 0, 'ids': [],
        'spk': [{'nomor_spk': b.nomor_spk, 'karton': b.karton, 'target': float(b.planned_qty),
                 'tanggal': _iso(b.scheduled_date)} for b in dibuat]}
    if mode == 'simulasi':
        db.session.rollback()
        return jsonify(hasil), 200
    hasil['ids'] = [b.id for b in dibuat]
    db.session.commit()
    return jsonify(hasil), 201


@spk_batch_bp.route('/<int:bid>/terbitkan', methods=['POST'])
@jwt_required()
@require_permission(*PPIC)
def terbitkan_draft(bid):
    b = _batch(bid, True)
    if b.status != 'draft':
        raise HasilError('SPK ini bukan draft', 409)
    b.status, b.approved_by, b.approved_at = 'approved', _uid(), datetime.utcnow()
    hb._segarkan(b)
    db.session.commit()
    return jsonify(_ringkas(b)), 200


@spk_batch_bp.route('/<int:bid>', methods=['PUT'])
@jwt_required()
@require_permission(*PPIC)
def ubah_spk(bid):
    """Karton, tanggal, dan mesin masih bisa diubah selama belum ada hasil."""
    b, d = _batch(bid, True), _isi()
    if b.status not in ('draft', 'approved') or hb.isian_batch(b.id):
        raise HasilError('SPK yang sudah berjalan tidak bisa diubah', 409)
    if 'karton' in d and not hb.untuk_development(b):
        k = _bulat(d['karton'], 'Karton')
        if k <= 0:
            raise HasilError('Karton harus lebih dari 0')
        b.karton, b.planned_qty = k, k * (b.isi_karton or 1)
    if d.get('tanggal'):
        b.scheduled_date = _tanggal(d['tanggal'], 'Rencana mulai', True)
    if d.get('machine_id') and int(d['machine_id']) != b.machine_id:
        m = db.session.get(Machine, int(d['machine_id']))
        if not m:
            raise HasilError('Mesin tidak ditemukan', 404)
        r = _resep(b.work_order.product_id, m.id)
        if not r:
            r = ProductionRecipe(product_id=b.work_order.product_id, machine_id=m.id, batch_size=0, rate_per_hour=0,
                                 is_default=False, is_active=True, created_by=_uid())
            db.session.add(r)
            db.session.flush()
        b.machine_id, b.recipe_id = m.id, r.id
    db.session.commit()
    db.session.refresh(b)
    return jsonify(_ringkas(b)), 200


@spk_batch_bp.route('/<int:bid>/batalkan-spk', methods=['POST'])
@jwt_required()
@require_permission(*PPIC)
def batalkan_spk(bid):
    b = _batch(bid, True)
    if b.status not in ('draft', 'approved') or hb.isian_batch(b.id):
        raise HasilError('SPK yang sudah punya hasil tidak bisa dibatalkan. Batalkan isian hasilnya dulu.', 409)
    # Nomor batch dilepas supaya bisa dipakai SPK penggantinya.
    b.status, b.batch_number = 'cancelled', b.nomor_spk
    hb._segarkan_wo(b.work_order)
    db.session.commit()
    return jsonify(_ringkas(b)), 200


# ───────────────────────── daftar & detail ─────────────────────────
def _status(b, fg=None):
    if b.status == 'cancelled':
        return 'dibatalkan'
    if b.status == 'draft':
        return 'draft'
    if b.admin_closed:
        return 'tutup'
    if hb.untuk_development(b):
        return 'trial'
    if b.status == 'in_progress':
        batas = float(b.planned_qty or 0) * (1 - hb.pengaturan()['toleransi'] / 100)
        return 'siap_ditutup' if float(b.realized_qty or 0) >= batas else 'berjalan'
    return 'terbit'


def _ringkas(b):
    wo = b.work_order
    return {'id': b.id, 'nomor_spk': b.nomor_spk, 'batch_number': b.batch_number if hb.bernomor(b) else None,
            'jenis': b.jenis_spk, 'jenis_nama': hb.JENIS_SPK[b.jenis_spk], 'product_id': wo.product_id,
            'product_name': wo.product.name, 'product_code': wo.product.code, 'uom': wo.uom,
            'machine_id': b.machine_id, 'mesin': b.machine.name if b.machine else None,
            'sales_order': b.sales_order.order_number if b.sales_order else None,
            'tanggal': _iso(b.scheduled_date), 'isi_karton': b.isi_karton, 'karton': b.karton,
            'target': float(b.planned_qty or 0), 'fg': float(b.realized_qty or 0), 'expiry_date': _iso(b.expiry_date),
            'larutan': _f(b.larutan), 'larutan_per_karton': _f(b.larutan_per_karton), 'status': _status(b),
            'work_order_id': wo.id,
            'bom_alternatif': (wo.bom.alternate_name if wo.bom and not wo.bom.is_active else None)}


def _record(r):
    to = hb.to_terakhir(r.id)
    return {'id': r.id, 'tanggal': _iso(r.production_date), 'shift': int(r.shift), 'karton': r.karton or 0,
            'fg': float(r.quantity_good or 0), 'output_mesin': _f(r.output_mesin), 'speed': _f(r.speed),
            'jam_shift': _f(r.jam_shift), 'kapasitas': _f(r.kapasitas_per_jam), 'efisiensi': _f(r.efisiensi),
            'downtime': r.downtime_rinci or [], 'downtime_menit': r.downtime_minutes or 0,
            'shift_leader': r.shift_leader, 'operator': r.operator_nama, 'jumlah_orang': r.jumlah_orang,
            'catatan': r.notes,
            'to': {'id': to.id, 'nomor': to.nomor, 'status': to.status, 'karton': to.karton,
                   'fisik_karton': to.fisik_karton, 'catatan': to.catatan} if to else None}


def _bahan_tutup(b):
    """Pemakaian bahan batch, gabungan akhir bulan dan penutupan."""
    per = {}
    for p in hb.penutupan(b.id):
        for i in p.items:
            k = i.bom_key or f'x{i.material_id}-{i.product_id}'
            r = per.setdefault(k, {'nama': i.nama, 'uom': i.uom, 'tambahan': not i.bom_key and not
                                   hb.untuk_development(b), 'aktual': 0.0, 'nilai': 0.0, 'nilai_waste': 0.0, 'lots': []})
            r['nama'], r['teoritis'], r['waste'] = i.nama, float(i.teoritis), float(i.waste)
            r['aktual'] = round(r['aktual'] + float(i.aktual), 4)
            r['nilai'] = round(r['nilai'] + float(i.nilai), 2)
            r['nilai_waste'] = float(i.nilai_waste)
            r['lots'] += [l['lot'] for l in i.lots or [] if l['lot'] not in r['lots']]
    for r in per.values():
        r['persen'] = round(r['waste'] / r['teoritis'] * 100, 2) if r['teoritis'] else None
    return list(per.values())


def _efisiensi_batch(rec):
    """Output mesin seluruh shift / (kapasitas x total jam shift)."""
    r = [x for x in rec if x.kapasitas_per_jam and x.output_mesin is not None]
    bagi = sum(float(x.kapasitas_per_jam) * float(x.jam_shift) for x in r)
    return round(sum(float(x.output_mesin) for x in r) / bagi * 100, 2) if bagi else None


@spk_batch_bp.route('', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def daftar():
    """bulan=YYYY-MM menurut rencana mulai; yang belum tutup dari bulan lain tetap ikut."""
    q = ProductionBatch.query.filter(ProductionBatch.jenis_spk.isnot(None))
    if request.args.get('machine_id', type=int):
        q = q.filter_by(machine_id=request.args.get('machine_id', type=int))
    m = re.fullmatch(r'(\d{4})-(\d{2})', request.args.get('bulan') or '')
    if m and 1 <= int(m.group(2)) <= 12:
        awal = datetime(int(m.group(1)), int(m.group(2)), 1).date()
        akhir = hb.tambah_bulan(awal, 1)
        q = q.filter(db.or_(db.and_(ProductionBatch.scheduled_date >= awal, ProductionBatch.scheduled_date < akhir),
                            db.and_(ProductionBatch.scheduled_date < awal, ProductionBatch.admin_closed.is_(False),
                                    ProductionBatch.status != 'cancelled')))
    rows = [_ringkas(b) for b in q.order_by(ProductionBatch.id.desc()).limit(1000).all()]
    batal = {t for (t,) in db.session.query(FGTransferOrder.production_batch_id).filter_by(status='dibatalkan').all()}
    for r in rows:
        r['perlu_koreksi'] = r['id'] in batal and bool(hb.perlu_koreksi(r['id']))
    return jsonify({'spk': rows}), 200


@spk_batch_bp.route('/<int:bid>', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def detail(bid):
    b = _batch(bid)
    rec = hb.isian_batch(b.id)
    tutup = next(iter(hb.penutupan(b.id, 'tutup')), None)
    return jsonify({**_ringkas(b), **hb.pengaturan(), 'kapasitas': _f(hb.kapasitas_mesin(b)) or None,
                    'kategori_downtime': list(hb.KATEGORI_DOWNTIME), 'isian': [_record(r) for r in rec],
                    'efisiensi': _efisiensi_batch(rec),
                    'output_mesin': sum(float(r.output_mesin or 0) for r in rec), 'bahan': _bahan_tutup(b),
                    'umur_simpan_bulan': next((s.umur_simpan_bulan for s in ProductProductionSetting.query.filter_by(
                        product_id=b.work_order.product_id)), None),
                    'tutup': {'tanggal': _iso(tutup.tanggal), 'nilai_fg': float(tutup.nilai_fg),
                              'nilai_waste': float(tutup.nilai_waste),
                              'nilai_development': float(tutup.nilai_development)} if tutup else None}), 200


# ───────────────────────── hasil shift ─────────────────────────
@spk_batch_bp.route('/<int:bid>/usulan-nomor', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def usulan_nomor(bid):
    b = _batch(bid)
    tgl = _tanggal(request.args.get('tanggal'), 'Tanggal')
    s = ProductProductionSetting.query.filter_by(product_id=b.work_order.product_id).first()
    return jsonify({'batch_number': hb.usulan_nomor_batch(b, tgl, request.args.get('shift', 1, type=int)),
                    'expiry_date': _iso(hb.tambah_bulan(tgl, s.umur_simpan_bulan)) if s and s.umur_simpan_bulan
                    else None}), 200


@spk_batch_bp.route('/<int:bid>/hasil', methods=['POST'])
@jwt_required()
@require_permission(*ADMIN)
def simpan_hasil(bid):
    rec, to = hb.catat_hasil(_batch(bid, True), _isi(), _uid())
    db.session.commit()
    return jsonify({'id': rec.id, 'to': to.nomor if to else None}), 201


def _isian(rid):
    r = db.session.get(ProductionRecord, rid)
    if not r or not r.production_batch_id or r.status == 'cancelled':
        raise HasilError('Isian tidak ditemukan atau sudah dibatalkan', 404)
    _batch(r.production_batch_id, True)
    return r


@spk_batch_bp.route('/hasil/<int:rid>', methods=['PUT'])
@jwt_required()
@require_permission(*ADMIN)
def ubah_hasil(rid):
    rec, to = hb.ubah_hasil(_isian(rid), _isi(), _uid())
    db.session.commit()
    return jsonify({'id': rec.id, 'to': to.nomor if to else None}), 200


@spk_batch_bp.route('/hasil/<int:rid>/batalkan', methods=['POST'])
@jwt_required()
@require_permission(*ADMIN)
def batalkan_hasil(rid):
    hb.batalkan_hasil(_isian(rid), (_isi().get('alasan') or '').strip(), _uid())
    db.session.commit()
    return jsonify({'message': 'Isian dibatalkan'}), 200


# ───────────────────────── tutup batch ─────────────────────────
@spk_batch_bp.route('/<int:bid>/konsumsi', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def konsumsi(bid):
    return jsonify(hb.acuan_tutup(_batch(bid))), 200


@spk_batch_bp.route('/<int:bid>/konsumsi', methods=['PUT'])
@jwt_required()
@require_permission(*ADMIN)
def simpan_sementara(bid):
    b, baris = _batch(bid, True), _isi().get('bahan')
    hb._cek_terbuka(b)
    if not isinstance(baris, list) or len(baris) > 200:
        raise HasilError('Isian konsumsi tidak terbaca')
    kolom = ('material_id', 'product_id', 'nama', 'uom', 'bom_key', 'aktual', 'lots')
    b.draft_konsumsi = [{k: r.get(k) for k in kolom} for r in baris if isinstance(r, dict)]
    db.session.commit()
    return jsonify({'message': 'Tersimpan sementara'}), 200


@spk_batch_bp.route('/<int:bid>/tutup', methods=['POST'])
@jwt_required()
@require_permission(*ADMIN)
def tutup(bid):
    d = _isi()
    doc = hb.tutup(_batch(bid, True), d.get('bahan'), d.get('tanggal'), _uid(), bool(d.get('abaikan_toleransi')))
    db.session.commit()
    return jsonify({'id': doc.id, 'nilai_fg': float(doc.nilai_fg), 'nilai_waste': float(doc.nilai_waste),
                    'nilai_development': float(doc.nilai_development),
                    'pemakaian': doc.material_usage.usage_number if doc.material_usage else None}), 200


@spk_batch_bp.route('/<int:bid>/koreksi', methods=['POST'])
@jwt_required()
@require_permission(*ADMIN)
def koreksi(bid):
    hb.buka(_batch(bid, True), (_isi().get('alasan') or '').strip(), _uid())
    db.session.commit()
    return jsonify({'message': 'Batch dibuka untuk dikoreksi'}), 200


@spk_batch_bp.route('/lot', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def lot():
    from routes.material_usage import lot_siap_pakai
    mid, pid = request.args.get('material_id', type=int), request.args.get('product_id', type=int)
    barang = db.session.get(Material, mid) if mid else db.session.get(Product, pid or 0)
    if not barang:
        raise HasilError('Barang tidak ditemukan', 404)
    return jsonify({'nama': barang.name, 'uom': barang.primary_uom,
                    'satuan': hb.satuan_barang(mid, pid, barang.primary_uom),
                    'lots': [{**s, 'tersedia': float(s['tersedia'])} for s in lot_siap_pakai(mid, pid)]}), 200


@spk_batch_bp.route('/barang', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def barang():
    """Bahan yang bisa ditambahkan atau dipakai sebagai pengganti."""
    cari = f"%{(request.args.get('q') or '').strip()}%"
    out = []
    for model, k in ((Material, 'material_id'), (Product, 'product_id')):
        q = model.query.filter(model.is_active.is_(True), db.or_(model.name.ilike(cari), model.code.ilike(cari)))
        if model is Product:
            q = q.filter(Product.material_type != 'finished_goods')
        else:
            q = q.filter(Material.material_type != 'non_inventory')
        out += [{'material_id': None, 'product_id': None, k: x.id, 'nama': x.name, 'kode': x.code,
                 'uom': x.primary_uom} for x in q.order_by(model.name).limit(30).all()]
    return jsonify({'barang': out}), 200


@spk_batch_bp.route('/akhir-bulan', methods=['GET', 'POST'])
@jwt_required()
@require_permission(*ADMIN)
def akhir_bulan():
    simpan = request.method == 'POST'
    hasil = hb.akhir_bulan(_isi().get('tanggal') if simpan else request.args.get('tanggal'), _uid(), simpan)
    db.session.commit() if simpan else db.session.rollback()
    return jsonify({'batch': hasil}), 200


# ───────────────────────── gudang: terima barang jadi ─────────────────────────
@spk_batch_bp.route('/transfer-order', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view', 'production.view')
def transfer_order():
    q = FGTransferOrder.query
    if request.args.get('status') == 'selesai':
        q = q.filter(FGTransferOrder.status == 'dikonfirmasi').order_by(FGTransferOrder.confirmed_at.desc()).limit(200)
    else:
        q = q.filter(FGTransferOrder.status.in_(hb.TO_TERBUKA)).order_by(FGTransferOrder.id)
    return jsonify({'transfer_order': [{
        'id': t.id, 'nomor': t.nomor, 'batch_number': t.batch.batch_number, 'nomor_spk': t.batch.nomor_spk,
        'product_name': t.product.name, 'tanggal': _iso(t.record.production_date), 'shift': t.record.shift,
        'karton': t.karton, 'quantity': float(t.quantity), 'isi_karton': t.batch.isi_karton,
        'uom': t.product.primary_uom, 'fisik_karton': t.fisik_karton, 'status': t.status, 'catatan': t.catatan,
        'lokasi': t.to_location.zone.name if t.to_location else None, 'batch_tutup': bool(t.batch.admin_closed),
        'confirmed_at': t.confirmed_at.isoformat() + 'Z' if t.confirmed_at else None,
        'confirmed_by': t.confirmer.full_name if t.confirmer else None} for t in q.all()]}), 200


@spk_batch_bp.route('/transfer-order/<int:tid>/<aksi>', methods=['POST'])
@jwt_required()
@require_permission('warehouse.edit')
def aksi_transfer_order(tid, aksi):
    to = FGTransferOrder.query.filter_by(id=tid).with_for_update().populate_existing().first()
    if not to:
        raise HasilError('Transfer order tidak ditemukan', 404)
    d = _isi()
    if aksi == 'konfirmasi':
        hb.konfirmasi_to(to, d.get('fisik_karton'), _uid())
    elif aksi == 'kurang':
        hb.minta_tambah(to, d.get('fisik_karton'), d.get('catatan'))
    elif aksi == 'batal':
        hb.batal_to(to, (d.get('alasan') or '').strip(), _uid(), d.get('fisik_karton'))
    else:
        raise HasilError('Tindakan tidak dikenal', 404)
    db.session.commit()
    return jsonify({'nomor': to.nomor, 'status': to.status}), 200


# ───────────────────────── QC: release per batch ─────────────────────────
@spk_batch_bp.route('/release', methods=['GET'])
@jwt_required()
@require_permission('quality.view')
def release():
    """Stok karantina batch SPK di Gudang Barang Jadi. Keputusannya lewat /qc-batch-status."""
    from models.warehouse import Inventory
    rows = (db.session.query(Inventory, ProductionBatch)
            .join(ProductionBatch, ProductionBatch.batch_number == Inventory.batch_number)
            .join(WorkOrder, db.and_(WorkOrder.id == ProductionBatch.work_order_id,
                                     WorkOrder.product_id == Inventory.product_id))
            .filter(ProductionBatch.jenis_spk.isnot(None), Inventory.is_active.is_(True),
                    Inventory.stock_status == 'quarantine', Inventory.quantity_on_hand > 0,
                    Inventory.location_id == hb.lokasi_barang_jadi().id).order_by(Inventory.id).all())
    return jsonify({'batch': [{
        'inventory_id': i.id, 'batch_id': b.id, 'batch_number': b.batch_number, 'nomor_spk': b.nomor_spk,
        'product_name': b.work_order.product.name, 'quantity': float(i.quantity_on_hand), 'uom': b.work_order.uom,
        'expiry_date': _iso(b.expiry_date), 'batch_tutup': bool(b.admin_closed),
        'alasan_tolak': hb.alasan_tolak_release(i)} for i, b in rows]}), 200


# ───────────────────────── laporan ─────────────────────────
def _data_laporan():
    dari = _tanggal(request.args.get('dari'), 'Tanggal awal', True)
    sampai = _tanggal(request.args.get('sampai'), 'Tanggal akhir', True)
    if sampai < dari:
        raise HasilError('Tanggal akhir sebelum tanggal awal')
    q = (ProductionBatch.query.join(WorkOrder, WorkOrder.id == ProductionBatch.work_order_id)
         .filter(ProductionBatch.jenis_spk.isnot(None), ProductionBatch.status.notin_(('draft', 'cancelled')),
                 ProductionBatch.scheduled_date >= dari, ProductionBatch.scheduled_date <= sampai))
    if request.args.get('product_id', type=int):
        q = q.filter(WorkOrder.product_id == request.args.get('product_id', type=int))
    if request.args.get('status') == 'tutup':
        q = q.filter(ProductionBatch.admin_closed.is_(True))
    elif request.args.get('status') == 'terbuka':
        q = q.filter(ProductionBatch.admin_closed.is_(False))
    atur, rows = hb.pengaturan(), []
    for b in q.order_by(ProductionBatch.scheduled_date, ProductionBatch.id).all():
        r, rec, bahan = _ringkas(b), hb.isian_batch(b.id), _bahan_tutup(b) if b.admin_closed else []
        tinggi = max((x for x in bahan if x['persen'] is not None), key=lambda x: x['persen'], default=None)
        doc = next(iter(hb.penutupan(b.id, 'tutup')), None)
        capaian = round(r['fg'] / r['target'] * 100, 1) if r['target'] else None
        r.update(capaian=capaian, luar_toleransi=bool(b.admin_closed and capaian is not None
                                                      and abs(capaian - 100) > atur['toleransi']),
                 waste_tertinggi={'nama': tinggi['nama'], 'persen': tinggi['persen'],
                                  'lewat': tinggi['persen'] > atur['batas_waste']} if tinggi else None,
                 output_mesin=sum(float(x.output_mesin or 0) for x in rec), efisiensi=_efisiensi_batch(rec),
                 downtime_menit=sum(x.downtime_minutes or 0 for x in rec), bahan=bahan,
                 tanggal_tutup=_iso(doc.tanggal) if doc else None,
                 nilai_waste=float(doc.nilai_waste) if doc else 0,
                 nilai_fg=sum(float(p.nilai_fg) for p in hb.penutupan(b.id)) if doc else 0)
        rows.append(r)
    return atur, rows, dari, sampai


@spk_batch_bp.route('/laporan', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def laporan():
    atur, rows, _, _ = _data_laporan()
    return jsonify({**atur, 'spk': rows}), 200


@spk_batch_bp.route('/laporan/excel', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def laporan_excel():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    from models.user import User
    from utils.sembunyi_harga import boleh_lihat_harga
    atur, rows, dari, sampai = _data_laporan()
    harga = boleh_lihat_harga(db.session.get(User, _uid()))      # berkas tidak lewat penyaring JSON
    merah = PatternFill('solid', start_color='FFF8D7DA')

    def lembar(ws, kepala, isi, format_kolom, tanda):
        ws.append([f'Laporan konfirmasi SPK {dari:%d/%m/%Y} sampai {sampai:%d/%m/%Y}'])
        ws['A1'].font = Font(name='Arial', bold=True, size=13)
        ws.append([])
        ws.append(kepala)
        for c in ws[3]:
            c.font, c.fill = Font(name='Arial', bold=True), PatternFill('solid', start_color='FFE5E7EB')
        for r in isi:
            ws.append(r)
            for c in ws[ws.max_row]:
                c.font = Font(name='Arial')
                if kepala[c.column - 1] in format_kolom:
                    c.number_format = format_kolom[kepala[c.column - 1]]
            if tanda(r):
                for c in ws[ws.max_row]:
                    c.fill = merah
        for i in range(1, len(kepala) + 1):
            lebar = max(len(str(r[i - 1] if r[i - 1] is not None else '')) for r in [kepala, *isi])
            ws.column_dimensions[get_column_letter(i)].width = min(max(lebar + 2, 11), 45)
        ws.freeze_panes = 'A4'

    wb = Workbook()
    ws = wb.active
    ws.title = 'Ringkasan SPK'
    kepala = ['Nomor SPK', 'Produk', 'Nomor batch', 'Mesin', 'Jenis', 'Rencana mulai', 'Tanggal tutup', 'Target', 'FG',
              'Capaian', 'Output mesin', 'Efisiensi', 'Downtime (menit)', 'Bahan waste tertinggi', 'Waste tertinggi']
    kepala += ['Nilai barang jadi', 'Nilai waste'] if harga else []
    hari = lambda t: datetime.fromisoformat(t).date() if t else None       # noqa: E731
    isi = []
    for r in rows:
        w = r['waste_tertinggi'] or {}
        isi.append([r['nomor_spk'], r['product_name'], r['batch_number'], r['mesin'], r['jenis_nama'], hari(r['tanggal']),
                    hari(r['tanggal_tutup']), r['target'], r['fg'], (r['capaian'] or 0) / 100 if r['capaian'] is not None
                    else None, r['output_mesin'], r['efisiensi'] / 100 if r['efisiensi'] is not None else None,
                    r['downtime_menit'], w.get('nama'), w['persen'] / 100 if w else None]
                   + ([r['nilai_fg'], r['nilai_waste']] if harga else []))
    luar = {r['nomor_spk'] for r in rows if r['luar_toleransi'] or (r['waste_tertinggi'] or {}).get('lewat')}
    angka = {'Rencana mulai': 'dd/mm/yyyy', 'Tanggal tutup': 'dd/mm/yyyy', 'Target': '#,##0', 'FG': '#,##0', 'Capaian': '0.0%', 'Output mesin': '#,##0', 'Efisiensi': '0.0%',
             'Waste tertinggi': '0.0%', 'Nilai barang jadi': '#,##0.00', 'Nilai waste': '#,##0.00'}
    lembar(ws, kepala, isi, angka, lambda r: r[0] in luar)
    kepala = ['Nomor SPK', 'Nomor batch', 'Produk', 'Bahan', 'Satuan', 'Nomor lot', 'Teoritis', 'Aktual', 'Waste',
              'Waste %', 'Keterangan'] + (['Nilai aktual', 'Nilai waste'] if harga else [])
    isi = [[r['nomor_spk'], r['batch_number'], r['product_name'], b['nama'], b['uom'], ', '.join(b['lots']),
            b['teoritis'], b['aktual'], b['waste'], b['persen'] / 100 if b['persen'] is not None else None,
            'Tambahan di luar BOM' if b['tambahan'] else ''] + ([b['nilai'], b['nilai_waste']] if harga else [])
           for r in rows for b in r['bahan']]
    q4 = '#,##0.####'
    lembar(wb.create_sheet('Rincian Bahan'), kepala, isi,
           {'Teoritis': q4, 'Aktual': q4, 'Waste': q4, 'Waste %': '0.0%', 'Nilai aktual': '#,##0.00',
            'Nilai waste': '#,##0.00'}, lambda r: r[9] is not None and r[9] * 100 > atur['batas_waste'])
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f'Konfirmasi_SPK_{dari:%Y%m%d}_{sampai:%Y%m%d}.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
