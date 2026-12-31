"""
Default print templates (Print Template Designer) - invoice, kwitansi, PO,
surat jalan, SPK, SPK batch.

Each builder returns canvas objects in the same shape the Designer saves
(Fabric JSON, 1 unit = 1mm, fontSize in mm), so the layouts show up in the
Designer, can be edited there, and print through the normal render engine.

ensure_default_template() creates a default when none exists and upgrades an
older *auto-generated* default to the current LAYOUT; a version somebody saved
from the Designer (change_note not starting with 'Auto-generated') is left alone.
"""
from datetime import datetime

from models import db
from models.document_management import DocumentTemplate, TemplateVersion

LAYOUT = 'v2-2026-12k'  # 12k: surat jalan memuat ekspedisi, berat, kubikasi, dan punya bentuk 9,5 x 11 inci (Giwa, 30 Des); 12j: label Subtotal dan PPN di invoice ikut pilihan PPN (Pipit, 30 Des); 12i: surat jalan memakai No. PO dan tanda tangan Inventory, Checker, Ekspedisi, Pembeli (SOP Made to Order, 25 Des); 12h: kolom Karton di invoice dan surat jalan (Pipit, 23 Des); 12g: surat jalan dot matrix tanpa kalimat 'mohon dikirim kembali' (17 Des); 12f: invoice 'Diserahkan oleh' (Pak Giwa, 15 Des); 12e: kolom Harga invoice dilebarkan; 12d: baris Uang Muka di invoice penjualan; 12c: pemindahan di kertas A4 tegak, ruang tanda tangan lebih besar
AUTO_NOTE_PREFIX = 'Auto-generated'
AUTO_NOTE_PREFIXES = ('Auto-generated', 'Migrasi otomatis')  # the font-unit migration only rescales values of auto-generated layouts

TEAL = '#1f4e5a'
GRID = '#8fa3aa'
CELL = '#e8eff1'
STRIPE = '#f5f8f9'
MUTED = '#5b6b72'
PT = 0.3528  # 1pt in mm


def _fs(pt):
    return round(pt * PT, 3)


def L(text, left, top, width, height=5, fs=9.5, bold=False, align='left', color='#000000', bg=None):
    o = {'type': 'Textbox', 'elementType': 'label', 'left': left, 'top': top, 'width': width, 'height': height,
         'scaleX': 1, 'scaleY': 1, 'text': text, 'fontSize': _fs(fs), 'fontWeight': 'bold' if bold else 'normal',
         'fontFamily': 'Arial', 'textAlign': align, 'fill': color}
    if bg:
        o['backgroundColor'] = bg
    return o


def F(path, left, top, width, height=5, fs=9.5, bold=False, align='left', color='#000000', fmt=None):
    o = {'type': 'Textbox', 'elementType': 'field', 'left': left, 'top': top, 'width': width, 'height': height,
         'scaleX': 1, 'scaleY': 1, 'text': path, 'fieldPath': path, 'fontSize': _fs(fs),
         'fontWeight': 'bold' if bold else 'normal', 'fontFamily': 'Arial', 'textAlign': align, 'fill': color}
    if fmt:
        o['format'] = fmt
    return o


def BOX(left, top, width, height, fill=None, stroke=GRID):
    o = {'type': 'Rect', 'elementType': 'box', 'left': left, 'top': top, 'width': width, 'height': height,
         'scaleX': 1, 'scaleY': 1, 'fill': 'transparent', 'stroke': stroke, 'strokeWidth': 1}
    if fill:
        o['cellFill'] = fill
    return o


def LINE(left, top, width, stroke='#111111', stroke_width=1):
    return {'type': 'Line', 'elementType': 'line', 'left': left, 'top': top, 'width': width, 'height': 0,
            'scaleX': 1, 'scaleY': 1, 'stroke': stroke, 'strokeWidth': stroke_width}


def IMG(path, left, top, width, height):
    return {'type': 'Rect', 'elementType': 'image', 'left': left, 'top': top, 'width': width, 'height': height,
            'scaleX': 1, 'scaleY': 1, 'fill': '#f3f4f6', 'stroke': '#9ca3af', 'strokeWidth': 1, 'fieldPath': path}


def QR(path, left, top, size):
    return {'type': 'Rect', 'elementType': 'qrcode', 'left': left, 'top': top, 'width': size, 'height': size,
            'scaleX': 1, 'scaleY': 1, 'fill': '#f3f4f6', 'stroke': '#9ca3af', 'strokeWidth': 1, 'fieldPath': path}


def TABLE(source, left, top, width, columns, min_rows=0, row_h=6.5, height=30, fs=9):
    return {'type': 'Rect', 'elementType': 'repeating_table', 'left': left, 'top': top, 'width': width,
            'height': height, 'scaleX': 1, 'scaleY': 1, 'fill': '#f3f4f6', 'stroke': '#9ca3af', 'strokeWidth': 1,
            'dataSource': source, 'columns': columns, 'showHeader': True,
            'gridColor': GRID, 'headerBg': TEAL, 'headerColor': '#ffffff', 'zebra': STRIPE,
            'minRows': min_rows, 'rowHeight': row_h, 'tableFontSize': _fs(fs), 'flow': True}


def C(path, label, width, align='left', fmt=None, bold=False):
    c = {'fieldPath': path, 'label': label, 'width': width, 'textAlign': align}
    if fmt:
        c['format'] = fmt
    if bold:
        c['bold'] = True
    return c


def flow(objs):
    """Mark objects to follow the flow table's bottom (see template_render_engine)."""
    for o in objs:
        o['flowAfter'] = True
    return objs


# ---- shared blocks -------------------------------------------------------

def header(left, width, title, lines=3):
    """Logo + company block (left), title + doc lines (right), rule below."""
    right_w = 82
    right_x = left + width - right_w
    objs = [
        IMG('company.logo_url', left, 9, 16, 14),
        F('company.name', left + 19, 8.5, 78, 10, fs=12, bold=True),
        F('company.address_contact_line', left + 19, 18.8, 78, 9.5, fs=7, color='#444444'),
        L(title, right_x, 8, right_w, 7, fs=15, bold=True, align='right'),
    ]
    for i, path in enumerate(['hdr_no', 'hdr_date', 'hdr_extra', 'hdr_extra2'][:lines]):
        objs.append(F(path, right_x, 15.5 + i * 4.3, right_w, 4.5, fs=9.5, align='right'))
    objs.append(LINE(left, max(15.5 + lines * 4.3 + 2.5, 28.5), width, stroke_width=2))
    return objs


def meta_grid(left, top, label_w, value_w, rows, row_h):
    objs = []
    for i, (label, path) in enumerate(rows):
        y = top + i * row_h
        objs.append(BOX(left, y, label_w, row_h, fill=CELL))
        objs.append(BOX(left + label_w, y, value_w, row_h))
        objs.append(L(label, left + 1.5, y + (row_h - 4) / 2, label_w - 2, 4, fs=9))
        objs.append(F(path, left + label_w + 1.5, y + (row_h - 4) / 2, value_w - 3, row_h - 1, fs=9))
    return objs


def totals_block(left, top, label_w, value_w, rows, row_h=6.5):
    """rows: (label, path, grand?) - grand rows get the teal fill."""
    objs = []
    for i, (label, path, grand) in enumerate(rows):
        y = top + i * row_h
        fill = TEAL if grand else None
        color = '#ffffff' if grand else '#000000'
        objs.append(BOX(left, y, label_w, row_h, fill=fill))
        objs.append(BOX(left + label_w, y, value_w, row_h, fill=fill))
        objs.append((F(label[1:], left + 1.5, y + 1.2, label_w - 2, 4, fs=9.5, bold=grand, color=color))
                    if label.startswith('@') else
                    L(label, left + 1.5, y + 1.2, label_w - 2, 4, fs=9.5, bold=grand, color=color))
        objs.append(F(path, left + label_w + 1.5, y + 1.2, value_w - 3, 4, fs=9.5, bold=grand, align='right',
                      color=color, fmt='rp'))
    return objs


def words_box(left, top, width, h=9):
    return [
        BOX(left, top, width, h, fill=STRIPE),
        L('Terbilang:', left + 2, top + 2.5, 22, 4, fs=9.5, bold=True),
        F('terbilang', left + 22, top + 2.5, width - 24, h - 3.5, fs=9.5),
    ]


def notes_side(left, top, width, h):
    """Catatan di samping blok TOTAL: font kecil, bisa beberapa kalimat."""
    return [L('Catatan:', left, top, width, 3.5, fs=7.5, bold=True), F('notes', left, top + 3.8, width, h - 3.8, fs=7)]


def notes_line(left, top, width, h=12):
    return [L('Catatan:', left, top, 18, 4, fs=9, bold=True), F('notes', left + 18, top, width - 18, h, fs=9)]


