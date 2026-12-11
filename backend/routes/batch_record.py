"""Batch Record - cetakan terkendali dan kopian terisinya.

Pemilik 2026-12-11: "MBR itu master batch record". Kodenya berpola, dan
awalannya ditentukan tahapnya:

    MBR-<produk>-<no urut>   cetakan mixing/produksi
    PBR-<produk>-<no urut>   cetakan pengemasan

Segmen tengahnya produk atau mereknya: "MBR-IDM = IDM itu indomaret",
"MBF = Mahakam Beta Farma" (Octenic). Jadi MBR-IDM-01 dan PBR-MBF-01 yang terlihat
di kertas itu dua PRODUK yang berbeda - "yg kamu lihat bukan pasangannya" -
bukan lembar mixing dan lembar kemasan untuk satu bets.

Yang dipasangkan tetap nomor batch: "setiap kopian batch record identitas
nyambung ke nomor batch". Nomor itu diminta sejak lembarnya diterbitkan, tidak
boleh kembar dalam satu cetakan, dan tidak boleh dikosongkan belakangan. Untuk
satu produk, lembar MBR dan lembar PBR bets yang sama memakai nomor batch yang
sama, dan `GET /?batch_number=` menyandingkannya.

Catatan proses - premiksnya TIDAK pernah jadi barang berstok, karena BOM
digabung sampai barang jadi.

Satu hal yang memang menggerakkan stok: pemakaian CHEMICAL-nya. Pemilik
2026-12-11: "Pemakaian Chemical di MBR tidak perlu rekonsiliasi, cukup diinput
sesuai angka yang ditimbang ke ERP." Jadi menutup lembar ini memotong kimianya
sebanyak yang BENAR-BENAR DITIMBANG (bukan sebanyak formulanya), langsung dari
gudang chemical - kimia tidak di-staging.

Kain dan bahan kemas tidak disentuh di sini: keduanya direkonsiliasi di PBR
(Packaging Batch Record) dan dicatat sekali sesudah pengemasan sekunder.

Dua tingkat, mengikuti kertasnya:
- Cetakan (`/master`) : terkendali per produk, punya Revision No.
- Kopian (`/`)    : satu per bets yang benar-benar dibuat, dikenali dari nomor
                    batch-nya. Jumlah menurut formula DISKALAKAN ke ukuran bets
                    lembar itu, jadi bets 75 liter tidak perlu cetakan sendiri.
"""
from datetime import datetime

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from models import db
from models.batch_record import (TAHAP, MasterBatchRecord, MasterBatchRecordItem,
                                 MasterBatchRecordStep, BatchRecord,
                                 BatchRecordItem, BatchRecordStep)
from utils import generate_number_v2, tanggal_dokumen
from utils.auth_decorators import require_permission
from utils.timezone import get_local_now

batch_record_bp = Blueprint('batch_record', __name__)


class BatchError(Exception):
    def __init__(self, pesan, status=400):
        super().__init__(pesan)
        self.pesan, self.status = pesan, status


@batch_record_bp.errorhandler(BatchError)
def _tangani(e):
    db.session.rollback()
    return jsonify({'error': e.pesan}), e.status


def _angka(v, bawaan=None):
    if v in (None, ''):
        return bawaan
    try:
        return float(v)
    except (TypeError, ValueError):
        raise BatchError(f'"{v}" bukan angka')


