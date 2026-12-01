"""Baca PO pelanggan (PDF) menjadi data terstruktur untuk dibuat Sales Order draf.

Dua tata letak yang betul-betul masuk ke pabrik ini, masing-masing punya
pembacanya sendiri:
  - Indomaret / Indomarco  -> _parse_indomaret()
  - Octenic (PT Mahakam Beta Farma) -> _parse_octenic()

Pembacaan dengan pola, bukan tebakan: hasilnya sama setiap kali dijalankan dan
bisa diuji dengan dokumen aslinya. Tata letak di luar keduanya tetap bisa
dikoreksi manual di pratinjau.
"""
import re
import shutil
import subprocess
from datetime import datetime

MONTHS = {'JAN': 1, 'FEB': 2, 'MAR': 3, 'APR': 4, 'MAY': 5, 'MEI': 5, 'JUN': 6, 'JUL': 7, 'AUG': 8, 'AGU': 8, 'SEP': 9, 'OCT': 10, 'OKT': 10, 'NOV': 11, 'DEC': 12, 'DES': 12}
NUM = r'[\d,]+(?:\.\d+)?'


def _num(s):
    return float(str(s).replace(',', ''))


def tata_letak_terjaga() -> bool:
    """Apakah mesin ini punya `pdftotext` (poppler-utils).

    Pembaca PO membaca PO seperti orang membacanya: posisi kolom ikut
    menentukan artinya - alamat pengiriman ada di kolom kanan pada baris fisik
    yang sama dengan alamat pabrik sendiri. Hanya `pdftotext -layout` yang
    mempertahankan itu.

    Tanpa poppler, cadangannya (PyPDF2) mengeluarkan teks yang urutannya kacau:
    di PO Octenic nomornya keluar sebagai ": TMF/2611/0001 P/O No" - nilainya
    MENDAHULUI labelnya. Dulu ini gagal diam-diam: barangnya terbaca, nomor PO
    dan alamatnya tidak, dan tidak ada yang tahu kenapa (dilaporkan 2026-12-01,
    VPS memang belum terpasang poppler-utils).
    """
    return shutil.which('pdftotext') is not None


def pdf_to_text(data: bytes) -> str:
    if tata_letak_terjaga():
        try:
            p = subprocess.run(['pdftotext', '-layout', '-', '-'], input=data,
                               capture_output=True, timeout=30)
            if p.returncode == 0 and p.stdout.strip():
                return p.stdout.decode('utf-8', 'ignore')
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        import io
        try:
            from pypdf import PdfReader
        except ImportError:
            from PyPDF2 import PdfReader
        return '\n'.join((pg.extract_text() or '') for pg in PdfReader(io.BytesIO(data)).pages)
    except Exception:
        return ''


def _date(txt, pat=r'TGL\s*:\s*(\d{1,2})-([A-Za-z]{3})-(\d{2,4})'):
    m = re.search(pat, txt)
    if not m:
        return None
    mon = MONTHS.get(m.group(2).upper())
    y = int(m.group(3))
    y = y + 2000 if y < 100 else y
    try:
        return datetime(y, mon, int(m.group(1))).date().isoformat() if mon else None
    except ValueError:
        return None


def _parse_indomaret(text: str) -> dict:
    """PO Indomaret/Indomarco: satu barang = dua baris berpasangan."""
    out = {'po_number': None, 'po_date': None, 'expired_date': None, 'terms_days': None, 'ship_to': None, 'customer_hint': None, 'items': [], 'warnings': []}
    m = re.search(r'NO\.?\s*PO\s*:\s*([A-Z0-9\-/]+)', text)
    out['po_number'] = m.group(1) if m else None
    m = re.search(r'TOP\s*:\s*(\d+)', text)
    out['terms_days'] = int(m.group(1)) if m else None
    out['terms_text'] = f"Net {out['terms_days']}" if out['terms_days'] else None
    out['po_date'] = _date(text)
    out['expired_date'] = _date(text, r'TIDAK\s+BERLAKU\s+LAGI\s+SETELAH\s+TGL\s*:?\s*(\d{1,2})-([A-Za-z]{3})-(\d{2,4})')
    m = re.search(r'KRM\s*KE\s*:\s*(.+?)(?:\s{2,}|\n)', text)
    out['ship_to'] = m.group(1).strip() if m else None
    m = re.search(r'W\.?P\s*:\s*(.+?)(?:\n|$)', text)
    out['customer_hint'] = m.group(1).strip() if m else None
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        head = re.match(r'^\s*(\d{6,12})\s+(.+?)\s+([A-Za-z]{2,5})/(\d+)\s*$', lines[i])
        if head and i + 1 < len(lines):
            d = re.match(rf'^\s*(\d{{6,12}})\s+(\d+)\s+(\d+)\s+({NUM})\s+({NUM})\s+({NUM})\s+({NUM})\s*$', lines[i + 1])
            if d:
                qty, price, disc_amt, ppn, total = int(d.group(2)), _num(d.group(4)), _num(d.group(5)), _num(d.group(6)), _num(d.group(7))
                gross = qty * price
                out['items'].append({
                    'plu': head.group(1), 'name': head.group(2).strip(), 'uom': head.group(3).upper(), 'pack': int(head.group(4)),
                    'quantity': qty, 'free_qty': int(d.group(3)), 'unit_price': price,
                    'discount_amount': disc_amt, 'discount_percent': round(disc_amt / gross * 100, 4) if gross else 0,
                    'ppn_amount': ppn, 'total': total,
                })
                i += 2
                continue
        i += 1
    return out


