"""Pemakaian Barang - produksi mencatat bahan yang benar-benar dipakai.

Dokumen terakhir pada rantai bahan: Permintaan Barang -> Kirim Barang ->
Terima Barang -> **Pemakaian Barang**. Di sinilah jurnalnya terbentuk
(Dr Persediaan Barang Dalam Proses / Cr Persediaan), dan stoknya dipotong dari
LOKASI AREA PRODUKSI - bukan dari gudang penyimpanan, karena bahan yang belum
diserahkan gudang belum boleh dipakai siapa pun.

Mengikuti bentuk Accurate (Pengambilan Bahan Baku), diminta pemilik 2026-12-10.
"""
from datetime import datetime
from decimal import Decimal

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from models import db
from models.material_usage import MaterialUsage, MaterialUsageItem
from models.warehouse import Inventory, WarehouseLocation, WarehouseZone
from utils import generate_number_v2, tanggal_dokumen
from utils.auth_decorators import require_permission
from utils.inventory_helpers import record_inventory_transaction
from utils.opname_lock import check_opname_lock
from utils.timezone import get_local_now

material_usage_bp = Blueprint('material_usage', __name__)
Q = Decimal('0.0001')


class PakaiError(Exception):
    def __init__(self, pesan, status=400):
        super().__init__(pesan)
        self.pesan, self.status = pesan, status


@material_usage_bp.errorhandler(PakaiError)
def _tangani(e):
    db.session.rollback()
    return jsonify({'error': e.pesan}), e.status


def _d(v):
    return Decimal(str(v or 0))


def _waktu(tanggal):
    sekarang = get_local_now()
    if tanggal == sekarang.date():
        return sekarang
    return datetime.combine(tanggal, datetime.max.time().replace(microsecond=0))


def _lokasi_aktif(loc_id):
    lok = db.session.get(WarehouseLocation, int(loc_id)) if loc_id else None
    if not lok or not lok.is_active:
        raise PakaiError('Lokasi pemakaian tidak ditemukan atau sudah tidak aktif')
    return lok


def _lokasi_produksi(loc_id):
    """Lokasi pemakaian harus berada di zona produksi."""
    lok = _lokasi_aktif(loc_id)
    zona = db.session.get(WarehouseZone, lok.zone_id)
    if not zona or zona.zone_type != 'production':
        raise PakaiError(f'{getattr(zona, "name", "Lokasi itu")} bukan Area Produksi. Bahan '
                         'hanya boleh dipakai dari area produksi - gudang menyerahkannya '
                         'dulu lewat Kirim Barang.')
    return lok


def _boleh_dari_gudang(barang):
    """Chemical boleh dipakai langsung dari gudangnya sendiri.

    Keputusan pemilik 2026-12-11: "Chemical dari gudang chemical. Kain dan
    bahan kemas dari area produksi (krn harusnya ada staging di awal dari area
    WH ke Prod)". Kimia memang tidak di-staging - tangki dan drumnya tetap di
    gudang chemical sampai ditimbang.
    """
    return (getattr(barang, 'material_type', '') or '').lower() == 'chemical_materials'


def _lokasi_baris(loc_id, barang, bawaan):
    """Asal satu baris. Kosong = ikut asal dokumennya."""
    if not loc_id:
        return bawaan
    lok = _lokasi_aktif(loc_id)
    if lok.id == bawaan.id:
        return lok
    zona = db.session.get(WarehouseZone, lok.zone_id)
    if zona and zona.zone_type == 'production':
        return lok
    if _boleh_dari_gudang(barang):
        return lok
    raise PakaiError(
        f'{barang.name} diambil dari {getattr(zona, "name", "gudang itu")}, padahal bukan Area '
        'Produksi. Hanya bahan kimia yang boleh dipakai langsung dari gudangnya; kain dan '
        'kemasan diserahkan gudang dulu lewat Kirim Barang.')


