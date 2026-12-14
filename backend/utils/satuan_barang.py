"""Satuan yang boleh dipakai saat mengisi transaksi barang.

Temuan UAT 2026-12-14: pilihan satuan di Permintaan & Pemindahan harus
berasal dari master barangnya. Kalau di master dipilih PCS dan ROL, yang
muncul hanya PCS dan ROL.

Yang dihitung "dari master":
- satuan utama (`primary_uom`), faktor 1;
- satuan kedua (`secondary_uom`), asal faktornya diketahui;
- satuan yang punya konversi KHUSUS barang itu (diisi di master juga).

Konversi umum (tidak menyebut barang) hanya dipakai untuk mencari faktor
satuan kedua. Sendirian ia tidak memunculkan satuan, sebab justru itu yang
membuat satuan barang lain ikut muncul.
"""
from decimal import Decimal


def pilihan_satuan(material_id=None, product_id=None):
    """(satuan dasar, {kode: faktor ke satuan dasar}); (None, {}) bila barang tak ada."""
    from models import db
    from models.product import Material, Product
    from models.uom import UoMConversion

    item = (db.session.get(Material, material_id) if material_id
            else db.session.get(Product, product_id) if product_id else None)
    if not item or not item.primary_uom:
        return None, {}
    base = item.primary_uom
    b = base.lower()
    kedua = (getattr(item, 'secondary_uom', None) or '').strip()

    q = UoMConversion.query.filter(UoMConversion.is_active == True)  # noqa: E712
    milik = (UoMConversion.material_id == material_id) if material_id else (UoMConversion.product_id == product_id)
    umum = db.and_(UoMConversion.material_id.is_(None), UoMConversion.product_id.is_(None))
    rows = q.filter(db.or_(milik, umum)).all()
    rows.sort(key=lambda r: 0 if (r.material_id or r.product_id) else 1)  # milik barang didahulukan

    def faktor(r):
        f = r.from_uom.code if r.from_uom else None
        t = r.to_uom.code if r.to_uom else None
        k = float(r.conversion_factor or 0)
        if not (f and t and k > 0):
            return None, None
        if t.lower() == b:
            return f, k
        if f.lower() == b:
            return t, round(1 / k, 6)
        return None, None

    out = {base: 1.0}
    for r in rows:
        kode, k = faktor(r)
        if not kode or any(kode.lower() == x.lower() for x in out):
            continue
        khusus = bool(r.material_id or r.product_id)
        if khusus or (kedua and kode.lower() == kedua.lower()):
            out[kode] = k
    return base, out


def ke_satuan_dasar(nama, material_id, product_id, qty, satuan):
    """qty dalam `satuan` -> (qty dasar, satuan dasar, entered_qty, entered_uom).

    entered_* None bila yang diisi sudah satuan dasar. ValueError bila
    satuannya bukan milik barang ini.
    """
    base, opsi = pilihan_satuan(material_id, product_id)
    qty = Decimal(str(qty))
    if base is None:
        return qty, satuan, None, None
    if not satuan or str(satuan).strip().lower() == base.lower():
        return qty, base, None, None
    s = str(satuan).strip().lower()
    for kode, f in opsi.items():
        if kode.lower() == s:
            return qty * Decimal(str(f)), base, qty, kode
    raise ValueError(f'{nama}: satuan {satuan} tidak terdaftar di master barang ini '
                     f'(pilihan: {", ".join(opsi)})')
