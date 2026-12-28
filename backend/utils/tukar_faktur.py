"""Invoice exchange ("tukar faktur") on sales invoices, decided 2026-12-24.

- Plain fields on the invoice, like the tax invoice number: the date the
  customer received the documents, and the number and date of the customer's
  goods receipt (BPB). No separate transaction and no journal.
- The official due date stays invoice date + TOP. Reports can also show
  date received + TOP. The TOP is read back from the invoice itself
  (due date - invoice date), so a TOP edited by hand is respected.
"""
from datetime import date, datetime, timedelta

from models.finance import Invoice
from utils.timezone import get_local_now

KOLOM = ('customer_received_date', 'bpb_number', 'bpb_date')


def _tanggal(nilai, nama):
    if not nilai:
        return None
    try:
        return datetime.strptime(str(nilai)[:10], '%Y-%m-%d').date()
    except ValueError:
        raise ValueError(f'{nama} tidak terbaca')


def bawa(inv, lama):
    """The "Ubah" flow replaces the invoice; its exchange data moves along."""
    if lama is not None:
        for k in KOLOM:
            setattr(inv, k, getattr(lama, k))


def terapkan(inv, data):
    """Raises ValueError. Only the fields that were sent are changed."""
    terima = _tanggal(data['customer_received_date'], 'Tanggal tukar faktur') if 'customer_received_date' in data else inv.customer_received_date
    nomor = (str(data['bpb_number'] or '').strip() or None) if 'bpb_number' in data else inv.bpb_number
    tgl_bpb = _tanggal(data['bpb_date'], 'Tanggal BPB') if 'bpb_date' in data else inv.bpb_date
    kini = get_local_now().date()
    if terima and terima > kini:
        raise ValueError('Tanggal tukar faktur belum lewat. Isi setelah dokumennya diterima pelanggan')
    if terima and terima < inv.invoice_date:
        raise ValueError(f'Tanggal tukar faktur sebelum tanggal invoice ({inv.invoice_date:%d/%m/%Y})')
    if nomor and len(nomor) > 100:
        raise ValueError('Nomor BPB terlalu panjang')
    if tgl_bpb and not nomor:
        raise ValueError('Isi nomor BPB dulu')
    if tgl_bpb and tgl_bpb > kini:
        raise ValueError('Tanggal BPB belum lewat')
    inv.customer_received_date, inv.bpb_number, inv.bpb_date = terima, nomor, tgl_bpb


def jatuh_tempo_terima(inv):
    """Date received + TOP, or None while the documents are not exchanged."""
    if not inv.customer_received_date:
        return None
    top = (inv.due_date - inv.invoice_date).days if inv.due_date else 0
    return inv.customer_received_date + timedelta(days=max(top, 0))


def ringkas(inv):
    jt = jatuh_tempo_terima(inv)
    return {'customer_received_date': inv.customer_received_date.isoformat() if inv.customer_received_date else None,
            'bpb_number': inv.bpb_number, 'bpb_date': inv.bpb_date.isoformat() if inv.bpb_date else None,
            'due_date_received': jt.isoformat() if jt else None}


