"""Pemindahan Barang (IT/YY/MM/NNN) dan Terima Barang (<nomor>-n).

Barang keluar dari gudang asal saat DIKIRIM dan masuk gudang tujuan saat
DITERIMA. Di antara keduanya barangnya ada di perjalanan: tidak dipegang baris
stok mana pun, jadi jumlahnya hanya bisa dibaca dari dokumen - lihat
`in_transit()` dan laporan Nilai Persediaan per gudang.

Tiga hal yang mudah salah dan dijaga di sini:
- status stok ikut berjalan bersama barangnya (karantina tetap karantina);
- baris stok yang sudah dinonaktifkan tidak pernah ditambahi (barangnya akan
  hilang dari semua laporan);
- jumlah yang dipindahkan tidak boleh melebihi sisa dokumen sumbernya.
"""
from datetime import datetime
from decimal import Decimal
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt_identity
from sqlalchemy import func, or_
from models import db
from models.stock_transfer import StockTransfer, StockTransferLine, StockTransferReceipt, StockTransferReceiptLine
from models.warehouse import WarehouseLocation, Inventory
from models.material_issue import MaterialIssue, MaterialIssueItem
from models.product import Material, Product
from utils import generate_number_v2, tanggal_dokumen
from utils.auth_decorators import require_permission
from utils.inventory_helpers import record_inventory_transaction
from utils.opname_lock import check_opname_lock
from utils.timezone import get_local_now

from utils.batch_internal import menunggu, pesan_tunggu
stock_transfer_bp = Blueprint('stock_transfer', __name__)

Q = Decimal('0.0001')


def _d(v):
    return Decimal(str(v or 0))


def _next_number(tanggal):
    """Nomor Kirim Barang: KB/YY/MM/NNN, ikut TANGGAL DOKUMEN.

    Dulu dihitung sendiri dengan SELECT max + 1 dan tanpa tahun ('IT/12/0001'):
    dua orang yang menyimpan pada saat yang sama mendapat nomor yang sama, dan
    nomor Desember tahun ini tidak bisa dibedakan dari Desember tahun lalu.
    generate_number_v2 memakai baris penghitung yang dikunci, sama seperti
    dokumen lain di aplikasi ini.
    """
    return generate_number_v2('stock_transfer', 'KB', StockTransfer, 'transfer_number',
                              style='slashed', tanggal=tanggal)


def _waktu_dokumen(tanggal):
    """Tanggal dokumen jadi waktu mutasi. Kalau tanggalnya hari ini, pakai jam
    sekarang supaya urutan kartu stok dalam satu hari tetap benar; kalau
    bertanggal mundur, pakai akhir hari itu."""
    if not tanggal:
        return None
    sekarang = get_local_now()
    if tanggal == sekarang.date():
        return sekarang
    return datetime.combine(tanggal, datetime.max.time().replace(microsecond=0))


def _isi_permintaan(t):
    """Penerimaan di Area Produksi = bahannya DISERAHKAN ke produksi.

    Sampai 2026-12-10 "mengeluarkan" Permintaan Barang memotong stok langsung
    dari gudang penyimpanan lewat FIFO: bahannya lenyap dari gudang dan tidak
    pernah muncul di mana pun, karena dianggap langsung terpakai. Area Produksi
    berdiri kosong sepanjang waktu.

    Sekarang penyerahannya adalah pemindahan ini, dan yang mencatat
    `issued_quantity` adalah PENERIMAANNYA - jadi angka "sudah diserahkan" pada
    permintaan sama dengan barang yang betul-betul sampai, bukan dengan niat
    gudang. Pemakaiannya dicatat terpisah oleh produksi; di situlah jurnalnya
    (Dr BDP / Cr Persediaan), seperti Pengambilan Bahan Baku di Accurate.
    """
    if t.source_type != 'material_issue' or not t.source_id:
        return
    mi = db.session.get(MaterialIssue, t.source_id)
    if not mi:
        return

    # Dihitung ulang dari SELURUH pemindahan permintaan ini, bukan ditambah
    # sedikit-sedikit: penerimaan sebagian yang diulang tidak boleh
    # menggandakan angkanya.
    diterima = {}
    for tr in StockTransfer.query.filter_by(source_type='material_issue', source_id=mi.id).all():
        if tr.status in ('cancelled', 'returned'):
            continue
        for l in tr.lines:
            k = (l.material_id, l.product_id)
            diterima[k] = diterima.get(k, Decimal('0')) + _d(l.received_quantity)

    # Bon harian bisa memuat barang yang sama berkali-kali (pagi 4 ROL, siang
    # 2 ROL). Yang diterima dibagi ke baris-barisnya URUT dari yang paling awal,
    # bukan ditempelkan utuh ke setiap baris - dulu baris siang ikut terbaca
    # "sudah diserahkan" padahal belum ada barangnya.
    for it in sorted(mi.items, key=lambda x: x.line_number):
        k = (it.material_id, it.product_id)
        sisa = diterima.get(k, Decimal('0'))
        if sisa <= 0:
            continue
        jatah = min(sisa, _d(it.required_quantity))
        diterima[k] = sisa - jatah
        it.issued_quantity = float(jatah)
        it.status = ('issued' if jatah >= _d(it.required_quantity) - Q else 'partial')
        if t.to_location_id:
            it.warehouse_location_id = t.to_location_id

    semua = all(_d(x.issued_quantity) >= _d(x.required_quantity) - Q for x in mi.items)
    ada = any(_d(x.issued_quantity) > 0 for x in mi.items)
    if semua:
        mi.status = 'issued'
    elif ada:
        mi.status = 'partial'


def _loc_label(loc):
    if not loc:
        return None
    zone = loc.zone.name if getattr(loc, 'zone', None) else None
    return f'{zone} / {loc.location_code}' if zone else loc.location_code


def _kategori_barang(material_id, product_id):
    """Kolom "Kategori Barang" pada tabel Pemindahan Barang Accurate."""
    if material_id:
        m = db.session.get(Material, material_id)
        return getattr(m, 'category', None) if m else None
    if product_id:
        pr = db.session.get(Product, product_id)
        if not pr:
            return None
        # Produk menyimpan kategorinya sebagai relasi; jenis barangnya dipakai
        # sebagai cadangan supaya kolomnya tidak kosong melompong.
        kat = getattr(pr, 'category', None)
        return getattr(kat, 'name', None) or pr.material_type
    return None


def _satuan_baris(l, barang, mid, pid, qty):
    """(qty dasar, satuan dasar, entered_qty, entered_uom) untuk satu baris.

    Baris yang diisi dalam satuan lain (entered_uom, mis. ROL) dihitung ke
    satuan dasar di server. Tanpa entered_uom, qty dianggap sudah satuan dasar."""
    from utils.satuan_barang import ke_satuan_dasar
    eu = (l.get('entered_uom') or '').strip()
    if not eu:
        return qty, l.get('uom') or barang.primary_uom, None, None
    dasar, base, eq, eu = ke_satuan_dasar(barang.name, int(mid) if mid else None, int(pid) if pid else None,
                                          l.get('entered_qty', qty), eu)
    if dasar <= 0:
        raise ValueError(f'{barang.name}: jumlahnya harus lebih dari 0')
    return _d(dasar), base, eq, eu


def _line_dict(l):
    return {'id': l.id, 'material_id': l.material_id, 'product_id': l.product_id, 'item_code': l.item_code, 'item_name': l.item_name,
            'uom': l.uom, 'quantity': float(l.quantity),
            'entered_qty': float(l.entered_qty) if l.entered_qty is not None else None, 'entered_uom': l.entered_uom,
            'received_quantity': float(l.received_quantity or 0),
            'outstanding': float(_d(l.quantity) - _d(l.received_quantity)), 'batch_number': l.batch_number,
            'category': _kategori_barang(l.material_id, l.product_id),
            'stock_status': l.stock_status}


def _dict(t, full=False):
    # Lokasi penerimaan yang SEBENARNYA: penerimaan boleh dialihkan ke gudang
    # lain, dan kalau itu tidak ikut terbaca, daftar dan laporan menyebut tujuan
    # rencana yang sudah tidak benar.
    diterima_di = []
    for r in t.receipts:
        lab = _loc_label(r.to_location)
        if lab and lab not in diterima_di:
            diterima_di.append(lab)
    d = {'id': t.id, 'transfer_number': t.transfer_number, 'source_type': t.source_type, 'source_id': t.source_id,
         'source_number': t.source_number, 'from_location_id': t.from_location_id, 'to_location_id': t.to_location_id,
         'from_label': _loc_label(t.from_location), 'to_label': _loc_label(t.to_location), 'status': t.status, 'notes': t.notes,
         'transfer_date': t.transfer_date.isoformat() if t.transfer_date else None,
         'received_locations': diterima_di,
         'outstanding': float(sum((_d(l.quantity) - _d(l.received_quantity) for l in t.lines), Decimal('0'))),
         'return_reason': t.return_reason,
         'shipped_at': t.shipped_at.isoformat() if t.shipped_at else None, 'created_at': t.created_at.isoformat() if t.created_at else None,
         'line_count': len(t.lines), 'receipt_count': len(t.receipts)}
    if full:
        d['lines'] = [_line_dict(l) for l in t.lines]
        d['receipts'] = [{'id': r.id, 'receipt_number': r.receipt_number, 'received_at': r.received_at.isoformat(),
                          'receipt_date': r.receipt_date.isoformat() if r.receipt_date else None,
                          'to_label': _loc_label(r.to_location),
                          'notes': r.notes, 'lines': [{'line_id': rl.line_id, 'quantity': float(rl.quantity)} for rl in r.lines]} for r in t.receipts]
    return d


