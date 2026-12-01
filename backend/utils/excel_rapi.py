"""Pembuat berkas Excel yang siap dibaca orang, dipakai bersama oleh ekspor.

Judul bahasa Indonesia, baris judul dibekukan, penyaring kolom menyala, angka
berformat angka (bukan teks) supaya bisa langsung dijumlah di Excel.

Dipakai `routes/master_export.py` dan `routes/purchasing_export.py`.
"""
import io
from datetime import datetime

from flask import send_file

HIJAU = '1F4D3A'


def lembar(wb, judul, kepala, baris, kolom_angka=(), kolom_uang=()):
    """Satu lembar bertabel. `kolom_angka`/`kolom_uang` nomor kolom mulai dari 1."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    ws = wb.create_sheet(judul[:31])
    ws.append(list(kepala))
    for sel in ws[1]:
        sel.font = Font(bold=True, color='FFFFFF', size=10)
        sel.fill = PatternFill('solid', fgColor=HIJAU)
        sel.alignment = Alignment(vertical='center', wrap_text=True)
    ws.row_dimensions[1].height = 28

    for b in baris:
        ws.append(list(b))

    for i in kolom_angka:
        for kolom in ws.iter_cols(min_col=i, max_col=i, min_row=2):
            for sel in kolom:
                sel.number_format = '#,##0.00'
    for i in kolom_uang:
        for kolom in ws.iter_cols(min_col=i, max_col=i, min_row=2):
            for sel in kolom:
                sel.number_format = '#,##0'

    # Lebar kolom mengikuti isi terpanjang, dibatasi supaya tidak ada kolom
    # selebar layar gara-gara satu nama barang yang kepanjangan.
    for i, judul_kolom in enumerate(kepala, start=1):
        panjang = max([len(str(judul_kolom))] + [len(str(b[i - 1])) for b in baris[:500] if b[i - 1] is not None])
        ws.column_dimensions[get_column_letter(i)].width = min(max(panjang + 2, 10), 42)

    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    return ws


def lembar_info(wb, judul_besar, keterangan):
    """Lembar 'Info': isinya apa, dibuat kapan dan oleh siapa, batasannya apa.

    Berkas ekspor sering beredar lepas dari sistemnya; tanpa lembar ini tidak
    ada yang tahu berkas itu posisi tanggal berapa dan apa saja yang disaring.
    `keterangan` berisi pasangan (label, nilai).
    """
    from openpyxl.styles import Font

    ws = wb.create_sheet('Info')
    ws.append([judul_besar])
    ws['A1'].font = Font(bold=True, size=12)
    ws.append([])
    for label, nilai in keterangan:
        ws.append([label, nilai])
    ws.column_dimensions['A'].width = 24
    ws.column_dimensions['B'].width = 80
    return ws


def kirim(wb, nama_berkas):
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                     as_attachment=True, download_name=nama_berkas)


def hari_ini():
    return datetime.now().strftime('%Y%m%d')
