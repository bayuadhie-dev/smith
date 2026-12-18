"""Nomor faktur pajak di faktur penjualan & pembelian, dan laporan PPN.

Permintaan Pak Giwa (2026-12-17):
- nomor dan tanggal faktur pajak bisa diisi saat faktur dibuat ATAU belakangan
  (nomor faktur penjualan baru terbit dari Coretax setelah fakturnya jadi);
- laporan PPN Masukan / Keluaran menurut periode tanggal pilihan, berisi nama
  pihak, nomor faktur pajak, nomor transaksi, tarif, subtotal, DPP, PPN, dan
  keterangan; satu faktur dengan dua tarif dipecah jadi dua baris; faktur
  tanpa PPN atau yang belum bernomor tetap tampil dengan keterangannya.

Tanggal pelaporan = tanggal faktur pajak, atau tanggal transaksi kalau nomor
faktur pajaknya belum ada - PPN masuk masa pajak menurut tanggal fakturnya.
Semua angka dalam Rupiah (faktur valas dikali kursnya).
"""
from datetime import date, datetime

from models import db
from models.finance import Invoice

KETERANGAN = {'sales': 'PPN Keluaran', 'purchase': 'PPN Masukan'}


def _tanggal(nilai):
    if not nilai:
        return None
    if isinstance(nilai, date):
        return nilai
    try:
        return datetime.strptime(str(nilai)[:10], '%Y-%m-%d').date()
    except ValueError:
        raise ValueError('Tanggal faktur pajak tidak terbaca')


def terapkan(inv, data, lama=None):
    """Isi nomor & tanggal faktur pajak dari kiriman form. Kalau form tidak
    mengirimnya dan faktur ini pengganti faktur lama (alur Ubah), nilai lama
    ikut terbawa. Melempar ValueError."""
    if 'tax_invoice_number' in data or 'tax_invoice_date' in data:
        nomor = (data.get('tax_invoice_number') or '').strip() or None
        tanggal = _tanggal(data.get('tax_invoice_date'))
    elif lama is not None:
        nomor, tanggal = lama.tax_invoice_number, lama.tax_invoice_date
    else:
        return
    if nomor and len(nomor) > 100:
        raise ValueError('Nomor faktur pajak terlalu panjang')
    if tanggal and tanggal > date.today().replace(year=date.today().year + 1):
        raise ValueError('Tanggal faktur pajak terlalu jauh di depan')
    if nomor:
        ganda = Invoice.query.filter(
            Invoice.tax_invoice_number == nomor, Invoice.invoice_type == inv.invoice_type,
            Invoice.status != 'cancelled', Invoice.id != (inv.id or 0),
            Invoice.id != (lama.id if lama is not None else 0)).first()
        if ganda:
            raise ValueError(f'Nomor faktur pajak {nomor} sudah dipakai di {ganda.invoice_number}')
    inv.tax_invoice_number, inv.tax_invoice_date = nomor, tanggal


def _f(x):
    return float(x or 0)


