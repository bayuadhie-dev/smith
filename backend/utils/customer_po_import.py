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
import subprocess
from datetime import datetime

MONTHS = {'JAN': 1, 'FEB': 2, 'MAR': 3, 'APR': 4, 'MAY': 5, 'MEI': 5, 'JUN': 6, 'JUL': 7, 'AUG': 8, 'AGU': 8, 'SEP': 9, 'OCT': 10, 'OKT': 10, 'NOV': 11, 'DEC': 12, 'DES': 12}
NUM = r'[\d,]+(?:\.\d+)?'


def _num(s):
    return float(str(s).replace(',', ''))


def pdf_to_text(data: bytes) -> str:
    try:
        p = subprocess.run(['pdftotext', '-layout', '-', '-'], input=data, capture_output=True, timeout=30)
        if p.returncode == 0 and p.stdout.strip():
            return p.stdout.decode('utf-8', 'ignore')
    except (FileNotFoundError, subprocess.TimeoutExpired):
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
# Pembaca cadangan: PO format lain dan PDF hasil pindaian/foto
#
# Pembaca di atas hanya mengenali tata letak Indomaret/Indomarco. PO pelanggan
# lain terbaca sebagai nol baris, dan PDF hasil scan tidak punya teks sama
# sekali - keduanya berakhir diketik ulang manual. Di sini PDF-nya diserahkan
# ke Gemini (kunci yang sama dengan OCR packing list) dan diminta mengembalikan
# bentuk data yang sama persis.
#
# Sengaja CADANGAN, bukan pengganti: untuk tata letak yang sudah dikenali,
# pembacaan dengan pola tetap dipakai - hasilnya pasti sama setiap kali
# dijalankan dan tidak perlu memanggil layanan luar. Hasil AI selalu ditandai
# supaya yang memeriksa di layar tahu angkanya perlu dicocokkan dulu.

PROMPT_PO = """Kamu membaca satu dokumen Purchase Order (PO) dari pelanggan sebuah pabrik nonwoven di Indonesia.

Kembalikan HANYA JSON, tanpa penjelasan, tanpa pagar kode, dengan bentuk persis:
{
  "po_number": string | null,
  "po_date": "YYYY-MM-DD" | null,
  "expired_date": "YYYY-MM-DD" | null,
  "terms_days": number | null,
  "ship_to": string | null,
  "customer_hint": string | null,
  "items": [
    {
      "plu": string | null,
      "name": string,
      "uom": string | null,
      "quantity": number,
      "unit_price": number,
      "discount_amount": number,
      "ppn_amount": number,
      "total": number
    }
  ]
}

Aturan:
- Angka dalam format Indonesia (1.234.567,89) maupun Inggris (1,234,567.89) harus dikembalikan sebagai angka murni, titik sebagai pemisah desimal.
- "terms_days" adalah termin pembayaran dalam hari (TOP, Net 30, dsb). Kalau tertulis "Net 30" kembalikan 30.
- "customer_hint" adalah nama perusahaan pembeli, "ship_to" adalah alamat/tujuan pengiriman.
- "plu" adalah kode barang menurut pelanggan, kalau tidak ada isi null.
- Jangan mengarang. Kalau satu nilai tidak tertulis di dokumen, isi null (untuk angka wajib seperti quantity, lewati barisnya).
- Harga satuan adalah harga sebelum diskon dan sebelum PPN, kecuali dokumen menyatakan sebaliknya.
"""


