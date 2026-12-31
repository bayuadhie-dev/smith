"""Jejak SO → produksi: dari mana ke mana, dan sekarang berhenti di mana.

Ditanya PPIC 2026-12-02: "SO yg turun otomatis ke produksi itu jalannya dari
mana kemana, PPIC sangat bingung". Rantainya sudah ada seluruhnya di kode, tapi
tidak ada satu layar pun yang memperlihatkannya: SO dikonfirmasi, lalu entah
jadi apa. Yang dibuat PPIC sendiri dan yang turun otomatis tampil sama saja.

Rantai sebenarnya:
    Sales Order (confirmed)
      -> Rencana Produksi  (ProductionPlan, based_on='sales_order')
      -> SPK / Work Order  (WorkOrder, sales_order_id terisi)
      -> Batch             (ProductionBatch, dibuat PPIC di Rencana Batch)
      -> SPK batch terbit + bahan di-staging  (saat batch di-approve)
      -> catatan produksi shift -> Tutup Batch -> Tutup SPK -> Surat Jalan

Modul ini menyusun jejak itu untuk satu SO, dan untuk tiap SPK menyebut langkah
berikutnya beserta penghalangnya kalau ada - memakai periksa_kesiapan() yang
sama dengan layar Rencana Batch, supaya dua layar tidak pernah bilang beda.
"""
import re

from models import db
from models.batch_scheduling import ProductionBatch
from models.production import ProductionPlan, WorkOrder

# Status batch yang berarti "sudah memesan tempat" (lihat batch_scheduling_algorithm).
STATUS_BATCH_HIDUP = ('draft', 'approved', 'in_progress', 'completed')

PERAN_PAKET = {
    'ingredient': 'bahan campuran',
    'wip': 'barang setengah jadi',
    'wipc': 'barang setengah jadi (converting)',
    'wipp': 'barang setengah jadi (packing)',
    'waste': 'sisa/waste',
}


def _angka(v):
    return float(v) if v is not None else 0.0


def _ringkas_batch(wo_id):
    """Hitung batch SPK ini per status + qty yang sudah tertutup batch."""
    baris = ProductionBatch.query.filter_by(work_order_id=wo_id).all()
    per_status = {}
    qty = 0.0
    realisasi = 0.0
    for b in baris:
        per_status[b.status] = per_status.get(b.status, 0) + 1
        if b.status in STATUS_BATCH_HIDUP:
            qty += _angka(b.planned_qty)
            realisasi += _angka(b.realized_qty)
    return {
        'total': len(baris),
        'per_status': per_status,
        'qty_dibatch': round(qty, 2),
        'qty_realisasi': round(realisasi, 2),
        'belum_ditutup': sum(1 for b in baris if b.status == 'completed' and not b.admin_closed),
        'sudah_ditutup': sum(1 for b in baris if b.admin_closed),
    }


