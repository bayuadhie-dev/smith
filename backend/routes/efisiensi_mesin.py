"""Machine efficiency per WO and shift, entered apart from the output. Rules: utils/hasil_batch.isi_efisiensi.

Rows of different machines or products are never added up: their units and speeds are not comparable.
"""
from datetime import datetime, timedelta
from io import BytesIO

from flask import Blueprint, jsonify, request, send_file
from flask_jwt_extended import jwt_required

from models import db
from models.batch_scheduling import ProductionBatch
from models.efisiensi_mesin import MachineEfficiency
from models.production import ProductionRecord
from routes.spk_batch import ADMIN, LIHAT, _batch, _f, _isi, _iso, _uid
from utils import hasil_batch as hb
from utils.auth_decorators import require_permission
from utils.hasil_batch import HasilError, _tanggal
from utils.timezone import get_local_now

efisiensi_bp = Blueprint('efisiensi_mesin', __name__)


@efisiensi_bp.errorhandler(HasilError)
def _tangani(e):
    db.session.rollback()
    return jsonify({'error': e.pesan, 'kode': e.kode}), e.status


def _wo(b):
    return {'batch_id': b.id, 'nomor_wo': b.nomor_spk, 'produk': b.work_order.product.name, 'uom': b.work_order.uom,
            'batch_number': b.batch_number if hb.bernomor(b) else None, 'machine_id': b.machine_id,
            'mesin': b.machine.name if b.machine else None}


def _saring():
    dari = _tanggal(request.args.get('dari'), 'Tanggal awal', True)
    sampai = _tanggal(request.args.get('sampai'), 'Tanggal akhir', True)
    if sampai < dari:
        raise HasilError('Tanggal akhir sebelum tanggal awal')
    q = MachineEfficiency.query.filter(MachineEfficiency.tanggal.between(dari, sampai))
    mesin = request.args.get('machine_id', type=int)
    if mesin:
        q = q.filter_by(machine_id=mesin)
    rows = [{**_wo(e.batch), 'id': e.id, 'tanggal': _iso(e.tanggal), 'shift': e.shift, 'machine_id': e.machine_id,
             'mesin': e.machine.name if e.machine else None, 'jam_shift': float(e.jam_shift),
             'output_mesin': float(e.output_mesin), 'speed': _f(e.speed), 'kapasitas': _f(e.kapasitas_per_jam),
             'efisiensi': _f(e.efisiensi), 'jumlah_orang': e.jumlah_orang, 'downtime': e.downtime_rinci or [],
             'downtime_menit': e.downtime_menit, 'catatan': e.catatan}
            for e in q.order_by(MachineEfficiency.tanggal.desc(), MachineEfficiency.shift.desc(),
                                MachineEfficiency.machine_id, MachineEfficiency.id).all()]
    return dari, sampai, mesin, rows