# ---------------------------------------------------------------------------
# PO Octenic (PT Mahakam Beta Farma)
#
# Satu barang = satu baris:
#   1   011200239-AH FIG QRT OCTENIC BWG 1S GMST   50.000 PACKAG   17/12/26   5.300   265.000.000.00
#
# Angkanya memakai titik sebagai pemisah ribuan, dan kolom Jumlah menambahkan
# ".00" di belakangnya (265.000.000.00 = dua ratus enam puluh lima juta). Dibaca
# dengan pembaca angka khusus, bukan float() biasa yang akan gagal diam-diam.

# Dua bentuk: "P/O No : TMF/2611/0001" (tata letak terjaga) dan
# ": TMF/2611/0001 P/O No" (urutan kacau dari pembaca cadangan).
RE_PO_OCTENIC = re.compile(r'P/O\s*No\s*:\s*([A-Z0-9/\-]+)', re.I)
RE_PO_OCTENIC_TERBALIK = re.compile(r':\s*([A-Z]{2,}[A-Z0-9]*/[0-9/\-]+)\s+P/O\s*No', re.I)
RE_BARIS_OCTENIC = re.compile(
    r'^\s*(\d{1,3})\s+'                 # nomor urut
    r'([A-Z0-9][A-Z0-9\-./]*)\s+'       # kode barang menurut pelanggan
    r'(.+?)\s+'                         # nama barang
    r'([\d.,]+)\s+'                     # qty
    r'([A-Z]{2,12})\s+'                 # satuan
    r'(\d{1,2}/\d{1,2}/\d{2,4})\s+'     # tanggal dibutuhkan
    r'([\d.,]+)\s+'                     # harga satuan
    r'([\d.,]+)\s*$'                    # jumlah
)


def _angka_octenic(teks):
    """Angka bergaya dokumen ini.

    265.000.000.00 -> 265000000.0   (titik ribuan + ".00" di ekor)
    29.150.000,00  -> 29150000.0    (gaya Indonesia biasa)
    50.000         -> 50000.0
    5.300          -> 5300.0
    """
    teks = (teks or '').strip()
    if not teks or teks == '-':
        return 0.0
    if re.fullmatch(r'\d{1,3}(?:\.\d{3})+\.\d{2}', teks):
        return int(teks.replace('.', '')) / 100
    if re.fullmatch(r'\d{1,3}(?:\.\d{3})*,\d{1,2}', teks):
        return float(teks.replace('.', '').replace(',', '.'))
    if re.fullmatch(r'\d{1,3}(?:\.\d{3})+', teks):
        return float(teks.replace('.', ''))
    try:
        return float(teks.replace(',', '.'))
    except ValueError:
        return 0.0


def _tanggal_octenic(teks):
    """17/12/26 -> 2026-12-17."""
    try:
        hari, bulan, tahun = (int(x) for x in teks.split('/'))
    except (ValueError, AttributeError):
        return None
    tahun = tahun + 2000 if tahun < 100 else tahun
    try:
        return datetime(tahun, bulan, hari).date().isoformat()
    except ValueError:
        return None


def _blok_kanan(lines, penanda, berhenti=('CURRENCY', 'NPWP', 'NPPKP')):
    """Ambil kolom kanan di bawah satu penanda.

    pdftotext -layout menaruh kolom kiri dan kanan di baris fisik yang sama,
    jadi "ALAMAT PENGIRIMAN" tidak bisa diambil baris demi baris - yang ikut
    terbawa nanti nama dan alamat PABRIK SENDIRI dari kolom kiri. Di sini
    posisi kolomnya dicatat, lalu tiap baris dipotong dari kolom itu.
    """
    for i, baris in enumerate(lines):
        kolom = baris.find(penanda)
        if kolom < 0:
            continue
        hasil = []
        for lanjutan in lines[i + 1:]:
            potong = lanjutan[kolom:].strip() if len(lanjutan) > kolom else ''
            if any(potong.upper().startswith(b) for b in berhenti):
                break
            if potong:
                hasil.append(potong)
            elif hasil:
                break        # satu baris kosong sesudah isinya = blok selesai
        return hasil
    return []


