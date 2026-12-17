"""Surat jalan uji coba: Sales menyusun, gudang mengecek dan menandai keluar.
STOK TIDAK DIPOTONG di versi ini - lihat models/surat_jalan.py."""
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from models import db
from models.sales import Customer, SalesOrder, SalesOrderItem
from models.surat_jalan import SuratJalanUji, SuratJalanUjiBaris
from utils.auth_decorators import require_permission
from utils.timezone import get_local_now

surat_jalan_bp = Blueprint('surat_jalan_uji', __name__)

AKTIF = ('draft', 'di_gudang', 'keluar')
LAMPIRAN = ('po', 'invoice', 'packing_list')


class Salah(Exception):
    pass


def _d(nilai, nama, wajib=False):
    if nilai in (None, ''):
        if wajib:
            raise Salah(f'{nama} wajib diisi')
        return None
    try:
        x = Decimal(str(nilai))
    except InvalidOperation:
        raise Salah(f'{nama} tidak terbaca')
    if not x.is_finite() or x < 0:
        raise Salah(f'{nama} tidak boleh minus')
    return x


def _f(x):
    return float(x or 0)


def _terpakai(item_id, kecuali=None):
    """Qty barang SO ini yang sudah ada di surat jalan uji lain yang masih hidup."""
    q = (db.session.query(db.func.coalesce(db.func.sum(SuratJalanUjiBaris.qty), 0))
         .join(SuratJalanUji).filter(SuratJalanUjiBaris.sales_order_item_id == item_id, SuratJalanUji.status.in_(AKTIF)))
    if kecuali:
        q = q.filter(SuratJalanUji.id != kecuali)
    return _f(q.scalar())


def _kemasan(produk):
    """Isi, berat, dan kubikasi per karton dari master kemasan, kalau ada."""
    k = getattr(produk, 'packaging', None)
    if not k:
        return {'isi_karton': None, 'kg_karton': None, 'm3_karton': None}
    m3 = None
    angka = [float(x) for x in re.findall(r'\d+(?:[.,]\d+)?', (k.karton_dimensions or '').replace(',', '.'))]
    if len(angka) >= 3:
        m3 = round(angka[0] * angka[1] * angka[2] / 1_000_000, 4)
    return {'isi_karton': k.packs_per_karton, 'kg_karton': _f(k.karton_weight_kg) or None, 'm3_karton': m3}


def _po_baris(item):
    if item.po_rincian:
        return [(r.get('po_number') or r.get('po'), _f(r.get('quantity') or r.get('qty'))) for r in item.po_rincian]
    return [(item.customer_po_number or item.order.customer_po_number, _f(item.quantity))]


def _bawaan(c):
    b = c.sj_bawaan or {}
    return {'bentuk': b.get('bentuk') or 'ringkas', 'ekspedisi': b.get('ekspedisi') or '',
            'lampiran': {k: bool((b.get('lampiran') or {}).get(k, k != 'packing_list')) for k in LAMPIRAN}}


def _jual(sj):
    c = sj.customer
    baris = []
    for b in sj.baris:
        it = b.sales_order_item
        p = it.product if it else None
        baris.append({'id': b.id, 'sales_order_item_id': b.sales_order_item_id, 'so_number': it.order.order_number if it else None,
                      'sales_order_id': it.order_id if it else None, 'po_number': b.po_number, 'kode': p.code if p else '',
                      'barang': (it.description or (p.name if p else '')) if it else '', 'qty': _f(b.qty), 'uom': b.uom,
                      'karton': _f(b.karton) if b.karton is not None else None, 'berat_kg': _f(b.berat_kg) if b.berat_kg is not None else None,
                      'kubikasi_m3': _f(b.kubikasi_m3) if b.kubikasi_m3 is not None else None, 'batch': b.batch,
                      'karton_dari': b.karton_dari, 'karton_sampai': b.karton_sampai, 'exp': b.exp, 'dicek': b.dicek})
    return {'id': sj.id, 'nomor': sj.nomor, 'customer_id': sj.customer_id, 'pelanggan': c.company_name if c else '',
            'alamat_pelanggan': (c.shipping_address or c.billing_address) if c else '', 'tanggal_kirim': sj.tanggal_kirim.isoformat(),
            'bentuk': sj.bentuk, 'ekspedisi': sj.ekspedisi, 'alamat_tujuan': sj.alamat_tujuan, 'lampiran': sj.lampiran or {},
            'catatan': sj.catatan, 'status': sj.status, 'alasan_kembali': sj.alasan_kembali, 'sopir': sj.sopir,
            'no_polisi': sj.no_polisi, 'amplop_cek': sj.amplop_cek or {}, 'baris': baris,
            'dikeluarkan_pada': sj.dikeluarkan_pada.isoformat() if sj.dikeluarkan_pada else None}