def _already_transferred(source_type, source_id, material_id, product_id, from_location_id=None,
                         abaikan_transfer_id=None):
    """`abaikan_transfer_id`: lihat catatan di _dalam_jalan()."""
    q = db.session.query(db.func.coalesce(db.func.sum(StockTransferLine.quantity), 0)).join(StockTransfer).filter(
        StockTransfer.source_type == source_type, StockTransfer.source_id == source_id,
        StockTransfer.status.notin_(('cancelled', 'returned')))
    if abaikan_transfer_id:
        q = q.filter(StockTransfer.id != abaikan_transfer_id)
    if from_location_id:
        q = q.filter(StockTransfer.from_location_id == from_location_id)
    q = q.filter(StockTransferLine.material_id == material_id) if material_id else q.filter(StockTransferLine.product_id == product_id)
    return _d(q.scalar())


def _harga_stok(inv):
    """Harga satuan baris stok asal, atau None kalau memang tak diketahui.

    Nol dianggap tidak diketahui: menuliskan 0 ke baris masuk membuat gudang
    tujuan mengunci nilai 0 untuk selamanya, sementara None membiarkan
    fifo_helper mencarinya sendiri lewat jalur cadangannya.
    """
    from utils.fifo_helper import _get_inventory_unit_cost

    try:
        harga = float(_get_inventory_unit_cost(inv) or 0)
    except Exception:
        return None
    return harga or None


def _harga_keluar(transfer_id, material_id, product_id, batch_number=None):
    """Harga dari baris KELUAR pemindahan ini - nilai yang ikut barangnya."""
    from models.wms_advanced import InventoryTransaction

    q = InventoryTransaction.query.filter(
        InventoryTransaction.reference_type == 'stock_transfer',
        InventoryTransaction.reference_id == transfer_id,
        InventoryTransaction.direction == 'out',
        InventoryTransaction.unit_cost.isnot(None))
    q = q.filter(InventoryTransaction.material_id == material_id) if material_id \
        else q.filter(InventoryTransaction.product_id == product_id)
    if batch_number:
        q = q.filter(InventoryTransaction.batch_number == batch_number)
    baris = q.order_by(InventoryTransaction.id.desc()).first()
    return float(baris.unit_cost) if baris and baris.unit_cost else None


def _dalam_jalan(source_type, source_id, material_id, product_id, from_location_id=None,
                 abaikan_transfer_id=None):
    """Qty yang sudah dikirim tapi belum diterima untuk satu dokumen sumber.

    `abaikan_transfer_id` dipakai saat MENGUBAH sebuah draft: baris draft itu
    sendiri sudah terhitung di sini, jadi tanpa dikecualikan, menyimpan ulang
    dokumen yang sama tanpa mengubah apa pun akan ditolak karena sisanya
    seolah habis terpakai oleh dirinya sendiri.
    """
    q = (db.session.query(StockTransferLine)
         .join(StockTransfer, StockTransfer.id == StockTransferLine.transfer_id)
         .filter(StockTransfer.source_type == source_type, StockTransfer.source_id == source_id,
                 StockTransfer.status.in_(('draft', 'shipped', 'partial'))))
    if abaikan_transfer_id:
        q = q.filter(StockTransfer.id != abaikan_transfer_id)
    if from_location_id:
        q = q.filter(StockTransfer.from_location_id == from_location_id)
    q = q.filter(StockTransferLine.material_id == material_id) if material_id \
        else q.filter(StockTransferLine.product_id == product_id)
    return sum((_d(l.quantity) - _d(l.received_quantity) for l in q.all()), Decimal('0'))


def _sisa_dokumen(source_type, source_id, from_location_id=None, abaikan_transfer_id=None):
    """Sisa yang belum dipindahkan per barang untuk satu dokumen sumber.

    Angka yang SAMA dengan yang dipakai mengisi layar - dipakai juga untuk
    memeriksa saat menyimpan, karena dulu layarnya saja yang dibatasi: lewat
    API, 900 kg bisa dipindahkan atas penerimaan yang isinya 10 kg.
    """
    from models.purchasing import GoodsReceivedNote

    sisa = {}
    if source_type == 'material_issue':
        mi = db.session.get(MaterialIssue, source_id)
        for it in (mi.items if mi else []):
            if not (it.material_id or it.product_id):
                continue
            k = (it.material_id, it.product_id)
            sisa[k] = sisa.get(k, Decimal('0')) + _d(it.required_quantity) - _d(it.issued_quantity)
        # `issued_quantity` sekarang diisi oleh PENERIMAAN pemindahan, jadi
        # mengurangi seluruh baris pemindahan lagi akan menghitungnya dua kali.
        # Yang masih harus dikurangi cuma yang sudah dikirim tapi belum
        # diterima - barangnya sudah keluar gudang, belum sampai produksi.
        for mid, pid in list(sisa):
            sisa[(mid, pid)] -= _dalam_jalan(source_type, source_id, mid, pid, from_location_id,
                                             abaikan_transfer_id)
        return sisa
    elif source_type == 'grn':
        g = db.session.get(GoodsReceivedNote, source_id)
        for it in (g.items if g else []):
            if not (it.material_id or it.product_id):
                continue
            if from_location_id and it.location_id and int(it.location_id) != int(from_location_id):
                continue
            k = (it.material_id, it.product_id)
            sisa[k] = sisa.get(k, Decimal('0')) + _d(it.quantity_accepted)
    elif source_type == 'packing_list':
        from models.production import PackingList, WorkOrder
        pl = db.session.get(PackingList, source_id)
        wo = db.session.get(WorkOrder, pl.work_order_id) if pl else None
        if wo:
            sisa[(None, wo.product_id)] = _d(wo.quantity_good or wo.quantity_produced or 0)
    for (mid, pid) in list(sisa):
        sisa[(mid, pid)] -= _already_transferred(source_type, source_id, mid, pid, from_location_id,
                                                abaikan_transfer_id)
    return sisa


def _sisa_per_baris(mi, sisa, abaikan_transfer_id=None):
    """[(request line, remaining)] so a request split per roll stays split in the transfer.

    `sisa` is the per-item remainder from _sisa_dokumen(), so the lines always add up to it.
    What has already been moved is matched first to the line with exactly that quantity
    (roll 3 sent before roll 1), and only the rest fills the lines in order.
    """
    baris = {}
    for it in sorted(mi.items, key=lambda x: x.line_number):
        if it.material_id or it.product_id:
            baris.setdefault((it.material_id, it.product_id), []).append([it, _d(it.required_quantity)])
    q = (StockTransferLine.query.join(StockTransfer, StockTransfer.id == StockTransferLine.transfer_id)
         .filter(StockTransfer.source_type == 'material_issue', StockTransfer.source_id == mi.id,
                 StockTransfer.status.notin_(('cancelled', 'returned'))))
    if abaikan_transfer_id:
        q = q.filter(StockTransfer.id != abaikan_transfer_id)
    pindah = {}
    for l in q.order_by(StockTransferLine.id):
        # A closed transfer only counts for what arrived; an open one for all it carries.
        jumlah = _d(l.received_quantity if l.transfer.status == 'received' else l.quantity)
        pindah.setdefault((l.material_id, l.product_id), []).append(jumlah)

    hasil = []
    for k, daftar in baris.items():
        selesai = sum((b[1] for b in daftar), Decimal('0')) - sisa.get(k, Decimal('0'))
        for jumlah in pindah.get(k, []):
            cocok = next((b for b in daftar if b[1] > 0 and abs(b[1] - jumlah) <= Q), None)
            if cocok and jumlah <= selesai + Q:
                cocok[1] = Decimal('0')
                selesai -= jumlah
        for b in daftar:
            ambil = min(max(selesai, Decimal('0')), b[1])
            b[1] -= ambil
            selesai -= ambil
        hasil += [(it, s) for it, s in daftar if s > Q]
    return sorted(hasil, key=lambda x: x[0].line_number)


# Kata status pengiriman, mengikuti Accurate ("Diterima Seluruhnya" pada kolom
# Status Pengiriman daftar Pemindahan Barang).
STATUS_KIRIM = {
    'draft': 'Belum dikirim',
    'shipped': 'Menunggu diterima',
    'partial': 'Diterima Sebagian',
    'received': 'Diterima Seluruhnya',
    'returned': 'Dikembalikan ke asal',
    'cancelled': 'Dibatalkan',
}


