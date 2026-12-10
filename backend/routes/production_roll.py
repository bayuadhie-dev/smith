"""Pencatatan roll spunlace.

Nomor roll ditulis operator dengan satu deret 1-10000 yang berulang. Karena itu
nomor saja tidak unik: sistem menyimpan putaran deret (`cycle`) di belakang layar
dan memperingatkan kalau nomor yang sama masih ada di stok untuk kain yang sama.
"""
from datetime import datetime

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import or_

from models import db
from models.product import Product
from models.production_roll import ProductionRoll
from utils.auth_decorators import require_permission
from utils.timezone import get_local_now

production_roll_bp = Blueprint('production_roll', __name__)

GRADES = ('A', 'B', 'C')
GRADE_LABEL = {'A': 'A - bagus', 'B': 'B - perlu sortir', 'C': 'C - reject'}
NOMOR_MAKS = 10000
AKTIF = ('available',)


SPK_AKTIF = ('planned', 'released', 'in_progress')


def _spk_spunlace(wo):
    """SPK yang keluarannya roll: mesinnya mesin spunlace, atau memang sudah punya roll.

    Produksi menegaskan NJO dan RPS itu dokumen yang sama, jadi satu SPK spunlace
    mewakili keduanya.
    """
    if wo is None:
        return False
    m = wo.machine
    if m is not None and ((m.machine_type or '').lower() == 'spunlace' or (m.department or '').lower() == 'spunlace'):
        return True
    return db.session.query(ProductionRoll.id).filter(ProductionRoll.work_order_id == wo.id).first() is not None


def _sinkron_realisasi(wo_id):
    """Realisasi SPK spunlace = jumlah berat bersih roll utamanya.

    wo_id kosong = roll uji jalan mesin yang memang tidak punya SPK; tidak ada
    realisasi yang perlu diperbarui.

    Grade A dan B dihitung sebagai hasil baik (B masih bisa disortir dan dijual),
    grade C masuk waste. Jumbo roll hasil sliting sengaja tidak ikut dijumlah -
    isinya berasal dari main roll yang sudah dihitung, jadi akan ganda.
    """
    from models.production import WorkOrder

    wo = db.session.get(WorkOrder, wo_id) if wo_id else None
    if wo is None:
        return
    rolls = ProductionRoll.query.filter(ProductionRoll.work_order_id == wo.id,
                                        ProductionRoll.parent_roll_id.is_(None),
                                        ProductionRoll.status != 'cancelled').all()
    baik = sum(float(r.net_weight_kg or 0) for r in rolls if r.grade in ('A', 'B'))
    reject = sum(float(r.net_weight_kg or 0) for r in rolls if r.grade == 'C')
    wo.quantity_produced = round(baik + reject, 2)
    wo.quantity_good = round(baik, 2)
    wo.quantity_scrap = round(reject, 2)