def signatures(left, width, top, labels, caption_paths=None, captions=None, gap=26):
    """labels: list of static texts or ('field', path). 3 or 2 columns."""
    n = len(labels)
    w = width / n
    objs = []
    for i, label in enumerate(labels):
        x = left + i * w
        if isinstance(label, tuple):
            objs.append(F(label[1], x, top, w, 5, fs=9.5, align='center'))
        else:
            objs.append(L(label, x, top, w, 5 + 4.6 * label.count('\n'), fs=9.5, align='center'))
        objs.append(LINE(x + w * 0.15, top + gap, w * 0.7, stroke_width=1))
        cap = (caption_paths or {}).get(i)
        static_cap = (captions or {}).get(i)
        if static_cap:
            objs.append(L(static_cap, x, top + gap + 1.3, w, 4, fs=9.5, bold=True, align='center'))
        elif cap:
            objs.append(F(cap, x, top + gap + 1.3, w, 4, fs=9, bold=True, align='center'))
        else:
            objs.append(L('Nama jelas & tanda tangan', x, top + gap + 1.3, w, 4, fs=8, align='center', color=MUTED))
    return objs


# ---- builders ------------------------------------------------------------

def build_invoice():
    o = header(14, 182, 'INVOICE')
    o += [BOX(14, 33, 90, 26),
          L('DITAGIHKAN KEPADA', 16, 34, 86, 3.5, fs=7.5, color=MUTED),
          F('customer_name', 16, 38.5, 86, 5, fs=11, bold=True),
          F('customer_address', 16, 44.5, 86, 13, fs=9)]
    o += meta_grid(104, 33, 34, 58, [('No. PO Customer', 'po_number'), ('Syarat Pembayaran', 'payment_terms'),
                                     ('Jatuh Tempo', 'due_date')], 8.67)
    o.append(TABLE('line_items', 14, 63, 182, [
        C('no', 'No.', 8, 'center'), C('code', 'Kode', 20), C('item_name', 'Deskripsi', 31),
        C('pack', 'Isi/Krt', 12, 'right', 'num'), C('karton', 'Karton', 14, 'right'),
        C('quantity', 'Qty', 17, 'right', 'num'), C('uom', 'Satuan', 14),
        C('unit_price', 'Harga', 24, 'right', 'num'), C('discount_text', 'Diskon', 16, 'right'),
        C('subtotal', 'Jumlah', 26, 'right', 'num'),
    ], min_rows=0, row_h=6.5, height=30, fs=9))
    o += flow(totals_block(116, 98, 40, 40, [('@subtotal_label', 'gross', False), ('Diskon', 'discount_total', False),
                                             ('Uang Muka', 'down_payment_amount', False),
                                             ('@tax_label', 'tax_amount', False), ('TOTAL', 'total_amount', True),
                                             ('Sudah Dibayar', 'paid_amount', False), ('Sisa Tagihan', 'balance_due', True)]))
    o += flow(words_box(14, 147, 182, 14))
    o += flow(notes_side(14, 98, 98, 45))
    o += flow(signatures(14, 182, 194, ['Diserahkan oleh,', 'Hormat kami,'], {1: 'company.name'}))
    return o, 'A4', 'portrait', None, None


def build_po():
    o = header(14, 182, 'PURCHASE ORDER', lines=3)
    o += [BOX(14, 33, 90, 32),
          L('KEPADA SUPPLIER', 16, 34, 86, 3.5, fs=7.5, color=MUTED),
          F('supplier_name', 16, 38.5, 86, 5, fs=11, bold=True),
          F('supplier_address', 16, 44.5, 86, 10, fs=8.5),
          F('supplier_contact', 16, 55, 86, 4, fs=8.5, color=MUTED),
          F('supplier_tax_id', 16, 59.5, 86, 4, fs=8.5, color=MUTED)]
    o += meta_grid(104, 33, 34, 58, [('Dibutuhkan', 'required_date'), ('Estimasi Kedatangan', 'expected_date'),
                                     ('Syarat Pembayaran', 'payment_terms')], 10.67)
    o += [BOX(14, 66, 34, 9, fill=CELL), BOX(48, 66, 148, 9),
          L('Kirim Ke', 15.5, 68.5, 32, 4, fs=9),
          F('delivery_address', 49.5, 66.8, 145, 8, fs=8)]
    o.append(TABLE('line_items', 14, 77, 182, [
        C('no', 'No.', 9, 'center'), C('code', 'Kode', 24), C('item_name', 'Deskripsi', 54),
        C('quantity', 'Qty', 18, 'right', 'num'), C('uom', 'Satuan', 15),
        C('unit_price_text', 'Harga', 30, 'right'), C('subtotal_text', 'Jumlah', 32, 'right'),
    ], min_rows=0, row_h=6.5, height=30, fs=9))
    o += flow(po_totals(116, 112))
    o += flow(notes_side(14, 112, 98, 26))
    o += flow(words_box(14, 142, 182, 14))
    o += flow([F('tax_note', 14, 158, 182, 8, fs=8.5, color=MUTED)])
    o += flow(signatures(14, 182, 188, ['Dibuat oleh,', 'Disetujui oleh,'],
                         caption_paths={0: 'prepared_by_name', 1: 'approved_by_name'}))
    return o, 'A4', 'portrait', None, None


# Label Indonesia -> Inggris untuk cetakan PO bermata uang asing. Tata letaknya
# SATU sumber (build_po); yang diterjemahkan cuma tulisannya, supaya kalau
# tata letaknya diubah suatu saat, versi asingnya ikut berubah sendiri.
PO_LABEL_EN = {
    'KEPADA SUPPLIER': 'TO SUPPLIER',
    'Dibutuhkan': 'Required Date',
    'Estimasi Kedatangan': 'Est. Arrival',
    'Syarat Pembayaran': 'Payment Terms',
    'Kirim Ke': 'Ship To',
    'No.': 'No.', 'Kode': 'Code', 'Deskripsi': 'Description',
    'Qty': 'Qty', 'Satuan': 'Unit', 'Harga': 'Price', 'Jumlah': 'Amount',
    'Diskon': 'Discount', 'TOTAL': 'TOTAL',
    'Terbilang:': 'Say:', 'Catatan:': 'Notes:',
    'Dibuat oleh,': 'Prepared by,', 'Disetujui oleh,': 'Approved by,',
    'Diterima oleh,': 'Received by,', 'Hormat kami,': 'Yours faithfully,',
}


def build_po_fx():
    """Purchase Order untuk pemasok luar negeri.

    Tata letaknya sama persis dengan PO rupiah - yang berbeda hanya bahasanya.
    Angkanya sendiri sudah bergaya internasional dari pembangun datanya
    (US$ 23,713.92), dan baris terbilangnya bahasa Inggris. Diminta Finance
    2026-12-09: "ini kan ada bikin PO USD tp cetakannya masih IDR".
    """
    objs, kertas, arah, w, h = build_po()
    for o in objs:
        if o.get('elementType') == 'label' and o.get('text') in PO_LABEL_EN:
            o['text'] = PO_LABEL_EN[o['text']]
        if o.get('elementType') == 'repeating_table':
            for c in o.get('columns', []):
                c['label'] = PO_LABEL_EN.get(c.get('label'), c.get('label'))
    return objs, kertas, arah, w, h


def build_sales_order():
    """Cetakan Pesanan Penjualan - konfirmasi pesanan untuk pelanggan.

    Mengikuti tata letak Purchase Order (lihat build_po) supaya dokumen keluar
    dan dokumen masuk terlihat satu keluarga; yang berbeda isinya: pelanggan,
    nomor PO pelanggan, dan tanggal yang diminta.
    """
    o = header(14, 182, 'PESANAN PENJUALAN', lines=3)
    o += [BOX(14, 33, 90, 32),
          L('KEPADA PELANGGAN', 16, 34, 86, 3.5, fs=7.5, color=MUTED),
          F('customer_name', 16, 38.5, 86, 5, fs=11, bold=True),
          F('customer_address', 16, 44.5, 86, 10, fs=8.5),
          F('customer_contact', 16, 55, 86, 4, fs=8.5, color=MUTED),
          F('customer_tax_id', 16, 59.5, 86, 4, fs=8.5, color=MUTED)]
    o += meta_grid(104, 33, 34, 58, [('No. PO Pelanggan', 'customer_po_number'),
                                     ('Tgl Dibutuhkan', 'required_date'),
                                     ('Syarat Pembayaran', 'payment_terms')], 10.67)
    o += [BOX(14, 66, 34, 9, fill=CELL), BOX(48, 66, 148, 9),
          L('Kirim Ke', 15.5, 68.5, 32, 4, fs=9),
          F('delivery_address', 49.5, 66.8, 145, 8, fs=8)]
    # Kolom "No. PO" dan baris yang diurut per PO: MBF/Octenic memecah satu
    # pesanan jadi beberapa PO dan minta qty-nya dirinci ke bawah per PO
    # (Pak Hizkia, 2026-12-02). Nomornya tetap diringkas di kanan atas juga.
    o.append(TABLE('line_items', 14, 77, 182, [
        C('no', 'No.', 8, 'center'), C('po_number', 'No. PO', 24), C('code', 'Kode', 20),
        C('item_name', 'Deskripsi', 41),
        C('quantity', 'Qty', 17, 'right', 'num'), C('uom', 'Satuan', 13),
        C('unit_price_text', 'Harga', 28, 'right'), C('subtotal_text', 'Jumlah', 31, 'right'),
    ], min_rows=0, row_h=6.5, height=30, fs=9))
    o += flow(po_totals(116, 112))
    o += flow(notes_side(14, 112, 98, 26))
    o += flow(words_box(14, 142, 182, 14))
    o += flow([F('tax_note', 14, 158, 182, 8, fs=8.5, color=MUTED)])
    o += flow(signatures(14, 182, 188, ['Hormat kami,', 'Disetujui pelanggan,'],
                         caption_paths={0: 'prepared_by_name'}))
    return o, 'A4', 'portrait', None, None