def laporan(status='semua', dari=None, sampai=None):
    """Sales invoices (down payment invoices too), exchanged or not yet.
    The counts always cover both groups of the chosen period."""
    q = Invoice.query.filter(Invoice.invoice_type == 'sales', Invoice.status != 'cancelled')
    if dari:
        q = q.filter(Invoice.invoice_date >= dari)
    if sampai:
        q = q.filter(Invoice.invoice_date <= sampai)
    kini = get_local_now().date()
    baris, jumlah = [], {k: {'invoices': 0, 'total_amount': 0.0, 'balance_amount': 0.0} for k in ('belum', 'sudah')}
    for inv in q.order_by(Invoice.invoice_date, Invoice.invoice_number).all():
        kelompok = 'sudah' if inv.customer_received_date else 'belum'
        kurs = float(inv.exchange_rate or 1) if (inv.currency or 'IDR') != 'IDR' else 1.0
        total, sisa = (round(float(x or 0) * kurs, 2) for x in (inv.total_amount, inv.balance_due))
        g = jumlah[kelompok]
        g['invoices'] += 1
        g['total_amount'] = round(g['total_amount'] + total, 2)
        g['balance_amount'] = round(g['balance_amount'] + sisa, 2)
        if status not in ('semua', kelompok):
            continue
        baris.append({
            'invoice_id': inv.id, 'invoice_number': inv.invoice_number, 'is_down_payment': bool(inv.is_down_payment),
            'invoice_date': inv.invoice_date.isoformat(), 'customer_name': inv.customer.company_name if inv.customer else '',
            'customer_po_number': (getattr(inv.sales_order, 'customer_po_number', None) or '') if inv.sales_order else '',
            'exchanged': kelompok == 'sudah', 'days_waiting': None if kelompok == 'sudah' else max((kini - inv.invoice_date).days, 0),
            'due_date': inv.due_date.isoformat() if inv.due_date else None,
            'total_amount': total, 'balance_amount': sisa, **ringkas(inv)})
    return {'rows': baris, 'summary': jumlah}


def excel(data, keterangan):
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    F, tipis = 'Arial', Side(style='thin', color='BFC7CF')
    garis = Border(left=tipis, right=tipis, top=tipis, bottom=tipis)
    wb = Workbook()
    ws = wb.active
    ws.title = 'Tukar Faktur'
    ws['A1'] = 'Laporan Tukar Faktur'
    ws['A1'].font = Font(name=F, size=13, bold=True)
    ws['A2'] = keterangan
    ws['A2'].font = Font(name=F, size=9, color='555555')
    kolom = [('Nomor Invoice', 22), ('Tanggal Invoice', 13), ('Pelanggan', 34), ('No. PO Pelanggan', 20), ('Status', 10),
             ('Tgl Tukar Faktur', 13), ('No. BPB', 20), ('Tgl BPB', 13), ('Jatuh Tempo (tgl invoice)', 15),
             ('Jatuh Tempo (tgl terima)', 15), ('Total', 17), ('Sisa Tagihan', 17)]
    for i, (judul, lebar) in enumerate(kolom, 1):
        c = ws.cell(4, i, judul)
        c.font, c.fill, c.border = Font(name=F, bold=True, color='FFFFFF'), PatternFill('solid', fgColor='1F4E5F'), garis
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        ws.column_dimensions[c.column_letter].width = lebar
    ws.freeze_panes = 'A5'

    def tgl(s):
        return date.fromisoformat(s) if s else None
    r = 4
    for b in data['rows']:
        r += 1
        isi = [b['invoice_number'], tgl(b['invoice_date']), b['customer_name'], b['customer_po_number'],
               'Sudah' if b['exchanged'] else 'Belum', tgl(b['customer_received_date']), b['bpb_number'], tgl(b['bpb_date']),
               tgl(b['due_date']), tgl(b['due_date_received']), b.get('total_amount'), b.get('balance_amount')]
        for i, v in enumerate(isi, 1):
            c = ws.cell(r, i, v)
            c.font, c.border = Font(name=F, size=10), garis
            if i in (2, 6, 8, 9, 10):
                c.number_format = 'dd/mm/yyyy'
            elif i > 10:
                c.number_format = '#,##0;(#,##0);-'
    ws.cell(r + 1, 1, 'Jumlah').font = Font(name=F, bold=True)
    if data['rows'] and 'total_amount' in data['rows'][0]:
        for huruf in 'KL':
            c = ws[f'{huruf}{r + 1}']
            c.value, c.font, c.number_format, c.border = f'=SUM({huruf}5:{huruf}{r})', Font(name=F, bold=True), '#,##0;(#,##0);-', garis
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
