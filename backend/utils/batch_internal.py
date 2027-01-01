"""Internal batch number of received goods, given by QC (owner, 2026-12-31).

A received line starts under a placeholder batch and in quarantine: nothing may use or move it until QC gives the
internal number. The supplier's own number is optional and stays in `GRNItem.batch_pemasok`; `GRNItem.batch_number`
is always the batch the stock carries. Lines received before this rule have `status_batch` empty and are left alone.
"""
from models import db
from utils.timezone import get_local_now

AWALAN = 'MENUNGGU QC #'
MENUNGGU, TERISI = 'menunggu', 'terisi'
# Corrections of the receipt itself, returns and physical counts still work while QC has not answered.
BOLEH_KELUAR = {'grn_inspection', 'grn_inspection_reject', 'grn_location_change', 'purchase_return', 'inventory_destruction',
                'stock_opname', 'inventory_adjustment', 'inventory_edit', 'qc_inspection', 'manual_disposition'}


class BatchError(ValueError):
    pass


def wajib(item):
    """Does this receipt line wait for QC? Each item decides; unknown items do (owner, 2027-01-01)."""
    from models.product import Material, Product
    barang = (db.session.get(Material, item.material_id) if item.material_id
              else db.session.get(Product, item.product_id) if item.product_id else None)
    return getattr(barang, 'wajib_batch_qc', True) is not False


def menunggu(batch_number):
    return bool(batch_number) and str(batch_number).startswith(AWALAN)


def pesan_tunggu(nama=None):
    return f'{nama or "Barang ini"} masih menunggu nomor batch internal dari QC, jadi belum bisa dipakai atau dipindahkan.'


def tahan(item, batch_pemasok):
    """Put a new receipt line on hold; its stock must be booked under item.batch_number. Returns that number."""
    item.batch_pemasok = (str(batch_pemasok).strip() or None) if batch_pemasok else None
    item.status_batch = MENUNGGU
    item.batch_number = None
    db.session.add(item)
    db.session.flush()
    item.batch_number = f'{AWALAN}{item.id}'
    return item.batch_number


def batch_tampil(item):
    """Supplier batch of a line, for the receipt itself and everything printed from it."""
    return item.batch_pemasok if item.status_batch else item.batch_number


def _barang(q, model, item):
    return q.filter(model.product_id == item.product_id) if item.product_id else q.filter(model.material_id == item.material_id)


def _ditolak_qc(item):
    from models.quality import QualityInspection
    return QualityInspection.query.filter_by(reference_type='goods_receipt_item', reference_id=item.id,
                                             result='rejected').first() is not None


def isi(item, nomor, user_id):
    """Give (or correct, while untouched) the internal batch number of one receipt line and unlock its stock."""
    from models.purchasing import GRNItem
    from models.warehouse import Inventory
    from models.wms_advanced import InventoryTransaction

    nama = item.item_name or (item.material or item.product).name
    nomor = str(nomor or '').strip()
    if not item.status_batch:
        raise BatchError(f'{nama} diterima sebelum aturan nomor batch internal berlaku')
    if not nomor:
        raise BatchError(f'Isi nomor batch internal {nama}')
    if len(nomor) > 100:
        raise BatchError('Nomor batch maksimal 100 karakter')
    if menunggu(nomor):
        raise BatchError('Nomor batch itu dipakai sistem sebagai tanda tunggu')
    lama = item.batch_number
    if nomor == lama:
        return
    if item.status_batch == TERISI:
        keluar = _barang(InventoryTransaction.query, InventoryTransaction, item).filter(
            InventoryTransaction.batch_number == lama, InventoryTransaction.direction == 'out').first()
        if keluar:
            raise BatchError(f'Batch {lama} sudah dipakai atau dipindahkan, nomornya tidak bisa diganti lagi')
    if (_barang(Inventory.query, Inventory, item).filter(Inventory.batch_number == nomor).first()
            or _barang(GRNItem.query, GRNItem, item).filter(GRNItem.batch_number == nomor, GRNItem.id != item.id).first()
            or _barang(InventoryTransaction.query, InventoryTransaction, item).filter(
                InventoryTransaction.batch_number == nomor).first()):
        raise BatchError(f'Nomor batch {nomor} sudah dipakai untuk {nama}')

    lepas = item.grn.status == 'approved' and not _ditolak_qc(item)
    for inv in _barang(Inventory.query, Inventory, item).filter(Inventory.batch_number == lama).with_for_update().all():
        inv.batch_number = nomor
        inv.supplier_batch = item.batch_pemasok
        if item.status_batch == MENUNGGU and lepas and inv.stock_status == 'quarantine':
            inv.stock_status = 'released' if inv.product_id else 'available'
            inv.qc_date = get_local_now()
        inv.updated_at = get_local_now()
    for t in _barang(InventoryTransaction.query, InventoryTransaction, item).filter(InventoryTransaction.batch_number == lama).all():
        t.batch_number = nomor
    item.batch_number, item.status_batch = nomor, TERISI
    item.batch_oleh, item.batch_pada = user_id, get_local_now()
    db.session.flush()
