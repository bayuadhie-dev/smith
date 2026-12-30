"""Daily production report (president director). Report only: no stock, no journal."""
from datetime import datetime
from io import BytesIO

from flask import Blueprint, jsonify, request, send_file
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy.exc import IntegrityError

from models import db
from models.batch_scheduling import ProductionBatch
from models.laporan_harian import DailyProductionReport as Laporan
from models.product import Product
from models.production import BillOfMaterials, Machine
from utils import laporan_harian as lh
from utils.auth_decorators import require_permission
from utils.hasil_batch import HasilError, _angka, _bulat, _tanggal, pengaturan

laporan_harian_bp = Blueprint('laporan_harian', __name__)

ISI = ('work_orders.complete', 'work_orders.edit')
LIHAT = ('work_orders.view', 'production.view')
OUTPUT = {'grade_a': 'Grade A', 'grade_b': 'Grade B', 'grade_c': 'Grade C', 'setting_pack': 'Setting pack'}


@laporan_harian_bp.errorhandler(HasilError)
def _tangani(e):
    db.session.rollback()
    return jsonify({'error': e.pesan}), e.status


def _ambil(rid):
    r = db.session.get(Laporan, rid)
    if not r:
        raise HasilError('Laporan tidak ditemukan', 404)
    return r


def _bentuk(r):
    return {'id': r.id, 'tanggal': r.tanggal.isoformat(), 'shift': r.shift, 'machine_id': r.machine_id,
            'mesin': r.machine.name if r.machine else '-', 'product_id': r.product_id,
            'produk': r.product.name if r.product else '-', 'uom': r.uom or 'PCK', 'batch_id': r.production_batch_id,
            'nomor_spk': r.batch.nomor_spk if r.batch else None, 'operator': r.operator, 'mtc': r.mtc,
            **{k: float(getattr(r, k) or 0) for k in OUTPUT}, 'bahan': lh.lengkapi(r), 'trouble': r.trouble or [],
            'trouble_menit': r.trouble_menit or 0, 'catatan': r.catatan}


def _rentang():
    dari = _tanggal(request.args.get('dari'), 'Dari tanggal', True)
    sampai = _tanggal(request.args.get('sampai') or request.args.get('dari'), 'Sampai tanggal', True)
    if sampai < dari:
        raise HasilError('Sampai tanggal lebih awal dari dari tanggal')
    if (sampai - dari).days > 92:
        raise HasilError('Rentang laporan paling lama 3 bulan')
    rows = (Laporan.query.join(Machine, Machine.id == Laporan.machine_id)
            .filter(Laporan.tanggal >= dari, Laporan.tanggal <= sampai)
            .order_by(Laporan.tanggal, Laporan.shift, Machine.id, Laporan.id).all())
    return dari, sampai, [_bentuk(r) for r in rows]


