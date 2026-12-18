"""Kurs faktur pembelian valas boleh berbeda dari kurs PO (Pak Giwa, 2026-12-18).

Barang impor tiba sekitar 30 hari setelah PO, jadi kurs PO sudah jauh dari kurs
saat tagihan datang. GRN menilai persediaan dengan kurs PO (Dr Persediaan /
Cr GR/IR). Faktur menutup GR/IR dengan kurs PO yang sama, dan selisih kurs
terhadap kurs faktur dipindahkan ke Persediaan, sehingga nilai persediaan
mengikuti kurs faktur. Nilai penerimaan di buku stok (inventory_transactions)
ikut disesuaikan supaya laporan Nilai Persediaan sama dengan buku besar.

Kebijakan Finance: faktur dibuat sebelum barangnya dipakai produksi, jadi
seluruh selisih masuk ke persediaan.
"""
from models import db


def _nilai_bersih(item):
    return float(item.total_amount or 0) - float(item.tax_amount or 0)


def _barang_stok(item):
    if not item.po_item_id or not (item.material_id or item.product_id):
        return False
    if item.material_id:
        from utils.finance_helpers import is_non_inventory_material
        return not is_non_inventory_material(item.material_id)
    return True


def selisih_per_baris(invoice):
    """[(InvoiceItem, selisih Rupiah)] untuk baris barang stok faktur ber-PO
    yang kursnya berbeda dari kurs PO. Kosong kalau kursnya sama."""
    po = invoice.purchase_order if invoice.purchase_order_id else None
    if not po or (invoice.currency or 'IDR').upper() == 'IDR':
        return []
    kurs_po = float(po.exchange_rate or 1)
    kurs = float(invoice.exchange_rate or 1)
    if abs(kurs - kurs_po) < 1e-9:
        return []
    from models.finance import InvoiceItem
    out = []
    for it in InvoiceItem.query.filter_by(invoice_id=invoice.id).order_by(InvoiceItem.id).all():
        if _barang_stok(it):
            d = round(_nilai_bersih(it) * (kurs - kurs_po), 2)
            if abs(d) >= 0.005:
                out.append((it, d))
    return out


def baris_jurnal(invoice):
    """Pindahkan selisih kurs dari GR/IR ke Persediaan: Dr Persediaan / Cr GR/IR
    (kebalikannya kalau kurs faktur lebih rendah). Hanya kalau GR/IR dipakai."""
    from models.finance import GlobalAccountDefault
    from utils.finance_helpers import resolve_account
    grir = GlobalAccountDefault.query.filter_by(transaction_key='gr_ir_clearing').first()
    if not grir:
        return []
    lines = []
    for it, d in selisih_per_baris(invoice):
        akun = resolve_account('akun_persediaan_id', product_id=it.product_id, material_id=it.material_id, category_id=None)
        ket = f'Selisih kurs faktur {invoice.invoice_number} ke persediaan'
        lines.append({'account_id': akun, 'debit': d if d > 0 else 0, 'credit': -d if d < 0 else 0, 'description': ket})
        lines.append({'account_id': grir.account_id, 'debit': -d if d < 0 else 0, 'credit': d if d > 0 else 0, 'description': ket})
    return lines


def _penerimaan(po_item_id, item):
    """Baris masuk stok dari GRN untuk baris PO ini."""
    from models.purchasing import GoodsReceivedNote, GRNItem
    from models.wms_advanced import InventoryTransaction
    grn_ids = [g for (g,) in db.session.query(GRNItem.grn_id).join(GoodsReceivedNote, GoodsReceivedNote.id == GRNItem.grn_id)
               .filter(GRNItem.po_item_id == po_item_id, GoodsReceivedNote.status != 'rejected').distinct()]
    if not grn_ids:
        return []
    q = InventoryTransaction.query.filter(InventoryTransaction.reference_type == 'purchase_order',
                                          InventoryTransaction.reference_id.in_(grn_ids),
                                          InventoryTransaction.direction == 'in', InventoryTransaction.quantity > 0)
    if item.material_id:
        q = q.filter(InventoryTransaction.material_id == item.material_id)
    else:
        q = q.filter(InventoryTransaction.product_id == item.product_id)
    return q.order_by(InventoryTransaction.id).all()


def terapkan_ke_stok(invoice, arah=1):
    """Tambahkan (arah=1) atau cabut (arah=-1, saat faktur dibatalkan/diubah)
    selisih kurs ke nilai penerimaan GRN, dibagi menurut kuantitas."""
    for it, d in selisih_per_baris(invoice):
        rows = _penerimaan(it.po_item_id, it)
        total_q = sum(float(r.quantity or 0) for r in rows)
        if total_q <= 0:
            continue
        sisa = d * arah
        for i, r in enumerate(rows):
            bagian = round(sisa, 2) if i == len(rows) - 1 else round(d * arah * float(r.quantity) / total_q, 2)
            sisa -= bagian
            lama = float(r.total_cost) if r.total_cost is not None else float(r.unit_cost or 0) * float(r.quantity)
            r.total_cost = round(lama + bagian, 2)
            r.unit_cost = round(float(r.total_cost) / float(r.quantity), 4)