@stock_transfer_bp.route('/pemindahan', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def daftar_pemindahan():
    """Satu daftar berisi dokumen Kirim Barang DAN Terima Barang.

    Begitulah Accurate menampilkannya: satu layar Pemindahan Barang, kolom
    "Tipe Proses" yang membedakan, dan nomornya berpasangan (IT-26/12/007 lalu
    IT-26/12/007-1) sehingga sepasang dokumen terbaca bersebelahan tanpa perlu
    dibuka. Layar kita memisahnya jadi dua tab, jadi "sudah dikirim, sudah
    diterima belum?" harus dijawab dengan berpindah tab.

    Kolomnya juga mengikuti Accurate: `Gudang` selalu gudang yang MELAKUKAN
    (asal untuk Kirim, tujuan untuk Terima), dan `Gudang Tujuan/Dari` lawannya.
    """
    from models.warehouse import WarehouseZone

    tipe = request.args.get('tipe')               # kirim | terima
    status = request.args.get('status')
    zona_id = request.args.get('zone_id', type=int)
    dari_tgl, sampai_tgl = request.args.get('dari'), request.args.get('sampai')

    lokasi_zona = None
    if zona_id:
        lokasi_zona = {l.id for l in WarehouseLocation.query.filter_by(zone_id=zona_id).all()}

    baris = []
    q = StockTransfer.query
    if dari_tgl:
        q = q.filter(func.coalesce(StockTransfer.transfer_date,
                                   func.date(StockTransfer.created_at)) >= dari_tgl)
    if sampai_tgl:
        q = q.filter(func.coalesce(StockTransfer.transfer_date,
                                   func.date(StockTransfer.created_at)) <= sampai_tgl)
    for t in q.order_by(StockTransfer.id.desc()).limit(1000).all():
        asal, tujuan = _loc_label(t.from_location), _loc_label(t.to_location)
        if tipe in (None, '', 'kirim'):
            if not (lokasi_zona and t.from_location_id not in lokasi_zona
                    and t.to_location_id not in lokasi_zona):
                baris.append({
                    'kind': 'kirim', 'id': t.id, 'transfer_id': t.id,
                    'number': t.transfer_number,
                    'date': (t.transfer_date.isoformat() if t.transfer_date
                             else (t.created_at.date().isoformat() if t.created_at else None)),
                    'tipe_proses': 'Kirim Barang',
                    'gudang': asal, 'lawan': tujuan,
                    'keterangan': t.notes or (t.source_number or ''),
                    'status': t.status,
                    'status_pengiriman': STATUS_KIRIM.get(t.status, t.status),
                    'href': f'/app/warehouse/transfers/{t.id}',
                })
        if tipe in (None, '', 'terima'):
            for r in t.receipts:
                lok_terima = r.to_location_id
                if lokasi_zona and lok_terima not in lokasi_zona and t.from_location_id not in lokasi_zona:
                    continue
                baris.append({
                    'kind': 'terima', 'id': r.id, 'transfer_id': t.id,
                    'number': r.receipt_number,
                    'date': (r.receipt_date.isoformat() if r.receipt_date
                             else (r.received_at.date().isoformat() if r.received_at else None)),
                    'tipe_proses': 'Terima Barang',
                    'gudang': _loc_label(r.to_location), 'lawan': asal,
                    'keterangan': r.notes or '',
                    'status': 'received',
                    # Accurate mengosongkan kolom ini pada dokumen Terima: yang
                    # punya status pengiriman adalah kirimannya, bukan terimanya.
                    'status_pengiriman': '-',
                    'href': f'/app/warehouse/transfers/{t.id}',
                })

    if status:
        baris = [b for b in baris if b['status'] == status]
    baris.sort(key=lambda b: (b['date'] or '', b['number']), reverse=True)
    return jsonify({'rows': baris, 'total': len(baris),
                    'status_options': [{'value': k, 'label': v} for k, v in STATUS_KIRIM.items()]}), 200


@stock_transfer_bp.route('/sources', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def sources():
    """Permintaan Barang dan Penerimaan Barang (GRN) yang masih punya qty belum dipindahkan.

    `?abaikan=<id transfer>` mengecualikan satu pemindahan dari hitungan "sudah
    dipindahkan". Dipakai layar saat MENGUBAH sebuah draft: barisnya sendiri
    sudah terhitung, jadi tanpa ini sisanya tampak 0 dan draftnya tidak bisa
    disimpan ulang.
    """
    from models.purchasing import GoodsReceivedNote
    abaikan = request.args.get('abaikan', type=int)
    out = []
    # 'partial' ikut: permintaan yang baru diterima sebagian justru yang paling
    # perlu dikirim sisanya. Dulu ia hilang dari daftar ini.
    for mi in MaterialIssue.query.filter(MaterialIssue.status.in_(['pending', 'approved', 'partial', 'issued'])).order_by(MaterialIssue.id.desc()).limit(200).all():
        lines = []
        # Sisanya dari rumus yang SAMA dengan pemeriksaan saat menyimpan
        # (_sisa_dokumen): diminta - sudah diterima - masih di jalan, per barang.
        # Dulu di sini yang sudah diterima DAN seluruh kiriman sama-sama
        # dikurangkan, jadi barang yang sudah sampai terhitung dua kali.
        sisa = _sisa_dokumen('material_issue', mi.id, abaikan_transfer_id=abaikan)
        for it, rem in _sisa_per_baris(mi, sisa, abaikan):
            item = db.session.get(Material, it.material_id) if it.material_id else db.session.get(Product, it.product_id)
            lines.append({'material_id': it.material_id, 'product_id': it.product_id, 'item_code': getattr(item, 'code', None),
                          'item_name': it.description, 'uom': it.uom, 'quantity': float(rem), 'batch_number': it.batch_number,
                          # Satuan yang dipakai peminta - layar pemindahan memakainya sebagai satuan awal.
                          'entered_uom': it.entered_uom})
        if lines:
            out.append({'source_type': 'material_issue', 'source_id': mi.id, 'key': f'material_issue:{mi.id}',
                        'source_number': mi.issue_number, 'from_location_id': None, 'lines': lines})
    for g in GoodsReceivedNote.query.filter(GoodsReceivedNote.status == 'approved').order_by(GoodsReceivedNote.id.desc()).limit(200).all():
        # DIPECAH PER LOKASI. Satu penerimaan bisa menaruh barangnya di beberapa
        # gudang; dulu lokasi item PERTAMA dipakai untuk seluruh baris, jadi
        # baris dari gudang lain pasti gagal saat dikirim ("stok tidak cukup")
        # tanpa petunjuk apa pun.
        per_lokasi = {}
        for it in g.items:
            if not it.location_id or not (it.material_id or it.product_id) or menunggu(it.batch_number):
                continue
            rem = _d(it.quantity_accepted) - _already_transferred(
                'grn', g.id, it.material_id, it.product_id, abaikan_transfer_id=abaikan)
            if rem <= 0:
                continue
            # Baris penerimaan tidak menyimpan kode barang sendiri - kodenya
            # ada di master yang ditunjuknya. Membaca `it.item_code` membuat
            # SELURUH daftar sumber gagal (500), jadi layar Pemindahan Barang
            # tampak kosong sama sekali: tidak ada penerimaan, tidak ada
            # permintaan, tidak ada packing list. Ketahuan 2026-11-26.
            master = it.material or it.product
            per_lokasi.setdefault(it.location_id, []).append(
                {'material_id': it.material_id, 'product_id': it.product_id,
                 'item_code': getattr(master, 'code', None),
                 'item_name': it.item_name or getattr(master, 'name', None),
                 'uom': it.uom, 'quantity': float(rem), 'batch_number': it.batch_number})
        for loc_id, lines in per_lokasi.items():
            label = _loc_label(db.session.get(WarehouseLocation, loc_id))
            out.append({'source_type': 'grn', 'source_id': g.id, 'key': f'grn:{g.id}:{loc_id}',
                        'source_number': g.grn_number if len(per_lokasi) == 1 else f'{g.grn_number} - {label}',
                        'from_location_id': loc_id, 'lines': lines})
    from models.production import PackingList, WorkOrder
    for pl in PackingList.query.filter(PackingList.total_karton > 0).order_by(PackingList.id.desc()).limit(200).all():
        wo = db.session.get(WorkOrder, pl.work_order_id)
        if not wo or wo.status != 'completed' or not wo.product:
            continue
        qty = _d(wo.quantity_good or wo.quantity_produced or 0)
        rem = qty - _already_transferred('packing_list', pl.id, None, wo.product_id,
                                         abaikan_transfer_id=abaikan)
        if rem > 0:
            out.append({'source_type': 'packing_list', 'source_id': pl.id, 'key': f'packing_list:{pl.id}',
                        'source_number': f'Packing List {wo.wo_number}', 'spk_number': wo.wo_number,
                        'from_location_id': None,
                        'lines': [{'material_id': None, 'product_id': wo.product_id, 'item_code': wo.product.code, 'item_name': wo.product.name,
                                   'uom': wo.uom, 'quantity': float(rem), 'batch_number': None}]})
    return jsonify({'sources': out}), 200


@stock_transfer_bp.route('/locations', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def locations_with_stock():
    """Daftar gudang/lokasi BESERTA isinya.

    Layar pemindahan dulu cuma menampilkan nama gudang, jadi orang memilih
    gudang kosong tanpa tahu, lalu layarnya diam saja. Jumlah barang dan
    kuantitasnya ikut dikirim supaya kelihatan sebelum dipilih - "apa yang
    dipindah" harus terjawab dari layarnya sendiri.
    """
    from models.warehouse import WarehouseZone

    isi = {}
    for loc_id, n, qty in (db.session.query(
            Inventory.location_id, db.func.count(Inventory.id),
            db.func.coalesce(db.func.sum(Inventory.quantity_on_hand), 0))
            .filter(Inventory.quantity_on_hand > 0, Inventory.is_active.is_(True))
            .group_by(Inventory.location_id).all()):
        isi[loc_id] = (int(n or 0), float(qty or 0))

    hasil = []
    for loc, zone in (db.session.query(WarehouseLocation, WarehouseZone)
                      .join(WarehouseZone, WarehouseZone.id == WarehouseLocation.zone_id)
                      .filter(WarehouseLocation.is_active.is_(True), WarehouseZone.is_active.is_(True))
                      .order_by(WarehouseZone.name, WarehouseLocation.location_code).all()):
        n, qty = isi.get(loc.id, (0, 0.0))
        hasil.append({'id': loc.id, 'location_code': loc.location_code, 'zone_name': zone.name,
                      # Jenis zonanya ikut: Kirim Barang atas Permintaan Barang
                      # harus bermuara di Area Produksi, dan layarnya tidak bisa
                      # tahu mana yang area produksi tanpa ini.
                      'zone_type': zone.zone_type,
                      'label': f'{zone.name} / {loc.location_code}', 'item_count': n,
                      'total_qty': round(qty, 3)})
    return jsonify({'locations': hasil}), 200


@stock_transfer_bp.route('/location-stock/<int:loc_id>', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def location_stock(loc_id):
    """Isi satu lokasi gudang, siap dipakai sebagai baris pemindahan.

    Dipakai pemindahan TANPA dokumen: barang yang sudah terlanjur ada di satu
    gudang dan mau dipindah ke gudang lain (mis. bahan trial dari Gudang
    Persiapan ke Gudang Spunlace) tidak punya Permintaan Barang maupun
    Penerimaan Barang yang bisa jadi sumber. Sebelum ini layar pemindahan tidak
    punya jalan untuk itu sama sekali (2026-11-26).
    """
    baris = []
    for inv in (Inventory.query
                .filter(Inventory.location_id == loc_id, Inventory.quantity_available > 0,
                        Inventory.is_active.is_(True))
                .all()):
        if menunggu(inv.batch_number):
            continue
        obj = (db.session.get(Material, inv.material_id) if inv.material_id
               else db.session.get(Product, inv.product_id) if inv.product_id else None)
        if obj is None:
            continue
        baris.append({
            'material_id': inv.material_id, 'product_id': inv.product_id,
            'item_code': getattr(obj, 'code', None), 'item_name': getattr(obj, 'name', None),
            'uom': getattr(obj, 'primary_uom', None) or getattr(obj, 'unit_of_measure', None),
            'quantity': float(inv.quantity_available or 0),
            'batch_number': inv.batch_number,
            'stock_status': inv.stock_status,
        })
    baris.sort(key=lambda b: ((b['item_name'] or ''), (b['batch_number'] or '')))
    return jsonify({'lines': baris}), 200


@stock_transfer_bp.route('', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def list_transfers():
    q = StockTransfer.query
    if request.args.get('status'):
        q = q.filter(StockTransfer.status == request.args['status'])
    if request.args.get('pending_receipt'):
        q = q.filter(StockTransfer.status.in_(['shipped', 'partial']))
    s = (request.args.get('search') or '').strip()
    if s:
        like = f'%{s}%'
        q = q.filter(or_(StockTransfer.transfer_number.ilike(like), StockTransfer.source_number.ilike(like)))
    page = request.args.get('page', 1, type=int)
    per_page = min(request.args.get('per_page', 30, type=int), 1000)
    res = q.order_by(StockTransfer.id.desc()).paginate(page=page, per_page=per_page, error_out=False)
    return jsonify({'transfers': [_dict(t) for t in res.items], 'total': res.total, 'pages': res.pages, 'current_page': res.page}), 200


@stock_transfer_bp.route('/<int:tid>', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_transfer(tid):
    t = db.session.get(StockTransfer, tid)
    if not t:
        return jsonify({'error': 'Pemindahan tidak ditemukan'}), 404
    return jsonify(_dict(t, full=True)), 200


@stock_transfer_bp.route('', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create', 'warehouse.transfer')
def create_transfer():
    try:
        d = request.get_json() or {}
        user_id = int(get_jwt_identity())
        frm, to = d.get('from_location_id'), d.get('to_location_id')
        if not frm or not to:
            return jsonify({'error': 'Pilih gudang/lokasi asal dan tujuan'}), 400
        if int(frm) == int(to):
            return jsonify({'error': 'Lokasi asal dan tujuan tidak boleh sama'}), 400
        for loc_id, label in ((frm, 'asal'), (to, 'tujuan')):
            loc = db.session.get(WarehouseLocation, int(loc_id))
            if not loc:
                return jsonify({'error': f'Gudang/lokasi {label} tidak ditemukan'}), 400
            if not loc.is_active:
                return jsonify({'error': f'Gudang/lokasi {label} sudah tidak aktif'}), 400
        tanggal = tanggal_dokumen(d.get('transfer_date'))
        if d.get('transfer_date') and not tanggal:
            return jsonify({'error': 'Tanggal pemindahan tidak valid'}), 400
        tanggal = (tanggal.date() if hasattr(tanggal, 'date') else tanggal) or get_local_now().date()
        if tanggal > get_local_now().date():
            return jsonify({'error': 'Tanggal pemindahan tidak boleh di masa depan'}), 400
        lines_in = d.get('lines') or []
        if not lines_in:
            return jsonify({'error': 'Minimal satu barang'}), 400
        stype, sid = d.get('source_type') or 'manual', d.get('source_id')
        src_no = None
        if stype == 'material_issue':
            mi = db.session.get(MaterialIssue, sid)
            if not mi:
                return jsonify({'error': 'Permintaan Barang tidak ditemukan'}), 404
            src_no = mi.issue_number
        elif stype == 'grn':
            from models.purchasing import GoodsReceivedNote
            g = db.session.get(GoodsReceivedNote, sid)
            if not g:
                return jsonify({'error': 'Penerimaan Barang tidak ditemukan'}), 404
            src_no = g.grn_number
        elif stype == 'packing_list':
            from models.production import PackingList, WorkOrder
            pl = db.session.get(PackingList, sid)
            wo = db.session.get(WorkOrder, pl.work_order_id) if pl else None
            if not pl or not wo:
                return jsonify({'error': 'Packing List tidak ditemukan'}), 404
            src_no = f'Packing List {wo.wo_number}'
        elif stype == 'production_return':
            # Pengembalian bahan sisa dari Area Produksi ke gudang. Tidak
            # berangkat dari dokumen sistem: dasarnya form pengembalian yang
            # diserahkan produksi BERSAMA barangnya, dan nomor form itu dicatat
            # di sini supaya gudang bisa mencocokkan fisik dengan dokumennya.
            # "Barang hanya dipindahkan dan diterima oleh pihak gudang setelah
            # pihak produksi menyerahkan barang fisik dan dokumen pendukung"
            # (pemilik, 2026-12-10) - karena itu gudang yang menerimanya,
            # bukan produksi yang memasukkan stoknya sendiri.
            from models.warehouse import WarehouseZone
            src_no = (d.get('handover_reference') or '').strip()
            if not src_no:
                return jsonify({'error': 'Tulis nomor form pengembalian barang yang '
                                         'diserahkan produksi ke gudang'}), 400
            src_no = f'Form Pengembalian {src_no}'[:100]

            def _zona(loc_id):
                loc = db.session.get(WarehouseLocation, int(loc_id))
                return db.session.get(WarehouseZone, loc.zone_id) if loc else None

            za, zt = _zona(frm), _zona(to)
            if not za or za.zone_type != 'production':
                return jsonify({'error': 'Pengembalian berangkat dari Area Produksi - bahan sisa '
                                         'yang dikembalikan ada di area produksi, bukan di gudang '
                                         'penyimpanan'}), 400
            if zt and zt.zone_type == 'production':
                return jsonify({'error': 'Tujuan pengembalian harus gudang penyimpanan, bukan '
                                         'area produksi lain'}), 400
        elif stype != 'manual':
            return jsonify({'error': 'Sumber tidak dikenal'}), 400
        # Barang jadi TIDAK lagi diwajibkan lewat Packing List. Packing List itu
        # dokumen PENGIRIMAN - isinya pemeriksaan per karton (nomor karton,
        # bobot karton, nomor batch di karton), bukan serah terima produksi ke
        # gudang. Mewajibkannya membuat relokasi barang jadi antar gudang
        # (gudang penuh, pindah ke gudang ekspor) tidak mungkin dilakukan sama
        # sekali, karena Packing List-nya memang tidak ada. Dikoreksi pemilik
        # 2026-12-09. Pemindahan hanya menggeser stok yang SUDAH ada, jadi ini
        # tidak bisa memunculkan barang jadi dari ketiadaan.

        # Sisa dokumen sumber diperiksa di sini, bukan cuma dibatasi di layar:
        # lewat API, 900 kg pernah bisa dipindahkan atas penerimaan berisi 10 kg.
        sisa = (_sisa_dokumen(stype, sid, int(frm))
                if stype not in ('manual', 'production_return') else None)

        t = StockTransfer(transfer_number=_next_number(tanggal), transfer_date=tanggal,
                          source_type=stype,
                          source_id=sid if stype not in ('manual', 'production_return') else None,
                          source_number=src_no, from_location_id=int(frm), to_location_id=int(to), status='draft',
                          notes=d.get('notes'), created_by=user_id)
        diminta = {}
        for l in lines_in:
            qty = _d(l.get('quantity'))
            mid, pid = l.get('material_id'), l.get('product_id')
            if qty <= 0 or not (mid or pid):
                return jsonify({'error': 'Setiap baris butuh barang dan qty lebih dari 0'}), 400
            if mid and pid:
                return jsonify({'error': 'Satu baris tidak boleh sekaligus bahan dan produk'}), 400
            barang = db.session.get(Material, int(mid)) if mid else db.session.get(Product, int(pid))
            if not barang:
                return jsonify({'error': f'Barang pada baris "{l.get("item_name") or "-"}" tidak ditemukan'}), 400
            try:
                qty, satuan, eq, eu = _satuan_baris(l, barang, mid, pid, qty)
            except ValueError as e:
                return jsonify({'error': str(e)}), 400
            if sisa is not None:
                k = (int(mid) if mid else None, int(pid) if pid else None)
                diminta[k] = diminta.get(k, Decimal('0')) + qty
                if diminta[k] > sisa.get(k, Decimal('0')) + Q:
                    return jsonify({'error': f'{barang.name}: sisa yang belum dipindahkan dari '
                                             f'{src_no} hanya {float(sisa.get(k, 0)):g} {barang.primary_uom or ""}'
                                             .strip()}), 400
            t.lines.append(StockTransferLine(material_id=mid, product_id=pid,
                                             item_code=l.get('item_code') or barang.code,
                                             item_name=(l.get('item_name') or '').strip() or barang.name,
                                             uom=satuan, quantity=qty, entered_qty=eq, entered_uom=eu,
                                             batch_number=l.get('batch_number') or None))
        db.session.add(t)
        db.session.commit()
        return jsonify({'message': f'Pemindahan {t.transfer_number} dibuat', **_dict(t, full=True)}), 201
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Gagal membuat pemindahan barang')
        return jsonify({'error': 'Pemindahan gagal disimpan. Periksa isian barang dan gudangnya; '
                                 'kalau tetap gagal, laporkan nomor waktunya supaya bisa dilacak di log.'}), 500


@stock_transfer_bp.route('/<int:tid>', methods=['PUT'])
@jwt_required()
@require_permission('warehouse.edit', 'warehouse.transfer')
def update_transfer(tid):
    """Ubah pemindahan yang masih draft.

    Sampai 2026-12-11 modul ini tidak punya endpoint ubah sama sekali: satu
    angka salah ketik hanya bisa dibatalkan lalu diketik ulang dari nol.

    Hanya selagi 'draft'. Begitu dikirim, stoknya sudah berpindah - mengubah
    barisnya di situ akan membuat dokumennya tidak lagi menggambarkan barang
    yang benar-benar keluar gudang.

    Dokumen sumbernya tidak bisa diganti. Pemindahan atas Permintaan A yang
    diubah jadi atas Permintaan B itu dokumen lain, bukan dokumen yang sama
    yang dibetulkan - dan sisa kedua dokumennya ikut bergeser diam-diam.
    """
    try:
        t = db.session.get(StockTransfer, tid)
        if not t:
            return jsonify({'error': 'Pemindahan tidak ditemukan'}), 404
        if t.status != 'draft':
            return jsonify({'error': f'Pemindahan {t.transfer_number} berstatus '
                                     f'{STATUS_KIRIM.get(t.status, t.status)} - yang bisa diubah '
                                     'hanya yang masih draft'}), 409

        d = request.get_json() or {}
        if ('source_type' in d and (d.get('source_type') or 'manual') != t.source_type) or                 ('source_id' in d and d.get('source_id') != t.source_id):
            return jsonify({'error': 'Dokumen sumber tidak bisa diganti - batalkan '
                                     'pemindahan ini lalu buat yang baru'}), 400

        frm = d.get('from_location_id', t.from_location_id)
        to = d.get('to_location_id', t.to_location_id)
        if not frm or not to:
            return jsonify({'error': 'Pilih gudang/lokasi asal dan tujuan'}), 400
        if int(frm) == int(to):
            return jsonify({'error': 'Lokasi asal dan tujuan tidak boleh sama'}), 400
        for loc_id, label in ((frm, 'asal'), (to, 'tujuan')):
            loc = db.session.get(WarehouseLocation, int(loc_id))
            if not loc:
                return jsonify({'error': f'Gudang/lokasi {label} tidak ditemukan'}), 400
            if not loc.is_active:
                return jsonify({'error': f'Gudang/lokasi {label} sudah tidak aktif'}), 400

        tanggal = t.transfer_date
        if 'transfer_date' in d:
            tanggal = tanggal_dokumen(d.get('transfer_date'))
            if d.get('transfer_date') and not tanggal:
                return jsonify({'error': 'Tanggal pemindahan tidak valid'}), 400
            tanggal = (tanggal.date() if hasattr(tanggal, 'date') else tanggal) or t.transfer_date
            if tanggal > get_local_now().date():
                return jsonify({'error': 'Tanggal pemindahan tidak boleh di masa depan'}), 400

        lines_in = d.get('lines')
        if lines_in is not None and not lines_in:
            return jsonify({'error': 'Minimal satu barang'}), 400

        # Sisa dokumen sumbernya diperiksa ulang TANPA menghitung draft ini
        # sendiri - barisnya sudah masuk hitungan, jadi tanpa dikecualikan
        # menyimpan ulang tanpa mengubah apa pun pun akan ditolak.
        sisa = (_sisa_dokumen(t.source_type, t.source_id, int(frm), abaikan_transfer_id=t.id)
                if t.source_type not in ('manual', 'production_return') else None)

        baris_baru = []
        if lines_in is not None:
            diminta = {}
            for l in lines_in:
                qty = _d(l.get('quantity'))
                mid, pid = l.get('material_id'), l.get('product_id')
                if qty <= 0 or not (mid or pid):
                    return jsonify({'error': 'Setiap baris butuh barang dan qty lebih dari 0'}), 400
                if mid and pid:
                    return jsonify({'error': 'Satu baris tidak boleh sekaligus bahan dan produk'}), 400
                barang = db.session.get(Material, int(mid)) if mid else db.session.get(Product, int(pid))
                if not barang:
                    return jsonify({'error': f'Barang pada baris "{l.get("item_name") or "-"}" '
                                             'tidak ditemukan'}), 400
                try:
                    qty, satuan, eq, eu = _satuan_baris(l, barang, mid, pid, qty)
                except ValueError as e:
                    return jsonify({'error': str(e)}), 400
                if sisa is not None:
                    k = (int(mid) if mid else None, int(pid) if pid else None)
                    diminta[k] = diminta.get(k, Decimal('0')) + qty
                    if diminta[k] > sisa.get(k, Decimal('0')) + Q:
                        return jsonify({'error': f'{barang.name}: sisa yang belum dipindahkan dari '
                                                 f'{t.source_number} hanya '
                                                 f'{float(sisa.get(k, 0)):g} {barang.primary_uom or ""}'
                                                 .strip()}), 400
                baris_baru.append(StockTransferLine(
                    material_id=mid, product_id=pid,
                    item_code=l.get('item_code') or barang.code,
                    item_name=(l.get('item_name') or '').strip() or barang.name,
                    uom=satuan, quantity=qty, entered_qty=eq, entered_uom=eu,
                    batch_number=l.get('batch_number') or None))

        t.transfer_date = tanggal
        t.from_location_id = int(frm)
        t.to_location_id = int(to)
        if 'notes' in d:
            t.notes = d.get('notes') or None
        if lines_in is not None:
            for l in list(t.lines):
                db.session.delete(l)
            db.session.flush()
            for l in baris_baru:
                t.lines.append(l)

        db.session.commit()
        return jsonify({'message': f'Pemindahan {t.transfer_number} tersimpan',
                        **_dict(t, full=True)}), 200
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Gagal mengubah pemindahan barang')
        return jsonify({'error': 'Perubahan gagal disimpan. Periksa isian barang dan gudangnya; '
                                 'kalau tetap gagal, laporkan jamnya supaya bisa dilacak di log.'}), 500


@stock_transfer_bp.route('/<int:tid>/ship', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create', 'warehouse.transfer')
def ship_transfer(tid):
    """Barang keluar dari lokasi asal (FIFO per batch). Setelah ini menunggu Terima Barang di tujuan."""
    try:
        user_id = int(get_jwt_identity())
        t = db.session.get(StockTransfer, tid)
        if not t:
            return jsonify({'error': 'Pemindahan tidak ditemukan'}), 404
        if t.status != 'draft':
            return jsonify({'error': 'Hanya pemindahan berstatus draft yang bisa dikirim'}), 400
        for loc in (t.from_location_id, t.to_location_id):
            lock = check_opname_lock(location_id=loc)
            if lock['locked']:
                return jsonify({'error': lock['message']}), 423
        new_lines = []
        # Lines that name a batch take theirs first; a line without one would
        # otherwise use up the very batch another line asked for.
        for l in sorted(t.lines, key=lambda x: not x.batch_number):
            need = _d(l.quantity)
            # Satuan isian ikut terbelah bersama barisnya (mis. 2 ROL dari dua batch
            # jadi 1,5 + 0,5 ROL), supaya tiap potongan tetap terbaca dalam ROL.
            fx = (need / _d(l.entered_qty)) if l.entered_uom and l.entered_qty else None
            isian = (lambda jml: {'entered_qty': (jml / fx) if fx else None, 'entered_uom': l.entered_uom if fx else None})
            # is_active ikut disaring: baris stok yang sudah dinonaktifkan tidak
            # boleh dikuras diam-diam - isinya tidak terbaca laporan mana pun,
            # jadi mengambil dari situ membuat selisih yang tidak bisa dijelaskan.
            q = Inventory.query.filter(Inventory.location_id == t.from_location_id, Inventory.material_id == l.material_id,
                                       Inventory.product_id == l.product_id, Inventory.quantity_available > 0,
                                       Inventory.is_active.is_(True))
            if l.batch_number:
                q = q.filter(Inventory.batch_number == l.batch_number)
            rows = q.order_by(Inventory.expiry_date.asc().nullslast(), Inventory.id.asc()).with_for_update().all()
            tertahan = [r for r in rows if menunggu(r.batch_number)]
            rows = [r for r in rows if not menunggu(r.batch_number)]
            if tertahan and sum((_d(r.quantity_available) for r in rows), Decimal('0')) < need:
                db.session.rollback()
                return jsonify({'error': pesan_tunggu(l.item_name)}), 400
            if sum((_d(r.quantity_available) for r in rows), Decimal('0')) < need:
                return jsonify({'error': f'Stok {l.item_name} di lokasi asal tidak cukup'}), 400
            first = True
            for r in rows:
                if need <= 0:
                    break
                take = min(need, _d(r.quantity_available))
                r.quantity_on_hand = _d(r.quantity_on_hand) - take
                r.quantity_available = _d(r.quantity_available) - take
                loc = db.session.get(WarehouseLocation, t.from_location_id)
                if loc:
                    loc.occupied = float(loc.occupied or 0) - float(take)
                # Harga ikut berpindah bersama barangnya. Tanpa ini baris
                # masuk di gudang tujuan tidak berharga, dan FIFO di sana
                # jatuh ke harga master barang - 0 untuk sebagian besar bahan.
                harga = _harga_stok(r)
                record_inventory_transaction(transaction_type='transfer_out', direction='out', quantity=float(take), material_id=l.material_id,
                                             product_id=l.product_id, from_location_id=t.from_location_id, to_location_id=t.to_location_id,
                                             batch_number=r.batch_number, lot_number=r.lot_number, reference_type='stock_transfer',
                                             reference_id=t.id, reference_number=t.transfer_number, created_by=user_id,
                                             transaction_date=_waktu_dokumen(t.transfer_date),
                                             unit_cost=harga,
                                             total_cost=(harga * float(take)) if harga else None,
                                             notes=f'Pemindahan {t.transfer_number}')
                # Status stok ikut berjalan bersama barangnya: barang karantina
                # harus tetap karantina di gudang tujuan.
                if first:
                    l.quantity, l.batch_number, l.stock_status, first = take, r.batch_number, r.stock_status, False
                    l.entered_qty, l.entered_uom = isian(take)['entered_qty'], isian(take)['entered_uom']
                else:
                    new_lines.append(StockTransferLine(transfer_id=t.id, material_id=l.material_id, product_id=l.product_id, item_code=l.item_code,
                                                       item_name=l.item_name, uom=l.uom, quantity=take, batch_number=r.batch_number,
                                                       stock_status=r.stock_status, **isian(take)))
                need -= take
        for nl in new_lines:
            t.lines.append(nl)
        t.status, t.shipped_by, t.shipped_at = 'shipped', user_id, datetime.utcnow()
        db.session.commit()
        return jsonify({'message': f'{t.transfer_number} dikirim, menunggu Terima Barang', **_dict(t, full=True)}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@stock_transfer_bp.route('/<int:tid>/receive', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create', 'warehouse.transfer')
def receive_transfer(tid):
    """Terima Barang: nomor IT/MM/NNNN-n. Boleh sebagian; sisanya diterima di penerimaan berikutnya."""
    try:
        user_id = int(get_jwt_identity())
        d = request.get_json() or {}
        t = db.session.get(StockTransfer, tid)
        if not t:
            return jsonify({'error': 'Pemindahan tidak ditemukan'}), 404
        if t.status not in ('shipped', 'partial'):
            return jsonify({'error': 'Pemindahan ini belum dikirim atau sudah diterima semua'}), 400
        to_loc = int(d.get('to_location_id') or t.to_location_id)
        lok_tujuan = db.session.get(WarehouseLocation, to_loc)
        if not lok_tujuan or not lok_tujuan.is_active:
            return jsonify({'error': 'Gudang/lokasi penerimaan tidak ditemukan atau sudah tidak aktif'}), 400
        lock = check_opname_lock(location_id=to_loc)
        if lock['locked']:
            return jsonify({'error': lock['message']}), 423
        tgl = tanggal_dokumen(d.get('receipt_date'))
        if d.get('receipt_date') and not tgl:
            return jsonify({'error': 'Tanggal penerimaan tidak valid'}), 400
        tgl = (tgl.date() if hasattr(tgl, 'date') else tgl) or get_local_now().date()
        if tgl > get_local_now().date():
            return jsonify({'error': 'Tanggal penerimaan tidak boleh di masa depan'}), 400
        if t.transfer_date and tgl < t.transfer_date:
            return jsonify({'error': f'Tanggal penerimaan tidak boleh mendahului tanggal '
                                     f'pengirimannya ({t.transfer_date:%d-%m-%Y})'}), 400
        by_id = {l.id: l for l in t.lines}
        picks = [(by_id.get(int(x.get('line_id'))), _d(x.get('quantity'))) for x in (d.get('lines') or []) if _d(x.get('quantity')) > 0]
        if not picks or any(l is None for l, _ in picks):
            return jsonify({'error': 'Isi qty yang diterima'}), 400
        for l, qty in picks:
            if qty > _d(l.quantity) - _d(l.received_quantity) + Q:
                return jsonify({'error': f'Qty {l.item_name} melebihi sisa yang belum diterima'}), 400
        # Nomor Terima Barang = NOMOR KIRIMNYA + "-n". Sampai 2026-12-10 di sini
        # dipakai seri sendiri (TB/YY/MM/NNN) atas dugaan saya bahwa begitulah
        # Accurate membentuknya; tangkapan layar Accurate milik Falmaco
        # menunjukkan sebaliknya - kirimnya IT-26/12/007, terimanya
        # IT-26/12/007-1. Nomor berpasangan begitu membuat daftar pemindahan
        # bisa dibaca sepasang-sepasang tanpa membuka dokumennya.
        urut = len(t.receipts) + 1
        nomor_terima = f'{t.transfer_number}-{urut}'
        while StockTransferReceipt.query.filter_by(receipt_number=nomor_terima).first():
            urut += 1
            nomor_terima = f'{t.transfer_number}-{urut}'
        receipt = StockTransferReceipt(
            transfer_id=t.id,
            receipt_number=nomor_terima,
            receipt_date=tgl, to_location_id=to_loc,
            notes=d.get('notes'), received_by=user_id)
        db.session.add(receipt)
        db.session.flush()
        dest = db.session.get(WarehouseLocation, to_loc)
        for l, qty in picks:
            src = Inventory.query.filter_by(location_id=t.from_location_id, material_id=l.material_id, product_id=l.product_id,
                                            batch_number=l.batch_number).first()
            status = l.stock_status or (src.stock_status if src else 'available')
            # Baris tujuan dicari dengan STATUS yang sama dan hanya yang AKTIF:
            #  - tanpa status, barang karantina dijumlahkan ke baris 'available'
            #    dan jadi stok siap pakai hanya karena dipindah gudang;
            #  - tanpa is_active, barangnya masuk ke baris nonaktif yang tidak
            #    terbaca laporan mana pun - diterima tapi hilang dari sistem.
            inv = Inventory.query.filter_by(location_id=to_loc, material_id=l.material_id, product_id=l.product_id,
                                            batch_number=l.batch_number, stock_status=status,
                                            is_active=True).with_for_update().first()
            if inv:
                inv.quantity_on_hand = _d(inv.quantity_on_hand) + qty
                inv.quantity_available = _d(inv.quantity_available) + qty
            else:
                db.session.add(Inventory(material_id=l.material_id, product_id=l.product_id, location_id=to_loc, quantity_on_hand=qty,
                                         quantity_available=qty, batch_number=l.batch_number, lot_number=src.lot_number if src else None,
                                         production_date=src.production_date if src else None, expiry_date=src.expiry_date if src else None,
                                         stock_status=status, is_active=True, created_by=user_id))
            if dest:
                dest.occupied = float(dest.occupied or 0) + float(qty)
            l.received_quantity = _d(l.received_quantity) + qty
            db.session.add(StockTransferReceiptLine(receipt_id=receipt.id, line_id=l.id, quantity=qty))
            # Harga diambil dari baris KELUAR pemindahan yang sama - barang
            # yang sama tidak boleh berganti nilai cuma karena pindah gudang.
            harga = _harga_keluar(t.id, l.material_id, l.product_id, l.batch_number)
            record_inventory_transaction(transaction_type='transfer_in', direction='in', quantity=float(qty), material_id=l.material_id,
                                         product_id=l.product_id, from_location_id=t.from_location_id, to_location_id=to_loc,
                                         batch_number=l.batch_number, reference_type='stock_transfer', reference_id=t.id,
                                         reference_number=receipt.receipt_number, created_by=user_id,
                                         transaction_date=_waktu_dokumen(tgl),
                                         unit_cost=harga,
                                         total_cost=(harga * float(qty)) if harga else None,
                                         notes=f'Terima Barang {receipt.receipt_number}')
        db.session.flush()
        t.status = 'received' if all(_d(x.received_quantity) >= _d(x.quantity) - Q for x in t.lines) else 'partial'
        _isi_permintaan(t)
        db.session.commit()
        return jsonify({'message': f'Terima Barang {receipt.receipt_number} tersimpan', **_dict(t, full=True)}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@stock_transfer_bp.route('/<int:tid>/return', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create', 'warehouse.transfer')
def return_transfer(tid):
    """Kembalikan sisa pengiriman ke gudang asal.

    Untuk pengiriman yang tidak sampai: barang hilang di jalan, salah kirim,
    atau gudang tujuan menolak. Tanpa ini dokumennya menggantung di status
    "dikirim" selamanya dan barangnya tidak ada di gudang mana pun - keluar dari
    asal, belum masuk tujuan - jadi hilang dari Nilai Persediaan tanpa jurnal
    apa pun yang menjelaskannya.
    """
    try:
        user_id = int(get_jwt_identity())
        d = request.get_json(silent=True) or {}
        t = db.session.get(StockTransfer, tid)
        if not t:
            return jsonify({'error': 'Pemindahan tidak ditemukan'}), 404
        if t.status not in ('shipped', 'partial'):
            return jsonify({'error': 'Hanya pengiriman yang sudah jalan dan belum selesai diterima '
                                     'yang bisa dikembalikan'}), 400
        alasan = (d.get('reason') or '').strip()
        if not alasan:
            return jsonify({'error': 'Tulis alasan pengembaliannya - barangnya sudah keluar dari gudang, '
                                     'jejaknya harus bisa dijelaskan'}), 400
        lock = check_opname_lock(location_id=t.from_location_id)
        if lock['locked']:
            return jsonify({'error': lock['message']}), 423

        tgl = tanggal_dokumen(d.get('return_date'))
        tgl = (tgl.date() if hasattr(tgl, 'date') else tgl) or get_local_now().date()
        dikembalikan = Decimal('0')
        for l in t.lines:
            sisa = _d(l.quantity) - _d(l.received_quantity)
            if sisa <= 0:
                continue
            status = l.stock_status or 'available'
            inv = Inventory.query.filter_by(location_id=t.from_location_id, material_id=l.material_id,
                                            product_id=l.product_id, batch_number=l.batch_number,
                                            stock_status=status, is_active=True).with_for_update().first()
            if inv:
                inv.quantity_on_hand = _d(inv.quantity_on_hand) + sisa
                inv.quantity_available = _d(inv.quantity_available) + sisa
            else:
                db.session.add(Inventory(material_id=l.material_id, product_id=l.product_id,
                                         location_id=t.from_location_id, quantity_on_hand=sisa,
                                         quantity_available=sisa, batch_number=l.batch_number,
                                         stock_status=status, is_active=True, created_by=user_id))
            asal = db.session.get(WarehouseLocation, t.from_location_id)
            if asal:
                asal.occupied = float(asal.occupied or 0) + float(sisa)
            record_inventory_transaction(transaction_type='transfer_return', direction='in',
                                         quantity=float(sisa), material_id=l.material_id,
                                         product_id=l.product_id, from_location_id=t.to_location_id,
                                         to_location_id=t.from_location_id, batch_number=l.batch_number,
                                         reference_type='stock_transfer_return', reference_id=t.id,
                                         reference_number=t.transfer_number, created_by=user_id,
                                         transaction_date=_waktu_dokumen(tgl),
                                         notes=f'Pengembalian pemindahan {t.transfer_number}: {alasan}'[:255])
            dikembalikan += sisa
        if dikembalikan <= 0:
            return jsonify({'error': 'Tidak ada sisa yang bisa dikembalikan - semuanya sudah diterima'}), 400
        # 'returned' kalau belum ada yang diterima sama sekali; kalau sebagian sudah
        # diterima, dokumennya tetap selesai - sisanya sudah kembali ke asal.
        t.status = 'returned' if not any(_d(x.received_quantity) > 0 for x in t.lines) else 'received'
        t.returned_by, t.returned_at, t.return_reason = user_id, datetime.utcnow(), alasan
        db.session.commit()
        return jsonify({'message': f'Sisa {float(dikembalikan):g} dikembalikan ke gudang asal',
                        **_dict(t, full=True)}), 200
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Gagal mengembalikan pemindahan barang')
        return jsonify({'error': 'Pengembalian gagal disimpan'}), 500


@stock_transfer_bp.route('/in-transit', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view', 'finance.view')
def in_transit():
    """Barang yang sudah dikirim tapi belum diterima.

    Barang ini tidak dipegang baris stok mana pun, jadi tidak terbaca Nilai
    Persediaan maupun daftar stok per gudang: sudah keluar dari asal, belum
    masuk tujuan. Satu-satunya tempat jumlahnya bisa dibaca adalah dokumennya.
    """
    baris, total = [], Decimal('0')
    for t in StockTransfer.query.filter(StockTransfer.status.in_(('shipped', 'partial'))).all():
        for l in t.lines:
            sisa = _d(l.quantity) - _d(l.received_quantity)
            if sisa <= 0:
                continue
            total += sisa
            baris.append({
                'transfer_id': t.id, 'transfer_number': t.transfer_number,
                'transfer_date': t.transfer_date.isoformat() if t.transfer_date else None,
                'shipped_at': t.shipped_at.isoformat() if t.shipped_at else None,
                'from_label': _loc_label(t.from_location), 'to_label': _loc_label(t.to_location),
                'item_code': l.item_code, 'item_name': l.item_name, 'uom': l.uom,
                'batch_number': l.batch_number, 'stock_status': l.stock_status,
                'quantity': float(sisa),
                'umur_hari': (get_local_now().date() - t.transfer_date).days if t.transfer_date else None,
            })
    baris.sort(key=lambda b: (-(b['umur_hari'] or 0), b['item_name'] or ''))
    return jsonify({'lines': baris, 'total_quantity': float(total), 'document_count':
                    len({b['transfer_id'] for b in baris})}), 200


@stock_transfer_bp.route('/<int:tid>/cancel', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create', 'warehouse.transfer')
def cancel_transfer(tid):
    t = db.session.get(StockTransfer, tid)
    if not t:
        return jsonify({'error': 'Pemindahan tidak ditemukan'}), 404
    if t.status != 'draft':
        return jsonify({'error': 'Hanya draft yang bisa dibatalkan (barang sudah keluar dari gudang asal)'}), 400
    t.status = 'cancelled'
    db.session.commit()
    return jsonify({'message': 'Dibatalkan', **_dict(t)}), 200


@stock_transfer_bp.route('/item-stock', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def item_stock():
    """Per barang: identitas, stok di tiap gudang/lokasi/batch, nilai, dan mutasinya.

    Dipakai halaman "Stok & Mutasi Barang" yang dibuka dari daftar Barang per
    Gudang. Dibuat selengkap mungkin supaya orang gudang tidak perlu pindah
    halaman untuk menjawab "barang ini ada berapa, di mana, batch apa, kapan
    kedaluwarsa, dan dari mana datangnya".
    """
    from models.wms_advanced import InventoryTransaction
    from models.product import Material, Product

    mid, pid = request.args.get('material_id', type=int), request.args.get('product_id', type=int)
    if not mid and not pid:
        return jsonify({'error': 'material_id atau product_id wajib'}), 400
    try:
        limit = max(10, min(int(request.args.get('limit') or 200), 1000))
    except ValueError:
        limit = 200
    sejak = request.args.get('date_from')
    sampai = request.args.get('date_to')

    item = db.session.get(Material, mid) if mid else db.session.get(Product, pid)
    info = {
        'kind': 'material' if mid else 'product',
        'id': mid or pid,
        'code': getattr(item, 'code', None),
        'name': getattr(item, 'name', None),
        'uom': getattr(item, 'primary_uom', None) or getattr(item, 'unit_of_measure', None),
        'group': getattr(item, 'material_type', None),
        'category': getattr(item, 'category', None),
        'min_stock': float(getattr(item, 'min_stock_level', 0) or 0),
        'shelf_life_days': getattr(item, 'expiry_days', None) if mid else getattr(item, 'self_life_days', None),
        'require_batch': bool(getattr(item, 'require_batch', False)),
        'require_expiry': bool(getattr(item, 'require_expiry', False)),
        'unit_cost': float(getattr(item, 'cost_per_unit', None) or getattr(item, 'cost', None) or 0),
    } if item else {}

    iq = Inventory.query.filter(Inventory.quantity_on_hand != 0)
    iq = iq.filter(Inventory.material_id == mid) if mid else iq.filter(Inventory.product_id == pid)
    stock = [{'zone': r.location.zone.name if r.location and r.location.zone else None,
              'location': r.location.location_code if r.location else None,
              'batch_number': r.batch_number, 'lot_number': r.lot_number,
              'on_hand': float(r.quantity_on_hand), 'available': float(r.quantity_available),
              'reserved': float(r.quantity_reserved or 0),
              'expiry_date': r.expiry_date.isoformat() if r.expiry_date else None,
              'production_date': r.production_date.isoformat() if r.production_date else None,
              'stock_status': r.stock_status}
             for r in iq.order_by(Inventory.location_id, Inventory.id).all()]

    tq = InventoryTransaction.query
    tq = tq.filter(InventoryTransaction.material_id == mid) if mid else tq.filter(InventoryTransaction.product_id == pid)
    if sejak:
        tq = tq.filter(InventoryTransaction.transaction_date >= datetime.fromisoformat(sejak))
    if sampai:
        tq = tq.filter(InventoryTransaction.transaction_date <= datetime.fromisoformat(sampai + 'T23:59:59'))
    rows = tq.order_by(InventoryTransaction.transaction_date.asc(), InventoryTransaction.id.asc()).all()

    # Saldo berjalan dihitung maju dari mutasi tertua supaya angkanya bisa
    # dicocokkan baris per baris dengan buku stok.
    saldo = 0.0
    moves = []
    for m in rows:
        qty = float(m.quantity or 0)
        saldo += qty if m.direction == 'in' else -qty
        moves.append({'date': m.transaction_date.isoformat() if m.transaction_date else None,
                      'type': m.transaction_type, 'direction': m.direction, 'quantity': qty,
                      'balance': round(saldo, 3), 'batch_number': m.batch_number,
                      'reference_number': m.reference_number, 'reference_type': m.reference_type,
                      'reference_id': m.reference_id,
                      'unit_cost': float(m.unit_cost or 0) if m.unit_cost is not None else None,
                      'notes': m.notes,
                      'from_location_id': m.from_location_id, 'to_location_id': m.to_location_id})
    moves = list(reversed(moves))[:limit]

    locs = {l.id: _loc_label(l) for l in WarehouseLocation.query.all()}
    for m in moves:
        m['from_label'], m['to_label'] = locs.get(m['from_location_id']), locs.get(m['to_location_id'])

    total = sum(s['on_hand'] for s in stock)
    kedaluwarsa = sorted([s['expiry_date'] for s in stock if s['expiry_date']])
    ringkas = {
        'total_on_hand': total,
        'total_available': sum(s['available'] for s in stock),
        'total_reserved': sum(s['reserved'] for s in stock),
        'locations': len({(s['zone'], s['location']) for s in stock}),
        'batches': len({s['batch_number'] for s in stock if s['batch_number']}),
        'nearest_expiry': kedaluwarsa[0] if kedaluwarsa else None,
        'value': round(total * (info.get('unit_cost') or 0), 2),
        'last_movement': moves[0]['date'] if moves else None,
        'below_min': bool(info.get('min_stock') and total < info['min_stock']),
    }
    return jsonify({'item': info, 'stock': stock, 'total_on_hand': total,
                    'summary': ringkas, 'movements': moves}), 200


# Isi Gudang boleh menampilkan barang yang stoknya nol, dan itu artinya menarik
# master barang. Tanpa batas, gudang serbaguna akan menyeret seluruh master.
MAX_BARANG_TANPA_STOK = 2000

# Tiap gudang sudah punya kategorinya sendiri di master (`warehouse_zones.
# material_type`): Gudang Chemical = chemical_materials, Gudang Bahan Baku =
# raw_materials, dan seterusnya. Jadi daftar "barang yang stoknya nol" TIDAK
# boleh diambil dari kategori pilihan bebas - menampilkan 76 bahan kimia di
# Gudang Bahan Kemas itu mencampur yang sudah dipisahkan. Kategori gudangnya
# sendiri yang menentukan. Hanya gudang bertipe 'all' (Area Produksi, Gudang
# Waste) yang boleh dipilihkan kelompoknya.
JENIS_SERBAGUNA = 'all'


def _barang_sejenis(jenis):
    """Seluruh barang aktif berjenis `jenis`, untuk ditampilkan dengan stok nol."""
    if not jenis or jenis == JENIS_SERBAGUNA:
        return []
    # Falmaco menulis sebagian material_type huruf besar ('RAW_MATERIALS'), jadi
    # dicocokkan tanpa peduli besar-kecil huruf - kalau tidak, Gudang Bahan Baku
    # di sana tidak memunculkan apa pun.
    jenis = jenis.lower()
    # Dua-duanya ditanya, bukan menebak tabel dari nama jenisnya: 'waste' ada di
    # produk (43 barang jadi yang direject) MAUPUN material (waste ex slitting,
    # waste packaging). Menebak satu tabel membuang separuh daftarnya.
    keluar = []
    for model in (Product, Material):
        sisa = MAX_BARANG_TANPA_STOK - len(keluar)
        if sisa <= 0:
            break
        keluar.extend(model.query.filter(func.lower(model.material_type) == jenis,
                                         model.is_active.is_(True)).limit(sisa).all())
    return keluar


@stock_transfer_bp.route('/zone-stock/<int:zone_id>', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def zone_stock(zone_id):
    """Master gudang: lokasi, stok per barang, dan mutasi satu gudang."""
    from models.warehouse import WarehouseZone
    from models.wms_advanced import InventoryTransaction
    zone = db.session.get(WarehouseZone, zone_id)
    if not zone:
        return jsonify({'error': 'Gudang tidak ditemukan'}), 404
    # Kelompok diambil dari kategori gudangnya sendiri. Parameter hanya dipakai
    # untuk gudang serbaguna, yang memang tidak punya kategori tetap.
    jenis_gudang = zone.material_type or JENIS_SERBAGUNA
    jenis_daftar = request.args.get('group') if jenis_gudang == JENIS_SERBAGUNA else jenis_gudang
    semua = (request.args.get('include_empty', '').lower() in ('1', 'true', 'yes'))

    locs = WarehouseLocation.query.filter_by(zone_id=zone_id).all()
    loc_ids = [l.id for l in locs]
    rows = Inventory.query.filter(Inventory.location_id.in_(loc_ids or [0]), Inventory.quantity_on_hand != 0).all()
    items, per_loc = {}, {}
    for r in rows:
        key = ('m', r.material_id) if r.material_id else ('p', r.product_id)
        it = items.setdefault(key, {'kind': 'material' if r.material_id else 'product', 'item_id': key[1], 'on_hand': 0.0, 'available': 0.0})
        it['on_hand'] += float(r.quantity_on_hand)
        it['available'] += float(r.quantity_available)
        per_loc[r.location_id] = per_loc.get(r.location_id, 0.0) + float(r.quantity_on_hand)

    # Barang yang belum pernah masuk gudang ini tidak punya baris stok sama
    # sekali, jadi daftarnya cuma memuat yang kebetulan ada isinya. Untuk
    # mengecek "bahan kimia kita apa saja di gudang ini", yang nol justru yang
    # dicari - itulah yang belum pernah diterima.
    if semua:
        for it in _barang_sejenis(jenis_daftar):
            items.setdefault(('m' if isinstance(it, Material) else 'p', it.id),
                             {'kind': 'material' if isinstance(it, Material) else 'product',
                              'item_id': it.id, 'on_hand': 0.0, 'available': 0.0})

    # Nama barang diambil sekali untuk semuanya, bukan satu query per baris.
    mids = [k[1] for k in items if k[0] == 'm']
    pids = [k[1] for k in items if k[0] == 'p']
    master = {}
    if mids:
        master.update({('m', m.id): m for m in Material.query.filter(Material.id.in_(mids)).all()})
    if pids:
        master.update({('p', p.id): p for p in Product.query.filter(Product.id.in_(pids)).all()})
    for key, it in items.items():
        obj = master.get(key)
        it['code'], it['name'] = getattr(obj, 'code', None), getattr(obj, 'name', None)
        it['uom'] = getattr(obj, 'primary_uom', None) or getattr(obj, 'unit_of_measure', None)
        it['category'] = getattr(obj, 'category', None)
        it['material_type'] = getattr(obj, 'material_type', None)
        # Barang yang ADA stoknya di sini tapi bukan kategori gudang ini tetap
        # ditampilkan - itu kenyataan di lapangan - tapi ditandai, supaya salah
        # taruh kelihatan alih-alih diam-diam ikut terdaftar.
        it['luar_kelompok'] = bool(
            jenis_gudang != JENIS_SERBAGUNA and it['material_type']
            and it['material_type'].lower() != jenis_gudang.lower())
    mq = InventoryTransaction.query.filter(or_(InventoryTransaction.to_location_id.in_(loc_ids or [0]), InventoryTransaction.from_location_id.in_(loc_ids or [0])))
    names = {l.id: l.location_code for l in locs}
    moves = []
    for m in mq.order_by(InventoryTransaction.id.desc()).limit(200).all():
        obj = db.session.get(Material, m.material_id) if m.material_id else (db.session.get(Product, m.product_id) if m.product_id else None)
        moves.append({'date': m.transaction_date.isoformat() if m.transaction_date else None, 'type': m.transaction_type, 'direction': m.direction,
                      'quantity': float(m.quantity), 'item': getattr(obj, 'name', None), 'batch_number': m.batch_number, 'reference_number': m.reference_number,
                      'location': names.get(m.to_location_id) or names.get(m.from_location_id)})
    return jsonify({'zone': {'id': zone.id, 'code': zone.code, 'name': zone.name, 'zone_type': zone.zone_type,
                             'is_active': zone.is_active, 'material_type': jenis_gudang},
                    'locations': [{'id': l.id, 'location_code': l.location_code, 'on_hand': per_loc.get(l.id, 0.0), 'is_active': l.is_active} for l in locs],
                    'items': sorted(items.values(), key=lambda x: (-x['on_hand'], (x['name'] or '').lower())), 'movements': moves}), 200


@stock_transfer_bp.route('/receipts', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def receipts():
    """Penerimaan Barang: gabungan GRN (asal GRN) dan pemindahan yang diterima/menunggu diterima (asal Pemindahan)."""
    from models.purchasing import GoodsReceivedNote
    origin = request.args.get('origin')
    status = request.args.get('status')
    s = (request.args.get('search') or '').strip().lower()
    rows = []
    if origin in (None, '', 'grn'):
        for g in GoodsReceivedNote.query.order_by(GoodsReceivedNote.id.desc()).limit(1000).all():
            locs = []
            for it in g.items:
                if it.location_id:
                    lab = _loc_label(db.session.get(WarehouseLocation, it.location_id))
                    if lab and lab not in locs:
                        locs.append(lab)
            rows.append({'origin': 'grn', 'id': g.id, 'number': g.grn_number, 'bisa_ambil': False, 'source_number': g.purchase_order.po_number if g.purchase_order else None,
                         'date': g.receipt_date.isoformat() if g.receipt_date else None,
                         'from_label': g.supplier.company_name if getattr(g, 'supplier', None) else None, 'to_label': ', '.join(locs) or '-',
                         'status': g.status, 'href': f'/app/purchasing/grn/{g.id}'})
    if origin in (None, '', 'transfer'):
        # DOKUMEN PENERIMAANNYA, bukan pengirimannya. Dulu layar ini menampilkan
        # baris pemindahan bertanggal KIRIM, jadi nomor penerimaan resminya
        # (IT/26/12/001-1, -2) tidak pernah muncul dan barang yang dikirim 30
        # Nov lalu diterima 2 Des tertulis 30 Nov di layar penerimaan.
        for r in (StockTransferReceipt.query.join(StockTransfer)
                  .order_by(StockTransferReceipt.id.desc()).limit(1000).all()):
            t = r.transfer
            rows.append({'origin': 'transfer', 'id': t.id, 'number': r.receipt_number,
                         'source_number': t.transfer_number,
                         'date': (r.receipt_date or r.received_at.date()).isoformat(),
                         'from_label': _loc_label(t.from_location), 'to_label': _loc_label(r.to_location),
                         'status': t.status, 'bisa_ambil': False,
                         'href': f'/app/warehouse/transfers/{t.id}'})
        # Yang masih menunggu diterima tetap tampil - ini yang punya tombol Ambil.
        for t in (StockTransfer.query.filter(StockTransfer.status.in_(('shipped', 'partial')))
                  .order_by(StockTransfer.id.desc()).limit(1000).all()):
            rows.append({'origin': 'transfer', 'id': t.id, 'number': t.transfer_number,
                         'source_number': t.source_number,
                         'date': (t.transfer_date.isoformat() if t.transfer_date
                                  else (t.shipped_at or t.created_at).isoformat()),
                         'from_label': _loc_label(t.from_location), 'to_label': _loc_label(t.to_location),
                         # Hanya baris kiriman yang menunggu yang boleh punya tombol
                         # Ambil - baris dokumen penerimaan sudah selesai diambil.
                         'status': t.status, 'bisa_ambil': True,
                         'href': f'/app/warehouse/transfers/{t.id}'})
    if status:
        rows = [r for r in rows if r['status'] == status]
    if s:
        rows = [r for r in rows if s in (r['number'] or '').lower() or s in (r['source_number'] or '').lower() or s in (r['from_label'] or '').lower()]
    rows.sort(key=lambda r: r['date'] or '', reverse=True)
    return jsonify({'receipts': rows, 'total': len(rows)}), 200