def _isi(sj, data, user_id):
    c = db.session.get(Customer, int(data.get('customer_id') or 0))
    if not c:
        raise Salah('Pelanggan wajib dipilih')
    try:
        sj.tanggal_kirim = datetime.strptime(data.get('tanggal_kirim') or '', '%Y-%m-%d').date()
    except ValueError:
        raise Salah('Tanggal kirim wajib diisi')
    sj.customer_id = c.id
    sj.bentuk = 'rinci' if data.get('bentuk') == 'rinci' else 'ringkas'
    sj.ekspedisi = (data.get('ekspedisi') or '').strip()[:200] or None
    sj.alamat_tujuan = (data.get('alamat_tujuan') or '').strip() or None
    sj.lampiran = {k: bool((data.get('lampiran') or {}).get(k)) for k in LAMPIRAN}
    sj.catatan = (data.get('catatan') or '').strip() or None
    rows = data.get('baris') or []
    if not rows:
        raise Salah('Pilih minimal satu barang yang dikirim')
    per_item, baru = {}, []
    for n, r in enumerate(rows, 1):
        it = db.session.get(SalesOrderItem, int(r.get('sales_order_item_id') or 0))
        if not it or it.order.customer_id != c.id:
            raise Salah(f'Baris {n}: barang SO tidak ditemukan untuk pelanggan ini')
        if it.order.status in ('draft', 'cancelled'):
            raise Salah(f'Baris {n}: SO {it.order.order_number} belum dikonfirmasi atau sudah batal')
        qty = _d(r.get('qty'), f'Baris {n}: qty', wajib=True)
        if not qty:
            raise Salah(f'Baris {n}: qty harus lebih dari 0')
        dari, sampai = r.get('karton_dari'), r.get('karton_sampai')
        dari = int(dari) if str(dari or '').strip().isdigit() else None
        sampai = int(sampai) if str(sampai or '').strip().isdigit() else None
        if dari and sampai and sampai < dari:
            raise Salah(f'Baris {n}: nomor karton akhir lebih kecil dari awal')
        per_item[it.id] = per_item.get(it.id, 0) + float(qty)
        baru.append(SuratJalanUjiBaris(
            urutan=n, sales_order_item_id=it.id, po_number=(r.get('po_number') or '').strip()[:100] or None, qty=qty,
            uom=it.uom, karton=_d(r.get('karton'), f'Baris {n}: karton'), berat_kg=_d(r.get('berat_kg'), f'Baris {n}: berat'),
            kubikasi_m3=_d(r.get('kubikasi_m3'), f'Baris {n}: kubikasi'), batch=(r.get('batch') or '').strip()[:100] or None,
            karton_dari=dari, karton_sampai=sampai, exp=(r.get('exp') or '').strip()[:40] or None))
    for item_id, qty in per_item.items():
        it = db.session.get(SalesOrderItem, item_id)
        sisa = _f(it.quantity) - _f(it.quantity_shipped) - _terpakai(item_id, sj.id)
        if qty > sisa + 0.005:
            raise Salah(f'{it.description or it.product.name} di {it.order.order_number}: dikirim {qty:g}, sisa yang belum dikirim {sisa:g}')
    sj.baris.clear()
    db.session.flush()
    sj.baris.extend(baru)
    # Bentuk, ekspedisi, dan isi amplop diingat untuk kiriman berikutnya ke pelanggan ini.
    c.sj_bawaan = {'bentuk': sj.bentuk, 'ekspedisi': sj.ekspedisi, 'lampiran': sj.lampiran}


def _ambil(id, *status):
    sj = db.session.get(SuratJalanUji, id)
    if not sj:
        raise Salah('Surat jalan tidak ditemukan')
    if status and sj.status not in status:
        raise Salah({'draft': 'Surat jalan ini masih draft di Sales', 'di_gudang': 'Surat jalan ini sedang di gudang',
                     'keluar': 'Barang surat jalan ini sudah keluar', 'batal': 'Surat jalan ini sudah dibatalkan'}[sj.status])
    return sj


