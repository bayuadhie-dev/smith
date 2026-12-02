"""Impor BOM dari berkas Excel pabrik (NEW BOM REV ...xlsx) ke master BOM.

Bentuk berkasnya: baris produk (kode di kolom B, total per karton di G, ukuran
batch di J), disusul baris-baris komponennya (kode di D, qty per karton di G,
satuan di H).

SATU HAL YANG MENENTUKAN SEMUANYA: berkas memberi takaran PER KARTON, sedangkan
produk di master bersatuan PCK/PCS/ROL. Sistem menghitung kebutuhan bahan
sebagai `qty BOM x jumlah produk` - batch_size TIDAK ikut dipakai (lihat
utils/auto_reserve.py `_get_bom_requirements`). Jadi yang disimpan harus
takaran per SATU satuan jual: qty per karton dibagi isi karton.

Isi karton dibaca dari berkasnya sendiri (baris PACKAGING / plastik / label
yang jumlahnya per karton) dan dicocokkan dengan angka @ di nama produk. Kalau
keduanya tidak sepakat, produk itu DILEWATI dan disebutkan - lebih baik satu
BOM tidak terbuat daripada seluruh kebutuhan bahannya meleset sekian puluh kali.

Pakai:
    python scripts/bom/impor_bom.py BERKAS.xlsx            # uji coba
    python scripts/bom/impor_bom.py BERKAS.xlsx --simpan
    python scripts/bom/impor_bom.py BERKAS.xlsx --lembar "18 produk"
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'backend'))


def baca_berkas(berkas, hanya_lembar=None):
    """Excel -> [{'lembar','kode','nama','per_ctn','satuan','per_batch','komponen':[...]}]"""
    import openpyxl

    wb = openpyxl.load_workbook(berkas, data_only=True)
    produk = []
    for nama_lembar in wb.sheetnames:
        if hanya_lembar and nama_lembar != hanya_lembar:
            continue
        ws = wb[nama_lembar]
        sekarang = None
        for row in ws.iter_rows(min_row=4, values_only=True):
            b, c, d, e, f, g, h, i, j = (tuple(row[1:10]) + (None,) * 9)[:9]
            kode_produk = str(b).strip() if b else ''
            kode_bahan = str(d).strip() if d else ''
            if kode_produk:
                sekarang = {'lembar': nama_lembar, 'kode': kode_produk,
                            'nama': (str(c).strip() if c else ''), 'per_ctn': g,
                            'satuan': (str(h).strip() if h else ''), 'per_batch': j,
                            'komponen': []}
                produk.append(sekarang)
            elif kode_bahan and sekarang is not None:
                sekarang['komponen'].append({
                    'kode': kode_bahan, 'nama': (str(e).strip() if e else ''),
                    'per_ctn': g, 'satuan': (str(h).strip() if h else '')})
    return produk


def isi_karton(p):
    """Berapa satuan jual dalam satu karton.

    Dua sumber yang harus sepakat: baris kemasan satuan di BOM (PACKAGING,
    plastik, atau label - yang jumlahnya persis sebanyak isi karton) dan angka
    di nama produk (@39, @12X2, @40X100). Mengembalikan (jumlah, alasan).
    """
    dari_nama = None
    m = re.search(r'@\s*(\d+)\s*[xX]\s*(\d+)', p['nama'])
    if m:
        dari_nama = int(m.group(1)) * int(m.group(2))
    else:
        m = re.search(r'@\s*(\d+)', p['nama'])
        if m:
            dari_nama = int(m.group(1))

    calon = []
    for k in p['komponen']:
        nama = k['nama'].upper()
        if (k['satuan'] or '').upper() != 'PCS':
            continue
        if nama.startswith('PACKAGING') or 'PLASTIK' in nama or 'KERTAS LABEL' in nama or nama.startswith('STC'):
            try:
                n = float(k['per_ctn'])
            except (TypeError, ValueError):
                continue
            if n and n == int(n) and n >= 1:
                calon.append(int(n))

    if dari_nama and dari_nama in calon:
        return dari_nama, f'nama produk (@{dari_nama}) cocok dengan baris kemasan'
    if dari_nama and not calon:
        return dari_nama, f'hanya dari nama produk (@{dari_nama})'
    if not dari_nama and calon and len(set(calon)) == 1:
        return calon[0], 'hanya dari baris kemasan'
    return None, f'tidak sepakat - nama: {dari_nama}, baris kemasan: {sorted(set(calon))}'


def jalankan(berkas, simpan=False, hanya_lembar=None):
    from app import create_app
    from models import db
    from models.product import Material, Product
    from models.production import BillOfMaterials, BOMItem
    from utils.helpers import generate_number

    data = baca_berkas(berkas, hanya_lembar)
    app = create_app()
    with app.app_context():
        dibuat, dilewati = [], []
        for p in data:
            produk = Product.query.filter_by(code=p['kode']).first()
            if not produk:
                dilewati.append((p['kode'], p['nama'], 'produk tidak ada di master'))
                continue
            isi, alasan = isi_karton(p)
            if not isi:
                dilewati.append((p['kode'], p['nama'], f'isi karton {alasan}'))
                continue

            baris, gagal = [], None
            for urut, k in enumerate(p['komponen'], 1):
                bahan = Material.query.filter_by(code=k['kode']).first()
                anak = None if bahan else Product.query.filter_by(code=k['kode']).first()
                if not bahan and not anak:
                    gagal = f"komponen {k['kode']} {k['nama']} tidak ada di master"
                    break
                try:
                    per_ctn = float(k['per_ctn'])
                except (TypeError, ValueError):
                    gagal = f"komponen {k['kode']} jumlahnya tidak terbaca"
                    break
                baris.append({'urut': urut, 'bahan': bahan, 'anak': anak,
                              'qty': per_ctn / isi, 'uom': k['satuan'],
                              'nama': k['nama'], 'per_ctn': per_ctn})
            if gagal:
                dilewati.append((p['kode'], p['nama'], gagal))
                continue

            print(f"\n  {p['kode']} {p['nama']}")
            print(f"    isi karton {isi} ({alasan}) · {len(baris)} komponen · per 1 {produk.primary_uom}")
            for b in baris[:4]:
                print(f"      {b['nama'][:34].ljust(34)} {b['per_ctn']:.6g} /ctn -> {b['qty']:.8g} {b['uom']}")
            if len(baris) > 4:
                print(f"      ... {len(baris) - 4} komponen lagi")

            if simpan:
                for lama in BillOfMaterials.query.filter_by(product_id=produk.id, is_active=True).all():
                    lama.is_active = False      # versi lama disimpan, tidak dihapus
                bom = BillOfMaterials(
                    bom_number=generate_number('BOM', BillOfMaterials, 'bom_number'),
                    product_id=produk.id, bom_level='finished_goods', version='1.0',
                    is_active=True, batch_size=1, batch_uom=produk.primary_uom or 'PCS',
                    pack_per_carton=isi,
                    notes=f"Impor dari {os.path.basename(berkas)} (lembar {p['lembar']}), "
                          f"takaran per karton dibagi isi karton {isi}")
                db.session.add(bom)
                db.session.flush()
                for b in baris:
                    db.session.add(BOMItem(
                        bom_id=bom.id, line_number=b['urut'],
                        material_id=b['bahan'].id if b['bahan'] else None,
                        product_id=b['anak'].id if b['anak'] else None,
                        quantity=b['qty'], uom=b['uom'] or 'PCS', scrap_percent=0))
            dibuat.append(p['kode'])

        print(f"\n  BOM siap dibuat : {len(dibuat)}")
        if dilewati:
            print(f"  DILEWATI        : {len(dilewati)}")
            for kode, nama, sebab in dilewati:
                print(f'    {kode} {nama[:32].ljust(32)} - {sebab}')
        if simpan:
            db.session.commit()
            print('  TERSIMPAN')
        else:
            db.session.rollback()
            print('  (uji coba, tidak disimpan)')


if __name__ == '__main__':
    arg = [a for a in sys.argv[1:] if not a.startswith('--')]
    if not arg:
        print(__doc__)
        sys.exit(1)
    lembar = None
    if '--lembar' in sys.argv:
        lembar = sys.argv[sys.argv.index('--lembar') + 1]
    jalankan(arg[0], simpan='--simpan' in sys.argv, hanya_lembar=lembar)