class RollError(Exception):
    def __init__(self, message, status=400, extra=None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.extra = extra or {}


@production_roll_bp.errorhandler(RollError)
def _handle(e):
    db.session.rollback()
    return jsonify({'error': e.message, **e.extra}), e.status


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        raise RollError('Isian angka tidak valid')


def _bentrok(product_id, roll_number, exclude_id=None):
    """Roll bernomor sama untuk kain yang sama dan masih ada di stok."""
    q = ProductionRoll.query.filter(ProductionRoll.product_id == product_id,
                                    ProductionRoll.roll_number == roll_number,
                                    ProductionRoll.status.in_(AKTIF))
    if exclude_id:
        q = q.filter(ProductionRoll.id != exclude_id)
    return q.order_by(ProductionRoll.id.desc()).first()


# ---- Roll masuk stok -------------------------------------------------------
# Roll yang sudah ditimbang langsung jadi stok kain, dengan nomor batch = nomor
# rollnya. Dengan begitu saldo kain kelihatan di laporan persediaan dan nomor
# rollnya bisa dipilih langsung saat dijual lewat Surat Jalan.

def _lokasi_gudang_kain():
    """Lokasi penyimpanan kain: zona Gudang Kain, kalau tidak ada pakai zona WIP.

    Mengembalikan None kalau gudangnya memang belum disiapkan - roll tetap boleh
    dicatat, hanya belum menambah stok, dan halamannya memberi tahu.
    """
    from models.warehouse import WarehouseLocation, WarehouseZone
    zona = (WarehouseZone.query.filter(WarehouseZone.code == 'WH-KAIN').first()
            or WarehouseZone.query.filter(WarehouseZone.name.ilike('%kain%')).first()
            or WarehouseZone.query.filter(WarehouseZone.material_type == 'wip').first())
    if not zona:
        return None
    return WarehouseLocation.query.filter_by(zone_id=zona.id, is_active=True).order_by(WarehouseLocation.id).first()


def _nomor_batch(roll_number, cycle, repeat_number=None):
    nomor = f'{roll_number}-{repeat_number}' if repeat_number else str(roll_number)
    return nomor if (cycle or 1) <= 1 else f'{nomor}/P{cycle}'


def _baris_stok(roll, buat=False):
    from models.warehouse import Inventory
    lokasi = _lokasi_gudang_kain()
    if not lokasi:
        return None
    inv = Inventory.query.filter_by(product_id=roll.product_id, location_id=lokasi.id,
                                    batch_number=roll.batch_number).first()
    if not inv and buat:
        inv = Inventory(product_id=roll.product_id, location_id=lokasi.id, batch_number=roll.batch_number,
                        quantity_on_hand=0, quantity_available=0, stock_status='available', is_active=True)
        db.session.add(inv)
        db.session.flush()
    return inv


def _biaya_per_kg(data):
    """Biaya per kg yang diisi di formulir roll. Kosong/0 = None (ikut hitungan)."""
    nilai = data.get('unit_cost')
    if nilai in (None, '', 0, '0'):
        return None
    try:
        angka = float(nilai)
    except (TypeError, ValueError):
        raise RollError('Biaya per kg tidak terbaca sebagai angka')
    if angka < 0:
        raise RollError('Biaya per kg tidak boleh negatif')
    return angka or None


def _harga_satuan(roll):
    """Biaya per kg untuk roll ini.

    Urutan: biaya yang diisi di roll -> hitungan BOM SPK -> harga pokok master
    produk. Isian di roll ditaruh paling depan karena roll TRIAL tidak punya
    SPK dan produk kainnya belum punya harga pokok - tanpa itu seluruh kain
    hasil trial masuk stok bernilai nol (Giwa, 2026-12-07).
    """
    if roll.unit_cost is not None and float(roll.unit_cost) > 0:
        return float(roll.unit_cost)
    if roll.work_order_id:
        try:
            from models.production import WorkOrderBOMItem
            total = db.session.query(db.func.sum(WorkOrderBOMItem.total_cost_planned)).filter(
                WorkOrderBOMItem.work_order_id == roll.work_order_id).scalar()
            wo = roll.work_order
            if total and wo and float(wo.quantity or 0) > 0:
                return round(float(total) / float(wo.quantity), 2)
        except Exception:
            pass
    biaya = getattr(roll.product, 'cost', None)
    return float(biaya) if biaya else None


def _masukkan_stok(roll, user_id):
    """Tambahkan roll ke stok kain. Kalau gudang kainnya belum ada, roll tetap
    tercatat tanpa stok (dikembalikan False) supaya pencatatan lapangan jalan terus."""
    from utils.inventory_helpers import record_inventory_transaction
    inv = _baris_stok(roll, buat=True)
    if not inv:
        return False
    qty = float(roll.net_weight_kg)
    inv.quantity_on_hand = float(inv.quantity_on_hand or 0) + qty
    inv.quantity_available = float(inv.quantity_available or 0) + qty
    inv.updated_at = datetime.utcnow()
    harga = _harga_satuan(roll)
    record_inventory_transaction(
        transaction_type='stock_in', direction='in', quantity=qty,
        product_id=roll.product_id, to_location_id=inv.location_id,
        batch_number=roll.batch_number, reference_type='production_roll', reference_id=roll.id,
        reference_number=roll.batch_number, work_order_id=roll.work_order_id, machine_id=roll.machine_id,
        shift=roll.shift, unit_cost=harga, total_cost=round(harga * qty, 2) if harga else None,
        notes=f'Roll spunlace {roll.batch_number} - {roll.product.name if roll.product else ""}',
        created_by=user_id,
    )
    return True


def _keluarkan_stok(roll, user_id, alasan):
    """Tarik kembali stok roll (saat dibatalkan atau beratnya dikoreksi)."""
    from utils.inventory_helpers import record_inventory_transaction
    inv = _baris_stok(roll)
    if not inv:
        return False          # memang belum pernah masuk stok
    qty = float(roll.net_weight_kg)
    if float(inv.quantity_available or 0) < qty - 0.001:
        raise RollError('Stok roll ini sudah dipakai atau dikirim sebagian, jadi tidak bisa ditarik lagi', 409)
    inv.quantity_on_hand = float(inv.quantity_on_hand) - qty
    inv.quantity_available = float(inv.quantity_available) - qty
    inv.updated_at = datetime.utcnow()
    record_inventory_transaction(
        transaction_type='stock_out', direction='out', quantity=qty,
        product_id=roll.product_id, from_location_id=inv.location_id,
        batch_number=roll.batch_number, reference_type='production_roll_cancel', reference_id=roll.id,
        reference_number=roll.batch_number, notes=alasan, created_by=user_id,
    )
    return True


def _sisa_stok(rolls):
    """Sisa kg per roll, dibaca dari stok - roll yang sudah terkirim tinggal 0."""
    from models.warehouse import Inventory
    batches = [r.batch_number for r in rolls if r.batch_number]
    if not batches:
        return {}
    rows = db.session.query(Inventory.product_id, Inventory.batch_number,
                            db.func.sum(Inventory.quantity_on_hand)).filter(
        Inventory.batch_number.in_(batches), Inventory.is_active.is_(True)).group_by(
        Inventory.product_id, Inventory.batch_number).all()
    return {(pid, b): float(q or 0) for pid, b, q in rows}


def _alasan_habis(roll):
    """Stok roll habis karena apa: dikirim ke pelanggan atau dipakai produksi."""
    from models.wms_advanced import InventoryTransaction
    terakhir = InventoryTransaction.query.filter(
        InventoryTransaction.product_id == roll.product_id,
        InventoryTransaction.batch_number == roll.batch_number,
        InventoryTransaction.direction == 'out',
    ).order_by(InventoryTransaction.id.desc()).first()
    rujukan = (terakhir.reference_type if terakhir else '') or ''
    return 'shipped' if rujukan in ('sales_order', 'shipping', 'shipping_order') else 'consumed'


def _sinkron_status(rolls):
    """Samakan status roll dengan sisa stoknya.

    Stok roll berkurang lewat Surat Jalan, permintaan bahan, atau sliting - semuanya
    memotong stok langsung tanpa tahu-menahu soal tabel roll. Daripada menyisipkan
    pengait di tiap jalur itu (mudah terlewat saat jalur baru ditambah), status roll
    diselaraskan di sini: begitu stoknya habis, rollnya ditandai terkirim atau
    terpakai sesuai mutasi keluar terakhirnya.
    """
    sisa = _sisa_stok(rolls)
    berubah = False
    for r in rolls:
        if r.status != 'available' or not r.batch_number:
            continue
        qty = sisa.get((r.product_id, r.batch_number))
        if qty is None or qty > 0.001:
            # None = roll ini memang belum pernah masuk stok (gudang kain belum
            # disiapkan), jadi bukan berarti habis.
            continue
        r.status = _alasan_habis(r)
        berubah = True
    if berubah:
        db.session.commit()
    return sisa


@production_roll_bp.route('/meta', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def meta():
    from models.production import Machine
    mesin = Machine.query.filter(Machine.is_active.is_(True),
                                 or_(Machine.machine_type == 'spunlace', Machine.department == 'Spunlace')).all()
    from models.production import WorkOrder

    spk_q = WorkOrder.query.filter(WorkOrder.status.in_(SPK_AKTIF))
    if mesin:
        spk_q = spk_q.filter(or_(WorkOrder.machine_id.in_([m.id for m in mesin]), WorkOrder.machine_id.is_(None)))
    spk = spk_q.order_by(WorkOrder.id.desc()).limit(200).all()
    return jsonify({
        'grades': [{'value': g, 'label': GRADE_LABEL[g]} for g in GRADES],
        'machines': [{'id': m.id, 'code': m.code, 'name': m.name} for m in mesin],
        'work_orders': [{'id': w.id, 'wo_number': w.wo_number,
                         'product_name': w.product.name if w.product else '',
                         'quantity': float(w.quantity or 0), 'uom': w.uom or ''} for w in spk],
        'max_number': NOMOR_MAKS,
        # Untuk isian Pemakaian Bahan. Bahan baku = fiber yang keluar; waste =
        # yang dikembalikan ke gudang karena masih dipakai lagi.
        'materials': _pilihan_material(('raw_materials',)),
        'waste_materials': _pilihan_material(('waste',)),
        # Bahan hanya boleh dipakai dari Area Produksi; isinya ikut dikirim
        # supaya operator tahu areanya kosong SEBELUM memilihnya.
        'production_areas': _pilihan_area_produksi(),
    })


def _pilihan_material(jenis):
    from models.product import Material

    rows = Material.query.filter(Material.is_active.is_(True),
                                 db.func.lower(Material.material_type).in_(jenis)
                                 ).order_by(Material.name).limit(500).all()
    return [{'id': m.id, 'code': m.code, 'name': m.name, 'uom': m.primary_uom or 'KG'} for m in rows]


@production_roll_bp.route('', methods=['GET'])
@production_roll_bp.route('/', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def list_rolls():
    a = request.args
    q = ProductionRoll.query
    if a.get('status'):
        q = q.filter(ProductionRoll.status == a['status'])
    if a.get('grade'):
        q = q.filter(ProductionRoll.grade == a['grade'])
    if a.get('product_id', type=int):
        q = q.filter(ProductionRoll.product_id == a.get('product_id', type=int))
    if a.get('roll_type'):
        q = q.filter(ProductionRoll.roll_type == a['roll_type'])
    if a.get('date_from'):
        q = q.filter(ProductionRoll.produced_at >= a['date_from'])
    if a.get('date_to'):
        q = q.filter(ProductionRoll.produced_at <= a['date_to'])
    if a.get('q'):
        s = a['q'].strip()
        like = f'%{s}%'
        cond = [ProductionRoll.notes.ilike(like), ProductionRoll.shift.ilike(like)]
        if s.isdigit():
            cond.append(ProductionRoll.roll_number == int(s))
        q = q.join(Product).filter(or_(*cond, Product.code.ilike(like), Product.name.ilike(like)))
    page = a.get('page', 1, type=int)
    per_page = min(a.get('per_page', 200, type=int), 1000)
    rows = q.order_by(ProductionRoll.produced_at.desc(), ProductionRoll.id.desc()).paginate(page=page, per_page=per_page, error_out=False)
    sisa = _sinkron_status(rows.items)
    out = []
    for r in rows.items:
        d = r.to_dict()
        d['stock_remaining_kg'] = round(sisa.get((r.product_id, r.batch_number), 0.0), 2)
        out.append(d)
    return jsonify({'rolls': out, 'total': rows.total, 'page': page, 'pages': rows.pages})


def _nama_lokasi(lok):
    if not lok:
        return None
    zona = getattr(lok, 'zone', None)
    nama = getattr(zona, 'name', None)
    kode = getattr(lok, 'location_code', None)
    return ' - '.join([x for x in (nama, kode) if x]) or None


def _riwayat_stok(roll):
    """Mutasi stok roll ini, dari masuk sampai keluar.

    Dibaca lewat (produk, nomor batch) - bukan reference_id - karena stok roll
    juga dipotong oleh Surat Jalan, permintaan bahan, dan sliting yang tidak
    tahu-menahu soal tabel roll.
    """
    from models.wms_advanced import InventoryTransaction
    if not roll.batch_number:
        return []
    rows = InventoryTransaction.query.filter(
        InventoryTransaction.product_id == roll.product_id,
        InventoryTransaction.batch_number == roll.batch_number,
    ).order_by(InventoryTransaction.transaction_date, InventoryTransaction.id).all()
    out = []
    for t in rows:
        out.append({
            'id': t.id,
            'transaction_date': t.transaction_date.isoformat() if t.transaction_date else None,
            'transaction_type': t.transaction_type,
            'direction': t.direction,
            'quantity': float(t.quantity or 0),
            'uom': t.uom or 'KG',
            'reference_type': t.reference_type,
            'reference_number': t.reference_number,
            'location': _nama_lokasi(t.to_location if t.direction == 'in' else t.from_location),
            'notes': t.notes,
            'created_by_name': getattr(getattr(t, 'created_by_user', None), 'full_name', None),
        })
    return out


def _waste_sliting(roll):
    """Berapa kg yang jadi waste saat main roll ini dipotong."""
    from models.wms_advanced import InventoryTransaction
    total = db.session.query(db.func.sum(InventoryTransaction.quantity)).filter(
        InventoryTransaction.reference_type == 'roll_slitting_waste',
        InventoryTransaction.reference_id == roll.id,
        InventoryTransaction.direction == 'in',
    ).scalar()
    if total is None:
        total = db.session.query(db.func.sum(InventoryTransaction.quantity)).filter(
            InventoryTransaction.reference_type == 'roll_slitting_waste',
            InventoryTransaction.reference_id == roll.id,
        ).scalar()
    return round(float(total or 0), 2)


@production_roll_bp.route('/<int:rid>', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def get_roll(rid):
    r = db.session.get(ProductionRoll, rid)
    if not r:
        raise RollError('Roll tidak ditemukan', 404)
    anak = sorted(r.children, key=lambda c: (c.repeat_number or 0, c.id))
    sisa = _sinkron_status([r] + list(anak))
    data = r.to_dict()
    data['children'] = []
    for c in anak:
        d = c.to_dict()
        d['stock_remaining_kg'] = round(sisa.get((c.product_id, c.batch_number), 0.0), 2)
        data['children'].append(d)
    data['stock_remaining_kg'] = round(sisa.get((r.product_id, r.batch_number), 0.0), 2)
    data['movements'] = _riwayat_stok(r)
    data['waste_slitting_kg'] = _waste_sliting(r)
    data['updated_at'] = r.updated_at.isoformat() if r.updated_at else None
    return jsonify(data)


def _ada(v):
    """Isian yang benar-benar diisi - string kosong dari form dihitung kosong."""
    return v is not None and str(v).strip() != ''


def _setelan_mesin(data):
    """Setelan mesin di lembar harian spunlace: gramasi, ketebalan, kecepatan,
    lama satu roll. Semuanya opsional - roll lama tidak punya angka ini.

    `minutes_per_roll` dihitung sendiri dari panjang dibagi kecepatan kalau
    operator tidak mengisinya; yang diketik tetap menang.
    """
    keluar = {}
    for k in ('length_m', 'width_cm', 'gramasi_gsm', 'thickness_micron',
              'speed_m_per_min', 'minutes_per_roll'):
        nilai = _f(data[k]) if _ada(data.get(k)) else None
        if nilai is not None and nilai < 0:
            raise RollError(f'{k.replace("_", " ")} tidak boleh negatif')
        keluar[k] = nilai
    if keluar['minutes_per_roll'] is None and keluar['length_m'] and keluar['speed_m_per_min']:
        keluar['minutes_per_roll'] = round(keluar['length_m'] / keluar['speed_m_per_min'], 2)
    return keluar


def _berat_dari_gramasi(gsm, lebar_cm, panjang_m):
    """Berat kain dari setelan mesin: gramasi (g/m2) x lebar (m) x panjang (m).

    Dipakai kalau operator tidak menimbang - pada uji jalan mesin yang dicatat
    memang panjang dan setelannya, bukan hasil timbangan.
    """
    if not (gsm and lebar_cm and panjang_m):
        return 0.0
    return round(gsm * (lebar_cm / 100.0) * panjang_m / 1000.0, 2)


def _berat_kotor(net, product):
    """Berat kotor = berat kain + berat cone dari spesifikasi kainnya."""
    cone = float(getattr(product, 'cone_weight_kg', 0) or 0)
    return round(net + cone, 2) if net else 0.0


def _validate(data, exclude_id=None):
    nomor = data.get('roll_number')
    try:
        nomor = int(nomor)
    except (TypeError, ValueError):
        raise RollError('Nomor roll harus angka')
    if not 1 <= nomor <= NOMOR_MAKS:
        raise RollError(f'Nomor roll di luar deret 1 sampai {NOMOR_MAKS}')

    product = db.session.get(Product, data.get('product_id')) if data.get('product_id') else None
    if not product:
        raise RollError('Pilih jenis kain atau produknya')

    setelan = _setelan_mesin(data)
    net = _f(data.get('net_weight_kg')) if _ada(data.get('net_weight_kg')) else _berat_dari_gramasi(
        setelan['gramasi_gsm'], setelan['width_cm'], setelan['length_m'])
    gross = _f(data.get('gross_weight_kg')) if _ada(data.get('gross_weight_kg')) else _berat_kotor(net, product)
    if gross <= 0 or net <= 0:
        raise RollError('Berat roll belum bisa ditentukan - isi beratnya, '
                        'atau lengkapi gramasi, lebar dan panjangnya')
    if net > gross:
        raise RollError('Berat bersih tidak boleh lebih besar dari berat kotor')

    grade = (data.get('grade') or 'A').upper()
    if grade not in GRADES:
        raise RollError('Grade hanya A, B, atau C')

    try:
        tanggal = datetime.fromisoformat(str(data.get('produced_at'))).date()
    except (TypeError, ValueError):
        raise RollError('Tanggal produksi tidak valid')

    return {'roll_number': nomor, 'product': product, 'gross': gross, 'net': net, 'grade': grade,
            'tanggal': tanggal, 'uji': bool(data.get('is_trial')), 'setelan': setelan,
            'wo': _validate_spk(data.get('work_order_id'), bool(data.get('is_trial')))}


def _validate_spk(wo_id, uji=False):
    """Roll produksi harus menunjuk SPK spunlace (NJO/RPS) - keputusan produksi
    2026-11-18: wajib mutlak, tidak ada roll tanpa job order.

    Kecualinya roll hasil UJI JALAN MESIN (2026-11-24): uji mesin memang belum
    punya job order, tapi kainnya tetap jadi dan tetap bisa dijual - jadi roll-nya
    harus bisa dicatat tanpa SPK.
    """
    from models.production import WorkOrder

    if not wo_id:
        if uji:
            return None
        raise RollError('Pilih SPK (NJO) produksinya - setiap roll harus menunjuk job order')
    wo = db.session.get(WorkOrder, wo_id)
    if not wo:
        raise RollError('SPK tidak ditemukan')
    if wo.status in ('completed', 'cancelled'):
        raise RollError(f'SPK {wo.wo_number} sudah {wo.status}, tidak bisa menerima roll baru')
    return wo


def _simpan_roll_baru(data, v, kembar, user_id):
    """Simpan satu main roll beserta stoknya. Dipakai halaman Catat Roll maupun
    roll hasil uji yang dicatat dari modal Pemakaian Bahan - satu jalan saja,
    supaya nomor batch, stok kain, dan realisasi SPK tidak pernah beda caranya."""
    roll = ProductionRoll(
        roll_number=v['roll_number'],
        cycle=(kembar.cycle + 1) if kembar else 1,
        roll_type='main',
        product_id=v['product'].id,
        work_order_id=v['wo'].id if v['wo'] else None,
        is_trial=v['uji'],
        machine_id=data.get('machine_id') or None,
        produced_at=v['tanggal'],
        shift=(data.get('shift') or '').strip()[:20] or None,
        gross_weight_kg=v['gross'],
        net_weight_kg=v['net'],
        unit_cost=_biaya_per_kg(data),
        grade=v['grade'],
        notes=(data.get('notes') or '').strip() or None,
        created_by=user_id,
        **v['setelan'],
    )
    roll.batch_number = _nomor_batch(roll.roll_number, roll.cycle)
    db.session.add(roll)
    db.session.flush()
    _masukkan_stok(roll, user_id)
    _sinkron_realisasi(roll.work_order_id)
    return roll


@production_roll_bp.route('', methods=['POST'])
@production_roll_bp.route('/', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def create_roll():
    data = request.get_json() or {}
    v = _validate(data)

    kembar = _bentrok(v['product'].id, v['roll_number'])
    if kembar and not data.get('confirm_duplicate'):
        # Nomor berulang itu wajar karena deretnya kembali ke 1; yang perlu dipastikan
        # adalah operator memang sadar roll lama bernomor sama masih ada di stok.
        raise RollError(
            f"Roll nomor {v['roll_number']} untuk {v['product'].name} masih ada di stok "
            f"(dicatat {kembar.produced_at:%d %b %Y}, {float(kembar.net_weight_kg):,.0f} kg). "
            'Pastikan ini roll baru dari putaran berikutnya.',
            409, {'duplicate_of': kembar.to_dict(), 'needs_confirmation': True})

    roll = _simpan_roll_baru(data, v, kembar, int(get_jwt_identity()))
    db.session.commit()
    return jsonify(roll.to_dict()), 201


@production_roll_bp.route('/<int:rid>', methods=['PUT'])
@jwt_required()
@require_permission('production.create')
def update_roll(rid):
    roll = db.session.get(ProductionRoll, rid)
    if not roll:
        raise RollError('Roll tidak ditemukan', 404)
    if roll.status != 'available':
        raise RollError(f'Roll ini berstatus {roll.status}, tidak bisa diubah lagi', 409)

    data = request.get_json() or {}
    v = _validate({**roll.to_dict(), **data}, exclude_id=roll.id)
    kembar = _bentrok(v['product'].id, v['roll_number'], exclude_id=roll.id)
    if kembar and not data.get('confirm_duplicate'):
        raise RollError(f"Roll nomor {v['roll_number']} untuk {v['product'].name} masih ada di stok.",
                        409, {'duplicate_of': kembar.to_dict(), 'needs_confirmation': True})

    # Kalau nomor, kain, atau berat bersihnya berubah, stok yang sudah terlanjur
    # masuk ikut dikoreksi: baris lama ditarik lalu dimasukkan ulang dengan nilai
    # baru. Kalau stoknya sudah dipakai, perubahan ditolak - bukan diam-diam beda.
    user_id = int(get_jwt_identity())
    biaya_baru = _biaya_per_kg(data) if 'unit_cost' in data else roll.unit_cost
    biaya_berubah = (float(biaya_baru or 0) != float(roll.unit_cost or 0))
    stok_berubah = (v['roll_number'] != roll.roll_number or v['product'].id != roll.product_id
                    or abs(float(v['net']) - float(roll.net_weight_kg)) > 0.001
                    # Nilai stok ikut ditulis ulang kalau biayanya dikoreksi -
                    # kalau tidak, kain yang sudah telanjur masuk Rp 0 akan
                    # tetap Rp 0 selamanya (Giwa, 2026-12-07).
                    or biaya_berubah)
    if stok_berubah:
        _keluarkan_stok(roll, user_id, f'Koreksi roll {roll.batch_number}')

    roll.roll_number = v['roll_number']
    roll.product_id = v['product'].id
    roll.produced_at = v['tanggal']
    roll.gross_weight_kg = v['gross']
    roll.net_weight_kg = v['net']
    roll.unit_cost = biaya_baru
    roll.grade = v['grade']
    if stok_berubah:
        roll.batch_number = _nomor_batch(roll.roll_number, roll.cycle)
        db.session.flush()
        _masukkan_stok(roll, user_id)
    spk_lama = roll.work_order_id
    roll.work_order_id = v['wo'].id if v['wo'] else None
    roll.is_trial = v['uji']
    if 'machine_id' in data:
        roll.machine_id = data['machine_id'] or None
    for k, nilai in v['setelan'].items():
        if k in data or nilai is not None:
            setattr(roll, k, nilai)
    if 'shift' in data:
        roll.shift = (data['shift'] or '').strip()[:20] or None
    if 'notes' in data:
        roll.notes = (data['notes'] or '').strip() or None
    _sinkron_realisasi(spk_lama)
    if roll.work_order_id != spk_lama:
        _sinkron_realisasi(roll.work_order_id)
    db.session.commit()
    return jsonify(roll.to_dict())


@production_roll_bp.route('/<int:rid>/cancel', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def cancel_roll(rid):
    roll = db.session.get(ProductionRoll, rid)
    if not roll:
        raise RollError('Roll tidak ditemukan', 404)
    if roll.status != 'available':
        raise RollError(f'Roll berstatus {roll.status} tidak bisa dibatalkan', 409)
    if roll.children:
        raise RollError('Roll ini sudah dipotong jadi jumbo roll, batalkan jumbo roll-nya dulu', 409)
    alasan = (request.get_json(silent=True) or {}).get('reason')
    _keluarkan_stok(roll, int(get_jwt_identity()), f'Roll {roll.batch_number} dibatalkan' + (f': {alasan}' if alasan else ''))
    roll.status = 'cancelled'
    if alasan:
        roll.notes = f'Dibatalkan: {alasan}' + (f'\n{roll.notes}' if roll.notes else '')
    _sinkron_realisasi(roll.work_order_id)
    db.session.commit()
    return jsonify(roll.to_dict())


SUSUT_MIN_DEFAULT = 5.0
SUSUT_MAKS_DEFAULT = 10.0


def _batas_susut():
    """Rentang susut wajar spunlace, dari produksi 2026-11-18: 5-10%.

    Bisa diubah di Pengaturan > Konfigurasi Sistem Lanjutan tanpa menyentuh kode.
    """
    from models.settings import SystemSetting

    nilai = {r.setting_key: (r.setting_value or '').strip()
             for r in SystemSetting.query.filter(SystemSetting.setting_key.in_(
                 ['production.spunlace_susut_min_pct', 'production.spunlace_susut_max_pct'])).all()}

    def angka(key, bawaan):
        try:
            return float(nilai.get(key) or bawaan)
        except (TypeError, ValueError):
            return bawaan

    return (angka('production.spunlace_susut_min_pct', SUSUT_MIN_DEFAULT),
            angka('production.spunlace_susut_max_pct', SUSUT_MAKS_DEFAULT))


def _berat_roll_per_spk(tanggal_set):
    """Berat bersih roll per (tanggal, SPK) untuk tanggal-tanggal yang diminta."""
    if not tanggal_set:
        return {}
    rolls = ProductionRoll.query.filter(ProductionRoll.produced_at.in_(list(tanggal_set)),
                                        ProductionRoll.parent_roll_id.is_(None),
                                        ProductionRoll.status != 'cancelled',
                                        ProductionRoll.work_order_id.isnot(None)).all()
    out = {}
    for r in rolls:
        out.setdefault(r.produced_at, {}).setdefault(r.work_order_id, 0.0)
        out[r.produced_at][r.work_order_id] += float(r.net_weight_kg or 0)
    return out


JENIS_UJI = 'trial'          # MaterialIssue.issue_type untuk uji jalan mesin


def _komposisi(bahan):
    """Porsi tiap bahan terhadap total pemakaian, dalam persen.

    Produksi ingin tahu campurannya: rayon berapa persen, polyester berapa
    persen. Dihitung hanya dari bahan bersatuan KG - mencampur kg dengan pcs
    atau liter akan menghasilkan persentase yang tidak berarti apa-apa.
    """
    total = sum(b['qty'] for b in bahan if (b['uom'] or '').upper() == 'KG')
    for b in bahan:
        b['pct'] = round(b['qty'] / total * 100, 1) if total and (b['uom'] or '').upper() == 'KG' else None
    return bahan


def _waste_kembali(mi_ids):
    """Waste yang masuk lagi ke stok dari dokumen-dokumen pemakaian ini (kg).

    Bahan yang dipakai tidak lenyap seluruhnya: sebagiannya jadi waste yang
    dikembalikan ke gudang dan dipakai lagi. Yang kembali bukan susut.
    """
    from models.wms_advanced import InventoryTransaction

    if not mi_ids:
        return 0.0
    total = db.session.query(db.func.coalesce(db.func.sum(InventoryTransaction.quantity), 0)).filter(
        InventoryTransaction.reference_type == 'spunlace_waste',
        InventoryTransaction.reference_id.in_(list(mi_ids))).scalar()
    return round(float(total or 0), 2)


def _bahan_uji(wo):
    """Bahan yang keluar untuk uji jalan mesin pada SPK ini.

    Tidak pernah menjadi roll, jadi tidak boleh masuk hitungan susut - tapi
    tetap harus kelihatan, karena jumlahnya tidak sedikit.
    """
    from models.material_issue import MaterialIssue, MaterialIssueItem

    rows = (db.session.query(MaterialIssueItem, MaterialIssue)
            .join(MaterialIssue, MaterialIssueItem.material_issue_id == MaterialIssue.id)
            .filter(MaterialIssue.status.in_(('issued', 'completed')),
                    MaterialIssue.issue_type == JENIS_UJI,
                    MaterialIssue.work_order_id == wo.id).all())
    bahan, dokumen = {}, set()
    for item, issue in rows:
        dokumen.add(issue.id)
        qty = float(item.issued_quantity or 0) - float(item.returned_quantity or 0)
        if abs(qty) < 0.0001:
            continue
        b = bahan.setdefault((item.material_id, item.product_id, item.uom),
                             {'name': item.description, 'uom': item.uom, 'qty': 0.0})
        b['qty'] = round(b['qty'] + qty, 2)
    daftar = sorted(bahan.values(), key=lambda x: x['name'] or '')
    return (daftar,
            round(sum(b['qty'] for b in daftar if (b['uom'] or '').upper() == 'KG'), 2),
            _waste_kembali(dokumen))


def _bahan_spk_spunlace(wo):
    """Bahan yang keluar gudang untuk SPK ini, dengan pembagian antar NJO.

    Keputusan produksi 2026-11-18 (pilihan b): kalau satu shift menjalankan dua
    NJO, bahan dari BON Permintaan Bahan hari itu dibagi menurut proporsi berat
    roll tiap NJO - bukan ditimpakan semua ke satu NJO yang kebetulan tertulis
    di BON. BON pada tanggal yang tidak punya roll sama sekali tetap utuh milik
    SPK yang tertulis di BON itu.

    Mengembalikan (daftar bahan, fiber_kg, catatan pembagian).
    """
    from models.material_issue import MaterialIssue, MaterialIssueItem

    # Tanggal produksi SPK ini menentukan hari mana saja yang mungkin dipakai
    # bersama NJO lain; BON yang diperiksa dibatasi ke SPK-SPK itu saja supaya
    # tidak memindai seluruh permintaan bahan pabrik.
    tanggal = {r.produced_at for r in ProductionRoll.query.filter(
        ProductionRoll.work_order_id == wo.id, ProductionRoll.parent_roll_id.is_(None),
        ProductionRoll.status != 'cancelled').all() if r.produced_at}
    berat = _berat_roll_per_spk(tanggal)
    spk_terkait = {wo.id} | {i for hari in berat.values() for i in hari}

    rows = (db.session.query(MaterialIssueItem, MaterialIssue)
            .join(MaterialIssue, MaterialIssueItem.material_issue_id == MaterialIssue.id)
            .filter(MaterialIssue.status.in_(('issued', 'completed')),
                    # Bahan untuk uji jalan mesin memang tidak menjadi roll dan
                    # jumlahnya tidak sedikit. Kalau ikut dihitung, susutnya
                    # melonjak dan statusnya berteriak "tinggi" tanpa ada yang
                    # salah di produksi. Dilaporkan terpisah, lihat _bahan_uji().
                    db.func.coalesce(MaterialIssue.issue_type, '') != JENIS_UJI,
                    MaterialIssue.work_order_id.in_(spk_terkait)).all())

    bahan, pembagian = {}, {}
    for item, issue in rows:
        tgl = issue.issue_date.date() if hasattr(issue.issue_date, 'date') else issue.issue_date
        per_spk = berat.get(tgl) or {}
        milik_sendiri = issue.work_order_id == wo.id
        if per_spk and wo.id in per_spk:
            total = sum(per_spk.values())
            bagian = (per_spk[wo.id] / total) if total else 0.0
        elif milik_sendiri:
            # Hari itu SPK ini belum menghasilkan roll (bahan ditarik lebih dulu,
            # rollnya jadi besok): biarkan utuh di SPK yang tertulis di BON.
            bagian = 1.0
        else:
            continue              # BON milik SPK lain dan SPK ini tidak produksi hari itu

        qty = (float(item.issued_quantity or 0) - float(item.returned_quantity or 0)) * bagian
        if abs(qty) < 0.0001:
            continue
        key = (item.material_id, item.product_id, item.uom)
        b = bahan.setdefault(key, {'name': item.description, 'uom': item.uom, 'qty': 0.0})
        b['qty'] = round(b['qty'] + qty, 2)
        if bagian < 0.9999 and tgl:
            lain = [i for i in per_spk if i != wo.id]
            pembagian[tgl] = {'tanggal': tgl.isoformat(), 'bagian_pct': round(bagian * 100, 1),
                              'spk_lain': len(lain)}

    fiber = round(sum(b['qty'] for b in bahan.values() if (b['uom'] or '').upper() == 'KG'), 2)
    return (sorted(bahan.values(), key=lambda x: x['name'] or ''), fiber,
            sorted(pembagian.values(), key=lambda x: x['tanggal']),
            _waste_kembali({i.id for _it, i in rows}))


@production_roll_bp.route('/spk/<int:wo_id>/summary', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def spk_summary(wo_id):
    """Neraca SPK spunlace: bahan yang keluar gudang lawan berat roll.

    Dipakai halaman Tutup SPK. Selisihnya susut proses (trim, serat terbuang,
    air). Rentang wajarnya 5-10% menurut produksi; di luar itu diberi peringatan,
    tapi tetap bukan gerbang yang memblokir penutupan SPK.
    """
    from models.production import WorkOrder

    wo = db.session.get(WorkOrder, wo_id)
    if not wo:
        raise RollError('SPK tidak ditemukan', 404)

    rolls = ProductionRoll.query.filter(ProductionRoll.work_order_id == wo.id,
                                        ProductionRoll.parent_roll_id.is_(None),
                                        ProductionRoll.status != 'cancelled').all()
    per_grade = {}
    for r in rolls:
        g = per_grade.setdefault(r.grade, {'grade': r.grade, 'label': GRADE_LABEL.get(r.grade, r.grade),
                                           'rolls': 0, 'net_kg': 0.0})
        g['rolls'] += 1
        g['net_kg'] = round(g['net_kg'] + float(r.net_weight_kg or 0), 2)
    net_total = round(sum(float(r.net_weight_kg or 0) for r in rolls), 2)
    net_baik = round(sum(float(r.net_weight_kg or 0) for r in rolls if r.grade in ('A', 'B')), 2)

    bahan, fiber_kg, pembagian, waste_produksi_kg = _bahan_spk_spunlace(wo)
    bahan_uji, fiber_uji_kg, waste_uji_kg = _bahan_uji(wo)
    _komposisi(bahan)
    _komposisi(bahan_uji)
    # Waste yang dikembalikan ke gudang bukan susut - barangnya masih ada.
    susut_kg = round(fiber_kg - net_total - waste_produksi_kg, 2) if fiber_kg else 0.0
    susut_pct = round(susut_kg / fiber_kg * 100, 2) if fiber_kg else 0.0
    batas_min, batas_maks = _batas_susut()
    if not fiber_kg:
        status = 'belum'
    elif susut_kg < 0:
        status = 'negatif'
    elif susut_pct > batas_maks:
        status = 'tinggi'
    elif susut_pct < batas_min:
        status = 'rendah'
    else:
        status = 'wajar'

    return jsonify({
        'work_order_id': wo.id,
        'wo_number': wo.wo_number,
        'is_spunlace': _spk_spunlace(wo),
        'rolls': len(rolls),
        'net_kg': net_total,
        'net_good_kg': net_baik,
        'net_reject_kg': round(net_total - net_baik, 2),
        'per_grade': sorted(per_grade.values(), key=lambda x: x['grade']),
        'materials': bahan,
        'fiber_kg': fiber_kg,
        'susut_kg': susut_kg,
        'susut_pct': susut_pct,
        'susut_status': status,
        'susut_min_pct': batas_min,
        'susut_max_pct': batas_maks,
        'pembagian': pembagian,
        'materials_uji': bahan_uji,
        'fiber_uji_kg': fiber_uji_kg,
        'waste_uji_kg': waste_uji_kg,
        'uji_terbuang_kg': round(fiber_uji_kg - waste_uji_kg, 2),
        'waste_kembali_kg': waste_produksi_kg,
    })


def _waste_masuk_stok(mi, baris, user_id, area=None):
    """Waste hasil pemakaian bahan kembali ke stok sebagai material.

    Bahan baku yang dipakai tidak lenyap: sebagiannya jadi waste yang di
    Fengsheng dipakai lagi (campuran bantal). Kalau tidak dicatat masuk lagi,
    neraca uji mesin tidak akan pernah seimbang dan barangnya hilang dari
    sistem padahal fisiknya ada di gudang.

    Wastenya kembali ke AREA PRODUKSI tempat bahannya tadi dipakai, bukan
    langsung ke gudang bahan baku. Dulu langsung ke gudang: artinya produksi
    bisa memasukkan barang ke gudang tanpa ada orang gudang yang menerimanya -
    persis yang tidak dikehendaki pemilik ("barang hanya dipindahkan dan
    diterima oleh pihak gudang setelah produksi menyerahkan barang fisik dan
    dokumen pendukung"). Dari area produksi, wastenya diserahkan ke gudang
    lewat Pengembalian Barang ke Gudang seperti sisa bahan lainnya.

    Nomor batch = nomor dokumen pemakaiannya.
    """
    from models.product import Material
    from models.warehouse import Inventory, WarehouseLocation
    from utils.inventory_helpers import record_inventory_transaction

    if not baris:
        return []

    lokasi = (WarehouseLocation.query.filter_by(zone_id=area.id, is_active=True).first()
              if area else None)
    if not lokasi:
        raise RollError(f'{area.name if area else "Area produksi"} belum punya lokasi '
                        'penyimpanan untuk menampung waste', 409)

    keluar = []
    for n, b in enumerate(baris, start=1):
        bahan = db.session.get(Material, b.get('material_id')) if b.get('material_id') else None
        if not bahan:
            raise RollError(f'Bahan waste baris {n} tidak ditemukan', 404)
        qty = float(b.get('quantity') or 0)
        if qty <= 0:
            raise RollError(f'Jumlah waste {bahan.name} harus lebih dari 0')

        inv = Inventory.query.filter_by(material_id=bahan.id, location_id=lokasi.id,
                                        batch_number=mi.issue_number).first()
        if not inv:
            inv = Inventory(material_id=bahan.id, location_id=lokasi.id, batch_number=mi.issue_number,
                            quantity_on_hand=0, quantity_available=0, stock_status='available', is_active=True)
            db.session.add(inv)
            db.session.flush()
        inv.quantity_on_hand = float(inv.quantity_on_hand or 0) + qty
        inv.quantity_available = float(inv.quantity_available or 0) + qty
        inv.updated_at = datetime.utcnow()
        record_inventory_transaction(
            transaction_type='stock_in', direction='in', quantity=qty,
            material_id=bahan.id, to_location_id=lokasi.id, batch_number=mi.issue_number,
            reference_type='spunlace_waste', reference_id=mi.id,
            notes=f'Waste hasil pemakaian bahan spunlace {mi.issue_number}', created_by=user_id)
        keluar.append({'material_id': bahan.id, 'name': bahan.name,
                       'uom': bahan.primary_uom or 'KG', 'qty': round(qty, 2)})
    return keluar


def _pilihan_area_produksi():
    """Area Produksi aktif beserta banyaknya barang di dalamnya."""
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    isi = {}
    for zid, n in (db.session.query(WarehouseLocation.zone_id, db.func.count(Inventory.id))
                   .join(Inventory, Inventory.location_id == WarehouseLocation.id)
                   .filter(Inventory.quantity_on_hand > 0, Inventory.is_active.is_(True))
                   .group_by(WarehouseLocation.zone_id).all()):
        isi[zid] = int(n or 0)
    return [{'id': z.id, 'code': z.code, 'name': z.name, 'item_count': isi.get(z.id, 0)}
            for z in WarehouseZone.query.filter(WarehouseZone.zone_type == 'production',
                                                WarehouseZone.is_active.is_(True))
            .order_by(WarehouseZone.name).all()]


def _area_produksi(zone_id=None):
    """Area Produksi tempat bahannya diambil.

    Disebut sendiri kalau ada lebih dari satu; kalau cuma satu yang aktif,
    itu yang dipakai tanpa perlu ditanya.
    """
    from models.warehouse import WarehouseZone

    aktif = WarehouseZone.query.filter(WarehouseZone.zone_type == 'production',
                                       WarehouseZone.is_active.is_(True)).order_by(
        WarehouseZone.name).all()
    if not aktif:
        raise RollError('Belum ada Area Produksi sama sekali. Buat dulu gudangnya di Master '
                        'Gudang dengan jenis Area Produksi, lalu gudang mengirim bahannya ke '
                        'sana lewat Kirim Barang.', 409)
    if zone_id:
        pilih = next((z for z in aktif if z.id == int(zone_id)), None)
        if not pilih:
            raise RollError('Gudang yang dipilih bukan Area Produksi yang aktif')
        return pilih
    if len(aktif) > 1:
        nama = ', '.join(z.name for z in aktif)
        raise RollError(f'Sebutkan area produksinya - ada {len(aktif)}: {nama}')
    return aktif[0]


@production_roll_bp.route('/material-usage', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def catat_pemakaian_bahan():
    """Catat pemakaian bahan baku spunlace dari halaman Roll Spunlace.

    Dulu satu-satunya jalan adalah BON Permintaan Bahan di modul Gudang, jadi
    operator spunlace harus pindah modul - padahal di lembar harian mereka
    pemakaian fiber dan daftar roll ada di kertas yang sama.

    Yang dibuat tetap MaterialIssue, bukan jalur stok baru: stok berkurang FIFO
    dan jurnalnya tercatat persis seperti BON biasa. Bedanya hanya pintu
    masuknya, dan satu isian "keperluan":

    - `produksi` : menjadi roll, ikut hitungan susut di Tutup SPK.
    - `uji`      : uji jalan mesin. Jumlahnya tidak sedikit, jadi kalau ikut
                   dihitung susutnya melonjak tanpa ada yang salah. Dicatat
                   terpisah dan dikecualikan dari susut.

    Uji jalan mesin sering tetap menghasilkan kain yang bisa dijual. Rollnya
    dicatat di isian yang sama (`rolls`) supaya operator tidak perlu membuka
    halaman Catat Roll sendiri - lembar hariannya memang satu kertas.
    """
    from models.material_issue import MaterialIssue, MaterialIssueItem
    from models.product import Material
    from models.production import WorkOrder
    from utils.helpers import generate_number
    from utils.material_issue_helper import StokKurang, keluarkan_bahan, pesan_bahan

    data = request.get_json() or {}
    user_id = int(get_jwt_identity())

    # Bahannya diambil dari AREA PRODUKSI, bukan dari gudang penyimpanan.
    #
    # Sampai 2026-12-10 pemakaian di sini memotong FIFO dari gudang MANA SAJA
    # (`fifo_deduct_stock` dipanggil tanpa zone_id), jadi lini spunlace
    # mengambil sendiri dari gudangnya Lisa tanpa ada yang menyerahkan. Keputusan
    # pemilik: lini spunlace ikut rantai yang sama - Permintaan Barang, Kirim
    # Barang, Terima Barang, baru pemakaiannya dicatat dari Area Produksi.
    area = _area_produksi(data.get('zone_id'))

    keperluan = (data.get('keperluan') or 'produksi').strip().lower()
    if keperluan not in ('produksi', 'uji'):
        raise RollError('Keperluan harus "produksi" atau "uji"')

    baris = [b for b in (data.get('items') or []) if b.get('material_id')]
    if not baris:
        raise RollError('Belum ada bahan yang diisi')

    wo = None
    if data.get('work_order_id'):
        wo = db.session.get(WorkOrder, data['work_order_id'])
        if not wo:
            raise RollError('SPK tidak ditemukan', 404)
    elif keperluan == 'produksi':
        # Uji mesin boleh tanpa SPK - memang belum ada job order yang jalan.
        raise RollError('Pemakaian untuk produksi harus menyebut SPK / NJO')

    try:
        tanggal = (datetime.fromisoformat(str(data['used_at'])).date()
                   if data.get('used_at') else get_local_now().date())
    except ValueError:
        raise RollError('Tanggal pemakaian tidak valid')

    mi = MaterialIssue(
        issue_number=generate_number('MI', MaterialIssue, 'issue_number'),
        work_order_id=wo.id if wo else None,
        from_zone_id=area.id,
        trigger_source='manual',
        issue_type='production' if keperluan == 'produksi' else JENIS_UJI,
        issue_date=datetime.combine(tanggal, datetime.min.time()),
        requested_by=user_id,
        status='pending',
        department='Spunlace',
        notes=(data.get('notes') or
               ('Uji jalan mesin spunlace' if keperluan == 'uji' else 'Pemakaian bahan spunlace')),
    )
    db.session.add(mi)
    db.session.flush()

    for n, b in enumerate(baris, start=1):
        bahan = db.session.get(Material, b['material_id'])
        if not bahan:
            raise RollError(f'Bahan baris {n} tidak ditemukan', 404)
        qty = float(b.get('quantity') or 0)
        if qty <= 0:
            raise RollError(f'Jumlah {bahan.name} harus lebih dari 0')
        db.session.add(MaterialIssueItem(
            material_issue_id=mi.id, line_number=n, material_id=bahan.id,
            description=bahan.name, uom=bahan.primary_uom or 'KG',
            required_quantity=qty, status='pending'))
    db.session.flush()

    try:
        pesan_bahan(mi, zone_id=area.id)
    except StokKurang as e:
        db.session.rollback()
        raise RollError(f'{e} Bahan diambil dari {area.name}; gudang perlu '
                        'mengirimnya ke sana dulu lewat Kirim Barang.')
    mi.status = 'approved'
    mi.approved_by = user_id
    mi.approved_date = get_local_now()

    keluar, rincian = keluarkan_bahan(mi, user_id, zone_id=area.id)
    if not keluar:
        db.session.rollback()
        raise RollError(f'Bahan tidak jadi keluar - periksa isi {area.name}')

    waste = _waste_masuk_stok(mi, data.get('waste') or [], user_id, area=area)
    rolls = _roll_hasil_uji(data.get('rolls') or [], keperluan, tanggal, data.get('machine_id'), user_id)
    db.session.commit()

    return jsonify({'id': mi.id, 'issue_number': mi.issue_number, 'keperluan': keperluan,
                    'items': keluar, 'detail': rincian, 'waste': waste,
                    'rolls': [r.to_dict() for r in rolls]}), 201


def _roll_hasil_uji(baris, keperluan, tanggal, machine_id, user_id):
    """Roll yang lahir dari uji jalan mesin, dicatat dari modal Pemakaian Bahan.

    Uji mesin memang belum punya job order, jadi rollnya ditandai `is_trial` dan
    tidak menambah realisasi SPK mana pun - tapi stok kainnya tetap masuk dan
    tetap bisa dijual, persis seperti roll yang dicatat dari halaman Catat Roll.

    Roll produksi sengaja TIDAK dibuat di sini: roll produksi menunjuk SPK dan
    punya pemeriksaan nomor bentrok yang perlu dijawab operator satu per satu.
    """
    if not baris:
        return []
    if keperluan != 'uji':
        raise RollError('Roll hanya bisa dicatat di sini untuk uji jalan mesin. '
                        'Roll produksi dicatat lewat tombol Catat Roll beserta SPK-nya')

    keluar = []
    for n, b in enumerate(baris, start=1):
        isi = {**b, 'is_trial': True, 'work_order_id': None,
               'produced_at': b.get('produced_at') or tanggal.isoformat(),
               'machine_id': b.get('machine_id') or machine_id}
        try:
            v = _validate(isi)
        except RollError as e:
            raise RollError(f'Roll baris {n}: {e.message}', e.status, e.extra)
        kembar = _bentrok(v['product'].id, v['roll_number'])
        if kembar and not b.get('confirm_duplicate'):
            raise RollError(
                f"Roll nomor {v['roll_number']} untuk {v['product'].name} masih ada di stok "
                f"(dicatat {kembar.produced_at:%d %b %Y}, {float(kembar.net_weight_kg):,.0f} kg). "
                'Pastikan ini roll baru dari putaran berikutnya.',
                409, {'duplicate_of': kembar.to_dict(), 'needs_confirmation': True,
                      'roll_index': n - 1})
        keluar.append(_simpan_roll_baru(isi, v, kembar, user_id))
    return keluar


def _waste_dokumen(mi_id):
    """Waste yang masuk lagi dari satu dokumen pemakaian."""
    from models.product import Material
    from models.wms_advanced import InventoryTransaction

    keluar = []
    for t in InventoryTransaction.query.filter_by(reference_type='spunlace_waste', reference_id=mi_id).all():
        m = db.session.get(Material, t.material_id) if t.material_id else None
        keluar.append({'name': m.name if m else None, 'uom': t.uom,
                       'qty': round(float(t.quantity or 0), 2)})
    return keluar


def _roll_dokumen(mi):
    """Roll uji yang dicatat pada hari dan mesin yang sama dengan dokumen ini.

    Roll uji tidak menyimpan tautan ke dokumen pemakaiannya (memang tidak punya
    SPK yang menghubungkan keduanya), jadi yang dipakai tanggalnya - sama seperti
    cara bahan uji dicocokkan ke harinya di kartu neraca.
    """
    if mi.issue_type != JENIS_UJI or not mi.issue_date:
        return []
    q = ProductionRoll.query.filter(ProductionRoll.is_trial.is_(True),
                                    ProductionRoll.produced_at == mi.issue_date.date(),
                                    ProductionRoll.status != 'cancelled')
    return [{'id': r.id, 'number': r.display_number, 'product_name': r.product.name if r.product else None,
             'net_weight_kg': float(r.net_weight_kg or 0), 'grade': r.grade,
             'length_m': float(r.length_m) if r.length_m is not None else None}
            for r in q.order_by(ProductionRoll.roll_number).all()]


@production_roll_bp.route('/material-usage', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def daftar_pemakaian_bahan():
    """Pemakaian bahan spunlace yang sudah dicatat, terbaru dulu."""
    from models.material_issue import MaterialIssue

    a = request.args
    q = MaterialIssue.query.filter(MaterialIssue.department == 'Spunlace',
                                   MaterialIssue.status.in_(('issued', 'completed', 'partial')))
    if a.get('date_from'):
        q = q.filter(MaterialIssue.issue_date >= a['date_from'])
    if a.get('date_to'):
        q = q.filter(MaterialIssue.issue_date <= f"{a['date_to']} 23:59:59")
    if a.get('work_order_id'):
        q = q.filter(MaterialIssue.work_order_id == a['work_order_id'])

    keluar = []
    for mi in q.order_by(MaterialIssue.issue_date.desc(), MaterialIssue.id.desc()).limit(200).all():
        keluar.append({
            'id': mi.id, 'issue_number': mi.issue_number,
            'used_at': mi.issue_date.date().isoformat() if mi.issue_date else None,
            'keperluan': 'uji' if mi.issue_type == JENIS_UJI else 'produksi',
            'work_order_id': mi.work_order_id,
            'wo_number': mi.work_order.wo_number if mi.work_order else None,
            'notes': mi.notes,
            'items': _komposisi([{'name': i.description, 'uom': i.uom,
                                  'qty': round(float(i.issued_quantity or 0) - float(i.returned_quantity or 0), 2)}
                                 for i in mi.items]),
            'waste': _waste_dokumen(mi.id),
            'rolls': _roll_dokumen(mi),
        })
    return jsonify({'usages': keluar})


@production_roll_bp.route('/summary', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def summary():
    """Ringkasan produksi roll untuk periode yang dipilih."""
    a = request.args
    q = ProductionRoll.query.filter(ProductionRoll.status != 'cancelled')
    if a.get('date_from'):
        q = q.filter(ProductionRoll.produced_at >= a['date_from'])
    if a.get('date_to'):
        q = q.filter(ProductionRoll.produced_at <= a['date_to'])
    rows = q.all()
    per_grade = {}
    for r in rows:
        g = per_grade.setdefault(r.grade, {'grade': r.grade, 'label': GRADE_LABEL.get(r.grade, r.grade), 'rolls': 0, 'net_kg': 0.0})
        g['rolls'] += 1
        g['net_kg'] += float(r.net_weight_kg or 0)
    return jsonify({
        'rolls': len(rows),
        'net_kg': round(sum(float(r.net_weight_kg or 0) for r in rows), 2),
        'gross_kg': round(sum(float(r.gross_weight_kg or 0) for r in rows), 2),
        'by_grade': sorted(per_grade.values(), key=lambda g: g['grade']),
    })


@production_roll_bp.route('/<int:rid>/slit', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def slit_roll(rid):
    """Potong satu main roll jadi beberapa jumbo roll.

    Jumbo roll memakai nomor main roll-nya ditambah nomor repeat (500-1, 500-2, ...)
    dan tetap tertaut ke induknya, jadi dari jumbo roll bisa ditelusuri balik sampai
    SPK dan shift yang membuatnya. Stok main roll berkurang sebesar yang dipotong,
    stok jumbo roll bertambah, dan sisa potongan (waste sliting) boleh dikembalikan
    ke gudang bahan baku sebagai material daur ulang.
    """
    induk = db.session.get(ProductionRoll, rid)
    if not induk:
        raise RollError('Roll tidak ditemukan', 404)
    if induk.roll_type != 'main':
        raise RollError('Yang dipotong harus main roll', 409)
    if induk.status != 'available':
        raise RollError(f'Main roll ini berstatus {induk.status}, tidak bisa dipotong', 409)

    data = request.get_json() or {}
    baris = data.get('rolls') or []
    if not baris:
        raise RollError('Isi minimal satu jumbo roll hasil potongan')

    waste = _f(data.get('waste_kg')) if data.get('waste_kg') else 0.0
    if waste < 0:
        raise RollError('Waste sliting tidak boleh minus')

    user_id = int(get_jwt_identity())
    tersedia = _sisa_stok([induk]).get((induk.product_id, induk.batch_number), 0.0)
    if tersedia <= 0:
        tersedia = float(induk.net_weight_kg)    # belum masuk stok (gudang kain belum ada)

    anak_data = []
    total = 0.0
    dipakai = {int(c.repeat_number) for c in induk.children if c.repeat_number}
    urut = 1
    for i, b in enumerate(baris, 1):
        neto = _f(b.get('net_weight_kg'))
        bruto = _f(b.get('gross_weight_kg')) if b.get('gross_weight_kg') else neto
        if neto <= 0:
            raise RollError(f'Baris {i}: isi berat bersih jumbo roll')
        if neto > bruto:
            raise RollError(f'Baris {i}: berat bersih tidak boleh lebih besar dari berat kotor')
        grade = (b.get('grade') or induk.grade or 'A').upper()
        if grade not in GRADES:
            raise RollError(f'Baris {i}: grade hanya A, B, atau C')
        repeat = b.get('repeat_number')
        if repeat:
            repeat = int(repeat)
        else:
            while urut in dipakai:
                urut += 1
            repeat = urut
        if repeat in dipakai:
            raise RollError(f'Nomor repeat {repeat} sudah dipakai pada main roll ini')
        dipakai.add(repeat)
        total += neto
        anak_data.append({'repeat': repeat, 'neto': neto, 'bruto': bruto, 'grade': grade,
                          'length_m': _f(b.get('length_m')) if b.get('length_m') else None,
                          'width_cm': _f(b.get('width_cm')) if b.get('width_cm') else None,
                          'notes': (b.get('notes') or '').strip() or None})

    if total + waste > tersedia + 0.001:
        raise RollError(f'Jumlah potongan ({total + waste:,.2f} kg) melebihi sisa main roll '
                        f'({tersedia:,.2f} kg)'.replace(',', '#').replace('.', ',').replace('#', '.'))

    # Stok main roll berkurang sebanyak yang dipotong, termasuk waste-nya.
    terpakai = round(total + waste, 2)
    inv_induk = _baris_stok(induk)
    if inv_induk:
        if float(inv_induk.quantity_available or 0) < terpakai - 0.001:
            raise RollError('Sisa stok main roll tidak cukup untuk potongan sebanyak ini', 409)
        inv_induk.quantity_on_hand = float(inv_induk.quantity_on_hand) - terpakai
        inv_induk.quantity_available = float(inv_induk.quantity_available) - terpakai
        inv_induk.updated_at = datetime.utcnow()
        from utils.inventory_helpers import record_inventory_transaction
        record_inventory_transaction(
            transaction_type='stock_out', direction='out', quantity=terpakai,
            product_id=induk.product_id, from_location_id=inv_induk.location_id,
            batch_number=induk.batch_number, reference_type='roll_slitting', reference_id=induk.id,
            reference_number=induk.batch_number, notes=f'Sliting main roll {induk.batch_number}',
            created_by=user_id)

    anak_keluar = []
    for a in anak_data:
        anak = ProductionRoll(
            roll_number=induk.roll_number, cycle=induk.cycle, repeat_number=a['repeat'],
            roll_type='jumbo', parent_roll_id=induk.id, product_id=induk.product_id,
            work_order_id=induk.work_order_id, machine_id=induk.machine_id,
            produced_at=_tanggal_sliting(data, induk), shift=induk.shift,
            gross_weight_kg=a['bruto'], net_weight_kg=a['neto'], grade=a['grade'],
            length_m=a['length_m'], width_cm=a['width_cm'], notes=a['notes'],
            created_by=user_id,
        )
        anak.batch_number = _nomor_batch(anak.roll_number, anak.cycle, anak.repeat_number)
        db.session.add(anak)
        db.session.flush()
        _masukkan_stok(anak, user_id)
        anak_keluar.append(anak)

    if waste > 0:
        _catat_waste_sliting(induk, waste, data.get('waste_material_id'), user_id)

    sisa = tersedia - terpakai
    if sisa <= 0.001:
        induk.status = 'consumed'
    db.session.commit()
    return jsonify({'parent': induk.to_dict(), 'children': [a.to_dict() for a in anak_keluar],
                    'waste_kg': waste, 'remaining_kg': round(max(sisa, 0), 2)}), 201


def _tanggal_sliting(data, induk):
    try:
        return datetime.fromisoformat(str(data['slit_date'])).date() if data.get('slit_date') else induk.produced_at
    except (TypeError, ValueError):
        raise RollError('Tanggal sliting tidak valid')


def _catat_waste_sliting(induk, qty, material_id, user_id):
    """Waste sliting kembali ke gudang bahan baku kalau materialnya ditunjuk -
    di Fengsheng waste warna campur dipakai lagi sebagai campuran bantal."""
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone
    from utils.inventory_helpers import record_inventory_transaction

    if not material_id:
        record_inventory_transaction(
            transaction_type='waste', direction='out', quantity=qty,
            product_id=induk.product_id, batch_number=induk.batch_number,
            reference_type='roll_slitting_waste', reference_id=induk.id,
            notes=f'Waste sliting main roll {induk.batch_number}', created_by=user_id)
        return

    zona = WarehouseZone.query.filter(WarehouseZone.material_type == 'raw_materials').first()
    lokasi = WarehouseLocation.query.filter_by(zone_id=zona.id, is_active=True).first() if zona else None
    if not lokasi:
        raise RollError('Gudang bahan baku belum punya lokasi penyimpanan untuk menampung waste sliting', 409)

    inv = Inventory.query.filter_by(material_id=int(material_id), location_id=lokasi.id,
                                    batch_number=induk.batch_number).first()
    if not inv:
        inv = Inventory(material_id=int(material_id), location_id=lokasi.id, batch_number=induk.batch_number,
                        quantity_on_hand=0, quantity_available=0, stock_status='available', is_active=True)
        db.session.add(inv)
        db.session.flush()
    inv.quantity_on_hand = float(inv.quantity_on_hand or 0) + qty
    inv.quantity_available = float(inv.quantity_available or 0) + qty
    inv.updated_at = datetime.utcnow()
    record_inventory_transaction(
        transaction_type='stock_in', direction='in', quantity=qty,
        material_id=int(material_id), to_location_id=lokasi.id, batch_number=induk.batch_number,
        reference_type='roll_slitting_waste', reference_id=induk.id,
        notes=f'Waste sliting main roll {induk.batch_number} masuk gudang bahan baku', created_by=user_id)