def _jawab(fn):
    def bungkus(*a, **k):
        try:
            return fn(*a, **k)
        except Salah as e:
            db.session.rollback()
            return jsonify({'error': str(e)}), 400
    bungkus.__name__ = fn.__name__
    return bungkus


@surat_jalan_bp.route('', methods=['GET'])
@jwt_required()
@require_permission('shipping.view')
def daftar():
    q = SuratJalanUji.query
    if request.args.get('status'):
        q = q.filter(SuratJalanUji.status == request.args['status'])
    return jsonify({'surat_jalan': [{
        'id': s.id, 'nomor': s.nomor, 'pelanggan': s.customer.company_name if s.customer else '',
        'tanggal_kirim': s.tanggal_kirim.isoformat(), 'status': s.status, 'bentuk': s.bentuk,
        'po': sorted({b.po_number for b in s.baris if b.po_number}), 'karton': sum(_f(b.karton) for b in s.baris),
    } for s in q.order_by(SuratJalanUji.id.desc()).limit(500)]})


@surat_jalan_bp.route('/sumber', methods=['GET'])
@jwt_required()
@require_permission('shipping.create')
def sumber():
    """Barang SO pelanggan yang masih bisa dikirim, satu baris per PO."""
    c = db.session.get(Customer, request.args.get('customer_id', type=int) or 0)
    if not c:
        return jsonify({'error': 'Pelanggan tidak ditemukan'}), 404
    kecuali = request.args.get('kecuali', type=int)
    hasil = []
    for o in SalesOrder.query.filter(SalesOrder.customer_id == c.id, SalesOrder.status.notin_(('draft', 'cancelled'))).order_by(SalesOrder.order_date):
        for it in sorted(o.items, key=lambda i: i.line_number):
            sisa = round(_f(it.quantity) - _f(it.quantity_shipped) - _terpakai(it.id, kecuali), 2)
            if sisa <= 0 and not kecuali:
                continue
            for po, qty_po in _po_baris(it):
                hasil.append({'sales_order_item_id': it.id, 'so_number': o.order_number, 'po_number': po,
                              'qty_po': qty_po, 'sisa_barang': sisa, 'uom': it.uom,
                              'kode': it.product.code if it.product else '', 'barang': it.description or (it.product.name if it.product else ''),
                              **_kemasan(it.product)})
    return jsonify({'pelanggan': c.company_name, 'alamat': c.shipping_address or c.billing_address or '',
                    'bawaan': _bawaan(c), 'barang': hasil})


@surat_jalan_bp.route('', methods=['POST'])
@jwt_required()
@require_permission('shipping.create')
@_jawab
def buat():
    from utils.helpers import generate_from_format
    data = request.get_json() or {}
    sj = SuratJalanUji(dibuat_oleh=get_jwt_identity(), status='draft', nomor='-')
    db.session.add(sj)
    with db.session.no_autoflush:
        _isi(sj, data, get_jwt_identity())
    sj.nomor = generate_from_format('surat_jalan_uji', 'SJ/YY/MM/####', 'month', SuratJalanUji, 'nomor',
                                    now=datetime.combine(sj.tanggal_kirim, datetime.min.time()))
    if data.get('kirim_ke_gudang'):
        sj.status = 'di_gudang'
    db.session.commit()
    return jsonify(_jual(sj)), 201