# ─────────────────────────────────────────────
# Pilihan & stok siap pakai
# ─────────────────────────────────────────────
@material_usage_bp.route('/pilihan', methods=['GET'])
@jwt_required()
@require_permission('production.view', 'warehouse.view')
def pilihan():
    """Area produksi yang ada beserta isinya, supaya yang mengisi tahu bahan
    mana sudah diserahkan ke mana."""
    lokasi = (db.session.query(WarehouseLocation, WarehouseZone)
              .join(WarehouseZone, WarehouseZone.id == WarehouseLocation.zone_id)
              .filter(WarehouseZone.zone_type == 'production',
                      WarehouseZone.is_active.is_(True),
                      WarehouseLocation.is_active.is_(True))
              .order_by(WarehouseZone.name, WarehouseLocation.location_code).all())
    isi = {}
    for loc_id, n, qty in (db.session.query(
            Inventory.location_id, db.func.count(Inventory.id),
            db.func.coalesce(db.func.sum(Inventory.quantity_on_hand), 0))
            .filter(Inventory.quantity_on_hand > 0, Inventory.is_active.is_(True))
            .group_by(Inventory.location_id).all()):
        isi[loc_id] = (int(n or 0), float(qty or 0))
    # SPK yang sedang jalan ikut dikirim: pemakaian bahan hampir selalu untuk
    # satu SPK, dan tanpa itu biaya bahan pada WIP batch tidak pernah bertambah.
    from models.batch_scheduling import ProductionBatch
    from models.product import Material
    from models.production import WorkOrder
    spk = (WorkOrder.query
           .filter(WorkOrder.status.in_(['released', 'in_progress']))
           .order_by(WorkOrder.id.desc()).limit(200).all())
    batch = {}
    for b in (ProductionBatch.query
              .filter(ProductionBatch.work_order_id.in_([w.id for w in spk] or [0]))
              .order_by(ProductionBatch.id).all()):
        batch.setdefault(b.work_order_id, []).append(
            {'id': b.id, 'batch_number': getattr(b, 'batch_number', None)})

    # Gudang (selain area produksi) yang berisi bahan kimia - kimia dipakai
    # langsung dari sana, tidak lewat staging.
    gudang_kimia = []
    for l, z, n in (db.session.query(WarehouseLocation, WarehouseZone,
                                     db.func.count(Inventory.id))
                    .join(WarehouseZone, WarehouseZone.id == WarehouseLocation.zone_id)
                    .join(Inventory, Inventory.location_id == WarehouseLocation.id)
                    .join(Material, Material.id == Inventory.material_id)
                    .filter(WarehouseZone.zone_type != 'production',
                            WarehouseZone.is_active.is_(True),
                            WarehouseLocation.is_active.is_(True),
                            Inventory.quantity_on_hand > 0, Inventory.is_active.is_(True),
                            db.func.lower(Material.material_type) == 'chemical_materials')
                    .group_by(WarehouseLocation.id, WarehouseZone.id)
                    .order_by(WarehouseZone.name).all()):
        gudang_kimia.append({'id': l.id, 'label': f'{z.name} / {l.location_code}',
                             'item_count': int(n or 0)})

    return jsonify({'gudang_kimia': gudang_kimia, 'area_produksi': [
        {'id': l.id, 'label': f'{z.name} / {l.location_code}',
         'item_count': isi.get(l.id, (0, 0.0))[0],
         'total_qty': round(isi.get(l.id, (0, 0.0))[1], 3)} for l, z in lokasi],
        'work_orders': [
            {'id': w.id, 'wo_number': w.wo_number, 'status': w.status,
             'product_name': getattr(w.product, 'name', None) if getattr(w, 'product', None) else None,
             'batches': batch.get(w.id, [])} for w in spk]}), 200