def build_proforma():
    """Proforma invoice made from a sales order: billing request, not an accounting document."""
    o = header(14, 182, 'PROFORMA INVOICE', lines=2)
    o += [BOX(14, 33, 90, 32),
          L('KEPADA YTH.', 16, 34, 86, 3.5, fs=7.5, color=MUTED),
          F('customer_name', 16, 38.5, 86, 5, fs=11, bold=True),
          F('customer_address', 16, 44.5, 86, 14, fs=8.5),
          F('customer_tax_id', 16, 59.5, 86, 4, fs=8.5, color=MUTED)]
    o += meta_grid(104, 33, 34, 58, [('No. PO', 'customer_po_number'), ('Tanggal Pesanan', 'document_date'),
                                     ('Syarat Pembayaran', 'payment_terms')], 10.67)
    o += [BOX(14, 66, 34, 9, fill=CELL), BOX(48, 66, 148, 9),
          L('Kirim Ke', 15.5, 68.5, 32, 4, fs=9),
          F('delivery_address', 49.5, 66.8, 145, 8, fs=8)]
    o.append(TABLE('line_items', 14, 77, 182, [
        C('no', 'No.', 8, 'center'), C('item_name', 'Nama Barang', 74),
        C('quantity', 'Qty', 20, 'right', 'num'), C('uom', 'Satuan', 15),
        C('unit_price_text', 'Harga', 30, 'right'), C('subtotal_text', 'Jumlah', 35, 'right'),
    ], min_rows=0, row_h=6.5, height=30, fs=9))
    o += flow(po_totals(116, 112))
    o += flow([BOX(116, 138, 40, 6.5, fill=CELL), BOX(156, 138, 40, 6.5, fill=CELL),
               F('billed_label', 117.5, 139.2, 38, 4, fs=9, bold=True),
               F('billed_text', 157.5, 139.2, 37, 4, fs=9.5, bold=True, align='right')])
    o += flow([F('rekening_label', 14, 112, 98, 8, fs=8.5), F('rekening', 14, 121, 98, 20, fs=9.5, bold=True)])
    o += flow(words_box(14, 149, 182, 14))
    o += flow(signatures(105, 91, 172, ['Hormat kami,'], caption_paths={0: 'company.name'}))
    return o, 'A4', 'portrait', None, None


def build_sales_order_produksi():
    """Cetakan Pesanan Penjualan untuk produksi - tanpa satu pun angka rupiah.

    Orang produksi perlu tahu barang apa, berapa, dan kapan dibutuhkan; mereka
    tidak boleh melihat harga jual (keputusan 2026-12-02). Harga tidak sekadar
    disembunyikan di tata letak ini - datanya memang tidak ikut dikirim ke
    dokumennya, jadi mengubah tata letak pun tidak bisa memunculkannya.
    """
    o = header(14, 182, 'PESANAN PENJUALAN - PRODUKSI', lines=3)
    o += [BOX(14, 33, 90, 26),
          L('PELANGGAN', 16, 34, 86, 3.5, fs=7.5, color=MUTED),
          F('customer_name', 16, 38.5, 86, 5, fs=11, bold=True),
          F('customer_address', 16, 44.5, 86, 10, fs=8.5)]
    o += meta_grid(104, 33, 34, 58, [('No. PO Pelanggan', 'customer_po_number'),
                                     ('Tgl Dibutuhkan', 'required_date')], 13)
    o += [BOX(14, 60, 34, 9, fill=CELL), BOX(48, 60, 148, 9),
          L('Kirim Ke', 15.5, 62.5, 32, 4, fs=9),
          F('delivery_address', 49.5, 60.8, 145, 8, fs=8)]
    o.append(TABLE('line_items', 14, 71, 182, [
        C('no', 'No.', 10, 'center'), C('po_number', 'No. PO', 30), C('code', 'Kode', 28),
        C('item_name', 'Deskripsi', 66), C('quantity', 'Qty', 26, 'right', 'num'),
        C('uom', 'Satuan', 22),
    ], min_rows=0, row_h=6.5, height=60, fs=9))
    o += flow(notes_side(14, 136, 182, 26))
    o += flow([L('Dokumen ini tidak memuat harga. Untuk nilai pesanan, lihat cetakan Pesanan '
                 'Penjualan versi Finance.', 14, 166, 182, 5, fs=8, color=MUTED)])
    # Kolom kedua berbunyi "Diterima," saja - kata "produksi" dicabut atas
    # permintaan produksi (2026-12-02), kolomnya tetap ada untuk diteken.
    o += flow(signatures(14, 182, 176, ['Dibuat oleh,', 'Diterima,'],
                         caption_paths={0: 'prepared_by_name'}))
    return o, 'A4', 'portrait', None, None


def build_purchase_invoice():
    o = header(14, 182, 'FAKTUR PEMBELIAN', lines=3)
    o += [BOX(14, 33, 90, 32),
          L('DARI PEMASOK', 16, 34, 86, 3.5, fs=7.5, color=MUTED),
          F('supplier_name', 16, 38.5, 86, 5, fs=11, bold=True),
          F('supplier_address', 16, 44.5, 86, 10, fs=8.5),
          F('supplier_contact', 16, 55, 86, 4, fs=8.5, color=MUTED),
          F('supplier_tax_id', 16, 59.5, 86, 4, fs=8.5, color=MUTED)]
    o += meta_grid(104, 33, 34, 58, [('No. Faktur Pemasok', 'supplier_invoice_number'), ('Tgl Faktur Pemasok', 'supplier_invoice_date'),
                                     ('Jatuh Tempo', 'due_date'), ('No. PO', 'po_number')], 8)
    o.append(TABLE('line_items', 14, 69, 182, [
        C('no', 'No.', 9, 'center'), C('code', 'Kode', 24), C('item_name', 'Deskripsi', 54),
        C('quantity', 'Qty', 18, 'right', 'num'), C('uom', 'Satuan', 15),
        C('unit_price_text', 'Harga', 30, 'right'), C('subtotal_text', 'Jumlah', 32, 'right'),
    ], min_rows=0, row_h=6.5, height=30, fs=9))
    o += flow(po_totals(116, 104))
    o += flow(notes_side(14, 104, 98, 26))
    o += flow(words_box(14, 134, 182, 14))
    o += flow(signatures(14, 182, 160, ['Dibuat oleh,', 'Disetujui oleh,'],
                         caption_paths={0: 'prepared_by_name', 1: 'approved_by_name'}))
    return o, 'A4', 'portrait', None, None


def po_totals(left, top, label_w=40, value_w=40, row_h=6.5):
    objs = []
    rows = [('@subtotal_label', 'subtotal_text', False), ('Diskon', 'discount_text', False),
            ('@tax_label', 'tax_text', False), ('TOTAL', 'total_text', True)]
    for i, (label, path, grand) in enumerate(rows):
        y = top + i * row_h
        fill = TEAL if grand else None
        color = '#ffffff' if grand else '#000000'
        objs.append(BOX(left, y, label_w, row_h, fill=fill))
        objs.append(BOX(left + label_w, y, value_w, row_h, fill=fill))
        if label.startswith('@'):
            objs.append(F(label[1:], left + 1.5, y + 1.2, label_w - 2, 4, fs=9, bold=grand, color=color))
        else:
            objs.append(L(label, left + 1.5, y + 1.2, label_w - 2, 4, fs=9.5, bold=grand, color=color))
        objs.append(F(path, left + label_w + 1.5, y + 1.2, value_w - 3, 4, fs=9.5, bold=grand, align='right', color=color))
    return objs