@efisiensi_bp.route('', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def daftar():
    """The reports in range, and the shifts that have output but no efficiency yet."""
    dari, sampai, mesin, rows = _saring()
    ada = {(e.production_batch_id, e.tanggal, e.shift) for e in MachineEfficiency.query.filter(
        MachineEfficiency.tanggal.between(dari, sampai)).all()}
    q = ProductionRecord.query.join(ProductionBatch, ProductionBatch.id == ProductionRecord.production_batch_id).filter(
        ProductionBatch.jenis_spk.isnot(None), ProductionRecord.status == 'posted',
        ProductionRecord.production_date >= dari, ProductionRecord.production_date < sampai + timedelta(days=1))
    if mesin:
        q = q.filter(ProductionBatch.machine_id == mesin)
    belum = {}
    for r in q.order_by(ProductionRecord.production_date, ProductionRecord.shift).all():
        k = (r.production_batch_id, r.production_date.date(), int(r.shift))
        if k not in ada:
            belum.setdefault(k, {**_wo(db.session.get(ProductionBatch, k[0])), 'tanggal': _iso(k[1]), 'shift': k[2]})
    return jsonify({'baris': rows, 'belum': list(belum.values())}), 200


@efisiensi_bp.route('/wo', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def pilihan_wo():
    """WOs that can be reported: every open one, plus those closed in the last 60 days."""
    batas = get_local_now().date() - timedelta(days=60)
    q = ProductionBatch.query.filter(
        ProductionBatch.jenis_spk.isnot(None), ProductionBatch.status.notin_(('draft', 'cancelled')),
        db.or_(ProductionBatch.admin_closed.is_(False), ProductionBatch.scheduled_date >= batas))
    return jsonify({'kategori_downtime': list(hb.KATEGORI_DOWNTIME), 'wo': [
        {**_wo(b), 'kapasitas': _f(hb.kapasitas_mesin(b)) or None}
        for b in q.order_by(ProductionBatch.id.desc()).limit(500).all()]}), 200


@efisiensi_bp.route('', methods=['POST'])
@jwt_required()
@require_permission(*ADMIN)
def simpan():
    d = _isi()
    ef = MachineEfficiency()
    hb.isi_efisiensi(ef, _batch(int(d.get('batch_id') or 0), True), d, _uid())
    db.session.commit()
    return jsonify({'id': ef.id, 'efisiensi': _f(ef.efisiensi)}), 201


def _ambil(eid):
    ef = db.session.get(MachineEfficiency, eid)
    if not ef:
        raise HasilError('Isian efisiensi tidak ditemukan', 404)
    return ef, _batch(ef.production_batch_id, True)


@efisiensi_bp.route('/<int:eid>', methods=['PUT'])
@jwt_required()
@require_permission(*ADMIN)
def ubah(eid):
    ef, b = _ambil(eid)
    hb.isi_efisiensi(ef, b, _isi(), _uid())
    db.session.commit()
    return jsonify({'id': ef.id, 'efisiensi': _f(ef.efisiensi)}), 200


@efisiensi_bp.route('/<int:eid>', methods=['DELETE'])
@jwt_required()
@require_permission(*ADMIN)
def hapus(eid):
    ef, b = _ambil(eid)
    kapan = (ef.tanggal, ef.shift)
    db.session.delete(ef)
    hb.segarkan_shift(b, *kapan, _uid())
    db.session.commit()
    return jsonify({'message': 'Isian efisiensi dihapus'}), 200


@efisiensi_bp.route('/excel', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def excel():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    dari, sampai, _, rows = _saring()
    hari = lambda t: datetime.fromisoformat(t).date()       # noqa: E731
    wb = Workbook()

    def lembar(ws, kepala, isi, fmt):
        ws.append([f'Laporan efisiensi mesin {dari:%d/%m/%Y} sampai {sampai:%d/%m/%Y}'])
        ws['A1'].font = Font(name='Arial', bold=True, size=13)
        ws.append([])
        ws.append(kepala)
        for c in ws[3]:
            c.font, c.fill = Font(name='Arial', bold=True), PatternFill('solid', start_color='FFE5E7EB')
        for r in isi:
            ws.append(r)
            for c in ws[ws.max_row]:
                c.font = Font(name='Arial')
                if kepala[c.column - 1] in fmt:
                    c.number_format = fmt[kepala[c.column - 1]]
        for i in range(1, len(kepala) + 1):
            lebar = max(len(str(r[i - 1] if r[i - 1] is not None else '')) for r in [kepala, *isi])
            ws.column_dimensions[get_column_letter(i)].width = min(max(lebar + 2, 11), 45)
        ws.freeze_panes = 'A4'

    ws = wb.active
    ws.title = 'Efisiensi'
    lembar(ws, ['Tanggal', 'Shift', 'Mesin', 'Nomor WO', 'Nomor batch', 'Produk', 'Satuan', 'Jam shift', 'Kapasitas/jam',
                'Output mesin', 'Efisiensi', 'Speed', 'Jumlah orang', 'Downtime terencana (menit)',
                'Downtime lainnya (menit)', 'Catatan'],
           [[hari(r['tanggal']), r['shift'], r['mesin'], r['nomor_wo'], r['batch_number'], r['produk'], r['uom'],
             r['jam_shift'], r['kapasitas'], r['output_mesin'],
             r['efisiensi'] / 100 if r['efisiensi'] is not None else None, r['speed'], r['jumlah_orang'], t,
             r['downtime_menit'] - t, r['catatan']]
            for r in rows for t in [sum(x['menit'] for x in r['downtime'] if x['kategori'] == 'Terencana')]],
           {'Tanggal': 'dd/mm/yyyy', 'Efisiensi': '0.0%', 'Output mesin': '#,##0.##', 'Kapasitas/jam': '#,##0.##'})
    lembar(wb.create_sheet('Downtime'), ['Tanggal', 'Shift', 'Mesin', 'Nomor WO', 'Kategori', 'Keterangan', 'Frekuensi',
                                         'Menit', 'No. WO maintenance'],
           [[hari(r['tanggal']), r['shift'], r['mesin'], r['nomor_wo'], x['kategori'], x['keterangan'], x['frekuensi'],
             x['menit'], x.get('no_wo')] for r in rows for x in r['downtime']], {'Tanggal': 'dd/mm/yyyy'})
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f'Efisiensi_Mesin_{dari}_{sampai}.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