def _baris_faktur(inv):
    """Satu baris per tarif PPN.

    Faktur PEMBELIAN menyimpan angkanya per baris barang (subtotal dan PPN di
    kepala nol; total baris = qty x harga - diskon + PPN), jadi dijumlahkan
    dari barisnya - totalnya sama dengan saldo akun PPN Masukan (diperiksa di
    produksi 2026-12-17). Faktur PENJUALAN memakai kepala faktur karena di
    sanalah potongan uang muka dan PPN ongkos kirim dihitung; barisnya hanya
    dipakai untuk membagi per tarif.
    """
    kurs = (_f(inv.exchange_rate) or 1.0) if (inv.currency or 'IDR') != 'IDR' else 1.0
    per_tarif = {}
    for it in inv.items:
        tarif = round(_f(it.tax_percent), 2) if _f(it.tax_amount) else 0.0
        g = per_tarif.setdefault(tarif, {'bruto': 0.0, 'dpp': 0.0, 'ppn': 0.0})
        bruto = _f(it.quantity) * _f(it.unit_price)
        g['bruto'] += bruto
        g['dpp'] += bruto - _f(it.discount_amount)
        g['ppn'] += _f(it.tax_amount)

    if inv.invoice_type == 'purchase' and per_tarif and not _f(inv.tax_amount):
        bagian = [(t, {'subtotal': g['bruto'], 'dpp': g['dpp'], 'ppn': g['ppn']})
                  for t, g in sorted(per_tarif.items(), reverse=True)]
    else:
        subtotal, dpp, ppn = _f(inv.subtotal), inv.dpp, _f(inv.tax_amount)   # dpp: sesudah diskon & uang muka
        kena = {t: g for t, g in per_tarif.items() if t and g['ppn']}
        if not ppn:
            porsi = [(0.0, 1.0, 0.0)]
        elif len(kena) <= 1:
            porsi = [(next(iter(kena)) if kena else (round(ppn / dpp * 100, 2) if dpp else 0.0), 1.0, 1.0)]
        else:
            tot_b = sum(g['bruto'] for g in kena.values()) or 1.0
            tot_p = sum(g['ppn'] for g in kena.values()) or 1.0
            porsi = [(t, g['bruto'] / tot_b, g['ppn'] / tot_p) for t, g in sorted(kena.items(), reverse=True)]
        bagian, sisa = [], {'subtotal': subtotal, 'dpp': dpp, 'ppn': ppn}
        for n, (tarif, w_dasar, w_ppn) in enumerate(porsi):
            nilai = {k: (sisa[k] if n == len(porsi) - 1 else v * w)
                     for k, v, w in (('subtotal', subtotal, w_dasar), ('dpp', dpp, w_dasar), ('ppn', ppn, w_ppn))}
            for k in sisa:
                sisa[k] -= nilai[k]
            bagian.append((tarif, nilai))

    pihak = inv.customer if inv.invoice_type == 'sales' else inv.supplier
    hasil = []
    for tarif, nilai in bagian:
        nilai = {k: round(v * kurs, 2) for k, v in nilai.items()}
        nilai['total'] = round(nilai['dpp'] + nilai['ppn'], 2)     # Pak Giwa: total = DPP + PPN
        status = 'Non PPN' if not nilai['ppn'] else ('' if inv.tax_invoice_number else 'Belum ada faktur pajak')
        hasil.append({
            'invoice_id': inv.id, 'jenis': inv.invoice_type, 'keterangan_pajak': KETERANGAN[inv.invoice_type],
            'tanggal': (inv.tax_invoice_date or inv.invoice_date).isoformat(),
            'tanggal_transaksi': inv.invoice_date.isoformat(),
            'nomor_transaksi': inv.invoice_number,
            'nomor_pemasok': inv.supplier_invoice_number if inv.invoice_type == 'purchase' else None,
            'pihak': (pihak.company_name if pihak else '') or '',
            'npwp': (getattr(pihak, 'tax_id', None) or getattr(pihak, 'npwp', None) or '') if pihak else '',
            'nomor_faktur_pajak': inv.tax_invoice_number or '',
            'tanggal_faktur_pajak': inv.tax_invoice_date.isoformat() if inv.tax_invoice_date else None,
            'tarif': tarif, 'mata_uang': inv.currency or 'IDR', **nilai, 'status': status,
        })
    return hasil