def _langkah_berikut(wo, batch):
    """(judul, keterangan, tautan, siapa) - satu langkah berikutnya yang nyata.

    Sengaja satu, bukan daftar: PPIC bingung justru karena tidak tahu harus ke
    layar mana sekarang.
    """
    from utils.batch_scheduling_algorithm import periksa_kesiapan

    sisa = _angka(wo.quantity) - batch['qty_dibatch']

    if wo.status == 'cancelled':
        return ('SPK dibatalkan', 'Tidak ada langkah lanjutan.', None, None)
    if wo.status == 'completed':
        return ('SPK sudah ditutup', 'Produksi pesanan ini selesai.', None, None)

    if wo.jenis_spk:                       # SPK from the monthly plan: its WO have their own screens
        if sisa > 0.01:
            return (f'Buat WO untuk {sisa:,.0f} {wo.uom or ""}'.strip(), 'Sisa jumlah SPK ini belum dibagi jadi WO.',
                    f'/app/production/spk/{wo.id}', 'PPIC')
        return ('Isi hasil dan tutup WO', 'Hasil tiap shift dan pemakaian bahan diisi di WO.',
                f'/app/production/spk/{wo.id}', 'Produksi')

    if sisa > 0.01:
        siap, sebab = periksa_kesiapan(wo)
        if not siap:
            return ('Belum bisa dibuatkan batch', sebab,
                    '/app/production/batch-planning', 'PPIC')
        return (f'Buat batch untuk {sisa:,.0f} {wo.uom or ""}'.strip(),
                'Sisa qty SPK ini belum dibagi jadi batch.',
                '/app/production/batch-planning', 'PPIC')

    draft = batch['per_status'].get('draft', 0)
    if draft:
        return (f'Approve {draft} batch',
                'Batch sudah dibuat tapi SPK batch-nya belum terbit, jadi produksi belum bisa '
                'mengisi hasil dan bahannya belum di-staging ke gudang.',
                '/app/production/batch-planning', 'PPIC')

    jalan = batch['per_status'].get('approved', 0) + batch['per_status'].get('in_progress', 0)
    if jalan:
        return (f'Isi hasil produksi {jalan} batch',
                'SPK batch sudah terbit. Hasil tiap shift diisi di Input Produksi.',
                '/app/production/input', 'Produksi')

    if batch['belum_ditutup']:
        return (f'Tutup {batch["belum_ditutup"]} batch',
                'Produksi sudah selesai, bahan aktual dan packing-nya belum dikonfirmasi.',
                '/app/production/batch-close', 'Admin Closing')

    if batch['total'] and batch['sudah_ditutup'] == batch['total']:
        return ('Tutup SPK', 'Semua batch sudah ditutup, SPK siap ditutup.',
                f'/app/production/work-orders/{wo.id}/close', 'Admin Closing')

    return ('Menunggu', 'Belum ada langkah yang bisa dijalankan.', None, None)


def _spk_dict(wo):
    batch = _ringkas_batch(wo.id)
    judul, keterangan, tautan, siapa = _langkah_berikut(wo, batch)
    anak = WorkOrder.query.filter_by(parent_wo_id=wo.id).order_by(WorkOrder.id).all()
    return {
        'work_order_id': wo.id,
        'wo_number': wo.wo_number,
        'jenis_spk': wo.jenis_spk,
        'product_code': wo.product.code if wo.product else None,
        'product_name': wo.product.name if wo.product else None,
        'quantity': _angka(wo.quantity),
        'uom': wo.uom,
        'status': wo.status,
        'machine_code': wo.machine.code if wo.machine else None,
        'required_date': wo.required_date.isoformat() if wo.required_date else None,
        'production_plan_id': wo.production_plan_id,
        'package_role': wo.package_role,
        'package_role_label': PERAN_PAKET.get(wo.package_role or ''),
        'batch': batch,
        'langkah_berikut': {'judul': judul, 'keterangan': keterangan, 'tautan': tautan,
                            'siapa': siapa},
        'anak': [{
            'work_order_id': a.id, 'wo_number': a.wo_number, 'status': a.status,
            'package_role': a.package_role,
            'package_role_label': PERAN_PAKET.get(a.package_role or ''),
            'product_name': a.product.name if a.product else None,
            'quantity': _angka(a.quantity), 'uom': a.uom,
        } for a in anak],
    }


def _sebab_belum_spk(order, product_id):
    """Kenapa qty pesanan ini belum turun jadi SPK.

    Selalu memberi sebab. Versi pertama modul ini hanya menyebut gerbang BOM dan
    mengembalikan None untuk sisanya - padahal justru keadaan nyata di VPS
    (2026-12-02) jatuh di luar gerbang itu: SO dibatalkan, SPK-nya ikut hilang,
    tapi Rencana Produksi-nya tertinggal. Panel yang diam di situ sama
    membingungkannya dengan keadaan sebelumnya.
    """
    from models.production import BillOfMaterials

    if order.status == 'cancelled':
        return 'SO ini dibatalkan, jadi produksinya tidak dilanjutkan.'
    if order.status in ('draft', 'pending'):
        return 'SO ini belum dikonfirmasi — produksi baru turun setelah SO dikonfirmasi.'

    if not BillOfMaterials.query.filter_by(product_id=product_id, is_active=True).count():
        return ('Produk ini belum punya BOM aktif — tanpa BOM, SPK tidak bisa diterbitkan.')

    if not order.untuk_produksi:
        return 'SO ini belum dicentang "Untuk produksi" oleh Sales, jadi belum muncul di Rencana Bulanan PPIC.'
    return ('SO sudah dikonfirmasi tapi SPK untuk barang ini belum terbit — '
            'PPIC mengambil pesanannya di Produksi > Rencana Bulanan, lalu menerbitkan SPK.')