def _angka_longgar(nilai):
    """Angka dari AI bisa datang sebagai teks berformat. Yang tidak terbaca
    dikembalikan 0, bukan membuat seluruh impor gagal.

    Satu titik dengan tepat tiga angka di belakangnya dibaca sebagai pemisah
    ribuan (12.500 = dua belas ribu lima ratus), bukan desimal. Di dokumen PO
    Indonesia harga memang ditulis begitu, dan salah baca ke arah ini membuat
    harga satuan masuk seribu kali lebih kecil. Ini jalur cadangan: promptnya
    sudah meminta angka murni, jadi biasanya yang datang sudah berupa angka.
    """
    if nilai is None:
        return 0.0
    if isinstance(nilai, (int, float)):
        return float(nilai)
    teks = str(nilai).strip().replace(' ', '')
    if not teks:
        return 0.0
    teks = re.sub(r'[^0-9.,\-]', '', teks)
    if ',' in teks and '.' in teks:
        # Yang muncul paling belakang adalah pemisah desimalnya.
        if teks.rfind(',') > teks.rfind('.'):
            teks = teks.replace('.', '').replace(',', '.')
        else:
            teks = teks.replace(',', '')
    elif ',' in teks:
        teks = teks.replace('.', '').replace(',', '.') if _ribuan(teks, ',') else teks.replace(',', '.')
    elif '.' in teks:
        if _ribuan(teks, '.'):
            teks = teks.replace('.', '')
    try:
        return float(teks or 0)
    except ValueError:
        return 0.0


def _ribuan(teks, pemisah):
    """Benar kalau pemisahnya memisahkan kelompok tiga angka (1.234.567 atau
    12.500) - bukan menandai desimal (12,5 / 1.25 / 0.515).

    Bagian depannya tidak boleh berawalan nol: tidak ada yang menulis ribuan
    sebagai 0.515, jadi yang seperti itu pasti desimal.
    """
    bagian = teks.lstrip('-').split(pemisah)
    if len(bagian) < 2 or not bagian[0].isdigit():
        return False
    if bagian[0].startswith('0'):
        return False
    return all(len(b) == 3 and b.isdigit() for b in bagian[1:])


def _tanggal_longgar(nilai):
    if not nilai:
        return None
    teks = str(nilai).strip()[:10]
    try:
        return datetime.strptime(teks, '%Y-%m-%d').date().isoformat()
    except ValueError:
        return None


def _panggil_gemini(pdf_bytes: bytes, api_key=None) -> str:
    """Kirim PDF-nya apa adanya ke Gemini, kembalikan teks jawabannya.

    Dipisah dari pemetaan di bawahnya supaya bagian yang paling mudah salah -
    membaca angka - bisa diuji tanpa menyentuh jaringan.
    """
    import os

    try:
        from google import genai
        from google.genai import types
    except ImportError:
        raise RuntimeError('Pustaka google-genai belum terpasang')

    api_key = api_key or os.environ.get('GEMINI_API_KEY')
    if not api_key:
        raise RuntimeError('GEMINI_API_KEY tidak ada')

    client = genai.Client(api_key=api_key)
    terakhir = None
    for model in ('gemini-flash-lite-latest', 'gemini-3.1-flash-lite'):
        try:
            jawaban = client.models.generate_content(
                model=model,
                contents=[types.Part.from_bytes(data=pdf_bytes, mime_type='application/pdf'), PROMPT_PO],
            )
            break
        except Exception as e:       # model sibuk/tidak tersedia: coba model berikutnya
            terakhir = e
            jawaban = None
    if jawaban is None:
        raise RuntimeError(f'Pembacaan AI gagal: {terakhir}')
    return jawaban.text or ''


