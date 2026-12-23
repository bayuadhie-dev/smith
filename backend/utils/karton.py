"""Carton counts for printed documents: expeditions count cartons, not rolls or packs."""
from decimal import Decimal

CARTON = {'KARTON', 'CARTON', 'CTN', 'KRT', 'DUS', 'BOX KARTON'}
SAME_UNIT = [{'PCS', 'PC', 'PIECE'}, {'PCK', 'PACK', 'PAK', 'PACKAG', 'PACKAGE'}, {'ROL', 'ROLL'}]


def _same_unit(a, b):
    a, b = (a or '').strip().upper(), (b or '').strip().upper()
    return not a or a == b or any(a in g and b in g for g in SAME_UNIT)


def isi_karton(product):
    """Units per carton from the packaging master, or None when it is not filled in."""
    k = product.packaging if product else None
    return k.packs_per_karton if k and (k.packs_per_karton or 0) > 0 else None


def hitung_karton(product, qty, uom):
    """(full cartons, loose units), or None when it cannot be known.

    The carton content counts the product's stock unit, so a line in another
    unit is left empty rather than printed with a wrong number.
    """
    qty = Decimal(str(qty or 0))
    if (uom or '').strip().upper() in CARTON:
        return qty, Decimal(0)
    isi = isi_karton(product)
    if not isi or not _same_unit(uom, product.primary_uom):
        return None
    return qty // isi, qty % isi


def _n(v):
    return f'{float(v):,.2f}'.rstrip('0').rstrip('.').replace(',', '_').replace('.', ',').replace('_', '.')


def teks_karton(hasil, uom=''):
    """'70', '50 + 5 ROL' when some units do not fill a carton, '-' when unknown."""
    if hasil is None:
        return '-'
    penuh, sisa = hasil
    if not sisa:
        return _n(penuh)
    lepas = f'{_n(sisa)} {uom or ""}'.strip()
    return f'{_n(penuh)} + {lepas}' if penuh else lepas


def total_karton(baris):
    """Total for a document from [(hasil, uom)]; '-' as soon as one line is unknown."""
    if not baris or any(h is None for h, _ in baris):
        return '-'
    lepas = {}
    for (_, sisa), uom in baris:
        if sisa:
            lepas[uom or ''] = lepas.get(uom or '', 0) + sisa
    return ' + '.join([_n(sum(h[0] for h, _ in baris))] + [f'{_n(v)} {u}'.strip() for u, v in lepas.items()])
