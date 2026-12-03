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
        return ('Produk ini belum punya BOM aktif — tanpa BOM, SPK tidak bisa dibuat dari SO '
                'sama sekali.')

    return ('SO sudah dikonfirmasi tapi produksinya belum dijalankan untuk barang ini — '
            'pakai tombol "Mulai Produksi" di halaman SO ini.')


def jejak_so(order):
    """Jejak lengkap satu SO ke produksi."""
    rencana = ProductionPlan.query.filter_by(sales_order_id=order.id).order_by(
        ProductionPlan.id).all()
    # SPK induk saja di tingkat atas; SPK paket (ingredient/WIP/waste) ikut
    # sebagai anak di dalam induknya supaya tingkatannya kelihatan.
    spk = WorkOrder.query.filter(
        WorkOrder.sales_order_id == order.id,
        WorkOrder.parent_wo_id.is_(None),
    ).order_by(WorkOrder.id).all()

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
        if w.product_id in per_produk:
            per_produk[w.product_id]['qty_spk'] += _angka(w.quantity)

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
