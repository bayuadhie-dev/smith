"""Weight and volume of goods sent. The item master holds the size and weight of ONE CARTON."""
from utils.karton import CARTON, _same_unit, isi_karton


def karton_setara(product, qty, uom):
    """Quantity as (fractional) cartons, or None when the carton content is unknown."""
    qty = float(qty or 0)
    if (uom or '').strip().upper() in CARTON:
        return qty
    isi = isi_karton(product)
    return qty / isi if isi and _same_unit(uom, product.primary_uom) else None


def hitung(product, qty, uom):
    """(kg, m3) of one line; each is None when the master does not have what it needs."""
    k = karton_setara(product, qty, uom) if product else None
    if k is None:
        return None, None
    berat = float(product.item_weight_kg or 0)
    p, l, t = (float(getattr(product, f'item_{n}_m') or 0) for n in ('length', 'width', 'height'))
    return round(berat * k, 3) if berat else None, round(p * l * t * k, 4) if p and l and t else None


def hitung_kiriman(items):
    """Totals for [{product_id, quantity, uom}], plus the items the master cannot answer for."""
    from models import db
    from models.product import Product
    kg = m3 = 0.0
    kurang = []
    for it in items or []:
        if not it.get('product_id') or not float(it.get('quantity') or 0):
            continue
        p = db.session.get(Product, it['product_id'])
        b, v = hitung(p, it['quantity'], it.get('uom'))
        kg, m3 = kg + (b or 0), m3 + (v or 0)
        if p and (b is None or v is None) and p.name not in kurang:
            kurang.append(p.name)
    return {'total_weight': round(kg, 3), 'total_volume': round(m3, 3), 'belum_lengkap': kurang}