@surat_jalan_bp.route('/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('shipping.view')
@_jawab
def detail(id):
    from models.finance import Invoice
    from models.record_attachment import RecordAttachment
    sj = _ambil(id)
    hasil = _jual(sj)
    so_ids = {b['sales_order_id'] for b in hasil['baris']}
    # Bahan isi amplop per PO: invoice yang sudah ada dan berkas PO pelanggan di SO.
    inv = Invoice.query.filter(Invoice.sales_order_id.in_(so_ids or {0}), Invoice.invoice_type == 'sales',
                               Invoice.status != 'cancelled', Invoice.is_down_payment.is_(False)).all()
    berkas = {s: RecordAttachment.query.filter_by(entity_type='sales_order', entity_id=s).count() for s in so_ids}
    po = {}
    for b in hasil['baris']:
        p = po.setdefault(b['po_number'] or '-', {'po_number': b['po_number'] or '-', 'so_number': b['so_number'],
                                                   'sales_order_id': b['sales_order_id'], 'invoice': [], 'berkas_po': berkas.get(b['sales_order_id'], 0)})
    for i in inv:
        for p in po.values():
            if p['sales_order_id'] == i.sales_order_id and i.invoice_number not in p['invoice']:
                p['invoice'].append(i.invoice_number)
    hasil['amplop'] = list(po.values())
    return jsonify(hasil)


@surat_jalan_bp.route('/<int:id>', methods=['PUT'])
@jwt_required()
@require_permission('shipping.edit')
@_jawab
def ubah(id):
    sj = _ambil(id, 'draft')
    data = request.get_json() or {}
    with db.session.no_autoflush:
        _isi(sj, data, get_jwt_identity())
    sj.alasan_kembali = None
    if data.get('kirim_ke_gudang'):
        sj.status = 'di_gudang'
    db.session.commit()
    return jsonify(_jual(sj))


@surat_jalan_bp.route('/<int:id>/kirim-gudang', methods=['POST'])
@jwt_required()
@require_permission('shipping.edit')
@_jawab
def kirim_gudang(id):
    sj = _ambil(id, 'draft')
    sj.status, sj.alasan_kembali = 'di_gudang', None
    db.session.commit()
    return jsonify(_jual(sj))


@surat_jalan_bp.route('/<int:id>/kembalikan', methods=['POST'])
@jwt_required()
@require_permission('shipping.edit')
@_jawab
def kembalikan(id):
    sj = _ambil(id, 'di_gudang')
    alasan = ((request.get_json() or {}).get('alasan') or '').strip()
    if not alasan:
        raise Salah('Tulis alasannya, misalnya jumlah di truk beda')
    sj.status, sj.alasan_kembali = 'draft', alasan
    for b in sj.baris:
        b.dicek = False
    db.session.commit()
    return jsonify(_jual(sj))


@surat_jalan_bp.route('/<int:id>/cek', methods=['PUT'])
@jwt_required()
@require_permission('shipping.edit')
@_jawab
def cek(id):
    sj = _ambil(id, 'di_gudang')
    data = request.get_json() or {}
    for b in sj.baris:
        if str(b.id) in data:
            b.dicek = bool(data[str(b.id)])
    db.session.commit()
    return jsonify(_jual(sj))


@surat_jalan_bp.route('/<int:id>/keluar', methods=['POST'])
@jwt_required()
@require_permission('shipping.edit')
@_jawab
def keluar(id):
    sj = _ambil(id, 'di_gudang')
    data = request.get_json() or {}
    if not all(b.dicek for b in sj.baris):
        raise Salah('Centang dulu semua baris yang sudah dicek di truk')
    sj.sopir = (data.get('sopir') or '').strip()[:150] or None
    sj.no_polisi = (data.get('no_polisi') or '').strip().upper()[:30] or None
    if not sj.sopir or not sj.no_polisi:
        raise Salah('Isi nama sopir dan nomor polisi')
    sj.status, sj.dikeluarkan_oleh, sj.dikeluarkan_pada = 'keluar', get_jwt_identity(), get_local_now()
    db.session.commit()      # uji coba: stok sengaja tidak dipotong
    return jsonify(_jual(sj))


@surat_jalan_bp.route('/<int:id>/amplop', methods=['PUT'])
@jwt_required()
@require_permission('shipping.view')
@_jawab
def amplop(id):
    sj = _ambil(id, 'keluar')
    sj.amplop_cek = {str(k): bool(v) for k, v in (request.get_json() or {}).items()}
    db.session.commit()
    return jsonify(_jual(sj))


@surat_jalan_bp.route('/<int:id>/batal', methods=['POST'])
@jwt_required()
@require_permission('shipping.edit')
@_jawab
def batal(id):
    sj = _ambil(id, 'draft', 'di_gudang')
    sj.status = 'batal'
    db.session.commit()
    return jsonify(_jual(sj))


@surat_jalan_bp.route('/<int:id>/cetak/<jenis>', methods=['GET'])
@jwt_required()
@require_permission('shipping.view')
@_jawab
def cetak(id, jenis):
    from utils.surat_jalan_cetak import html_cetak
    sj = _ambil(id)
    if sj.status == 'batal':
        raise Salah('Surat jalan ini sudah dibatalkan')
    if jenis not in ('surat-jalan', 'packing-list'):
        raise Salah('Jenis cetakan tidak dikenal')
    return jsonify({'html': html_cetak(sj, jenis, get_jwt_identity())})