@material_usage_bp.route('/stok/<int:loc_id>', methods=['GET'])
@jwt_required()
@require_permission('production.view', 'warehouse.view')
def stok_area(loc_id):
    """Isi satu lokasi yang boleh dipakai.

    Area produksi untuk semua barang; gudang lain hanya menampilkan bahan
    kimianya, karena cuma kimia yang boleh dipakai langsung dari gudang.
    """
    from models.product import Material, Product

    lok = _lokasi_aktif(loc_id)
    zona = db.session.get(WarehouseZone, lok.zone_id)
    hanya_kimia = not (zona and zona.zone_type == 'production')
    baris = []
    for inv in (Inventory.query
                .filter(Inventory.location_id == loc_id, Inventory.quantity_available > 0,
                        Inventory.is_active.is_(True))
                .all()):
        obj = (db.session.get(Material, inv.material_id) if inv.material_id
               else db.session.get(Product, inv.product_id) if inv.product_id else None)
        if obj is None:
            continue
        if hanya_kimia and not _boleh_dari_gudang(obj):
            continue
        baris.append({
            'inventory_id': inv.id, 'material_id': inv.material_id, 'product_id': inv.product_id,
            'item_code': getattr(obj, 'code', None), 'item_name': getattr(obj, 'name', None),
            'uom': getattr(obj, 'primary_uom', None),
            'batch_number': inv.batch_number, 'stock_status': inv.stock_status,
            'quantity': float(inv.quantity_available or 0),
            'unit_cost': float(getattr(obj, 'cost_per_unit', None) or getattr(obj, 'cost', 0) or 0),
        })
    baris.sort(key=lambda b: ((b['item_name'] or ''), (b['batch_number'] or '')))
    return jsonify({'lines': baris}), 200


# ─────────────────────────────────────────────
# Daftar & detail
# ─────────────────────────────────────────────
@material_usage_bp.route('', methods=['GET'])
@material_usage_bp.route('/', methods=['GET'])
@jwt_required()
@require_permission('production.view', 'warehouse.view')
def daftar():
    q = MaterialUsage.query
    if request.args.get('work_order_id'):
        q = q.filter(MaterialUsage.work_order_id == request.args.get('work_order_id', type=int))
    if request.args.get('status'):
        q = q.filter(MaterialUsage.status == request.args['status'])
    if request.args.get('dari'):
        q = q.filter(MaterialUsage.usage_date >= request.args['dari'])
    if request.args.get('sampai'):
        q = q.filter(MaterialUsage.usage_date <= request.args['sampai'])
    baris = q.order_by(MaterialUsage.usage_date.desc(), MaterialUsage.id.desc()).limit(500).all()
    return jsonify({'usages': [u.to_dict(with_items=False) for u in baris],
                    'total_cost': round(sum(float(u.total_cost or 0) for u in baris
                                            if u.status != 'cancelled'), 2)}), 200


@material_usage_bp.route('/<int:uid>', methods=['GET'])
@jwt_required()
@require_permission('production.view', 'warehouse.view')
def detail(uid):
    u = db.session.get(MaterialUsage, uid)
    if not u:
        raise PakaiError('Pemakaian tidak ditemukan', 404)
    return jsonify(u.to_dict()), 200