# ─────────────────────────────────────────────
# Master: formula baku
# ─────────────────────────────────────────────
@batch_record_bp.route('/master', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def daftar_master():
    q = MasterBatchRecord.query
    if request.args.get('aktif') != 'semua':
        q = q.filter(MasterBatchRecord.is_active.is_(True))
    baris = q.order_by(MasterBatchRecord.code).all()
    return jsonify({'master': [m.to_dict(full=False) for m in baris]}), 200


@batch_record_bp.route('/master/<int:mid>', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def detail_master(mid):
    m = db.session.get(MasterBatchRecord, mid)
    if not m:
        raise BatchError('Cetakan tidak ditemukan', 404)
    return jsonify(m.to_dict()), 200


def _isi_master(m, data, user_id):
    from models.product import Material

    m.code = (data.get('code') or m.code or '').strip().upper()
    m.title = (data.get('title') or m.title or '').strip()
    if not m.code or not m.title:
        raise BatchError('Kode dan judul cetakan wajib diisi')
    m.product_id = data.get('product_id') or None
    m.base_code = (data.get('base_code') or '').strip() or None
    m.revision_no = str(data.get('revision_no') or m.revision_no or '0')
    tahap = (data.get('stage') or m.stage or 'mixing').strip()
    if tahap not in TAHAP:
        raise BatchError('Tahapnya "mixing" atau "kemasan"')
    m.stage = tahap

    # Kodenya berpola MBR-<produk>-<no urut> untuk mixing, PBR-... untuk
    # kemasan. Awalan yang tidak cocok tahapnya dulu lolos tanpa ada yang
    # menyadarinya - cetakan kemasan bernama MBR- baru terasa salah waktu
    # lembarnya sudah dipakai di lini.
    harus = 'PBR' if tahap == 'kemasan' else 'MBR'
    if not m.code.startswith(harus + '-'):
        raise BatchError(f'Kode cetakan {tahap} diawali "{harus}-" '
                         f'— polanya {harus}-<produk>-<no urut>, mis. {harus}-IDM-01')
    if len(m.code.split('-')) < 3:
        raise BatchError(f'Kode belum lengkap — polanya {harus}-<produk>-<no urut>, '
                         f'mis. {harus}-IDM-01')
    m.batch_size = _angka(data.get('batch_size'), float(m.batch_size or 0) or None)
    m.batch_uom = (data.get('batch_uom') or m.batch_uom or '').strip()
    if not m.batch_size or m.batch_size <= 0 or not m.batch_uom:
        raise BatchError('Ukuran bets baku beserta satuannya wajib diisi')
    m.spec_text = (data.get('spec_text') or '').strip() or None
    m.adjustment_note = (data.get('adjustment_note') or '').strip() or None
    if 'is_active' in data:
        m.is_active = bool(data['is_active'])

    if 'items' in data:
        m.items.clear()
        db.session.flush()
        for n, b in enumerate(data.get('items') or [], start=1):
            nama = (b.get('item_name') or '').strip()
            mid_ = b.get('material_id') or None
            bahan = db.session.get(Material, mid_) if mid_ else None
            if mid_ and not bahan:
                raise BatchError(f'Baris {n}: bahan tidak ditemukan')
            jumlah = _angka(b.get('quantity_std'))
            if jumlah is None or jumlah <= 0:
                raise BatchError(f'Baris {n}: jumlah untuk ukuran bets baku harus lebih dari 0')
            m.items.append(MasterBatchRecordItem(
                line_number=n, material_id=mid_,
                item_name=(nama or getattr(bahan, 'name', ''))[:255],
                percentage=_angka(b.get('percentage')), quantity_std=jumlah,
                uom=(b.get('uom') or getattr(bahan, 'primary_uom', None))))
        if not m.items:
            raise BatchError('Cetakannya belum berisi bahan apa pun')

    for kind in ('clearance', 'procedure'):
        if kind not in data:
            continue
        for s in [x for x in m.steps if x.kind == kind]:
            m.steps.remove(s)
        db.session.flush()
        for n, b in enumerate(data.get(kind) or [], start=1):
            teks = (b.get('text') or '').strip() if isinstance(b, dict) else str(b).strip()
            if not teks:
                continue
            m.steps.append(MasterBatchRecordStep(
                kind=kind, line_number=n, text=teks,
                parameter=((b.get('parameter') or '').strip() or None)
                if isinstance(b, dict) else None))

    m.created_by = m.created_by or user_id


@batch_record_bp.route('/master', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def buat_master():
    user_id = int(get_jwt_identity())
    data = request.get_json() or {}
    if MasterBatchRecord.query.filter_by(code=(data.get('code') or '').strip()).first():
        raise BatchError(f'Kode {data.get("code")} sudah dipakai formula lain', 409)
    m = MasterBatchRecord()
    _isi_master(m, data, user_id)
    db.session.add(m)
    db.session.commit()
    return jsonify(m.to_dict()), 201


@batch_record_bp.route('/master/<int:mid>', methods=['PUT'])
@jwt_required()
@require_permission('production.create')
def ubah_master(mid):
    user_id = int(get_jwt_identity())
    m = db.session.get(MasterBatchRecord, mid)
    if not m:
        raise BatchError('Cetakan tidak ditemukan', 404)
    data = request.get_json() or {}
    kode = (data.get('code') or '').strip()
    if kode and kode != m.code and MasterBatchRecord.query.filter_by(code=kode).first():
        raise BatchError(f'Kode {kode} sudah dipakai formula lain', 409)
    _isi_master(m, data, user_id)
    db.session.commit()
    return jsonify(m.to_dict()), 200


# ─────────────────────────────────────────────
# Lembar: satu bets yang benar-benar dibuat
# ─────────────────────────────────────────────
@batch_record_bp.route('', methods=['GET'])
@batch_record_bp.route('/', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def daftar():
    q = BatchRecord.query
    if request.args.get('status'):
        q = q.filter(BatchRecord.status == request.args['status'])
    if request.args.get('batch_number'):
        q = q.filter(BatchRecord.batch_number == request.args['batch_number'])
    if request.args.get('mbr_id'):
        q = q.filter(BatchRecord.mbr_id == request.args.get('mbr_id', type=int))
    baris = q.order_by(BatchRecord.made_on.desc(),
                       BatchRecord.id.desc()).limit(500).all()
    return jsonify({'records': [r.to_dict(full=False) for r in baris]}), 200


@batch_record_bp.route('/<int:rid>', methods=['GET'])
@jwt_required()
@require_permission('production.view')
def detail(rid):
    r = db.session.get(BatchRecord, rid)
    if not r:
        raise BatchError('Lembar batch tidak ditemukan', 404)
    return jsonify(r.to_dict()), 200


@batch_record_bp.route('', methods=['POST'])
@batch_record_bp.route('/', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def buat():
    """Terbitkan lembar baru dari formula; jumlahnya diskalakan ke ukuran bets."""
    user_id = int(get_jwt_identity())
    data = request.get_json() or {}

    m = db.session.get(MasterBatchRecord, data.get('mbr_id'))
    if not m:
        raise BatchError('Pilih formula (Master Batch Record) yang dipakai')
    if not m.is_active:
        raise BatchError(f'Formula {m.code} sudah tidak aktif')
    if not m.items:
        raise BatchError(f'Formula {m.code} belum berisi bahan apa pun')

    tgl = tanggal_dokumen(data.get('made_on'))
    tgl = (tgl.date() if hasattr(tgl, 'date') else tgl) or get_local_now().date()
    if tgl > get_local_now().date():
        raise BatchError('Tanggal pembuatan tidak boleh di masa depan')

    # "setiap kopian batch record identitas nyambung ke nomor batch" - jadi
    # diminta di muka, bukan menyusul saat ditutup. Nomor batch inilah yang
    # menyambungkan lembar mixing dengan lembar kemasan untuk bets yang sama.
    nomor_batch = (data.get('batch_number') or '').strip()
    if not nomor_batch:
        raise BatchError('Nomor batch wajib diisi - itu identitas lembar ini')
    kembar = BatchRecord.query.filter(
        BatchRecord.batch_number == nomor_batch,
        BatchRecord.mbr_id == m.id,
        BatchRecord.status != 'dibatalkan').first()
    if kembar:
        raise BatchError(f'Batch {nomor_batch} sudah punya lembar {kembar.record_number} '
                         f'untuk cetakan {m.code}', 409)

    ukuran = _angka(data.get('batch_size'), float(m.batch_size))
    if not ukuran or ukuran <= 0:
        raise BatchError('Ukuran bets harus lebih dari 0')
    # Formula ditulis untuk ukuran bets baku; bets yang lain tinggal diskalakan,
    # jadi bets 75 liter tidak perlu formula sendiri.
    faktor = ukuran / float(m.batch_size)

    r = BatchRecord(
        record_number=generate_number_v2('batch_record', 'BR',
                                         BatchRecord, 'record_number',
                                         style='slashed', tanggal=tgl),
        mbr_id=m.id, made_on=tgl, batch_number=nomor_batch,
        mixer_number=(data.get('mixer_number') or '').strip() or None,
        batch_size=ukuran, batch_uom=data.get('batch_uom') or m.batch_uom,
        work_order_id=data.get('work_order_id') or None,
        notes=(data.get('notes') or '').strip() or None,
        status='draft', created_by=user_id)
    db.session.add(r)
    db.session.flush()

    for it in m.items:
        r.items.append(BatchRecordItem(
            line_number=it.line_number, material_id=it.material_id, item_name=it.item_name,
            percentage=it.percentage,
            quantity_std=round(float(it.quantity_std or 0) * faktor, 4), uom=it.uom))
    for st in m.steps:
        r.steps.append(BatchRecordStep(
            kind=st.kind, line_number=st.line_number, text=st.text, parameter=st.parameter))

    db.session.commit()
    return jsonify(r.to_dict()), 201


@batch_record_bp.route('/<int:rid>', methods=['PUT'])
@jwt_required()
@require_permission('production.create')
def isi(rid):
    """Isi lembarnya: penimbangan, nomor batch bahan, jam langkah, pH/IR."""
    r = db.session.get(BatchRecord, rid)
    if not r:
        raise BatchError('Lembar batch tidak ditemukan', 404)
    if r.status != 'draft':
        raise BatchError(f'Lembar ini sudah {r.status} - tidak bisa diubah lagi', 409)
    data = request.get_json() or {}

    if 'batch_number' in data:
        nomor_batch = (data.get('batch_number') or '').strip()
        if not nomor_batch:
            raise BatchError('Nomor batch tidak boleh dikosongkan - itu identitas lembar ini')
        r.batch_number = nomor_batch
    for kolom in ('mixer_number', 'result_ph', 'result_ir',
                  'adjustment', 'aroma_check', 'notes'):
        if kolom in data:
            setattr(r, kolom, (data.get(kolom) or '').strip() or None)
    if data.get('made_on'):
        tgl = tanggal_dokumen(data['made_on'])
        tgl = tgl.date() if hasattr(tgl, 'date') else tgl
        if tgl and tgl > get_local_now().date():
            raise BatchError('Tanggal pembuatan tidak boleh di masa depan')
        r.made_on = tgl or r.made_on

    per_id = {i.id: i for i in r.items}
    for b in data.get('items') or []:
        it = per_id.get(b.get('id'))
        if not it:
            continue
        if 'quantity_weighed' in b:
            nilai = _angka(b.get('quantity_weighed'))
            if nilai is not None and nilai < 0:
                raise BatchError(f'{it.item_name}: penimbangan tidak boleh negatif')
            it.quantity_weighed = nilai
        for kolom in ('material_batch_number', 'weighed_by', 'checked_by'):
            if kolom in b:
                setattr(it, kolom, (b.get(kolom) or '').strip() or None)

    langkah = {s.id: s for s in r.steps}
    for b in data.get('steps') or []:
        st = langkah.get(b.get('id'))
        if not st:
            continue
        if 'done' in b:
            st.done = bool(b['done'])
        for kolom in ('done_by', 'verified_by', 'started_at', 'finished_at'):
            if kolom in b:
                setattr(st, kolom, (b.get(kolom) or '').strip() or None)

    db.session.commit()
    return jsonify(r.to_dict()), 200


@batch_record_bp.route('/<int:rid>/selesai', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def selesaikan(rid):
    """Tutup lembarnya. Line clearance wajib lengkap dulu - itu gunanya ada."""
    user_id = int(get_jwt_identity())
    r = db.session.get(BatchRecord, rid)
    if not r:
        raise BatchError('Lembar batch tidak ditemukan', 404)
    if r.status != 'draft':
        raise BatchError(f'Lembar ini sudah {r.status}', 409)

    belum = [s.text for s in r.steps if s.kind == 'clearance' and not s.done]
    if belum:
        raise BatchError('Line clearance belum lengkap: ' + '; '.join(belum[:3])
                         + (f' (dan {len(belum) - 3} lagi)' if len(belum) > 3 else ''))
    kosong = [i.item_name for i in r.items if i.quantity_weighed is None]
    if kosong:
        raise BatchError('Penimbangan belum diisi: ' + ', '.join(kosong[:5]))
    dipakai = _catat_pemakaian_kimia(r, user_id)

    r.status = 'selesai'
    r.closed_by = user_id
    r.closed_at = datetime.utcnow()
    db.session.commit()
    pesan = f'{r.record_number} ditutup'
    if dipakai:
        pesan += f'; pemakaian kimia tercatat di {dipakai}'
    return jsonify({'message': pesan, 'usage_number': dipakai, **r.to_dict()}), 200


def _catat_pemakaian_kimia(r, user_id):
    """Potong kimianya sebanyak yang ditimbang, lewat Pemakaian Barang.

    Dibuat lewat dokumen Pemakaian Barang yang sama dengan pemakaian lain -
    bukan jalur potong-stok tersendiri. Satu rantai, satu tempat melihat
    "bahan ini keluar ke mana", dan jurnalnya ikut terbentuk di sana.

    Hanya baris berbahan KIMIA yang dipotong; kain dan kemasan direkonsiliasi
    di PBR. Lembar tanpa bahan kimia sama sekali tidak membuat dokumen apa pun.
    """
    from models.product import Material
    from routes.material_usage import _boleh_dari_gudang, buat_pemakaian_internal

    baris = []
    for it in r.items:
        bahan = db.session.get(Material, it.material_id) if it.material_id else None
        if not bahan or not _boleh_dari_gudang(bahan):
            continue
        qty = float(it.quantity_weighed or 0)
        if qty <= 0:
            continue
        catat = f'Timbangan {r.record_number}'
        if it.material_batch_number:
            # Lot pemasok yang tertulis di drum - dicatat, bukan dipakai
            # memilih baris stok: keduanya jarang sama penomorannya.
            catat += f' · lot {it.material_batch_number}'
        baris.append({'material_id': bahan.id, 'item_name': it.item_name, 'uom': it.uom,
                      'quantity': qty, 'notes': catat})
    if not baris:
        return None
    from routes.material_usage import PakaiError
    try:
        return buat_pemakaian_internal(
            baris, user_id, tanggal=r.made_on, work_order_id=r.work_order_id,
            catatan=f'Pemakaian kimia dari {r.record_number}'
            + (f' batch {r.batch_number}' if r.batch_number else ''))
    except PakaiError as e:
        # Pesannya sudah menyebutkan bahan mana yang bermasalah - diteruskan
        # apa adanya, kalau tidak yang terlihat cuma "Internal server error".
        raise BatchError(str(e.pesan), 409)


@batch_record_bp.route('/<int:rid>/cancel', methods=['POST'])
@jwt_required()
@require_permission('production.create')
def batalkan(rid):
    r = db.session.get(BatchRecord, rid)
    if not r:
        raise BatchError('Lembar batch tidak ditemukan', 404)
    if r.status == 'dibatalkan':
        raise BatchError('Lembar ini sudah dibatalkan', 409)
    alasan = ((request.get_json(silent=True) or {}).get('reason') or '').strip()
    if not alasan:
        raise BatchError('Tulis alasan pembatalannya')
    r.status = 'dibatalkan'
    r.notes = f'{r.notes + " | " if r.notes else ""}Dibatalkan: {alasan}'
    db.session.commit()
    return jsonify(r.to_dict()), 200