def build_three_way_match():
    o = header(10, 277, 'PENCOCOKAN 3 ARAH', lines=3)
    o += [BOX(10, 33, 150, 18),
          L('PEMASOK', 12, 34, 100, 3.5, fs=7.5, color=MUTED),
          F('supplier_name', 12, 38.5, 146, 5, fs=11, bold=True),
          F('summary_line', 12, 44.5, 146, 5, fs=8.5, color=MUTED)]
    o += meta_grid(165, 33, 40, 72, [('No. Faktur', 'invoice_number'), ('No. PO', 'po_number'), ('Status', 'overall_text')], 6)
    o.append(TABLE('lines', 10, 55, 277, [
        C('no', 'No.', 8, 'center'), C('item_name', 'Barang', 62), C('uom', 'Sat.', 12),
        C('po_qty', 'PO Qty', 18, 'right', 'num'), C('po_price_text', 'PO Harga', 24, 'right'),
        C('grn_qty', 'GRN Diterima', 22, 'right', 'num'),
        C('inv_qty', 'Faktur Qty', 18, 'right', 'num'), C('inv_price_text', 'Faktur Harga', 24, 'right'), C('inv_total_text', 'Faktur Total', 28, 'right'),
        C('diff_text', 'Selisih', 36, 'left'), C('status_text', 'Status', 25, 'left'),
    ], min_rows=0, row_h=7, height=30, fs=8.5))
    o += flow([BOX(177, 92, 55, 7, fill=CELL), BOX(232, 92, 55, 7), L('Total harga PO x qty faktur', 178.5, 93.5, 52, 4, fs=8.5),
               F('po_total_text', 233.5, 93.5, 52, 4, fs=9, align='right'),
               BOX(177, 99, 55, 7, fill=CELL), BOX(232, 99, 55, 7), L('Total Faktur (tanpa PPN)', 178.5, 100.5, 52, 4, fs=9),
               F('invoice_subtotal_text', 233.5, 100.5, 52, 4, fs=9, align='right'),
               BOX(177, 106, 55, 7, fill=TEAL), BOX(232, 106, 55, 7, fill=TEAL), L('Selisih nilai', 178.5, 107.5, 52, 4, fs=9.5, bold=True, color='#ffffff'),
               F('value_diff_text', 233.5, 107.5, 52, 4, fs=9.5, bold=True, align='right', color='#ffffff')])
    o += flow(notes_side(10, 92, 160, 22))
    o += flow(signatures(10, 277, 122, ['Dibuat oleh,', 'Diperiksa oleh,', 'Disetujui oleh,'],
                         caption_paths={0: 'prepared_by_name', 1: 'checked_by_name', 2: 'approved_by_name'}))
    return o, 'A4', 'landscape', None, None


def build_grn():
    o = header(14, 182, 'PENERIMAAN BARANG', lines=3)
    o += [BOX(14, 33, 90, 26),
          L('PEMASOK', 16, 34, 86, 3.5, fs=7.5, color=MUTED),
          F('supplier_name', 16, 38.5, 86, 5, fs=11, bold=True),
          F('summary_line', 16, 45, 86, 9, fs=8.5, color=MUTED)]
    o += meta_grid(104, 33, 34, 58, [('No. PO', 'po_number'), ('No. Surat Jalan', 'delivery_note'), ('No. Faktur Pemasok', 'supplier_invoice_number'),
                                     ('Kendaraan / Sopir', 'vehicle_driver')], 6.5)
    o.append(TABLE('lines', 14, 63, 182, [
        C('no', 'No.', 9, 'center'), C('item_name', 'Barang', 70), C('uom', 'Sat.', 16),
        C('qty', 'Diterima', 26, 'right', 'num'), C('batch_text', 'No. Batch', 61),
    ], min_rows=0, row_h=6.5, height=30, fs=9))
    o += flow([BOX(116, 98, 40, 7, fill=CELL), BOX(156, 98, 40, 7),
               L('TOTAL DITERIMA', 117.5, 99.5, 36, 4, fs=9, bold=True),
               F('total_qty_text', 157.5, 99.5, 37, 4, fs=9, bold=True, align='right')])
    o += flow(notes_line(14, 109, 182))
    o += flow(signatures(14, 182, 130, ['Diterima oleh,', 'Diperiksa oleh,'], captions={0: ' ', 1: ' '}))
    return o, 'A4', 'portrait', None, None


def build_purchase_requisition():
    """Meniru formulir kertas FRM-PRC-01 (A5 landscape): kotak kop, baris revisi, blok Bagian/BPP No, tabel, tanda tangan."""
    INK = '#111111'
    o = [BOX(10, 8, 85, 16, stroke=INK), BOX(95, 8, 65, 16, stroke=INK), BOX(160, 8, 40, 16, stroke=INK),
         IMG('company.logo_url', 12, 9.5, 14, 13),
         F('company.name', 28, 11, 66, 11, fs=11, bold=True),
         L('BON PERMINTAAN PEMBELIAN', 96, 13, 63, 6, fs=11, bold=True, align='center'),
         L('FRM-PRC-01', 161, 14, 38, 5, fs=8, bold=True),
         BOX(10, 24, 190, 9, stroke=INK),
         L('Revision No.: 0', 12, 24.8, 120, 4, fs=8, bold=True),
         L('Create Date : 30 Oktober 2026', 12, 28.6, 120, 4, fs=8),
         BOX(10, 33, 190, 19, stroke=INK),
         L('BAGIAN', 12, 34, 22, 4, fs=8), L(':', 34, 34, 3, 4, fs=8), F('bagian', 37, 34, 80, 4, fs=8.5, bold=True),
         L('BPP NO', 12, 38.5, 22, 4, fs=8), L(':', 34, 38.5, 3, 4, fs=8), F('bpp_no', 37, 38.5, 80, 4, fs=8.5, bold=True),
         L('TANGGAL', 125, 34, 22, 4, fs=8), L(':', 147, 34, 3, 4, fs=8), F('tanggal_text', 150, 34, 48, 4, fs=8.5, bold=True),
         L('KEPADA', 125, 38.5, 22, 4, fs=8), L(':', 147, 38.5, 3, 4, fs=8), F('kepada', 150, 38.5, 48, 4, fs=8.5, bold=True),
         L('Harap diberikan / dibelikan barang - barang tersebut dibawah ini :', 12, 46.5, 180, 4, fs=7.5)]
    t = TABLE('lines', 10, 52, 190, [
        C('no', 'NO.', 14, 'center'), C('item_name', 'JENIS BARANG', 90), C('qty_text', 'KUANTUM', 30, 'center'),
        C('notes', 'KETERANGAN', 56),
    ], min_rows=11, row_h=5.6, height=30, fs=8.5)
    t.update({'headerBg': '#e5e7eb', 'headerColor': '#000000', 'gridColor': INK, 'zebra': '#ffffff'})
    o.append(t)
    o += flow(signatures(10, 190, 90, ['Pemohon,', 'Mengetahui,', 'Menyetujui,'], caption_paths={0: 'requester_name', 1: 'mengetahui_name', 2: 'menyetujui_name'}, gap=14))
    return o, 'A5', 'landscape', 210, 148


def build_reimbursement():
    """Bukti Reimbursement (A5 landscape): data karyawan, rincian pengeluaran, total + terbilang, rekening, empat tanda tangan."""
    o = header(10, 190, 'BUKTI REIMBURSEMENT', lines=2)
    o += [BOX(10, 30, 95, 22),
          L('KARYAWAN', 12, 31, 91, 3.5, fs=7.5, color=MUTED),
          F('employee_name', 12, 35.5, 91, 5, fs=11, bold=True),
          F('bank_line', 12, 42, 91, 9, fs=8.5, color=MUTED)]
    o += meta_grid(107, 30, 30, 63, [('Periode', 'period_text'), ('Dibayar dari', 'paid_from'), ('Tgl Bayar', 'paid_date_text'), ('No. Referensi', 'payment_reference')], 5.5)
    o.append(TABLE('lines', 10, 55, 190, [
        C('no', 'No.', 9, 'center'), C('tanggal', 'Tanggal', 24), C('kategori', 'Kategori', 36),
        C('uraian', 'Uraian', 78), C('jumlah', 'Jumlah', 43, 'right', 'rp'),
    ], min_rows=0, row_h=6, height=30, fs=8.5))
    o += flow([BOX(110, 90, 40, 7, fill=CELL), BOX(150, 90, 50, 7, fill=CELL),
               L('TOTAL', 111.5, 91.5, 36, 4, fs=9.5, bold=True),
               F('total_amount', 151.5, 91.5, 47, 4, fs=9.5, bold=True, align='right', fmt='rp')])
    o += flow(words_box(10, 99, 190, 8))
    o += flow(signatures(10, 190, 112, ['Penerima,', 'Mengetahui,', 'Menyetujui,', 'Dibayar oleh,'],
                         caption_paths={0: 'employee_name', 1: 'mengetahui_name', 2: 'menyetujui_name', 3: 'payer_name'}, gap=12))
    return o, 'A5', 'landscape', 210, 148