@laporan_harian_bp.route('/pilihan', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def pilihan():
    ber_bom = {p for (p,) in db.session.query(BillOfMaterials.product_id).filter_by(is_active=True).distinct()}
    produk = (Product.query.filter(Product.is_active.is_(True), Product.material_type == 'finished_goods')
              .order_by(Product.name).all())
    batch = (ProductionBatch.query.filter(ProductionBatch.jenis_spk.isnot(None), ProductionBatch.status != 'cancelled')
             .order_by(ProductionBatch.id.desc()).limit(200).all())
    return jsonify({
        'batas_waste': pengaturan()['batas_waste'], 'bagian': lh.BAGIAN,
        'mesin': [{'id': m.id, 'nama': m.name} for m in Machine.query.filter_by(is_active=True).order_by(Machine.id)],
        'produk': [{'id': p.id, 'kode': p.code, 'nama': p.name, 'uom': p.primary_uom, 'ada_bom': p.id in ber_bom}
                   for p in produk],
        'spk': [{'id': b.id, 'nomor': b.nomor_spk, 'batch': b.batch_number, 'machine_id': b.machine_id,
                 'product_id': b.work_order.product_id} for b in batch if b.work_order]}), 200


@laporan_harian_bp.route('/standar', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def standar():
    pid = request.args.get('product_id', type=int)
    batch = lh.batch_dipilih(request.args.get('batch_id', type=int), pid)
    bom, acuan = lh.standar(pid, lh.bom_batch(batch))
    return jsonify({'ada_bom': bool(bom), 'kelompok': acuan}), 200


@laporan_harian_bp.route('', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def daftar():
    _, _, rows = _rentang()
    return jsonify({'batas_waste': pengaturan()['batas_waste'], 'laporan': rows}), 200


@laporan_harian_bp.route('/<int:rid>', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def rinci(rid):
    return jsonify(_bentuk(_ambil(rid))), 200


def _simpan(r, data):
    r.tanggal = _tanggal(data.get('tanggal'), 'Tanggal')
    r.shift = _bulat(data.get('shift'), 'Shift')
    if r.shift not in (1, 2, 3):
        raise HasilError('Shift harus 1, 2, atau 3')
    mesin = db.session.get(Machine, _bulat(data.get('machine_id') or 0, 'Mesin'))
    produk = db.session.get(Product, _bulat(data.get('product_id') or 0, 'Produk'))
    if not mesin:
        raise HasilError('Pilih mesinnya dulu')
    if not produk:
        raise HasilError('Pilih produknya dulu')
    batch = lh.batch_dipilih(data.get('batch_id'), produk.id)
    r.machine_id, r.product_id, r.uom = mesin.id, produk.id, produk.primary_uom
    r.production_batch_id = batch.id if batch else None
    for k, nama in OUTPUT.items():
        setattr(r, k, _angka(data.get(k), nama, True) or 0)
    r.operator = str(data.get('operator') or '').strip()[:300] or None
    r.mtc = str(data.get('mtc') or '').strip()[:300] or None
    r.catatan = str(data.get('catatan') or '').strip() or None
    r.bahan = lh.bahan_tersimpan(data.get('konsumsi'), lh.standar(produk.id, lh.bom_batch(batch))[1], r.grade_a)
    r.trouble = lh.baca_trouble(data.get('trouble'))
    r.trouble_menit = sum(t['menit'] for t in r.trouble)
    if not (any(getattr(r, k) for k in OUTPUT) or r.trouble or any(b['konsumsi'] for b in r.bahan.values())):
        raise HasilError('Isi dulu output, konsumsi, atau trouble-nya')
    ganda = (Laporan.query.filter_by(tanggal=r.tanggal, shift=r.shift, machine_id=mesin.id, product_id=produk.id)
             .filter(Laporan.id != (r.id or 0)))
    pesan = f'{mesin.name} shift {r.shift} tanggal {r.tanggal:%d/%m/%Y} untuk produk ini sudah diisi. Ubah laporan yang ada.'
    with db.session.no_autoflush:
        if ganda.first():
            raise HasilError(pesan, 409)
    r.updated_by = int(get_jwt_identity())
    db.session.add(r)
    try:
        db.session.commit()
    except IntegrityError:                                       # two people saving the same shift at once
        raise HasilError(pesan, 409)
    return r


@laporan_harian_bp.route('', methods=['POST'])
@jwt_required()
@require_permission(*ISI)
def buat():
    r = _simpan(Laporan(created_by=int(get_jwt_identity())), request.get_json(silent=True) or {})
    return jsonify(_bentuk(r)), 201


@laporan_harian_bp.route('/<int:rid>', methods=['PUT'])
@jwt_required()
@require_permission(*ISI)
def ubah(rid):
    r = _ambil(rid)
    with db.session.no_autoflush:
        return jsonify(_bentuk(_simpan(r, request.get_json(silent=True) or {}))), 200


@laporan_harian_bp.route('/<int:rid>', methods=['DELETE'])
@jwt_required()
@require_permission(*ISI)
def hapus(rid):
    db.session.delete(_ambil(rid))
    db.session.commit()
    return jsonify({'message': 'Laporan dihapus'}), 200


@laporan_harian_bp.route('/excel', methods=['GET'])
@jwt_required()
@require_permission(*LIHAT)
def excel():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    dari, sampai, rows = _rentang()
    batas = pengaturan()['batas_waste']
    tgl = lambda t: datetime.fromisoformat(t).date()             # noqa: E731
    merah = Font(name='Arial', bold=True, color='FFB3401B')
    wb = Workbook()

    def lembar(ws, judul, kepala, isi, format_kolom):
        ws.append([f'{judul} {dari:%d/%m/%Y} sampai {sampai:%d/%m/%Y}'])
        ws['A1'].font = Font(name='Arial', bold=True, size=13)
        ws.append([])
        ws.append(kepala)
        for c in ws[3]:
            c.font, c.fill = Font(name='Arial', bold=True), PatternFill('solid', start_color='FFE5E7EB')
        for baris in isi:
            ws.append(baris)
            for c in ws[ws.max_row]:
                nama = kepala[c.column - 1]
                c.number_format = format_kolom.get(nama, 'General')
                lewat = nama.endswith('waste (%)') and c.value is not None and c.value * 100 > batas
                c.font = merah if lewat else Font(name='Arial')
        for i, k in enumerate(kepala, 1):
            lebar = max([len(k)] + [len(str(b[i - 1] if b[i - 1] is not None else '')) for b in isi])
            ws.column_dimensions[get_column_letter(i)].width = min(max(lebar + 2, 10), 45)
        ws.freeze_panes = 'A4'

    ws = wb.active
    ws.title = 'Hasil dan waste'
    kepala = ['Tanggal', 'Shift', 'Mesin', 'Produk', 'No. SPK', 'Operator', 'MTC', 'Satuan', *OUTPUT.values()]
    fmt = {'Tanggal': 'dd/mm/yyyy', **{v: '#,##0.##' for v in OUTPUT.values()}}
    for label in lh.KELOMPOK.values():
        kepala += [f'{label} konsumsi', f'{label} satuan', f'{label} menurut BOM', f'{label} waste', f'{label} waste (%)']
        fmt.update({f'{label} konsumsi': '#,##0.00', f'{label} menurut BOM': '#,##0.00', f'{label} waste': '#,##0.00',
                    f'{label} waste (%)': '0.0%'})
    kepala += ['Trouble (menit)', 'Catatan']
    isi = []
    for r in rows:
        b = [tgl(r['tanggal']), r['shift'], r['mesin'], r['produk'], r['nomor_spk'], r['operator'], r['mtc'], r['uom'],
             *[r[k] for k in OUTPUT]]
        for k in lh.KELOMPOK:
            x = r['bahan'][k]
            b += [x['konsumsi'], x['satuan'], x['kebutuhan'], x['waste'], None if x['persen'] is None else x['persen'] / 100]
        isi.append(b + [r['trouble_menit'], r['catatan']])
    lembar(ws, 'Laporan harian produksi', kepala, isi, fmt)
    lembar(wb.create_sheet('Trouble'), 'Trouble', ['Tanggal', 'Shift', 'Mesin', 'Produk', 'Awal', 'Akhir', 'Menit', 'Issue',
                                                   'PIC (bagian)'],
           [[tgl(r['tanggal']), r['shift'], r['mesin'], r['produk'], t['awal'], t['akhir'], t['menit'], t['issue'], t['bagian']]
            for r in rows for t in r['trouble']], {'Tanggal': 'dd/mm/yyyy'})
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f'Laporan_Harian_Produksi_{dari}_{sampai}.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