# ─────────────────────────────────────────────
# Mencatat pemakaian
# ─────────────────────────────────────────────
def _potong_stok(lok_id, b, qty, u, user_id):
    """Potong stok di area produksi, batch yang disebut kalau ada.

    Mengembalikan (biaya_satuan, total_biaya). Biaya diambil dari nilai
    penerimaan terakhir barang itu, bukan dari harga master - itu yang
    membuat BDP sama dengan nilai yang benar-benar keluar dari persediaan.
    """
    q = Inventory.query.filter(Inventory.location_id == lok_id,
                               Inventory.material_id == b.material_id,
                               Inventory.product_id == b.product_id,
                               Inventory.quantity_available > 0,
                               Inventory.is_active.is_(True))
    if b.batch_number:
        q = q.filter(Inventory.batch_number == b.batch_number)
    rows = q.order_by(Inventory.expiry_date.asc().nullslast(), Inventory.id.asc()).with_for_update().all()
    tersedia = sum((_d(r.quantity_available) for r in rows), Decimal('0'))
    if tersedia < qty:
        raise PakaiError(f'{b.item_name}: di area produksi hanya ada {float(tersedia):g} '
                         f'{b.uom or ""}'.strip() + f', diminta {float(qty):g}. Gudang perlu '
                         'mengirim dulu lewat Kirim Barang.')

    from utils.fifo_helper import _get_inventory_unit_cost
    sisa = qty
    total = Decimal('0')
    for r in rows:
        if sisa <= 0:
            break
        ambil = min(sisa, _d(r.quantity_available))
        r.quantity_on_hand = _d(r.quantity_on_hand) - ambil
        r.quantity_available = _d(r.quantity_available) - ambil
        r.updated_at = get_local_now()
        # Biaya per baris stok yang benar-benar diambil - penerimaan terakhir
        # barang itu, baru harga master sebagai cadangan.
        harga = _d(_get_inventory_unit_cost(r))
        total += ambil * harga
        record_inventory_transaction(
            transaction_type='material_usage', direction='out', quantity=float(ambil),
            product_id=b.product_id, material_id=b.material_id, from_location_id=lok_id,
            batch_number=r.batch_number, lot_number=r.lot_number,
            reference_type='material_usage', reference_id=u.id, reference_number=u.usage_number,
            work_order_id=u.work_order_id,
            unit_cost=float(harga), total_cost=float(ambil * harga),
            transaction_date=_waktu(u.usage_date), created_by=user_id,
            notes=f'Pemakaian {u.usage_number}')
        sisa -= ambil
    satuan = (total / qty) if qty else Decimal('0')
    return float(satuan), float(round(total, 2))


def _jurnal(u, user_id):
    """Dr Persediaan Barang Dalam Proses / Cr Persediaan - per akun barangnya.

    Sisi kredit dipecah per AKUN BARANG, bukan dikreditkan seluruhnya ke satu
    akun persediaan bawaan: pemakaian kemasan dan bahan kimia tidak boleh
    tercatat keluar dari Persediaan Bahan Baku (Giwa, 2026-12-07).
    """
    from models.approval_workflow import PendingJournalEntry
    from models.finance import GlobalAccountDefault
    from utils.finance_helpers import is_period_locked, post_pending_journal, resolve_account

    total = float(u.total_cost or 0)
    if total <= 0:
        return      # bahan berbiaya 0: jangan memposting jurnal Rp0 palsu
    if is_period_locked(u.usage_date, transaction_type='journal_entry'):
        raise PakaiError(f'Periode {u.usage_date:%Y-%m} sudah ditutup, pemakaian bertanggal '
                         'itu tidak bisa dijurnal', 409)

    wip = GlobalAccountDefault.query.filter_by(transaction_key='wip_persediaan').first()
    if not wip:
        raise PakaiError('Akun Persediaan Barang Dalam Proses belum diatur. Setel kunci '
                         '"wip_persediaan" di Pengaturan Akun dulu.')

    per_akun = {}
    for b in u.items:
        nilai = float(b.total_cost or 0)
        if nilai <= 0:
            continue
        try:
            akun = resolve_account('akun_persediaan_id', product_id=b.product_id,
                                   material_id=b.material_id, category_id=None)
        except ValueError:
            akun = None
        if not akun:
            raise PakaiError(f'Akun persediaan untuk {b.item_name} belum diatur, jurnalnya '
                             'tidak akan seimbang. Atur di master barang atau Pengaturan Akun.')
        per_akun[akun] = round(per_akun.get(akun, 0.0) + nilai, 2)

    lines = [{'account_id': wip.account_id, 'debit': total, 'credit': 0,
              'description': f'Bahan masuk BDP - {u.usage_number}'}]
    lines += [{'account_id': a, 'debit': 0, 'credit': n,
               'description': f'Pemakaian persediaan - {u.usage_number}'}
              for a, n in sorted(per_akun.items())]
    pending = PendingJournalEntry(
        workflow_id=None, entry_date=u.usage_date,
        description=f'Pemakaian Barang {u.usage_number}', reference=u.usage_number,
        lines=lines, total_debit=total, total_credit=total, created_by=user_id)
    db.session.add(pending)
    db.session.flush()
    entries = post_pending_journal(pending.id, posted_by_user_id=user_id,
                                   reference_type='material_usage', reference_id=u.id)
    if entries:
        u.journal_number = entries[0].entry_number.rsplit('-', 1)[0]


