"""Pemesanan dan pengeluaran bahan baku - satu jalur untuk semua pemanggil.

Dulu seluruh urutannya (pesan FIFO -> keluarkan FIFO -> jurnal) hanya ada di
dalam dua fungsi route di `routes/material_issue.py`. Begitu ada layar lain yang
perlu mengeluarkan bahan - mis. pemakaian bahan di halaman Roll Spunlace -
satu-satunya jalan adalah menyalin ulang, dan salinan itu pasti menyimpang:
jurnalnya terlewat, atau stok dikurangi tanpa pernah dipesan lebih dulu.
"""
from models import db
from models.material_issue import MaterialIssue, MaterialIssueItem
from utils.timezone import get_local_now


class StokKurang(Exception):
    """Bahan tidak cukup untuk dipesan. Tidak ada yang disimpan."""


def _alasan_kurang(item, butuh, zone_id=None):
    """Kenapa baris ini tidak bisa dipesan, dengan angka yang bisa dicocokkan ke layar stok.

    Stok yang ditahan QC tetap terlihat di gudang. Pesan "stok tidak ada" untuk
    barang yang jelas-jelas ada membuat orang mengira sistemnya rusak (Giwa, 2026-12-31).
    """
    from models.warehouse import Inventory, WarehouseLocation
    from utils.batch_internal import menunggu

    q = Inventory.query.filter(Inventory.material_id == item.material_id, Inventory.is_active.is_(True),
                               Inventory.quantity_on_hand > 0)
    if zone_id:
        q = q.join(WarehouseLocation, WarehouseLocation.id == Inventory.location_id).filter(WarehouseLocation.zone_id == zone_id)
    siap = tunggu = tahan = dipesan = 0.0
    for inv in q.all():
        if inv.stock_status in ('quarantine', 'reject'):
            if menunggu(inv.batch_number):
                tunggu += float(inv.quantity_on_hand)
            else:
                tahan += float(inv.quantity_on_hand)
        else:
            siap += float(inv.quantity_available or 0)
            dipesan += float(inv.quantity_reserved or 0)

    nama = item.material.name if item.material else 'Bahan'
    sat = item.uom or ''
    pesan = f'{nama}: butuh {butuh:g} {sat}, yang siap dipakai {siap:g} {sat}.'
    if tunggu:
        pesan += (f' Ada {tunggu:g} {sat} yang masih menunggu nomor batch dari QC.'
                  ' Minta QC mengisinya di Quality Control > Batch Barang Masuk, lalu setujui lagi.')
    if tahan:
        pesan += f' {tahan:g} {sat} ditahan karena karantina atau ditolak QC.'
    if dipesan:
        pesan += f' {dipesan:g} {sat} sudah dipesan permintaan lain.'
    return pesan


def pesan_bahan(mi, zone_id=None):
    """Pesan (reserve) seluruh baris permintaan secara FIFO. Status -> approved.

    Melempar StokKurang kalau ada bahan yang tidak cukup; pemanggil yang
    memutuskan rollback.

    `zone_id` membatasi pencarian ke SATU gudang - dipakai pemakaian bahan
    produksi, yang hanya boleh mengambil dari Area Produksi.
    """
    from utils.fifo_helper import fifo_reserve_stock

    rincian = []
    for item in mi.items:
        if not item.material_id:
            continue
        butuh = float(item.required_quantity) - float(item.issued_quantity or 0)
        if butuh <= 0:
            continue

        hasil = fifo_reserve_stock(material_id=item.material_id, quantity_needed=butuh,
                                   zone_id=zone_id)
        if not hasil['success']:
            raise StokKurang(_alasan_kurang(item, butuh, zone_id))

        if hasil['reservations']:
            item.warehouse_location_id = hasil['reservations'][0]['location_id']
            item.batch_number = hasil['reservations'][0]['batch_number']

        rincian.append({
            'material_id': item.material_id,
            'material_name': item.material.name if item.material else None,
            'quantity_reserved': hasil['reserved'],
            'batches': len(hasil['reservations']),
        })
    return rincian