def _dari_jawaban_ai(mentah: str) -> dict:
    """Teks jawaban AI -> bentuk data yang sama persis dengan
    parse_customer_po(), supaya layar pratinjau dan pembuatan SO tidak perlu
    tahu dari mana datanya."""
    import json

    mentah = (mentah or '').strip()
    if mentah.startswith('```'):
        mentah = mentah.split('```')[1]
        if mentah.startswith('json'):
            mentah = mentah[4:]
        mentah = mentah.strip()
    try:
        data = json.loads(mentah)
    except json.JSONDecodeError as e:
        raise RuntimeError(f'Jawaban AI bukan JSON: {e}')

    hasil = {
        'po_number': (data.get('po_number') or None),
        'po_date': _tanggal_longgar(data.get('po_date')),
        'expired_date': _tanggal_longgar(data.get('expired_date')),
        'terms_days': int(_angka_longgar(data.get('terms_days'))) or None,
        'ship_to': (data.get('ship_to') or None),
        'customer_hint': (data.get('customer_hint') or None),
        'items': [],
        'warnings': [],
        'sumber': 'ai',
    }
    for baris in (data.get('items') or []):
        qty = _angka_longgar(baris.get('quantity'))
        if qty <= 0:
            continue
        harga = _angka_longgar(baris.get('unit_price'))
        diskon = _angka_longgar(baris.get('discount_amount'))
        bruto = qty * harga
        hasil['items'].append({
            'plu': (str(baris.get('plu')).strip() if baris.get('plu') else ''),
            'name': (baris.get('name') or '').strip(),
            'uom': (baris.get('uom') or '').strip().upper() or None,
            'pack': None,
            'quantity': qty,
            'free_qty': 0,
            'unit_price': harga,
            'discount_amount': diskon,
            'discount_percent': round(diskon / bruto * 100, 4) if bruto else 0,
            'ppn_amount': _angka_longgar(baris.get('ppn_amount')),
            'total': _angka_longgar(baris.get('total')) or round(bruto - diskon, 2),
        })
    hasil['warnings'].append(
        'Dibaca otomatis oleh AI karena tata letak PO ini belum dikenali. '
        'Cocokkan dulu nomor PO, jumlah, dan harganya dengan dokumen aslinya sebelum disimpan.')
    if not hasil['items']:
        hasil['warnings'].append('Baris barang tidak terbaca. Isi barang secara manual di pratinjau.')
    return hasil


def baca_po_dengan_ai(pdf_bytes: bytes, api_key=None) -> dict:
    """PDF -> bentuk data yang sama dengan parse_customer_po().

    Melempar RuntimeError kalau kuncinya tidak ada atau panggilannya gagal -
    pemanggil yang memutuskan mau mundur ke pesan lama atau tidak.
    """
    return _dari_jawaban_ai(_panggil_gemini(pdf_bytes, api_key))


# ---------------------------------------------------------------------------
# PO Octenic (PT Mahakam Beta Farma)
#
# Satu barang = satu baris:
#   1   011200239-AH FIG QRT OCTENIC BWG 1S GMST   50.000 PACKAG   17/12/26   5.300   265.000.000.00
#
# Angkanya memakai titik sebagai pemisah ribuan, dan kolom Jumlah menambahkan
# ".00" di belakangnya (265.000.000.00 = dua ratus enam puluh lima juta). Dibaca
# dengan pembaca angka khusus, bukan float() biasa yang akan gagal diam-diam.

RE_PO_OCTENIC = re.compile(r'P/O\s*No\s*:\s*([A-Z0-9/\-]+)', re.I)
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
           'items': [], 'warnings': [], 'sumber': 'octenic'}

    m = RE_PO_OCTENIC.search(text)
    out['po_number'] = m.group(1) if m else None

    lines = text.splitlines()
    kirim = _blok_kanan(lines, 'ALAMAT PENGIRIMAN')
    if kirim:
        out['customer_hint'] = kirim[0]
        out['ship_to'] = ', '.join(kirim[1:]) or None
    if not out['customer_hint'] and lines:
        out['customer_hint'] = lines[0].strip() or None

    m = re.search(r'Catatan\s+Khusus\s*:\s*(.+?)\s*$', text, re.M)
    out['catatan'] = m.group(1).strip() if m and m.group(1).strip() else None
    # Termin yang bisa dipastikan angkanya saja. "DP 30%, 70% 14 hari setelah
    # pengiriman" bukan Net 14 - sengaja tidak ditebak, catatannya yang dibawa.
    m = re.search(r'Syarat\s+Pembayaran\s*:\s*(?:Net\s*)?(\d{1,3})\s*hari', text, re.I)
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