def _lokasi_berisi(material_id, batch_number=None):
    """Lokasi yang BENAR-BENAR memegang barang ini, yang paling banyak isinya.

    Dipakai pencatatan dari dokumen lain (mis. Manufacturing Batch Record)
    yang tidak menyebut lokasinya: yang ditulis di kertas cuma "ethanol 117,15
    L", bukan rak mana. Batch yang disebut didahulukan kalau ada.
    """
    q = Inventory.query.filter(Inventory.material_id == material_id,
                               Inventory.quantity_available > 0,
                               Inventory.is_active.is_(True))
    baris = q.order_by(Inventory.quantity_available.desc()).all()
    if batch_number:
        cocok = [b for b in baris if (b.batch_number or '') == batch_number]
        if cocok:
            return db.session.get(WarehouseLocation, cocok[0].location_id)
    if not baris:
        return None
    return db.session.get(WarehouseLocation, baris[0].location_id)


def buat_pemakaian_internal(baris, user_id, tanggal=None, work_order_id=None,
                            production_batch_id=None, catatan=None):
    """Catat Pemakaian Barang dari dokumen lain, bukan dari formulirnya.

    Dipakai Manufacturing Batch Record: menutup lembar mixing memotong kimianya
    sebanyak yang benar-benar ditimbang. Lewat dokumen yang SAMA dengan
    pemakaian lain supaya "bahan ini keluar ke mana" tetap satu tempat
    melihatnya, dan jurnalnya ikut terbentuk.

    `baris`: [{material_id, quantity, item_name, uom, batch_number, notes}]
    Mengembalikan nomor dokumennya.
    """
    from models.product import Material

    tgl = tanggal or get_local_now().date()
    if hasattr(tgl, 'date'):
        tgl = tgl.date()

    lokasi_awal = None
    siap = []
    for n, b in enumerate(baris, start=1):
        barang = db.session.get(Material, b.get('material_id'))
        if not barang:
            raise PakaiError(f'Baris {n}: barang tidak ditemukan')
        qty = _d(b.get('quantity'))
        if qty <= 0:
            continue
        lok = _lokasi_berisi(barang.id, b.get('batch_number'))
        if not lok:
            raise PakaiError(f'{barang.name}: tidak ada stoknya di gudang mana pun, '
                             'jadi pemakaiannya tidak bisa dicatat')
        lokasi_awal = lokasi_awal or lok
        siap.append((barang, qty, lok, b))
    if not siap:
        return None

    u = MaterialUsage(
        usage_number=generate_number_v2('material_usage', 'PB', MaterialUsage, 'usage_number',
                                        style='slashed', tanggal=tgl),
        usage_date=tgl, from_location_id=lokasi_awal.id,
        work_order_id=work_order_id or None, production_batch_id=production_batch_id or None,
        notes=catatan, status='posted', created_by=user_id)
    db.session.add(u)
    db.session.flush()

    total = 0.0
    for n, (barang, qty, lok, b) in enumerate(siap, start=1):
        item = MaterialUsageItem(
            usage_id=u.id, line_number=n, material_id=barang.id,
            from_location_id=lok.id,
            item_name=(b.get('item_name') or barang.name)[:255],
            batch_number=(b.get('batch_number') or '').strip() or None,
            uom=b.get('uom') or barang.primary_uom, quantity=qty,
            notes=(b.get('notes') or '').strip() or None)
        db.session.add(item)
        db.session.flush()
        satuan, biaya = _potong_stok(lok.id, item, qty, u, user_id)
        item.unit_cost, item.total_cost = satuan, biaya
        total += biaya

    u.total_cost = round(total, 2)
    _jurnal(u, user_id)
    _tambah_biaya_wip(u)
    return u.usage_number