def laporan_ppn(dari: date, sampai: date):
    tanggal = db.func.coalesce(Invoice.tax_invoice_date, Invoice.invoice_date)
    faktur = (Invoice.query.filter(Invoice.invoice_type.in_(tuple(KETERANGAN)), Invoice.status != 'cancelled',
                                   tanggal >= dari, tanggal <= sampai)
              .order_by(tanggal, Invoice.invoice_number).all())
    kelompok = []
    for jenis in ('sales', 'purchase'):
        baris = [b for inv in faktur if inv.invoice_type == jenis for b in _baris_faktur(inv)]
        kelompok.append({'keterangan_pajak': KETERANGAN[jenis], 'baris': baris,
                         'jumlah': {k: round(sum(b[k] for b in baris), 2) for k in ('subtotal', 'dpp', 'ppn', 'total')},
                         'belum_bernomor': sum(1 for b in baris if b['status'] == 'Belum ada faktur pajak')})
    keluar, masuk = kelompok[0]['jumlah']['ppn'], kelompok[1]['jumlah']['ppn']
    return {'dari': dari.isoformat(), 'sampai': sampai.isoformat(), 'kelompok': kelompok,
            'ppn_keluaran': keluar, 'ppn_masukan': masuk, 'selisih': round(keluar - masuk, 2)}


def excel_laporan_ppn(data):
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = Workbook()
    ws = wb.active
    ws.title = 'Laporan PPN'
    F = 'Arial'
    tipis = Side(style='thin', color='BFC7CF')
    garis = Border(left=tipis, right=tipis, top=tipis, bottom=tipis)
    ws['A1'] = 'Laporan PPN Masukan dan Keluaran'
    ws['A1'].font = Font(name=F, size=13, bold=True)
    ws['A2'] = f"Periode {data['dari']} s/d {data['sampai']}. Nilai dalam Rupiah. Tanggal = tanggal faktur pajak, atau tanggal transaksi bila belum ada."
    ws['A2'].font = Font(name=F, size=9, color='555555')
    kolom = [('Keterangan Pajak', 16), ('Tanggal', 12), ('Nomor Transaksi', 20), ('Pelanggan / Pemasok', 34), ('NPWP', 22),
             ('Nomor Faktur Pajak', 24), ('Tgl Faktur Pajak', 14), ('Tarif', 8), ('DPP', 17), ('PPN', 16), ('Total', 17), ('Keterangan', 22)]
    r = 4
    for i, (judul, lebar) in enumerate(kolom, 1):
        c = ws.cell(r, i, judul)
        c.font = Font(name=F, bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='1F4E5F')
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        c.border = garis
        ws.column_dimensions[c.column_letter].width = lebar
    ws.freeze_panes = 'A5'
    angka = '#,##0;(#,##0);-'
    for g in data['kelompok']:
        r += 1
        ws.cell(r, 1, g['keterangan_pajak']).font = Font(name=F, bold=True)
        awal = r + 1
        for b in g['baris']:
            r += 1
            isi = [b['keterangan_pajak'], b['tanggal'], b['nomor_transaksi'], b['pihak'], b['npwp'], b['nomor_faktur_pajak'],
                   b['tanggal_faktur_pajak'] or '', b['tarif'] / 100, b['dpp'], b['ppn'], b['total'], b['status']]
            for i, v in enumerate(isi, 1):
                c = ws.cell(r, i, v)
                c.font = Font(name=F, size=10)
                c.border = garis
                if i in (9, 10, 11):
                    c.number_format = angka
                elif i == 8:
                    c.number_format = '0.0%'
        r += 1
        ws.cell(r, 1, f"Jumlah {g['keterangan_pajak']}").font = Font(name=F, bold=True)
        for i in (9, 10, 11):
            huruf = ws.cell(r, i).column_letter
            c = ws.cell(r, i, f'=SUM({huruf}{awal}:{huruf}{r - 1})' if r - 1 >= awal else 0)
            c.font = Font(name=F, bold=True)
            c.number_format = angka
            c.border = garis
        g['_baris_jumlah'] = r
    r += 2
    k, m = (g['_baris_jumlah'] for g in data['kelompok'])
    ws.cell(r, 1, 'PPN Keluaran dikurangi PPN Masukan').font = Font(name=F, bold=True)
    c = ws.cell(r, 10, f'=J{k}-J{m}')
    c.font = Font(name=F, bold=True)
    c.number_format = angka
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
