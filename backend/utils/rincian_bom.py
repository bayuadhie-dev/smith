"""A BOM opened down to its raw materials, for reading (no stock, no price).

Planning uses utils.bom_explosion, which nets stock at every level. Here the
question is only what one batch is made of.
"""
from models.production import BillOfMaterials
from utils.bom_explosion import _build_material_code_to_active_bom_map

KEDALAMAN = 10


def rincian(bom, jumlah=None):
    """{'jumlah', 'satuan', 'baris', 'bahan_baku'} for `jumlah` stock units of the BOM's product (default one batch)."""
    kode_ke_produk = _build_material_code_to_active_bom_map()
    jumlah = float(jumlah) if jumlah else float(bom.batch_packs)
    total = {}

    def buka(b, qty, jejak):
        kali, hasil = b.need_for(qty), []
        for it in b.items:
            butuh = float(it.quantity) * kali * (1 + float(it.scrap_percent or 0) / 100)
            barang = it.product or it.material
            produk_id = it.product_id or kode_ke_produk.get(it.material_id)
            anak = BillOfMaterials.query.filter_by(product_id=produk_id, is_active=True).first() if produk_id else None
            berulang = bool(produk_id and produk_id in jejak)
            # The sub-BOM counts the component's stock unit, the line may use another one.
            butuh_stok = butuh * float(it.conversion_factor or 1)
            isi = buka(anak, butuh_stok, jejak | {produk_id}) if anak and not berulang and len(jejak) < KEDALAMAN else []
            hasil.append({'id': it.id, 'kode': it.item_code, 'nama': it.item_name, 'jumlah': round(butuh, 6), 'satuan': it.uom,
                          'bom_number': anak.bom_number if anak else None, 'berulang': berulang, 'isi': isi})
            if not isi:
                satuan = getattr(barang, 'primary_uom', None) or getattr(barang, 'unit_of_measure', None) or it.uom
                if float(it.conversion_factor or 1) == 1:
                    satuan = it.uom
                k = (it.item_code, satuan)
                total.setdefault(k, {'kode': it.item_code, 'nama': it.item_name, 'jumlah': 0.0, 'satuan': satuan})
                total[k]['jumlah'] += butuh_stok
        return hasil

    baris = buka(bom, jumlah, {bom.product_id})
    produk = bom.product
    return {'jumlah': jumlah, 'satuan': produk.primary_uom if produk else bom.batch_uom, 'baris': baris,
            'bahan_baku': [{**v, 'jumlah': round(v['jumlah'], 6)} for v in sorted(total.values(), key=lambda v: v['nama'] or '')]}