def stok_area_produksi(material_id=None, product_id=None):
    """[(lokasi_id, jumlah tersedia)] barang ini di semua Area Produksi, terbanyak dulu."""
    q = (db.session.query(Inventory.location_id, db.func.sum(Inventory.quantity_available))
         .join(WarehouseLocation, WarehouseLocation.id == Inventory.location_id)
         .join(WarehouseZone, WarehouseZone.id == WarehouseLocation.zone_id)
         .filter(WarehouseZone.zone_type == 'production', WarehouseLocation.is_active.is_(True),
                 Inventory.is_active.is_(True), Inventory.quantity_available > 0))
    q = q.filter(Inventory.material_id == material_id) if material_id else q.filter(Inventory.product_id == product_id)
    rows = q.group_by(Inventory.location_id).all()
    return sorted(((lid, _d(n)) for lid, n in rows), key=lambda x: -x[1])


def buat_pemakaian_area_produksi(baris, user_id, tanggal, work_order_id=None,
                                 production_batch_id=None, catatan=None):
    """Pemakaian dari Area Produksi saja (input produksi per batch, 2026-12-21).

    `baris`: [{material_id | product_id, quantity, item_name, uom}]. Barang boleh
    bahan maupun produk setengah jadi (kain gloves), diambil dari area yang
    paling banyak isinya dulu, boleh lebih dari satu area. Semua kekurangan
    dilaporkan sekaligus supaya gudang bisa mengirim dalam satu kali Kirim Barang.
    Mengembalikan MaterialUsage, atau None kalau tidak ada yang dipakai.
    """
    rencana, kurang = [], []
    for b in baris:
        qty = _d(b.get('quantity'))
        if qty <= 0:
            continue
        stok = stok_area_produksi(b.get('material_id'), b.get('product_id'))
        ada = sum((n for _, n in stok), Decimal('0'))
        if ada < qty:
            kurang.append(f"{b.get('item_name')}: perlu {float(qty):g} {b.get('uom') or ''}".rstrip()
                          + f", di Area Produksi ada {float(ada):g}")
            continue
        sisa, potong = qty, []
        for lid, n in stok:
            if sisa <= 0:
                break
            ambil = min(n, sisa)
            potong.append((lid, ambil))
            sisa -= ambil
        rencana.append((b, potong))
    if kurang:
        raise PakaiError('Stok di Area Produksi belum cukup - gudang perlu Kirim Barang dulu. '
                         + '; '.join(kurang))
    if not rencana:
        return None

    u = MaterialUsage(
        usage_number=generate_number_v2('material_usage', 'PB', MaterialUsage, 'usage_number',
                                        style='slashed', tanggal=tanggal),
        usage_date=tanggal, from_location_id=rencana[0][1][0][0],
        work_order_id=work_order_id, production_batch_id=production_batch_id,
        notes=catatan, status='posted', created_by=user_id)
    db.session.add(u)
    db.session.flush()
    total, n = 0.0, 0
    biaya_baris = []
    for b, potong in rencana:
        biaya_b = 0.0
        for lid, qty in potong:
            n += 1
            item = MaterialUsageItem(
                usage_id=u.id, line_number=n, material_id=b.get('material_id'), product_id=b.get('product_id'),
                from_location_id=lid, item_name=(b.get('item_name') or '-')[:255], uom=b.get('uom'), quantity=qty)
            db.session.add(item)
            db.session.flush()
            _, biaya = _potong_stok(lid, item, qty, u, user_id)
            item.unit_cost, item.total_cost = (biaya / float(qty)) if qty else 0, biaya
            biaya_b += biaya
        biaya_baris.append(round(biaya_b, 2))
        total += biaya_b
    u.total_cost = round(total, 2)
    _jurnal(u, user_id)
    _tambah_biaya_wip(u)
    u._biaya_baris = biaya_baris
    return u