def _spk_so(order_id):
    """SPK made for this order directly, or taken from a monthly plan row that contains it."""
    from models.rencana_bulanan import MonthlyPlanSource
    baris = db.session.query(MonthlyPlanSource.item_id).filter_by(sales_order_id=order_id)
    return WorkOrder.query.filter(
        db.or_(WorkOrder.sales_order_id == order_id, WorkOrder.monthly_plan_item_id.in_(baris)),
        WorkOrder.parent_wo_id.is_(None),
    ).order_by(WorkOrder.id).all()


def jejak_so(order):
    """Jejak lengkap satu SO ke produksi."""
    rencana = ProductionPlan.query.filter_by(sales_order_id=order.id).order_by(
        ProductionPlan.id).all()
    # SPK induk saja di tingkat atas; SPK paket (ingredient/WIP/waste) ikut
    # sebagai anak di dalam induknya supaya tingkatannya kelihatan.
    spk = _spk_so(order.id)

    daftar_spk = [_spk_dict(w) for w in spk]

    # Qty pesanan yang belum punya SPK sama sekali - gerbang paling awal, dan
    # paling sering diam: produk tanpa BOM aktif gagal di sini.
    per_produk = {}
    for item in order.items:
        per_produk.setdefault(item.product_id, {
            'product_id': item.product_id,
            'product_code': item.product.code if item.product else None,
            'product_name': item.product.name if item.product else None,
            'uom': item.uom,
            'qty_pesan': 0.0, 'qty_spk': 0.0,
        })
        per_produk[item.product_id]['qty_pesan'] += _angka(item.quantity)
    for w in spk:
        # SPK yang dibatalkan TIDAK menutupi qty pesanan - kalau dihitung ikut,
        # qty-nya terlihat sudah turun padahal tidak ada yang mengerjakannya
        # (ketemu saat membuat pembatalan berantai, 2026-12-02).
        if w.status != 'cancelled' and w.product_id in per_produk:
            per_produk[w.product_id]['qty_spk'] += _angka(w.quantity)

    # Realisasi per produk, diambil dari batch SPK-nya - dipakai menghitung
    # karton yang sudah jadi di samping karton yang dipesan.
    realisasi_produk = {}
    for w in spk:
        realisasi_produk[w.product_id] = realisasi_produk.get(w.product_id, 0.0) + \
            _ringkas_batch(w.id)['qty_realisasi']

    for pid, p in per_produk.items():
        from models.product import Product

        produk = db.session.get(Product, pid)
        p['karton'] = rincian_karton(produk, p['qty_pesan'], realisasi_produk.get(pid, 0.0))
        p['qty_jadi'] = round(realisasi_produk.get(pid, 0.0), 2)

    tanpa_spk = []
    for p in per_produk.values():
        kurang = p['qty_pesan'] - p['qty_spk']
        if kurang > 0.01:
            tanpa_spk.append({
                **p,
                'qty_belum_spk': round(kurang, 2),
                'sebab': _sebab_belum_spk(order, p['product_id']),
            })

    return {
        'sales_order_id': order.id,
        'order_number': order.order_number,
        # Rincian per barang: qty pesan, qty jadi, dan pembagian kartonnya.
        # TIDAK ada satu pun nilai harga di sini - layar produksi memakai jejak
        # ini, dan orang produksi tidak boleh melihat harga.
        'barang': sorted(per_produk.values(), key=lambda x: (x['product_code'] or '')),
        'status': order.status,
        'customer_name': order.customer.company_name if order.customer else None,
        'required_date': order.required_date.isoformat() if order.required_date else None,
        'rencana': [{
            'production_plan_id': r.id,
            'plan_number': r.plan_number,
            'plan_name': r.plan_name,
            'based_on': r.based_on,
            'product_name': r.product.name if r.product else None,
            'planned_quantity': _angka(r.planned_quantity),
            'uom': r.uom,
            'status': r.status,
            'machine_code': r.machine.code if r.machine else None,
            'period_start': r.period_start.isoformat() if r.period_start else None,
            'period_end': r.period_end.isoformat() if r.period_end else None,
        } for r in rencana],
        'spk': daftar_spk,
        'belum_jadi_spk': tanpa_spk,
        'purchase_requisition': _pr_so(order),
    }