def build_surat_jalan():
    o = header(14, 182, 'SURAT JALAN')
    o += [BOX(14, 33, 90, 26),
          L('KEPADA', 16, 34, 86, 3.5, fs=7.5, color=MUTED),
          F('customer_name', 16, 38.5, 86, 5, fs=11, bold=True),
          F('customer_address', 16, 44.5, 86, 9, fs=9),
          F('customer_phone', 16, 54, 86, 4, fs=9)]
    o += meta_grid(104, 33, 34, 58, [('No. PO', 'po_number'), ('Ekspedisi', 'expedition'), ('Sopir', 'driver_name'),
                                     ('No. Kendaraan', 'vehicle_number')], 6.5)
    o.append(TABLE('items', 14, 63, 182, [
        C('no', 'No.', 9, 'center'), C('code', 'Kode', 22), C('product_name', 'Nama Produk', 43),
        C('pack', 'Isi/Krt', 12, 'right', 'num'), C('karton', 'Karton', 15, 'right'),
        C('quantity', 'Qty', 16, 'right', 'num'), C('uom', 'Satuan', 15),
        C('batch_text', 'Batch', 28), C('description', 'Keterangan', 22),
    ], min_rows=0, row_h=6.5, height=30, fs=9))
    o += flow([BOX(14, 98, 40, 7, fill=CELL), BOX(54, 98, 50, 7),
               L('TOTAL KARTON', 15.5, 99.5, 36, 4, fs=9.5, bold=True),
               F('total_karton', 55.5, 99.5, 47, 4, fs=9.5, bold=True, align='right'),
               BOX(116, 98, 40, 7, fill=CELL), BOX(156, 98, 40, 7),
               L('TOTAL QTY', 117.5, 99.5, 36, 4, fs=9.5, bold=True),
               F('total_text', 157.5, 99.5, 37, 4, fs=9.5, bold=True, align='right'),
               BOX(14, 105, 40, 7, fill=CELL), BOX(54, 105, 50, 7),
               L('TOTAL BERAT', 15.5, 106.5, 36, 4, fs=9.5, bold=True),
               F('total_berat', 55.5, 106.5, 47, 4, fs=9.5, bold=True, align='right'),
               BOX(116, 105, 40, 7, fill=CELL), BOX(156, 105, 40, 7),
               L('TOTAL KUBIKASI', 117.5, 106.5, 36, 4, fs=9.5, bold=True),
               F('total_kubikasi', 157.5, 106.5, 37, 4, fs=9.5, bold=True, align='right')])
    o += flow(notes_line(14, 116, 182))
    o += flow([L('Barang diterima dalam keadaan baik dan jumlah sesuai.', 14, 129, 182, 4, fs=8, color=MUTED)])
    o += flow(signatures(14, 182, 137, ['Dibuat oleh,', 'Diperiksa oleh,', 'Dibawa oleh,', 'Diterima oleh,'],
                         captions={0: 'Inventory', 1: 'Checker', 2: 'Ekspedisi', 3: 'Pembeli'}))
    return o, 'A4', 'portrait', None, None