@material_usage_bp.route('', methods=['POST'])
@material_usage_bp.route('/', methods=['POST'])
@jwt_required()
@require_permission('production.create', 'warehouse.create')
def buat():
    """Catat pemakaian: stok berkurang di area produksi, jurnalnya terbentuk."""
    from models.product import Material, Product

    user_id = int(get_jwt_identity())
    data = request.get_json() or {}

    lok = _lokasi_produksi(data.get('from_location_id'))
    lock = check_opname_lock(location_id=lok.id)
    if lock['locked']:
        raise PakaiError(lock['message'], 423)

    tgl = tanggal_dokumen(data.get('usage_date'))
    tgl = (tgl.date() if hasattr(tgl, 'date') else tgl) or get_local_now().date()
    if tgl > get_local_now().date():
        raise PakaiError('Tanggal pemakaian tidak boleh di masa depan')

    masuk = data.get('items') or []
    if not masuk:
        raise PakaiError('Isi bahan yang dipakai')

    u = MaterialUsage(
        usage_number=generate_number_v2('material_usage', 'PB', MaterialUsage, 'usage_number',
                                        style='slashed', tanggal=tgl),
        usage_date=tgl, from_location_id=lok.id,
        work_order_id=data.get('work_order_id') or None,
        production_batch_id=data.get('production_batch_id') or None,
        notes=(data.get('notes') or '').strip() or None,
        status='posted', created_by=user_id)
    db.session.add(u)
    db.session.flush()

    total = 0.0
    for n, b in enumerate(masuk, start=1):
        pid, mid = b.get('product_id') or None, b.get('material_id') or None
        if not (pid or mid):
            raise PakaiError(f'Baris {n}: barangnya belum dipilih')
        if pid and mid:
            raise PakaiError(f'Baris {n}: pilih produk ATAU bahan, bukan dua-duanya')
        barang = db.session.get(Product, pid) if pid else db.session.get(Material, mid)
        if not barang:
            raise PakaiError(f'Baris {n}: barang tidak ditemukan')
        qty = _d(b.get('quantity'))
        if qty <= 0:
            raise PakaiError(f'Baris {n}: jumlah pemakaian harus lebih dari 0')

        item = MaterialUsageItem(
            usage_id=u.id, line_number=n, material_id=mid, product_id=pid,
            material_issue_item_id=b.get('material_issue_item_id') or None,
            item_name=(b.get('item_name') or barang.name)[:255],
            batch_number=(b.get('batch_number') or '').strip() or None,
            uom=b.get('uom') or getattr(barang, 'primary_uom', None), quantity=qty,
            notes=(b.get('notes') or '').strip() or None)
        asal = _lokasi_baris(b.get('from_location_id'), barang, lok)
        item.from_location_id = asal.id
        db.session.add(item)
        db.session.flush()
        satuan, biaya = _potong_stok(asal.id, item, qty, u, user_id)
        item.unit_cost, item.total_cost = satuan, biaya
        total += biaya

    u.total_cost = round(total, 2)
    _jurnal(u, user_id)
    _tambah_biaya_wip(u)
    db.session.commit()
    return jsonify(u.to_dict()), 201


def _tambah_biaya_wip(u, pengurang=False):
    """Biaya bahan pada WIP batch ikut bertambah saat pemakaian dicatat.

    Dulu diisi sekali di muka dari BOM saat SPK dimulai - angka rencana, bukan
    yang betul-betul dipakai.
    """
    if not u.work_order_id:
        return
    try:
        from models.production import WIPBatch
        wip = WIPBatch.query.filter_by(work_order_id=u.work_order_id).first()
        if not wip:
            return
        nilai = float(u.total_cost or 0) * (-1 if pengurang else 1)
        wip.material_cost = float(wip.material_cost or 0) + nilai
        if hasattr(wip, 'update_wip_value'):
            wip.update_wip_value()
    except Exception as e:                                  # noqa: BLE001
        current_app.logger.warning('Biaya WIP gagal diperbarui untuk %s: %s', u.usage_number, e)


