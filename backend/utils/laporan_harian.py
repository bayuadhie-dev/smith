"""Rules of the daily production report: BOM need per material group, waste, trouble minutes."""
import re

from models import db
from utils.hasil_batch import HasilError, _angka
from utils.karton import SAME_UNIT

KELOMPOK = {'kain': 'Kain', 'ingredient': 'Ingredient', 'packaging': 'Packaging'}
SATUAN_BAWAAN = {'kain': 'KG', 'ingredient': 'KG', 'packaging': 'PCS'}
BAGIAN = ['Produksi', 'Maintenance', 'Gudang', 'PPIC', 'QC', 'R&D', 'Purchasing', 'Utility', 'Lainnya']
MENIT_WAJAR = 12 * 60


def _satuan(u):
    u = (u or '').strip().upper()
    return next((('PCS' if 'PCS' in g else u) for g in SAME_UNIT if u in g), u)


def _kelompok(it):
    """Material group of a BOM line; None for stickers, cartons, tape and other secondary packaging."""
    if not it.material_id:
        return 'kain'
    jenis = it.material.material_type if it.material else ''
    if jenis == 'chemical_materials':
        return 'ingredient'
    return 'packaging' if jenis == 'packaging_materials' else 'kain'


def standar(product_id, bom=None):
    """{group: {satuan, per_pack, bahan}} from the product's BOM; per_pack None = cannot be computed."""
    from models.production import BillOfMaterials
    bom = bom or (BillOfMaterials.query.filter_by(product_id=product_id, is_active=True)
                  .order_by(BillOfMaterials.id.desc()).first())
    out = {k: {'satuan': SATUAN_BAWAAN[k], 'per_pack': None, 'bahan': []} for k in KELOMPOK}
    if not bom:
        return None, out
    isi = {k: [] for k in KELOMPOK}
    for it in bom.items:
        if (it.material_id or it.product_id) and float(it.quantity or 0) > 0:
            isi[_kelompok(it)].append(it)
    # Only the pack itself counts: "PACKAGING ..." or, for products without one, the plastic wrap counted in pieces.
    pcs = [it for it in isi['packaging'] if _satuan(it.uom) == 'PCS']
    nama = lambda it: (it.item_name or '').strip().upper()       # noqa: E731
    isi['packaging'] = ([it for it in pcs if nama(it).startswith('PACKAGING')]
                        or [it for it in pcs if nama(it).startswith('PLASTIK')])
    for k, baris in isi.items():
        out[k]['bahan'] = [it.item_name for it in baris]
        satuan = {_satuan(it.uom) for it in baris}
        jumlah, packs = sum(float(it.quantity) for it in baris), float(bom.batch_packs or 1)
        if k == 'ingredient' and float(bom.premix_batch_size or 0) > 0 and bom.premix_batch_uom:
            satuan, jumlah = {_satuan(bom.premix_batch_uom)}, float(bom.premix_batch_size)   # KG and LTR lines cannot be added up
        if len(satuan) == 1:
            out[k]['satuan'], out[k]['per_pack'] = satuan.pop(), jumlah / packs
    return bom, out


def bahan_tersimpan(masuk, acuan, grade_a):
    """What the report keeps: typed consumption, its unit, and the BOM need for Grade A at this moment."""
    out = {}
    for k, label in KELOMPOK.items():
        konsumsi = _angka((masuk or {}).get(k), f'Konsumsi {label.lower()}', True)
        per = acuan[k]['per_pack']
        out[k] = {'konsumsi': None if konsumsi is None else float(konsumsi), 'satuan': acuan[k]['satuan'],
                  'kebutuhan': None if per is None else round(per * float(grade_a), 4)}
    return out


def waste(b):
    """(quantity, percent) of one group; percent is over the BOM need."""
    if not b or b.get('konsumsi') is None or b.get('kebutuhan') is None:
        return None, None
    lebih = round(b['konsumsi'] - b['kebutuhan'], 4)
    return lebih, (round(lebih / b['kebutuhan'] * 100, 2) if b['kebutuhan'] > 0 else None)


def _jam(v, nama, i):
    m = re.fullmatch(r'([01]\d|2[0-3]):([0-5]\d)', str(v or '').strip()[:5])
    if not m:
        raise HasilError(f'Trouble baris {i}: jam {nama} belum diisi')
    return int(m.group(1)) * 60 + int(m.group(2)), m.group(0)


def baca_trouble(baris):
    out = []
    for i, t in enumerate(baris or [], 1):
        issue = str(t.get('issue') or '').strip()[:300]
        if not (issue or t.get('awal') or t.get('akhir')):
            continue
        a, awal = _jam(t.get('awal'), 'awal', i)
        b, akhir = _jam(t.get('akhir'), 'akhir', i)
        menit = (b - a) % 1440                                   # past midnight on shift 3
        if not menit:
            raise HasilError(f'Trouble baris {i}: jam awal dan akhir sama')
        if menit > MENIT_WAJAR:
            raise HasilError(f'Trouble baris {i}: {awal} sampai {akhir} lebih dari 12 jam. Periksa jamnya.')
        if not issue:
            raise HasilError(f'Trouble baris {i}: issue belum diisi')
        if t.get('bagian') not in BAGIAN:
            raise HasilError(f'Trouble baris {i}: pilih bagian yang bertanggung jawab')
        out.append({'awal': awal, 'akhir': akhir, 'menit': menit, 'issue': issue, 'bagian': t['bagian']})
    return out


def bom_batch(batch):
    from utils.bom_snapshot import bom_for_work_order
    return bom_for_work_order(batch.work_order) if batch and batch.work_order else None


def lengkapi(r):
    """Material groups of a saved report with waste. A report saved before its BOM existed uses the BOM it has now."""
    simpan = r.bahan or {}
    acuan = None
    if any((simpan.get(k) or {}).get('kebutuhan') is None for k in KELOMPOK):
        acuan = standar(r.product_id, bom_batch(r.batch))[1]
    out = {}
    for k in KELOMPOK:
        b = {'konsumsi': None, 'satuan': SATUAN_BAWAAN[k], 'kebutuhan': None, **(simpan.get(k) or {})}
        if b['kebutuhan'] is None and acuan and acuan[k]['per_pack'] is not None and acuan[k]['satuan'] == b['satuan']:
            b['kebutuhan'] = round(acuan[k]['per_pack'] * float(r.grade_a or 0), 4)
        b['waste'], b['persen'] = waste(b)
        out[k] = b
    return out


def batch_dipilih(batch_id, product_id):
    from models.batch_scheduling import ProductionBatch
    if not batch_id:
        return None
    b = db.session.get(ProductionBatch, batch_id)
    if not b or not b.work_order or b.work_order.product_id != product_id:
        raise HasilError('SPK yang dipilih bukan untuk produk ini')
    return b