def _pr_so(order):
    """PR yang lahir otomatis dari kekurangan bahan SO ini."""
    from models.purchasing import PurchaseRequisition

    pr = PurchaseRequisition.query.filter_by(sales_order_id=order.id).order_by(
        PurchaseRequisition.id).all()
    return [{
        'id': p.id,
        'pr_number': p.pr_number,
        'status': p.status,
        'priority': p.priority,
        'jumlah_item': len(p.items or []),
        'bisa_diedit': p.status in ('draft', 'submitted') and not any(
            (s.status or '') == 'approved' for s in (p.approval_steps or [])),
    } for p in pr]


# ─────────────────────────────────────────────
# ISI KARTON
#
# Diminta PPIC 2026-12-02: dari qty SO, berapa karton jadinya dan sisa pack
# berapa setelah semuanya dikartonkan. Isi karton tersebar di tiga tempat
# (keadaan VPS: 18 BOM aktif mengisinya, 135 produk punya baris packaging, dan
# nama produk memuat "@108" / "@12X9"), jadi sumbernya ikut dilaporkan supaya
# angkanya bisa ditelusuri dan tidak terbaca seperti hasil karangan.
# ─────────────────────────────────────────────
RE_ISI_NAMA = re.compile(r'@\s*(\d+)\s*(?:[Xx]\s*(\d+))?')


def isi_karton(product):
    """(isi_per_karton, sumber) - berapa pack per karton untuk produk ini."""
    if not product:
        return None, None

    from models.production import BillOfMaterials

    bom = BillOfMaterials.query.filter_by(product_id=product.id, is_active=True).order_by(
        BillOfMaterials.id.desc()).first()
    if bom and bom.pack_per_carton and int(bom.pack_per_carton) > 1:
        return int(bom.pack_per_carton), 'BOM aktif'

    kemasan = getattr(product, 'packaging', None)
    if kemasan and kemasan.packs_per_karton and int(kemasan.packs_per_karton) > 0:
        return int(kemasan.packs_per_karton), 'data kemasan produk'

    cocok = RE_ISI_NAMA.search(product.name or '')
    if cocok:
        a = int(cocok.group(1))
        b = int(cocok.group(2)) if cocok.group(2) else 1
        if a * b > 1:
            return a * b, f'nama produk ({cocok.group(0).strip()})'

    return None, None