def keluarkan_bahan(mi, user_id, items_to_issue=None, zone_id=None):
    """Kurangi stok yang sudah dipesan secara FIFO, lalu catat jurnalnya.

    items_to_issue: [{'item_id', 'quantity'}]; kosong = seluruh sisa baris.
    Mengembalikan (jumlah_baris_keluar, rincian_fifo).
    """
    from utils.fifo_helper import fifo_deduct_stock

    if not items_to_issue:
        items_to_issue = [{'item_id': item.id, 'quantity': float(item.pending_quantity)}
                          for item in mi.items if item.pending_quantity > 0]

    keluar, rincian = 0, []
    for baris in items_to_issue:
        item = db.session.get(MaterialIssueItem, baris['item_id'])
        if not item or item.material_issue_id != mi.id:
            continue

        qty = float(baris.get('quantity', item.pending_quantity))
        if qty <= 0 or qty > float(item.pending_quantity):
            continue

        wo_number = mi.work_order.wo_number if mi.work_order else ''
        hasil = fifo_deduct_stock(
            material_id=item.material_id,
            quantity_needed=qty,
            zone_id=zone_id,
            reference_number=mi.issue_number,
            reference_type='material_issue',
            reference_id=mi.id,
            notes=f'Issued for Work Order {wo_number}',
            user_id=user_id,
            from_reserved=True,
        )

        if not hasil['success']:
            rincian.append({
                'material_id': item.material_id,
                'material_name': item.material.name if item.material else None,
                'error': hasil['error'],
            })
            continue

        item.issued_quantity = float(item.issued_quantity or 0) + hasil['deducted']
        item.unit_cost = hasil['weighted_avg_cost']
        item.total_cost = hasil['total_cost']
        if hasil['movements']:
            item.batch_number = hasil['movements'][0]['batch_number']
            item.warehouse_location_id = hasil['movements'][0]['location_id']
        item.status = 'issued' if item.is_fully_issued else 'partial'
        keluar += 1

        # '_transaction' (baris InventoryTransaction mentah) hanya untuk pemanggil
        # internal yang menambal GL; kalau ikut ke JSON, responsnya gagal diserialisasi.
        rincian.append({
            'material_id': item.material_id,
            'material_name': item.material.name if item.material else None,
            'quantity_issued': hasil['deducted'],
            'batches_used': len(hasil['movements']),
            'weighted_avg_cost': hasil['weighted_avg_cost'],
            'total_cost': hasil['total_cost'],
            'batch_details': [{k: v for k, v in m.items() if k != '_transaction'}
                              for m in hasil['movements']],
        })

    semua = all(item.is_fully_issued for item in mi.items)
    ada = any(item.issued_quantity > 0 for item in mi.items)
    if semua:
        mi.status = 'issued'
        mi.issued_date = get_local_now()
    elif ada:
        mi.status = 'partial'
    mi.issued_by = user_id

    _jurnal_pemakaian(mi, rincian, user_id)
    return keluar, rincian


def _jurnal_pemakaian(mi, rincian, user_id):
    """Dr Persediaan Barang Dalam Proses / Cr Persediaan Bahan Baku.

    Hanya menjurnal yang benar-benar keluar PADA panggilan ini, jadi pengeluaran
    bertahap atas permintaan yang sama tidak terjurnal dua kali. Bahan berbiaya 0
    dilewati - bukan galat - mengikuti kebiasaan "jangan memposting jurnal Rp0
    palsu" yang sudah dipakai di tempat lain.
    """
    total = sum(float(d.get('total_cost') or 0) for d in rincian if 'total_cost' in d)
    if total <= 0:
        return

    from models.approval_workflow import PendingJournalEntry
    from models.finance import GlobalAccountDefault
    from utils.finance_helpers import post_pending_journal, resolve_account

    wip = GlobalAccountDefault.query.filter_by(transaction_key='wip_persediaan').first()
    if not wip:
        return

    # Sisi kredit dipecah per AKUN BARANGNYA. Dulu seluruh nilai dikreditkan ke
    # satu akun persediaan bawaan (`product_id=None` = langsung jatuh ke global
    # default), jadi pemakaian kemasan dan bahan kimia pun tercatat keluar dari
    # Persediaan Bahan Baku (Giwa, 2026-12-07).
    per_akun = {}
    for d in rincian:
        nilai = float(d.get('total_cost') or 0)
        if nilai <= 0:
            continue
        try:
            akun = resolve_account('akun_persediaan_id', product_id=None,
                                   material_id=d.get('material_id'), category_id=None)
        except ValueError:
            akun = None
        if not akun:
            return      # satu bahan tanpa akun = jurnalnya tidak seimbang; jangan dipaksa
        per_akun[akun] = per_akun.get(akun, 0.0) + nilai

    if not per_akun:
        return

    baris = [{'account_id': wip.account_id, 'debit': total, 'credit': 0,
              'description': f'Bahan baku masuk WIP - {mi.issue_number}'}]
    baris += [{'account_id': akun, 'debit': 0, 'credit': round(nilai, 2),
               'description': f'Pemakaian persediaan - {mi.issue_number}'}
              for akun, nilai in sorted(per_akun.items())]

    # Tanggal jurnal = tanggal PEMAKAIANNYA, bukan hari ini. Pemakaian yang
    # dicatat menyusul (atau dibackdate) dulu selalu masuk ke bulan berjalan,
    # jadi jurnalnya jatuh di periode yang berbeda dengan dokumennya sendiri -
    # ketahuan saat mencatat trial November di bulan Desember (2026-12-07).
    tgl_jurnal = mi.issue_date
    tgl_jurnal = tgl_jurnal.date() if hasattr(tgl_jurnal, 'date') else tgl_jurnal
    pending = PendingJournalEntry(
        workflow_id=None,
        entry_date=tgl_jurnal or get_local_now().date(),
        description=f'Pemakaian bahan baku - {mi.issue_number}',
        reference=mi.issue_number,
        lines=baris,
        total_debit=total,
        total_credit=total,
        created_by=user_id,
    )
    db.session.add(pending)
    db.session.flush()
    post_pending_journal(pending.id, posted_by_user_id=user_id,
                         reference_type='material_issue', reference_id=mi.id)
