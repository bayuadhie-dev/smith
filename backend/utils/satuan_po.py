"""Goods receipt quantities expressed in the unit of their purchase order line.

A receipt is stored in the stock unit (275,000 PCS) while the order is written
in the purchase unit (60 ROLL). Anything compared with the order has to be in
the order's unit first.
"""
from utils.karton import SAME_UNIT


def satuan_sama(a, b):
    """True for the same unit, including its spellings (ROL and ROLL)."""
    a, b = (a or '').strip().upper(), (b or '').strip().upper()
    return a == b or any(a in g and b in g for g in SAME_UNIT)


def _faktor(opsi, satuan):
    return next((f for kode, f in opsi.items() if satuan_sama(kode, satuan)), None)


def jumlah_satuan_po(gi, qty):
    """`qty` of receipt line `gi`, converted to the unit of its PO line.

    Uses the quantity as typed first, then the item's own conversion. Without
    either, the quantity is returned unchanged.
    """
    qty = float(qty or 0)
    poi = gi.po_item
    if not poi or not poi.uom or not gi.uom or satuan_sama(gi.uom, poi.uom):
        return qty
    diterima = float(gi.quantity_received or 0)
    if gi.entered_qty and diterima > 0 and satuan_sama(gi.entered_uom, poi.uom):
        return qty * float(gi.entered_qty) / diterima
    from utils.satuan_barang import pilihan_satuan
    _, opsi = pilihan_satuan(gi.material_id, gi.product_id)
    dari, ke = _faktor(opsi, gi.uom), _faktor(opsi, poi.uom)
    return qty * dari / ke if dari and ke else qty