def _parse_octenic(text: str) -> dict:
    out = {'po_number': None, 'po_date': None, 'expired_date': None, 'terms_days': None,
           'ship_to': None, 'customer_hint': None, 'required_date': None, 'catatan': None,
           'terms_text': None,
           'items': [], 'warnings': [], 'sumber': 'octenic'}

    m = RE_PO_OCTENIC.search(text) or RE_PO_OCTENIC_TERBALIK.search(text)
    out['po_number'] = m.group(1) if m else None

    lines = text.splitlines()
    kirim = _blok_kanan(lines, 'ALAMAT PENGIRIMAN')
    if kirim:
        out['customer_hint'] = kirim[0]
        out['ship_to'] = ', '.join(kirim[1:]) or None
    if not out['customer_hint'] and lines:
        out['customer_hint'] = lines[0].strip() or None

    m = re.search(r'Catatan\s+Khusus[ \t]*:[ \t]*(\S.*?)[ \t]*$', text, re.M)
    out['catatan'] = m.group(1).strip() if m and m.group(1).strip() else None

    # Termin pembayaran. Angkanya hanya diambil kalau memang berbentuk "Net N"
    # atau "N hari" - "DP 30%, 70% 14 hari setelah pengiriman" BUKAN Net 14,
    # dan menebaknya membuat tanggal jatuh tempo salah sejak awal. Kalimatnya
    # tetap dibawa apa adanya supaya tidak hilang dan tidak perlu diketik ulang.
    syarat = re.search(r'Syarat\s+Pembayaran[ \t]*:[ \t]*(\S.*?)[ \t]*$', text, re.M)
    syarat = syarat.group(1).strip() if syarat and syarat.group(1).strip() else None
    out['terms_text'] = syarat or out['catatan']
    m = re.search(r'^\s*(?:Net\s*)?(\d{1,3})\s*hari\s*$', syarat or '', re.I)
    out['terms_days'] = int(m.group(1)) if m else None

    tanggal_minta = []
    for baris in lines:
        b = RE_BARIS_OCTENIC.match(baris)
        if not b:
            continue
        qty = _angka_octenic(b.group(4))
        harga = _angka_octenic(b.group(7))
        jumlah = _angka_octenic(b.group(8))
        if qty <= 0:
            continue
        butuh = _tanggal_octenic(b.group(6))
        if butuh:
            tanggal_minta.append(butuh)
        # Penjaga salah baca angka: kalau qty x harga tidak sama dengan kolom
        # Jumlah, yang salah adalah pembacaan kita - bukan dokumennya.
        if jumlah and abs(qty * harga - jumlah) > max(1.0, jumlah * 0.001):
            out['warnings'].append(
                f'Baris "{b.group(3).strip()}": {qty:,.0f} x {harga:,.0f} tidak sama dengan '
                f'jumlah di PO ({jumlah:,.0f}). Periksa angkanya.')
        out['items'].append({
            'plu': b.group(2).strip(), 'name': b.group(3).strip(),
            'uom': b.group(5).strip().upper(), 'pack': None,
            'quantity': qty, 'free_qty': 0, 'unit_price': harga,
            'discount_amount': 0, 'discount_percent': 0,
            'ppn_amount': 0, 'total': jumlah or round(qty * harga, 2),
            'required_date': butuh,
        })
    out['required_date'] = min(tanggal_minta) if tanggal_minta else None
    return out


def parse_customer_po(text: str) -> dict:
    """Coba tiap tata letak yang dikenali, pakai yang menghasilkan baris barang.

    Urutannya tidak penting selama polanya spesifik: pola Indomaret menuntut
    sepasang baris berangka, pola Octenic menuntut satu baris lengkap dengan
    tanggal - keduanya tidak akan cocok pada dokumen yang bukan miliknya.
    """
    hasil = None
    for pembaca, nama in ((_parse_indomaret, 'indomaret'), (_parse_octenic, 'octenic')):
        coba = pembaca(text)
        coba.setdefault('sumber', nama)
        if coba['items']:
            if not coba['po_number']:
                coba['warnings'].append('Nomor PO tidak terbaca.')
            return coba
        hasil = hasil or coba

    hasil['warnings'].append(
        'Baris barang tidak terbaca otomatis. Isi barang secara manual di pratinjau.')
    if not hasil['po_number']:
        hasil['warnings'].append('Nomor PO tidak terbaca.')
    return hasil