def build_surat_jalan_95x11():
    """The same delivery note on three-ply continuous paper, 9.5 x 11 inch: black only, for a dot matrix printer."""
    INK = '#000000'
    X, W = 15, 211   # the tractor strips take 12.7 mm on each side
    o = [F('company.name', X, 8, 125, 6, fs=12, bold=True, color=INK),
         F('company.address_contact_line', X, 14.5, 125, 9, fs=8, color=INK),
         L('SURAT JALAN', X + 130, 7, W - 130, 7, fs=15, bold=True, align='right', color=INK),
         F('hdr_no', X + 130, 14.5, W - 130, 5, fs=10, bold=True, align='right', color=INK),
         F('hdr_date', X + 130, 19, W - 130, 5, fs=9, align='right', color=INK),
         LINE(X, 25, W, stroke=INK, stroke_width=2),
         L('Kepada', X, 27.5, 20, 4, fs=8.5, color=INK),
         F('customer_name', X, 31.5, 115, 5, fs=11, bold=True, color=INK),
         F('customer_address', X, 37, 115, 13, fs=9, color=INK),
         F('customer_phone', X, 50, 115, 4, fs=9, color=INK)]
    for i, (label, path) in enumerate([('No. PO', 'po_number'), ('Ekspedisi', 'expedition'), ('Sopir', 'driver_name'),
                                       ('No. Kendaraan', 'vehicle_number')]):
        y = 27.5 + i * 6.5
        o += [L(label, X + 122, y, 28, 5, fs=9, color=INK), L(':', X + 150, y, 3, 5, fs=9, color=INK),
              F(path, X + 153, y, W - 153, 6, fs=9, bold=True, color=INK)]
    t = TABLE('items', X, 56, W, [
        C('no', 'No.', 9, 'center'), C('code', 'Kode', 26), C('product_name', 'Nama Barang', 56),
        C('pack', 'Isi/Krt', 14, 'right', 'num'), C('karton', 'Karton', 18, 'right'), C('quantity', 'Qty', 20, 'right', 'num'),
        C('uom', 'Satuan', 15), C('batch_text', 'Batch', 33), C('description', 'Keterangan', 20)],
        min_rows=0, row_h=6, height=30, fs=9)
    t.update({'headerBg': None, 'headerColor': INK, 'gridColor': INK, 'zebra': None})
    o.append(t)
    for i, (label, path) in enumerate([('Total karton', 'total_karton'), ('Total qty', 'total_text'),
                                       ('Total berat', 'total_berat'), ('Total kubikasi', 'total_kubikasi')]):
        x, y = X + (i % 2) * 110, 89 + (i // 2) * 5.5
        o += flow([L(label, x, y, 28, 5, fs=9.5, color=INK), L(':', x + 28, y, 3, 5, fs=9.5, color=INK),
                   F(path, x + 31, y, 74, 5, fs=9.5, bold=True, color=INK)])
    o += flow([L('Catatan:', X, 101, 18, 4, fs=8.5, color=INK), F('notes', X + 18, 101, W - 18, 9, fs=8.5, color=INK),
               L('Barang diterima dalam keadaan baik dan jumlah sesuai.', X, 111, W, 4, fs=8.5, color=INK)])
    for i, (label, siapa) in enumerate([('Dibuat oleh,', 'Inventory'), ('Diperiksa oleh,', 'Checker'),
                                        ('Dibawa oleh,', 'Ekspedisi'), ('Diterima oleh,', 'Pembeli')]):
        x = X + i * W / 4
        o += flow([L(label, x, 118, W / 4, 4, fs=9, align='center', color=INK),
                   L('(________________)', x, 137, W / 4, 4, fs=9, align='center', color=INK),
                   L(siapa, x, 141.5, W / 4, 4, fs=8.5, align='center', color=INK)])
    return o, 'Custom', 'portrait', 241.3, 279.4


def build_packing_list():
    """Packing list that travels with the delivery note: one row per batch, no prices."""
    o = header(14, 182, 'PACKING LIST')
    o += [BOX(14, 33, 90, 26),
          L('KEPADA', 16, 34, 86, 3.5, fs=7.5, color=MUTED),
          F('customer_name', 16, 38.5, 86, 5, fs=11, bold=True),
          F('customer_address', 16, 44.5, 86, 14, fs=9)]
    o += meta_grid(104, 33, 34, 58, [('No. PO', 'po_number'), ('Ekspedisi', 'expedition'),
                                     ('No. Kendaraan', 'vehicle')], 8.67)
    o.append(TABLE('batches', 14, 63, 182, [
        C('no', 'No.', 9, 'center'), C('code', 'Kode', 24), C('product_name', 'Nama Barang', 59),
        C('batch', 'Batch', 34), C('pack', 'Isi/Krt', 13, 'right', 'num'), C('karton', 'Karton', 16, 'right'),
        C('quantity', 'Qty', 14, 'right', 'num'), C('uom', 'Satuan', 13),
    ], min_rows=0, row_h=6.5, height=30, fs=9))
    o += flow([BOX(14, 98, 40, 7, fill=CELL), BOX(54, 98, 50, 7),
               L('TOTAL KARTON', 15.5, 99.5, 36, 4, fs=9.5, bold=True),
               F('total_karton', 55.5, 99.5, 47, 4, fs=9.5, bold=True, align='right'),
               BOX(116, 98, 32, 7, fill=CELL), BOX(148, 98, 48, 7),
               L('TOTAL QTY', 117.5, 99.5, 29, 4, fs=9.5, bold=True),
               F('total_text', 149.5, 99.5, 45, 4, fs=9.5, bold=True, align='right')])
    o += flow(notes_line(14, 109, 182))
    o += flow(signatures(14, 182, 124, ['Dibuat oleh,', 'Diperiksa oleh,', 'Diterima oleh,'],
                         captions={0: 'Inventory', 1: 'Checker', 2: 'Pembeli'}))
    return o, 'A4', 'portrait', None, None


def build_izin_keluar():
    """Surat Ijin Keluar Barang: made by Inventory, checked by Security at the gate. No prices."""
    o = header(14, 182, 'SURAT IJIN KELUAR BARANG')
    o += [BOX(14, 33, 90, 27),
          L('TUJUAN', 16, 34, 86, 3.5, fs=7.5, color=MUTED),
          F('customer_name', 16, 38.5, 86, 5, fs=11, bold=True),
          F('customer_address', 16, 44.5, 86, 14, fs=9)]
    o += meta_grid(104, 33, 34, 58, [('No. PO', 'po_number'), ('Ekspedisi', 'expedition'),
                                     ('Sopir', 'driver_name'), ('No. Kendaraan', 'vehicle')], 6.75)
    o.append(TABLE('items', 14, 64, 182, [
        C('no', 'No.', 9, 'center'), C('code', 'Kode', 24), C('product_name', 'Nama Barang', 53),
        C('batch_text', 'Batch', 30), C('karton', 'Karton', 16, 'right'),
        C('quantity', 'Qty', 18, 'right', 'num'), C('uom', 'Satuan', 15), C('cek', 'Cek', 17, 'center'),
    ], min_rows=0, row_h=6.5, height=30, fs=9))
    o += flow([BOX(14, 99, 40, 7, fill=CELL), BOX(54, 99, 50, 7),
               L('TOTAL KARTON', 15.5, 100.5, 36, 4, fs=9.5, bold=True),
               F('total_karton', 55.5, 100.5, 47, 4, fs=9.5, bold=True, align='right'),
               BOX(116, 99, 32, 7, fill=CELL), BOX(148, 99, 48, 7),
               L('TOTAL QTY', 117.5, 100.5, 29, 4, fs=9.5, bold=True),
               F('total_text', 149.5, 100.5, 45, 4, fs=9.5, bold=True, align='right')])
    o += flow(notes_line(14, 110, 182))
    # Filled in by hand at the gate.
    o += flow([BOX(14, 124, 182, 24),
               L('PEMERIKSAAN DI GERBANG (diisi Security)', 16, 125.5, 178, 4, fs=8, bold=True, color=MUTED),
               L('Jam keluar: ........................', 16, 131.5, 58, 4, fs=9),
               L('No. polisi: ........................', 76, 131.5, 58, 4, fs=9),
               L('No. segel: ........................', 136, 131.5, 58, 4, fs=9),
               BOX(16, 139, 4, 4), L('Surat Jalan', 22, 139, 30, 4, fs=9),
               BOX(54, 139, 4, 4), L('Packing List', 60, 139, 30, 4, fs=9),
               BOX(92, 139, 4, 4), L('Muatan sesuai', 98, 139, 34, 4, fs=9),
               BOX(136, 139, 4, 4), L('Tidak sesuai, ditahan', 142, 139, 50, 4, fs=9)])
    o += flow(signatures(14, 182, 154, ['Dibuat oleh,', 'Diperiksa oleh,', 'Dibawa oleh,', 'Diizinkan keluar,'],
                         captions={0: 'Inventory', 1: 'Checker', 2: 'Ekspedisi', 3: 'Security'}))
    return o, 'A4', 'portrait', None, None


def _spk_product_box(width_box=66):
    return [BOX(14, 33, width_box, 28),
            L('PRODUK YANG DIKERJAKAN', 16, 34, width_box - 4, 3.5, fs=7.5, color=MUTED),
            F('product_name', 16, 38.5, width_box - 4, 5, fs=11, bold=True),
            F('product_code_line', 16, 44.5, width_box - 4, 4, fs=9),
            F('quantity', 16, 50, 26, 7, fs=14, bold=True, fmt='num'),
            F('uom', 16 + 27, 52, 20, 5, fs=11)]


def build_spk():
    o = header(14, 182, 'SURAT PERINTAH KERJA')
    o += _spk_product_box(66)
    o += meta_grid(80, 33, 34, 82, [('Mesin', 'machine'), ('Mulai', 'start_date'), ('Target Selesai', 'due_date'),
                                    ('Prioritas', 'priority_label')], 7)
    o += [BOX(14, 66, 182, 7, fill=TEAL),
          L('Instruksi / Catatan Produksi', 16, 67.5, 170, 4, fs=9, bold=True, color='#ffffff'),
          BOX(14, 73, 182, 80),
          F('notes', 16, 74, 178, 14, fs=9.5)]
    for i in range(1, 10):
        o.append(LINE(14, 73 + i * 8, 182, stroke=GRID, stroke_width=1))
    o += signatures(14, 182, 234, ['Dibuat oleh,', 'Disetujui oleh,'], captions={0: 'PPIC', 1: 'Manager Produksi'})
    return o, 'A4', 'portrait', None, None


def build_spk_batch():
    o = header(14, 182, 'SPK PER BATCH')
    o += [BOX(14, 33, 62, 28),
          L('PRODUK YANG DIKERJAKAN', 16, 34, 58, 3.5, fs=7.5, color=MUTED),
          F('product_name', 16, 38.5, 58, 5, fs=11, bold=True),
          F('product_code_line', 16, 44, 58, 4, fs=9),
          F('wo_line', 16, 48, 58, 4, fs=9),
          F('quantity', 16, 53, 24, 7, fs=14, bold=True, fmt='num'),
          F('uom', 41, 55, 20, 5, fs=11)]
    o += meta_grid(76, 33, 32, 58, [('Mesin', 'machine'), ('Tanggal Jadwal', 'scheduled_date'), ('Shift', 'shift_number'),
                                    ('Urutan di Shift', 'sequence_in_shift')], 7)
    o += [BOX(166, 33, 30, 28), QR('batch_number', 170, 35, 22)]
    o.append(L('Rincian Kebutuhan Material (BOM Berlapis)', 14, 65, 182, 5, fs=9.5, bold=True))
    o.append(TABLE('bom_items', 14, 71, 182, [
        C('no', 'No.', 10, 'center'), C('name', 'Nama Bahan / Sub-Rakitan', 96), C('quantity', 'Kebutuhan', 30, 'right', 'num'),
        C('uom', 'Satuan', 22), C('realisasi', 'Realisasi', 24),
    ], min_rows=0, row_h=6.5, height=30, fs=9))
    o += flow(signatures(14, 182, 108, ['Dibuat oleh,', 'Disetujui oleh,'], captions={0: 'PPIC', 1: 'Manager Produksi'}))
    return o, 'A4', 'portrait', None, None


def build_kwitansi():
    o = header(10, 190, 'BUKTI', lines=2)
    # title is dynamic (penerimaan / pembayaran): replace the static label with a field
    o = [x for x in o if not (x.get('elementType') == 'label' and x.get('text') == 'BUKTI')]
    o.insert(4, F('title', 118, 7, 82, 7, fs=15, bold=True, align='right'))
    o += [BOX(10, 30, 95, 24),
          F('party_label', 12, 31, 91, 4, fs=7.5, color=MUTED),
          F('party_name', 12, 35.5, 91, 17, fs=10, bold=True)]
    o += meta_grid(107, 30, 30, 63, [('Metode', 'payment_method'), ('Kas/Bank', 'bank_account'), ('No. Referensi', 'reference_number')], 8)
    o += words_box(10, 56, 190)
    o.append(TABLE('detail_rows', 10, 67, 190, [
        C('no', 'No.', 10, 'center'), C('uraian', 'Uraian', 72), C('keterangan', 'Keterangan', 58),
        C('nilai', 'Nilai', 50, 'right', 'rp'),
    ], min_rows=0, row_h=6.5, height=30, fs=9))
    o += flow([BOX(110, 98, 40, 7, fill=CELL), BOX(150, 98, 50, 7, fill=CELL),
               L('TOTAL', 111.5, 99.5, 36, 4, fs=9.5, bold=True),
               F('amount', 151.5, 99.5, 47, 4, fs=9.5, bold=True, align='right', fmt='rp')])
    o += flow(notes_side(10, 98, 96, 15))
    o += flow(signatures(10, 190, 115, [('field', 'sign_1'), ('field', 'sign_2'), ('field', 'sign_3')], gap=14))
    return o, 'A5', 'landscape', 210, 148


def build_material_issue():
    """Meniru bon kertas FRM-PIC-06 (A4 landscape): blok INVENTORY STOCK DATA
    ikut tercetak, karena di kertasnya kolom itu yang dipakai gudang
    mencocokkan sisa - bukan hiasan."""
    INK = '#111111'
    o = [BOX(10, 8, 90, 16, stroke=INK), BOX(100, 8, 110, 16, stroke=INK),
         IMG('company.logo_url', 12, 9.5, 14, 13),
         F('company.name', 28, 11, 70, 11, fs=11, bold=True),
         L('PERMINTAAN BARANG', 101, 11, 108, 6, fs=12, bold=True, align='center'),
         L('FRM-PIC-06', 101, 18, 108, 4, fs=8, bold=True, align='center'),
         BOX(10, 24, 200, 19, stroke=INK),
         L('NOMOR', 12, 25, 24, 4, fs=8), L(':', 36, 25, 3, 4, fs=8),
         F('document_number', 39, 25, 70, 4, fs=8.5, bold=True),
         L('TANGGAL', 12, 29.5, 24, 4, fs=8), L(':', 36, 29.5, 3, 4, fs=8),
         F('tanggal_text', 39, 29.5, 70, 4, fs=8.5, bold=True),
         L('DIMINTA OLEH', 12, 34, 24, 4, fs=8), L(':', 36, 34, 3, 4, fs=8),
         F('requester_name', 39, 34, 70, 4, fs=8.5, bold=True),
         L('DARI GUDANG', 120, 25, 26, 4, fs=8), L(':', 146, 25, 3, 4, fs=8),
         F('from_zone', 149, 25, 59, 4, fs=8.5, bold=True),
         L('KE', 120, 29.5, 26, 4, fs=8), L(':', 146, 29.5, 3, 4, fs=8),
         F('to_zone', 149, 29.5, 59, 4, fs=8.5, bold=True),
         L('SPK', 120, 34, 26, 4, fs=8), L(':', 146, 34, 3, 4, fs=8),
         F('wo_number', 149, 34, 59, 4, fs=8.5, bold=True),
         L('INVENTORY STOCK DATA', 150, 44.5, 58, 4, fs=7.5, bold=True, align='center')]
    t = TABLE('lines', 10, 48, 200, [
        C('no', 'NO.', 10, 'center'), C('item_name', 'NAMA BARANG', 62),
        C('specification', 'SPESIFIKASI', 30), C('qty_text', 'DIMINTA', 26, 'center'),
        C('opening_text', 'SALDO AWAL', 24, 'right'),
        C('issued_text', 'DIKELUARKAN', 24, 'right'),
        C('closing_text', 'SISA', 24, 'right'),
    ], min_rows=10, row_h=6, height=30, fs=8)
    t.update({'headerBg': '#e5e7eb', 'headerColor': '#000000', 'gridColor': INK, 'zebra': '#ffffff'})
    o.append(t)
    o += flow(notes_line(10, 122, 200))
    o += flow(signatures(10, 200, 140, ['Diminta oleh,', 'Disetujui,', 'Diserahkan oleh,'],
                         caption_paths={0: 'requester_name', 1: 'approver_name', 2: 'issuer_name'}, gap=16))
    return o, 'A4', 'landscape', 297, 210


def build_stock_transfer():
    """Surat serah terima Pemindahan Barang (A4 tegak - kertas yang dipakai gudang): dari gudang mana ke
    gudang mana, apa yang dikirim, dan apa yang benar-benar diterima."""
    INK = '#111111'
    o = [BOX(10, 8, 85, 16, stroke=INK), BOX(95, 8, 105, 16, stroke=INK),
         IMG('company.logo_url', 12, 9.5, 14, 13),
         F('company.name', 28, 11, 66, 11, fs=11, bold=True),
         L('PEMINDAHAN BARANG', 96, 11, 103, 6, fs=11, bold=True, align='center'),
         F('status_label', 96, 18, 103, 4, fs=8, align='center'),
         BOX(10, 24, 190, 19, stroke=INK),
         L('NOMOR', 12, 25, 22, 4, fs=8), L(':', 34, 25, 3, 4, fs=8),
         F('document_number', 37, 25, 60, 4, fs=8.5, bold=True),
         L('TANGGAL', 12, 29.5, 22, 4, fs=8), L(':', 34, 29.5, 3, 4, fs=8),
         F('tanggal_text', 37, 29.5, 60, 4, fs=8.5, bold=True),
         L('DOKUMEN', 12, 34, 22, 4, fs=8), L(':', 34, 34, 3, 4, fs=8),
         F('source_number', 37, 34, 60, 4, fs=8.5),
         L('DARI', 110, 25, 20, 4, fs=8), L(':', 130, 25, 3, 4, fs=8),
         F('from_location', 133, 25, 65, 4, fs=8.5, bold=True),
         L('KE', 110, 29.5, 20, 4, fs=8), L(':', 130, 29.5, 3, 4, fs=8),
         F('to_location', 133, 29.5, 65, 4, fs=8.5, bold=True),
         L('DIKIRIM OLEH', 110, 34, 20, 4, fs=8), L(':', 130, 34, 3, 4, fs=8),
         F('shipped_by', 133, 34, 65, 4, fs=8.5)]
    t = TABLE('lines', 10, 45, 190, [
        C('no', 'NO.', 10, 'center'), C('item_code', 'KODE', 28),
        C('item_name', 'NAMA BARANG', 74), C('batch_number', 'BATCH', 26),
        C('qty_text', 'DIKIRIM', 26, 'center'), C('received_text', 'DITERIMA', 26, 'center'),
    ], min_rows=12, row_h=6, height=30, fs=8.5)
    t.update({'headerBg': '#e5e7eb', 'headerColor': '#000000', 'gridColor': INK, 'zebra': '#ffffff'})
    o.append(t)
    o += flow(notes_line(10, 95, 190, h=8))
    # Ruang tanda tangan 24 mm - 14 mm terlalu sempit untuk paraf & nama
    # jelas (keluhan pemilik 2026-12-14).
    o += flow(signatures(10, 190, 106, ['Dikirim oleh,', 'Diterima oleh,'],
                         caption_paths={0: 'shipped_by', 1: 'received_by'}, gap=24))
    return o, 'A4', 'portrait', 210, 297


def build_quotation():
    """Penawaran harga satuan, mengikuti surat Word yang dipakai Sales (2026-12-16)."""
    air = IMG('company.logo_url', 35, 85, 140, 140)
    air['opacity'] = 0.1
    o = [air,
         IMG('company.logo_url', 20, 9, 22, 20),
         F('company.name', 45, 11, 145, 8, fs=16, bold=True, color=TEAL),
         F('company.address_line', 45, 19.5, 145, 10, fs=9, color='#333333'),
         LINE(20, 32, 170, stroke=TEAL, stroke_width=2),
         L('QUOTATION', 20, 39, 170, 10, fs=24, bold=True, align='center', color=TEAL)]
    for i, (label, path) in enumerate([('Quote No', 'quote_number'), ('Date', 'date_text'),
                                       ('To', 'customer_name'), ('Attn', 'attention')]):
        y = 55 + i * 6
        o += [L(label, 20, y, 22, 5, fs=10.5, bold=True), L(':', 42, y, 3, 5, fs=10.5, bold=True),
              F(path, 45, y, 145, 5, fs=10.5, bold=True)]
    t = TABLE('line_items', 20, 83, 170, [
        C('item_name', 'Product', 70), C('composition', 'Composition', 55, 'center'),
        C('price_text', 'Price', 45, 'center'),
    ], min_rows=0, row_h=9, height=30, fs=10)
    o.append(t)
    catatan = F('notes_text', 22, 127, 166, 20, fs=10)
    catatan['grow'] = True
    o += flow([L('Note:', 20, 120, 60, 5, fs=10.5, bold=True), catatan,
               L('Best Regards,', 20, 155, 80, 5, fs=10.5, bold=True),
               L('Mengetahui,', 115, 155, 75, 5, fs=10.5, bold=True),
               F('signer_name', 20, 183, 85, 5, fs=10.5, bold=True),
               F('signer_title', 20, 188, 85, 5, fs=10.5),
               F('approver_name', 115, 183, 75, 5, fs=10.5, bold=True),
               F('approver_title', 115, 188, 75, 5, fs=10.5)])
    return o, 'A4', 'portrait', None, None


def build_kwitansi_faktur(tgl='Tgl. Invoice', no='No. Faktur'):
    """Kwitansi penagihan dari invoice DP / faktur penjualan (contoh Sales, 2026-12-16)."""
    INK = '#222222'
    air = IMG('company.logo_url', 88, 45, 120, 130)
    air['opacity'] = 0.1
    o = [air,
         IMG('company.logo_url', 20, 8, 20, 18),
         F('company.name', 43, 9.5, 234, 8, fs=16, bold=True, color=TEAL),
         F('company.address_line', 43, 17.5, 234, 9, fs=9, color='#333333'),
         LINE(20, 29, 257, stroke=TEAL, stroke_width=2),
         L('KWITANSI', 20, 33, 257, 9, fs=18, bold=True, align='center', color=TEAL),
         L('Telah terima dari', 20, 46, 40, 5, fs=10), L(':', 60, 46, 3, 5, fs=10),
         F('customer_name', 63, 46, 214, 5, fs=10, bold=True),
         L('Uang sejumlah', 20, 52, 40, 5, fs=10), L(':', 60, 52, 3, 5, fs=10),
         F('terbilang_text', 63, 52, 214, 10, fs=10),
         L('Untuk pembayaran', 20, 64, 60, 5, fs=10)]
    t = TABLE('rows', 20, 70, 257, [
        C('tanggal', tgl, 25, 'center'), C('nomor', no, 45),
        C('keterangan', 'Keterangan', 63), C('subtotal', 'Sub Total', 31, 'right'),
        C('dpp', 'DPP', 31, 'right'), C('ppn', 'PPN', 29, 'right'), C('total', 'Total', 33, 'right', bold=True),
    ], min_rows=0, row_h=8, height=24, fs=9)
    t.update({'gridColor': INK, 'zebra': None})
    o.append(t)
    o += flow([BOX(20, 98, 70, 8, stroke=INK), BOX(90, 98, 43, 8, stroke=INK),
               L('Total Tagihan', 20, 99.8, 70, 5, fs=10, align='center'),
               F('total_text', 91, 99.8, 41, 5, fs=10, bold=True, align='right'),
               F('rekening_label', 20, 111, 150, 5, fs=10),
               F('rekening', 40, 116.5, 130, 24, fs=10, bold=True),
               F('tempat_tanggal', 187, 111, 90, 5, fs=10, align='center'),
               L('Mengetahui,', 187, 116.5, 90, 5, fs=10, align='center'),
               L('Direktur Utama', 187, 146, 90, 5, fs=10, align='center')])
    return o, 'A4', 'landscape', 297, 210


def build_kwitansi_proforma():
    """The same receipt, for a proforma: there is no invoice number yet."""
    return build_kwitansi_faktur('Tgl. Proforma', 'No. Proforma')


def build_sj_dot_matrix():
    """Surat jalan uji coba untuk dot matrix 3 ply 9,5 x 11 inci (Yahyu, 2026-12-17):
    hitam polos tanpa blok warna, kertas continuous 241,3 x 279,4 mm."""
    INK = '#000000'
    W, X = 217, 12
    o = [F('company.name', X, 8, 150, 7, fs=13, bold=True, color=INK),
         F('company.address_line', X, 15, 150, 8, fs=8, color=INK),
         L('FRM-MKT-07', X + 150, 8, W - 150, 4, fs=8, align='right', color=INK),
         LINE(X, 24, W, stroke=INK, stroke_width=2),
         L('SURAT JALAN BARANG', X, 27, W, 7, fs=14, bold=True, align='center', color=INK),
         BOX(X, 36, 100, 24, stroke=INK), BOX(X + 100, 36, W - 100, 24, stroke=INK)]
    for i, (label, path) in enumerate([('Nomor', 'nomor'), ('Tanggal', 'tanggal_text'), ('No. PO', 'po_text')]):
        y = 38 + i * 6.5
        o += [L(label, X + 2, y, 20, 5, fs=9, color=INK), L(':', X + 22, y, 3, 5, fs=9, color=INK),
              F(path, X + 25, y, 73, 6, fs=9, bold=True, color=INK)]
    o += [L('Kepada:', X + 102, 38, 20, 5, fs=9, color=INK), F('kepada', X + 102, 43, W - 104, 5, fs=10, bold=True, color=INK),
          F('alamat_kepada', X + 102, 48.5, W - 104, 11, fs=8.5, color=INK)]
    t = TABLE('baris_cetak', X, 63, W, [
        C('no', 'No', 9, 'center'), C('kode', 'Kode', 24), C('nama', 'Nama Barang', 76),
        C('qty', 'Kwantum', 22, 'right'), C('uom', 'Satuan', 16), C('berat', 'Berat', 20, 'right'),
        C('kubikasi', 'Kubikasi', 20, 'right'), C('keterangan', 'Keterangan', 30)],
        min_rows=8, row_h=6, height=48, fs=9)
    t.update({'headerBg': None, 'headerColor': INK, 'gridColor': INK, 'zebra': None})
    o.append(t)
    o += flow([F('tujuan_akhir', X, 115, W, 14, fs=9, color=INK),
               L('Pengirim', X, 132, 70, 5, fs=9, align='center', color=INK),
               L('Ekspedisi', X + 72, 132, 70, 5, fs=9, align='center', color=INK),
               L('Penerima', X + 145, 132, 72, 5, fs=9, align='center', color=INK),
               F('ekspedisi_text', X + 74, 137, 68, 16, fs=8.5, color=INK),
               L('(______________)', X, 158, 70, 5, fs=9, align='center', color=INK),
               L('(______________)', X + 72, 158, 70, 5, fs=9, align='center', color=INK),
               L('(______________)', X + 145, 158, 72, 5, fs=9, align='center', color=INK),
               F('catatan', X, 166, W, 8, fs=8.5, color=INK)])
    return o, 'Custom', 'portrait', 241.3, 279.4


def build_packing_list_sj():
    """Packing list per rentang karton, kertas HVS A4."""
    o = header(14, 182, 'PACKING LIST', lines=3)
    o += [BOX(14, 33, 182, 16),
          L('Kepada', 16, 34, 30, 4, fs=8, color=MUTED), F('pelanggan', 16, 38.5, 110, 5, fs=11, bold=True),
          L('No. PO', 130, 34, 60, 4, fs=8, color=MUTED), F('po_text', 130, 38.5, 64, 9, fs=9)]
    o.append(TABLE('baris_cetak', 14, 52, 182, [
        C('no', 'No', 9, 'center'), C('nama', 'Barang', 55), C('batch', 'Batch', 26), C('karton', 'No. Karton', 30),
        C('jumlah_karton', 'Karton', 16, 'right'), C('qty', 'Qty', 26, 'right'), C('exp', 'Exp', 20)],
        min_rows=0, row_h=6.5, height=30, fs=9))
    o += flow([BOX(116, 86, 80, 7, fill=CELL), L('TOTAL KARTON', 118, 87.5, 40, 4, fs=9.5, bold=True),
               F('total_karton', 158, 87.5, 36, 4, fs=9.5, bold=True, align='right')])
    o += flow(signatures(14, 182, 100, ['Dibuat oleh,', 'Diperiksa QA,', 'Diterima Gudang,'],
                         captions={0: 'End Product', 1: 'QA', 2: 'Gudang'}))
    return o, 'A4', 'portrait', None, None


DEFAULTS = {
    'surat_jalan_dot_matrix': ('Surat Jalan Dot Matrix', 'SJ_DM_DEFAULT', build_sj_dot_matrix),
    'packing_list_sj': ('Packing List Pengiriman', 'PL_SJ_DEFAULT', build_packing_list_sj),
    'kwitansi_faktur': ('Kwitansi Faktur Default', 'KWITANSI_FAKTUR_DEFAULT', build_kwitansi_faktur),
    'kwitansi_proforma': ('Kwitansi Proforma Default', 'KWITANSI_PROFORMA_DEFAULT', build_kwitansi_proforma),
    'quotation': ('Penawaran Default', 'QUOTATION_DEFAULT', build_quotation),
    'invoice': ('Invoice Default', 'INVOICE_DEFAULT', build_invoice),
    'purchase_order': ('Purchase Order Default', 'PO_DEFAULT', build_po),
    'purchase_order_fx': ('Purchase Order (Mata Uang Asing)', 'PO_FX_DEFAULT', build_po_fx),
    'sales_order': ('Pesanan Penjualan Default', 'SO_DEFAULT', build_sales_order),
    'proforma_invoice': ('Proforma Invoice Default', 'PROFORMA_DEFAULT', build_proforma),
    'sales_order_produksi': ('Pesanan Penjualan Produksi Default', 'SO_PROD_DEFAULT', build_sales_order_produksi),
    'purchase_invoice': ('Faktur Pembelian Default', 'PI_DEFAULT', build_purchase_invoice),
    'three_way_match': ('Pencocokan 3 Arah Default', 'TWM_DEFAULT', build_three_way_match),
    'purchase_requisition': ('Bon Permintaan Pembelian Default', 'PR_DEFAULT', build_purchase_requisition),
    'reimbursement': ('Bukti Reimbursement Default', 'REIMB_DEFAULT', build_reimbursement),
    'grn': ('Penerimaan Barang Default', 'GRN_DEFAULT', build_grn),
    'surat_jalan': ('Surat Jalan Default', 'SJ_DEFAULT', build_surat_jalan),
    'surat_jalan_95x11': ('Surat Jalan 9,5 x 11 inci', 'SJ_95X11_DEFAULT', build_surat_jalan_95x11),
    'packing_list': ('Packing List Surat Jalan Default', 'PL_DEFAULT', build_packing_list),
    'izin_keluar': ('Surat Ijin Keluar Barang Default', 'SIK_DEFAULT', build_izin_keluar),
    'spk': ('SPK Default', 'SPK_DEFAULT', build_spk),
    'spk_batch': ('SPK Batch Default', 'SPK_BATCH_DEFAULT', build_spk_batch),
    'kwitansi': ('Kwitansi Default', 'KWITANSI_DEFAULT', build_kwitansi),
    'material_issue': ('Permintaan Barang Default', 'MI_DEFAULT', build_material_issue),
    'stock_transfer': ('Pemindahan Barang Default', 'ST_DEFAULT', build_stock_transfer),
}


def _publish_default(user_id, document_type):
    name, code, builder = DEFAULTS[document_type]
    objects, paper, orientation, w_mm, h_mm = builder()

    template = DocumentTemplate.query.filter_by(template_code=code).first()
    if template:
        template.is_default = True
        template.is_active = True
        for v in TemplateVersion.query.filter_by(document_template_id=template.id, status='published').all():
            v.status = 'archived'
        next_no = (db.session.query(db.func.max(TemplateVersion.version_number))
                   .filter_by(document_template_id=template.id).scalar() or 0) + 1
    else:
        template = DocumentTemplate(template_name=name, template_code=code, document_type=document_type,
                                    is_default=True, is_active=True, created_by=user_id)
        db.session.add(template)
        db.session.flush()
        next_no = 1

    version = TemplateVersion(
        document_template_id=template.id, version_number=next_no, status='published',
        canvas_data={'version': 'fabric-6', 'layout': LAYOUT, 'objects': objects},
        paper_size=paper, orientation=orientation, canvas_width_mm=w_mm, canvas_height_mm=h_mm,
        change_note=f'{AUTO_NOTE_PREFIX} default layout {LAYOUT}',
        published_at=datetime.utcnow(), published_by=user_id, created_by=user_id,
    )
    db.session.add(version)
    db.session.flush()
    template.current_version_id = version.id
    db.session.flush()
    db.session.refresh(template)  # current_version relationship still points at the old version object otherwise
    return template


def ensure_default_template(user_id, document_type):
    """Return the default template for document_type, creating or upgrading the
    auto-generated one as needed (never overwrites a Designer-saved version)."""
    name, code, _builder = DEFAULTS[document_type]
    template = (DocumentTemplate.query
                .filter_by(document_type=document_type, is_default=True, is_active=True)
                .filter(DocumentTemplate.current_version_id.isnot(None)).first())
    if template:
        if template.template_code != code:
            return template  # an admin-designated default - respect it
        cv = template.current_version
        if (cv.canvas_data or {}).get('layout') == LAYOUT:
            return template
        if not (cv.change_note or '').startswith(AUTO_NOTE_PREFIXES):
            return template  # saved from the Designer - never overwrite
    return _publish_default(user_id, document_type)
