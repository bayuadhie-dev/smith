"""Monthly production plan. The rules live in utils/rencana_bulanan.py. No prices here."""
from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from models import db
from models.rencana_bulanan import MonthlyPlanItem
from models.sales import SalesOrder
from utils import rencana_bulanan as rb
from utils.auth_decorators import require_permission
from utils.hasil_batch import HasilError

rencana_bulanan_bp = Blueprint('rencana_bulanan', __name__)

PPIC = ('work_orders.release',)
LIHAT = ('work_orders.view', 'production.view')


@rencana_bulanan_bp.errorhandler(HasilError)
def _tangani(e):
    db.session.rollback()
    return jsonify({'error': e.pesan, 'kode': e.kode}), e.status


def _iso(t):
    return t.isoformat()[:10] if t else None


def _pelanggan(so):
    return so.customer.company_name if so.customer else None


def _item(iid):
    item = MonthlyPlanItem.query.filter_by(id=iid).with_for_update().first()
    if not item:
        raise HasilError('Rencana tidak ditemukan', 404)
    return item


def _dict(item, bom):
    spk = rb.spk_item(item)
    total, pakai = rb.jumlah(item), sum((rb._d(w.quantity) for w in spk), rb.NOL)
    return {
        'id': item.id, 'bulan': _iso(item.bulan)[:7], 'product_id': item.product_id, 'kode': item.product.code,
        'nama': item.product.name, 'uom': item.uom, 'mulai': _iso(item.mulai), 'selesai': _iso(item.selesai),
        'catatan': item.catatan, 'jumlah': float(total), 'jumlah_spk': float(pakai), 'sisa': float(max(rb.NOL, total - pakai)),
        'hasil': float(sum((rb._d(w.quantity_good) for w in spk), rb.NOL)), 'punya_bom': item.product_id in bom,
        'sumber': [{'id': s.id, 'sales_order_id': s.sales_order_id,
                    'asal': s.sales_order.order_number if s.sales_order else 'Forecast',
                    'pelanggan': _pelanggan(s.sales_order) if s.sales_order else None,
                    'butuh': _iso(s.sales_order.required_date) if s.sales_order else None,
                    'quantity': float(s.quantity)} for s in item.sumber],
        'spk': [{'id': w.id, 'nomor': w.wo_number, 'quantity': float(w.quantity), 'status': w.status} for w in spk]}


@rencana_bulanan_bp.route('', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def daftar():
    bulan = rb.baca_bulan(request.args.get('bulan'))
    items = MonthlyPlanItem.query.filter_by(bulan=bulan).order_by(MonthlyPlanItem.mulai, MonthlyPlanItem.id).all()
    bom = rb.punya_bom({i.product_id for i in items})
    return jsonify({'bulan': _iso(bulan)[:7], 'baris': [_dict(i, bom) for i in items]}), 200


@rencana_bulanan_bp.route('/sumber', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def sumber():
    """What can still be taken: open orders ticked for production, and the forecast of the month."""
    bulan = rb.baca_bulan(request.args.get('bulan'))
    so = [r for r in rb.sisa_so().values() if r['sisa'] > 0]
    fc = [r for r in rb.forecast_bulan(bulan).values() if r['sisa'] > 0]
    bom = rb.punya_bom({r['produk'].id for r in so + fc})

    def barang(r):
        p = r['produk']
        return {'product_id': p.id, 'kode': p.code, 'nama': p.name, 'uom': p.primary_uom, 'punya_bom': p.id in bom,
                'direncanakan': float(r['direncanakan']), 'sisa': float(r['sisa'])}
    belum = (SalesOrder.query.filter(SalesOrder.status.in_(rb.SO_TERBUKA), SalesOrder.untuk_produksi.is_(False))
             .order_by(SalesOrder.id.desc()).all())
    return jsonify({
        'so': [{**barang(r), 'sales_order_id': r['so'].id, 'nomor': r['so'].order_number, 'pelanggan': _pelanggan(r['so']),
                'butuh': _iso(r['so'].required_date), 'pesanan': float(r['pesanan']), 'terkirim': float(r['terkirim']),
                'satuan_so': r['satuan_so']} for r in so],
        'forecast': [{**barang(r), 'forecast': float(r['forecast']), 'so_bulan_ini': float(r['so'])} for r in fc],
        'belum_dicentang': [s.order_number for s in belum]}), 200


@rencana_bulanan_bp.route('', methods=['POST'])
@jwt_required()
@require_permission(*PPIC)
def tambah():
    d = request.get_json(silent=True) or {}
    rb.ambil(rb.baca_bulan(d.get('bulan')), d.get('ambil') or [], int(get_jwt_identity()))
    db.session.commit()
    return jsonify({'message': 'Rencana tersimpan'}), 201


@rencana_bulanan_bp.route('/<int:iid>', methods=['PUT'])
@jwt_required()
@require_permission(*PPIC)
def ubah(iid):
    item = _item(iid)
    rb.ubah(item, request.get_json(silent=True) or {})
    if not item.sumber:
        rb.hapus(item)
        db.session.commit()
        return jsonify({'dihapus': True}), 200
    db.session.commit()
    return jsonify(_dict(item, rb.punya_bom({item.product_id}))), 200


@rencana_bulanan_bp.route('/<int:iid>', methods=['DELETE'])
@jwt_required()
@require_permission(*PPIC)
def hapus(iid):
    rb.hapus(_item(iid))
    db.session.commit()
    return jsonify({'message': 'Baris rencana dihapus'}), 200