@material_usage_bp.route('/<int:uid>/cancel', methods=['POST'])
@jwt_required()
@require_permission('production.create', 'warehouse.create')
def batalkan(uid):
    """Batalkan pemakaian: bahannya kembali ke area produksi, jurnalnya dibalik."""
    from utils.finance_helpers import is_period_locked, reverse_accounting_entries

    user_id = int(get_jwt_identity())
    u = db.session.get(MaterialUsage, uid)
    if not u:
        raise PakaiError('Pemakaian tidak ditemukan', 404)
    if u.status == 'cancelled':
        raise PakaiError('Pemakaian ini sudah dibatalkan', 409)
    if is_period_locked(u.usage_date, transaction_type='journal_entry'):
        raise PakaiError(f'Periode {u.usage_date:%Y-%m} sudah ditutup, jurnalnya tidak bisa '
                         'dibalik', 409)
    alasan = ((request.get_json(silent=True) or {}).get('reason') or '').strip()
    if not alasan:
        raise PakaiError('Tulis alasan pembatalannya - bahannya sudah tercatat terpakai')
    batalkan_pemakaian(u, user_id, alasan)
    db.session.commit()
    return jsonify(u.to_dict()), 200


def batalkan_pemakaian(u, user_id, alasan):
    """Inti pembatalan (tanpa commit): bahan kembali ke asalnya, jurnal dibalik.

    Dipakai juga oleh pembatalan isian produksi per batch.
    """
    from utils.finance_helpers import is_period_locked, reverse_accounting_entries
    if u.status == 'cancelled':
        return
    if is_period_locked(u.usage_date, transaction_type='journal_entry'):
        raise PakaiError(f'Periode {u.usage_date:%Y-%m} sudah ditutup, jurnalnya tidak bisa '
                         'dibalik', 409)
    reverse_accounting_entries('material_usage', u.id, u.usage_date, user_id,
                               description=f'Pembatalan Pemakaian Barang {u.usage_number}')
    for b in u.items:
        # Kembali ke tempat asal BARIS itu, bukan asal dokumennya - sejak satu
        # dokumen boleh mengambil dari dua tempat, keduanya bisa berbeda.
        asal_id = b.from_location_id or u.from_location_id
        inv = Inventory.query.filter_by(location_id=asal_id, material_id=b.material_id,
                                        product_id=b.product_id, batch_number=b.batch_number,
                                        is_active=True).with_for_update().first()
        if inv:
            inv.quantity_on_hand = _d(inv.quantity_on_hand) + _d(b.quantity)
            inv.quantity_available = _d(inv.quantity_available) + _d(b.quantity)
        else:
            db.session.add(Inventory(material_id=b.material_id, product_id=b.product_id,
                                     location_id=asal_id,
                                     quantity_on_hand=b.quantity, quantity_available=b.quantity,
                                     batch_number=b.batch_number, stock_status='available',
                                     is_active=True, created_by=user_id))
        record_inventory_transaction(
            transaction_type='material_usage_reversal', direction='in', quantity=float(b.quantity),
            product_id=b.product_id, material_id=b.material_id, to_location_id=asal_id,
            batch_number=b.batch_number, reference_type='material_usage_cancel',
            reference_id=u.id, reference_number=u.usage_number,
            unit_cost=float(b.unit_cost or 0), total_cost=float(b.total_cost or 0),
            transaction_date=_waktu(u.usage_date), created_by=user_id,
            notes=f'Pembatalan pemakaian {u.usage_number}: {alasan}'[:255])

    _tambah_biaya_wip(u, pengurang=True)
    u.status = 'cancelled'
    u.cancelled_by, u.cancelled_at, u.cancel_reason = user_id, datetime.utcnow(), alasan