def hitung_karton(qty, isi):
    """Pembagian qty jadi karton penuh + sisa pack."""
    if not isi or isi <= 0 or qty is None:
        return {'isi_karton': isi, 'karton_penuh': None, 'sisa_pack': None}
    karton = int(qty // isi)
    return {
        'isi_karton': isi,
        'karton_penuh': karton,
        'sisa_pack': round(qty - karton * isi, 2),
    }


def rincian_karton(product, qty_pesan, qty_jadi=0.0):
    """Rincian karton satu baris pesanan: dipesan vs yang sudah jadi."""
    isi, sumber = isi_karton(product)
    pesan = hitung_karton(qty_pesan, isi)
    jadi = hitung_karton(qty_jadi, isi)
    return {
        'isi_karton': isi,
        'sumber_isi_karton': sumber,
        'sebab': (None if isi else
                  'Isi per karton belum diketahui — belum ada di BOM aktif maupun data kemasan '
                  'produk, dan tidak terbaca dari namanya.'),
        'karton_pesan': pesan['karton_penuh'],
        'sisa_pack_pesan': pesan['sisa_pack'],
        'karton_jadi': jadi['karton_penuh'],
        'sisa_pack_jadi': jadi['sisa_pack'],
    }


# ─────────────────────────────────────────────
# DAFTAR SO UNTUK LAYAR PRODUKSI
#
# TANPA satu pun nilai harga: kolom harga tidak diikutkan, bukan disembunyikan
# di layar. Pola yang sama dengan cetak SO untuk produksi (2026-12-02).
# ─────────────────────────────────────────────
def daftar_jejak(status=None, dari=None, sampai=None, batas=300):
    """Semua SO beserta kemajuan produksinya, untuk layar Jejak Produksi."""
    from models.sales import SalesOrder

    q = SalesOrder.query
    if status:
        q = q.filter(SalesOrder.status == status)
    if dari:
        q = q.filter(SalesOrder.order_date >= dari)
    if sampai:
        q = q.filter(SalesOrder.order_date <= sampai)
    pesanan = q.order_by(SalesOrder.order_date.desc().nullslast(),
                         SalesOrder.id.desc()).limit(batas).all()

    hasil = []
    for o in pesanan:
        spk = _spk_so(o.id)
        batch_total = batch_draft = batch_jalan = batch_tutup = 0
        qty_batch = qty_realisasi = 0.0
        for w in spk:
            b = _ringkas_batch(w.id)
            batch_total += b['total']
            batch_draft += b['per_status'].get('draft', 0)
            batch_jalan += b['per_status'].get('approved', 0) + b['per_status'].get('in_progress', 0)
            batch_tutup += b['sudah_ditutup']
            qty_batch += b['qty_dibatch']
            qty_realisasi += b['qty_realisasi']

        qty_pesan = 0.0
        karton_pesan = 0
        karton_jadi = 0
        isi_belum_tahu = 0
        barang = []
        for item in o.items:
            qty_pesan += _angka(item.quantity)
            r = rincian_karton(item.product, _angka(item.quantity), 0.0)
            if r['isi_karton']:
                karton_pesan += r['karton_pesan'] or 0
            else:
                isi_belum_tahu += 1
            barang.append({
                'product_code': item.product.code if item.product else None,
                'product_name': item.product.name if item.product else None,
                'quantity': _angka(item.quantity),
                'uom': item.uom,
                'isi_karton': r['isi_karton'],
                'karton_pesan': r['karton_pesan'],
                'sisa_pack_pesan': r['sisa_pack_pesan'],
            })

        # Karton yang sudah jadi dihitung dari realisasi batch tiap SPK, bukan
        # dibagi rata - tiap SPK punya produk dan isi kartonnya sendiri.
        for w in spk:
            r = rincian_karton(w.product, 0.0, _ringkas_batch(w.id)['qty_realisasi'])
            if r['karton_jadi']:
                karton_jadi += r['karton_jadi']

        hasil.append({
            'sales_order_id': o.id,
            'order_number': o.order_number,
            'customer_name': o.customer.company_name if o.customer else None,
            'order_date': o.order_date.isoformat() if o.order_date else None,
            'required_date': o.required_date.isoformat() if o.required_date else None,
            'status': o.status,
            'jumlah_barang': len(o.items),
            'qty_pesan': round(qty_pesan, 2),
            'qty_dibatch': round(qty_batch, 2),
            'qty_realisasi': round(qty_realisasi, 2),
            'karton_pesan': karton_pesan,
            'karton_jadi': karton_jadi,
            'isi_karton_belum_tahu': isi_belum_tahu,
            'jumlah_spk': len(spk),
            'batch': {'total': batch_total, 'draft': batch_draft, 'jalan': batch_jalan,
                      'ditutup': batch_tutup},
            'barang': barang,
            'langkah_berikut': _langkah_so(o, spk),
        })
    return hasil


def _langkah_so(order, spk):
    """Satu langkah berikutnya untuk SO ini secara keseluruhan."""
    if order.status in ('cancelled', 'draft', 'pending'):
        return {'judul': ('SO dibatalkan' if order.status == 'cancelled'
                          else 'SO belum dikonfirmasi'),
                'tautan': None, 'siapa': None}
    if not spk:
        return {'judul': 'Belum turun jadi SPK', 'tautan': f'/app/sales/orders/{order.id}',
                'siapa': 'Sales/PPIC'}

    # Ambil langkah SPK pertama yang masih punya langkah nyata - itu yang
    # paling mendesak, dan PPIC cukup melihat satu.
    for w in spk:
        b = _ringkas_batch(w.id)
        judul, _, tautan, siapa = _langkah_berikut(w, b)
        if tautan:
            return {'judul': judul, 'tautan': tautan, 'siapa': siapa}
    return {'judul': 'Semua SPK selesai', 'tautan': None, 'siapa': None}
