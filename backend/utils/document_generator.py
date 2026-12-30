"""
Document Generator Utility
Auto-generate documents from transactions (like Accurate)

Print Template Designer rebuild (Fase 1): every generator here now (1) injects
document_data['company'] via utils.company_context.get_company_context() -
company profile is a dynamic field for every document type, never hardcoded
per-template, and (2) renders through utils.template_render_engine (Fabric.js
canvas_data), not the old routes.document_management.render_document_html()
(retired - it only understood the deleted `sections` schema).
"""
from models import db
from models.document_management import DocumentTemplate, TemplateVersion, Document, DocumentLog
from models.sales import SalesOrder, SalesOrderItem
from models.production import WorkOrder
from models.user import User
from datetime import datetime
from utils import generate_number
from utils.company_context import get_company_context
from utils.template_render_engine import render_template_version_to_html, _format_value
from utils.default_templates import ensure_default_template


def generate_spk_from_work_order(work_order_id, user_id):
    """
    Generate SPK (Surat Perintah Kerja) from Work Order
    Like Accurate: Work Order → SPK
    """
    try:
        work_order = db.session.get(WorkOrder, work_order_id)
        if not work_order:
            raise ValueError('Work Order not found')

        template = ensure_default_template(user_id, 'spk')

        doc_number = generate_number('SPK', Document, 'document_number')

        document_data = {
            'document_number': doc_number,
            'hdr_no': f'No. {doc_number}',
            'hdr_date': f"Tanggal: {datetime.utcnow().strftime('%d-%m-%Y')}",
            'hdr_extra': f'Ref. WO: {work_order.wo_number}',
            'product_code_line': f"Kode: {work_order.product.code if work_order.product else '-'}",
            'priority_label': {'low': 'Rendah', 'normal': 'Normal', 'high': 'Tinggi', 'urgent': 'Mendesak'}.get(str(work_order.priority or 'normal').lower(), work_order.priority or '-'),
            'document_date': datetime.utcnow().strftime('%d-%m-%Y'),
            'work_order_number': work_order.wo_number,
            'product_name': work_order.product.name if work_order.product else '',
            'product_code': work_order.product.code if work_order.product else '',
            'quantity': float(work_order.quantity),
            'uom': work_order.uom if work_order.uom else 'PCS',
            'start_date': work_order.scheduled_start_date.strftime('%d-%m-%Y') if work_order.scheduled_start_date else '',
            'due_date': work_order.scheduled_end_date.strftime('%d-%m-%Y') if work_order.scheduled_end_date else '',
            'priority': work_order.priority or 'normal',
            'notes': work_order.notes or '',
            'machine': work_order.machine.name if work_order.machine else '',
            'operator': '',
            'supervisor': '',
            'approved_by': '',
            'company': get_company_context(),
        }

        document = Document(
            document_number=doc_number,
            document_title=f'SPK - {work_order.product.name if work_order.product else work_order.wo_number}',
            document_type='spk',
            template_version_id=template.current_version_id,
            document_data=document_data,
            reference_type='work_order',
            reference_id=work_order.id,
            reference_number=work_order.wo_number,
            status='generated',
            created_by=user_id
        )
        document.html_content = render_template_version_to_html(template.current_version, document_data)

        db.session.add(document)
        db.session.flush()

        log = DocumentLog(
            document_id=document.id,
            activity_type='auto_generated',
            activity_description=f'SPK auto-generated from Work Order {work_order.wo_number}',
            user_id=user_id
        )
        db.session.add(log)

        db.session.commit()
        return document

    except Exception as e:
        db.session.rollback()
        raise e


def _flatten_bom_for_print(exploded, depth=1):
    """DFS-flatten explode_bom_requirements()'s nested sub_assemblies/materials
    (Barang Jadi -> WIP -> Mixing) into indented rows for a repeating_table
    print element - reuses the same nested `children` shape routes/spk.py's
    build_tree() re-derives from `path`, just walked directly instead."""
    rows = []
    indent = '&nbsp;&nbsp;&nbsp;&nbsp;' * (depth - 1)
    for sa in exploded.get('sub_assemblies', []):
        rows.append({
            'name': f"{indent}{sa.get('product_name') or '-'} (WIP)",
            'quantity': round(sa['required_quantity'], 4),
            'uom': '',
        })
        if sa.get('children'):
            rows.extend(_flatten_bom_for_print(sa['children'], depth + 1))
    for m in exploded.get('materials', []):
        rows.append({
            'name': f"{indent}{m.get('material_name') or '-'}",
            'quantity': round(m['required_quantity'], 4),
            'uom': m.get('uom') or '',
        })
    return rows


def _build_spk_bom_rows(product_id, quantity, bom=None):
    """Multi-level BOM breakdown for the SPK-per-batch print document
    (user requirement: "surat SPK per batch harus lengkap, harus ada bom
    berlapis juga"). Reuses explode_bom_requirements() directly rather than
    routes/spk.py's HTTP endpoint, since this runs inside document
    generation, not a request."""
    if not product_id or not quantity:
        return []

    from utils.bom_explosion import explode_bom_requirements, CircularBOMError, MaxDepthExceededError
    from models.production import BillOfMaterials

    bom = bom or BillOfMaterials.query.filter_by(product_id=product_id, is_active=True).first()
    if not bom:
        return []

    def scale_fn(bom_item, parent_qty, _bom):
        return float(bom_item.effective_quantity) * _bom.batches_for(parent_qty)

    try:
        exploded = explode_bom_requirements(product_id, float(quantity), scale_fn, root_bom=bom)
    except (CircularBOMError, MaxDepthExceededError):
        return []

    return _flatten_bom_for_print(exploded)


def generate_spk_from_batch(batch_id, user_id):
    """
    Generate SPK (Surat Perintah Kerja) per ProductionBatch (Batch Scheduling §7).
    Meniru generate_spk_from_work_order() apa adanya, cuma level datanya per-Batch.
    Tidak commit/rollback sendiri — caller (approve / reprint endpoint) yang mengatur transaksi,
    supaya update ProductionBatch.spk_document_id ikut 1 transaksi yang sama.
    """
    from models.batch_scheduling import ProductionBatch

    batch = db.session.get(ProductionBatch, batch_id)
    if not batch:
        raise ValueError('Batch not found')

    template = ensure_default_template(user_id, 'spk_batch')

    doc_number = generate_number('SPK', Document, 'document_number')

    recipe = batch.recipe
    document_data = {
        'document_number': doc_number,
        'hdr_no': f'No. {doc_number}',
        'hdr_date': f"Tanggal: {datetime.utcnow().strftime('%d-%m-%Y')}",
        'hdr_extra': f'Batch: {batch.batch_number}',
        'product_code_line': f"Kode: {recipe.product.code if recipe and recipe.product else '-'}",
        'wo_line': f"Ref. WO: {batch.work_order.wo_number if batch.work_order else '-'}",
        'document_date': datetime.utcnow().strftime('%d-%m-%Y'),
        'batch_number': batch.batch_number,
        'work_order_number': batch.work_order.wo_number if batch.work_order else '',
        'product_name': recipe.product.name if recipe and recipe.product else '',
        'product_code': recipe.product.code if recipe and recipe.product else '',
        'quantity': float(batch.planned_qty) if batch.planned_qty is not None else 0,
        'uom': batch.work_order.uom if batch.work_order else 'PCS',
        'machine': batch.machine.name if batch.machine else '',
        'scheduled_date': batch.scheduled_date.strftime('%d-%m-%Y') if batch.scheduled_date else '',
        'shift_number': batch.shift_number,
        'sequence_in_shift': batch.sequence_in_shift,
        'operator': '',
        'supervisor': '',
        'approved_by': '',
        'company': get_company_context(),
        'bom_items': [dict(r, no=i, realisasi='') for i, r in enumerate(_build_spk_bom_rows(recipe.product_id, batch.planned_qty, batch.work_order.bom if batch.work_order else None) if recipe else [], 1)],
    }

    document = Document(
        document_number=doc_number,
        document_title=f'SPK Batch - {batch.batch_number}',
        document_type='spk_batch',
        template_version_id=template.current_version_id,
        document_data=document_data,
        reference_type='production_batch',
        reference_id=batch.id,
        reference_number=batch.batch_number,
        status='generated',
        created_by=user_id
    )
    document.html_content = render_template_version_to_html(template.current_version, document_data)

    db.session.add(document)
    db.session.flush()

    log = DocumentLog(
        document_id=document.id,
        activity_type='auto_generated',
        activity_description=f'SPK auto-generated from Production Batch {batch.batch_number}',
        user_id=user_id
    )
    db.session.add(log)

    batch.spk_document_id = document.id
    batch.spk_is_outdated = False

    return document


# Sama dengan frontend/src/utils/syaratBayar.ts; nilai lain dicetak apa adanya.
SYARAT_BAYAR = {'due_on_receipt': 'Tunai / saat diterima', 'net_7': 'NET 7 hari', 'net_15': 'NET 15 hari',
                'net_30': 'NET 30 hari', 'net_45': 'NET 45 hari', 'net_60': 'NET 60 hari', 'net_90': 'NET 90 hari'}


def generate_invoice_document(invoice_id, user_id):
    """
    Generate a printable Invoice document (Print Template Designer Fase 1 proof-of-concept #2).
    Invoice had NO print/PDF mechanism anywhere in SMITH before this - see the
    Print Template Designer scoping investigation (2026-08-23). Mirrors the
    SPK/Surat Jalan generators' shape exactly, just a new document_type.
    """
    from models.finance import Invoice
    from utils.karton import hitung_karton, isi_karton, teks_karton
    from utils.ppn_penjualan import INCLUDE, bruto_baris_faktur

    invoice = db.session.get(Invoice, invoice_id)
    if not invoice:
        raise ValueError('Invoice not found')

    template = ensure_default_template(user_id, 'invoice')

    doc_number = generate_number('DOC-INV', Document, 'document_number')

    customer = invoice.customer
    sales_order = invoice.sales_order

    termasuk = invoice.tax_mode == INCLUDE
    line_items = []
    gross = diskon_dpp = 0.0
    for item in invoice.items:
        # Lines show the price as typed; with PPN included the totals below split it.
        line_gross = float(item.quantity or 0) * float(item.unit_price or 0)
        net = float(item.total_amount or 0) + (float(item.tax_amount or 0) if termasuk else 0)
        discount = max(0.0, round(line_gross - net, 2))
        bruto = bruto_baris_faktur(item, invoice)
        gross += bruto
        diskon_dpp += max(0.0, bruto - float(item.total_amount or 0))
        pct = float(item.discount_percent or 0) or (round(discount / line_gross * 100, 2) if line_gross and discount else 0)
        line_items.append({
            'no': len(line_items) + 1,
            'discount_text': ((_format_value(discount, 'num') + (f' ({_format_value(pct, "num")}%)' if pct else '')) if discount else '-'),
            'code': item.product.code if item.product else '',
            'pack': isi_karton(item.product),
            'karton': teks_karton(hitung_karton(item.product, item.quantity, item.uom), item.uom),
            'item_name': item.description or (item.product.name if item.product else ''),
            'quantity': float(item.quantity),
            'uom': item.uom or '',
            'unit_price': float(item.unit_price),
            'discount': discount,
            'discount_percent': pct,
            'subtotal': line_gross,
        })

    status_label = {
        'draft': 'Draft', 'sent': 'Terkirim', 'partial': 'Sebagian Lunas',
        'paid': 'Lunas', 'overdue': 'Jatuh Tempo', 'cancelled': 'Dibatalkan',
    }.get(invoice.status, invoice.status)

    total = float(invoice.total_amount or 0)
    from utils.uang_muka_penjualan import nomor_po
    ccy = (invoice.currency or 'IDR').upper()
    terbilang = _terbilang_uang(total, ccy)

    def nilai(v):
        # Tata letaknya menulis 'Rp' dan membulatkan; valas dikirim sudah jadi teks.
        v = float(v or 0)
        return v if ccy == 'IDR' else f'{ccy} ' + f'{v:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')

    uang_muka = float(invoice.down_payment_amount or 0)
    catatan = invoice.notes or ''
    if uang_muka:
        from utils.uang_muka_penjualan import pemakaian
        catatan = '\n'.join(x for x in [catatan, 'Dipotong uang muka: ' + ', '.join(
            u.dp_invoice.invoice_number for u in pemakaian(invoice.id))] if x)
    keterangan = [f'Status: {status_label}'] if not invoice.is_down_payment else ['INVOICE UANG MUKA (DP)']
    if ccy != 'IDR':
        keterangan.append(f'Mata Uang: {ccy}')
    document_data = {
        'document_number': invoice.invoice_number,
        'hdr_no': f'No. {invoice.invoice_number}',
        'hdr_date': f"Tanggal: {invoice.invoice_date.strftime('%d-%m-%Y') if invoice.invoice_date else ''}",
        'hdr_extra': ' | '.join(keterangan),
        'document_date': invoice.invoice_date.strftime('%d-%m-%Y') if invoice.invoice_date else '',
        'due_date': invoice.due_date.strftime('%d-%m-%Y') if invoice.due_date else '',
        'po_number': nomor_po(sales_order) if sales_order else '',
        'ship_to': sales_order.delivery_address if sales_order else '',
        'status': status_label,
        'customer_name': customer.company_name if customer else '',
        'customer_address': customer.billing_address if customer else '',
        'payment_terms': SYARAT_BAYAR.get(invoice.payment_terms or '', invoice.payment_terms or ''),
        'notes': catatan,
        'gross': nilai(gross),
        'discount_total': nilai(diskon_dpp),
        'subtotal_label': 'DPP' if termasuk else 'Subtotal',
        'tax_label': 'PPN (termasuk)' if termasuk else 'PPN',
        'subtotal': nilai(invoice.subtotal),
        'down_payment_amount': nilai(uang_muka),
        'tax_amount': nilai(invoice.tax_amount),
        'total_amount': nilai(total),
        'paid_amount': nilai(invoice.paid_amount),
        'balance_due': nilai(invoice.balance_due),
        'terbilang': terbilang,
        'line_items': line_items,
        'company': get_company_context(),
    }
    if not float(invoice.tax_amount or 0) and not uang_muka:
        document_data['sembunyikan_baris'] = ['tax_amount']
    if invoice.is_down_payment:
        # Invoice DP cukup nama barang dan nominalnya; qty, satuan, dan harga baru
        # muncul di faktur penjualan (Yahyu & Pak Giwa, 2026-12-15).
        document_data['sembunyikan_kolom'] = ['code', 'pack', 'karton', 'quantity', 'uom', 'unit_price', 'discount_text']

    document = Document(
        document_number=doc_number,
        document_title=f'Invoice {invoice.invoice_number} - {customer.company_name if customer else ""}',
        document_type='invoice',
        template_version_id=template.current_version_id,
        document_data=document_data,
        reference_type='invoice',
        reference_id=invoice.id,
        reference_number=invoice.invoice_number,
        status='generated',
        created_by=user_id
    )
    document.html_content = render_template_version_to_html(template.current_version, document_data)

    db.session.add(document)
    db.session.flush()

    log = DocumentLog(
        document_id=document.id,
        activity_type='auto_generated',
        activity_description=f'Invoice document generated from Invoice {invoice.invoice_number}',
        user_id=user_id
    )
    db.session.add(log)

    db.session.commit()
    return document


def _baris_surat_jalan(so_ship):
    """(rows, total qty, carton lines) of a delivery note, one row per ordered item with its batches."""
    from utils.karton import hitung_karton, isi_karton, teks_karton

    grouped = {}
    for it in so_ship.items:
        # Lines without a product (waste, services) are told apart by material and text;
        # keyed on the product alone they were all printed as one nameless row.
        key = (it.sales_order_item_id or 0, it.product_id, it.material_id, None if it.product_id else it.description, it.uom)
        g = grouped.setdefault(key, {'item': it, 'qty': 0.0, 'batches': []})
        g['qty'] += float(it.quantity)
        if it.batch_number:
            g['batches'].append((it.batch_number, float(it.quantity)))
    items_data, total_qty, karton_baris = [], 0.0, []
    for g in grouped.values():
        it = g['item']
        prod = it.product
        barang = prod or it.material
        so_item = it.sales_order_item
        total_qty += g['qty']
        karton = hitung_karton(prod, g['qty'], it.uom)
        karton_baris.append((karton, it.uom))
        items_data.append({
            'no': len(items_data) + 1,
            'code': barang.code if barang else '',
            'product_name': barang.name if barang else (it.description or ''),
            'pack': isi_karton(prod),
            'karton': teks_karton(karton, it.uom),
            'quantity': g['qty'],
            'uom': it.uom,
            'batch_text': ', '.join(f"{b} ({_format_value(q, 'num')})" for b, q in g['batches']),
            # Keterangan baris hanya dicetak bila berbeda dari nama barang (bawaannya sama dengan nama barang).
            'description': ((so_item.description or '').strip() if so_item and (so_item.description or '').strip() != (prod.name if prod else '').strip() else ''),
        })
    return items_data, total_qty, karton_baris


def generate_surat_jalan_from_shipping_order(shipping_id, user_id):
    """Printable Surat Jalan for an existing ShippingOrder. Stock was already deducted when the
    shipping order was created, so this only renders - it never touches inventory."""
    from models.shipping import ShippingOrder
    from utils.karton import total_karton

    so_ship = db.session.get(ShippingOrder, shipping_id)
    if not so_ship:
        raise ValueError('Surat Jalan tidak ditemukan')
    template = ensure_default_template(user_id, 'surat_jalan')
    doc_number = generate_number('SJ', Document, 'document_number')
    sales_order = so_ship.sales_order
    customer = so_ship.customer

    items_data, total_qty, karton_baris = _baris_surat_jalan(so_ship)
    d = so_ship.shipping_date.strftime('%d-%m-%Y') if so_ship.shipping_date else ''
    document_data = {
        'document_number': so_ship.shipping_number,
        'document_date': d,
        'sales_order_number': sales_order.order_number if sales_order else '',
        'customer_name': customer.company_name if customer else '',
        'customer_address': so_ship.shipping_address or (sales_order.delivery_address if sales_order else None) or (customer.billing_address if customer else ''),
        'customer_phone': customer.phone if customer else '',
        'hdr_no': f'No. {so_ship.shipping_number}',
        'hdr_date': f'Tanggal: {d}',
        'hdr_extra': f'Ref. SO: {sales_order.order_number}' if sales_order else '',
        'items': items_data,
        'total_quantity': total_qty,
        'total_karton': total_karton(karton_baris),
        'notes': so_ship.notes or '',
        'po_number': _po_pelanggan(sales_order),
        'driver_name': so_ship.driver_name or '',
        'vehicle_number': so_ship.vehicle_number or '',
        'company': get_company_context(),
    }
    document = Document(
        document_number=doc_number,
        document_title=f'Surat Jalan {so_ship.shipping_number}',
        document_type='surat_jalan',
        template_version_id=template.current_version_id,
        document_data=document_data,
        reference_type='shipping_order',
        reference_id=so_ship.id,
        reference_number=so_ship.shipping_number,
        status='generated',
        created_by=user_id,
    )
    document.html_content = render_template_version_to_html(template.current_version, document_data)
    db.session.add(document)
    db.session.flush()
    db.session.add(DocumentLog(document_id=document.id, activity_type='auto_generated',
                               activity_description=f'Surat Jalan dicetak dari pengiriman {so_ship.shipping_number}', user_id=user_id))
    db.session.commit()
    return document


def _po_pelanggan(so):
    if not so:
        return ''
    return ', '.join(p.po_number for p in so.customer_pos) or so.customer_po_number or ''


def _baris_per_batch(sj):
    """Packing list rows: one per item and batch."""
    from utils.karton import hitung_karton, isi_karton, teks_karton

    grouped = {}
    for it in sj.items:
        key = (it.product_id, it.material_id, None if it.product_id else it.description, it.uom, it.batch_number)
        g = grouped.setdefault(key, {'item': it, 'qty': 0.0})
        g['qty'] += float(it.quantity)
    rows = []
    for n, g in enumerate(grouped.values(), 1):
        it = g['item']
        barang = it.product or it.material
        rows.append({'no': n, 'code': barang.code if barang else '', 'product_name': barang.name if barang else (it.description or ''),
                     'batch': it.batch_number or '-', 'pack': isi_karton(it.product),
                     'karton': teks_karton(hitung_karton(it.product, g['qty'], it.uom), it.uom), 'quantity': g['qty'], 'uom': it.uom})
    return rows


# Papers that go out with a delivery note: (number prefix, printed name).
PENGIRING_SURAT_JALAN = {'izin_keluar': ('SIK', 'Surat Ijin Keluar Barang'), 'packing_list': ('PL', 'Packing List')}


def generate_pengiring_surat_jalan(shipping_id, user_id, jenis):
    """Exit permit for Security, or packing list, of a delivery note (SOP Made to Order, steps 18-22).

    One of each per delivery note, numbered after it, so both exist as soon as the delivery note does
    (president director, 2026-12-24). Printing again refreshes the same document.
    """
    from models.shipping import ShippingOrder
    from utils.karton import total_karton

    sj = db.session.get(ShippingOrder, shipping_id)
    if not sj:
        raise ValueError('Surat Jalan tidak ditemukan')
    kode, nama = PENGIRING_SURAT_JALAN[jenis]
    if sj.status == 'cancelled':
        raise ValueError(f'{sj.shipping_number} sudah dibatalkan, jadi {nama} tidak bisa dicetak')
    rows, total_qty, karton = _baris_surat_jalan(sj)
    so, customer = sj.sales_order, sj.customer
    nomor = f'{kode}-' + (sj.shipping_number[4:] if sj.shipping_number.startswith('SHP-') else sj.shipping_number)
    tanggal = sj.shipping_date.strftime('%d-%m-%Y') if sj.shipping_date else ''
    satuan = {r['uom'] for r in rows}
    data = {
        'document_number': nomor, 'document_date': tanggal,
        'hdr_no': f'No. {nomor}', 'hdr_date': f'Tanggal: {tanggal}', 'hdr_extra': f'Surat Jalan: {sj.shipping_number}',
        'delivery_note_number': sj.shipping_number,
        'sales_order_number': so.order_number if so else '', 'po_number': _po_pelanggan(so),
        'customer_name': customer.company_name if customer else '',
        'customer_address': sj.shipping_address or (so.delivery_address if so else None) or (customer.billing_address if customer else ''),
        'expedition': (sj.logistics_provider.company_name if sj.logistics_provider else '')
                      or ('Diambil sendiri' if sj.delivery_method == 'self_pickup' else ''),
        'driver_name': sj.driver_name or sj.pickup_person_name or '',
        'vehicle': ' / '.join(filter(None, [sj.vehicle_number, sj.vehicle_type])),
        'items': rows, 'batches': _baris_per_batch(sj),
        # Adding KG to PCS says nothing; the total only appears when every row shares a unit.
        'total_text': f"{_format_value(total_qty, 'num')} {satuan.pop() or ''}".strip() if len(satuan) == 1 else '-',
        'total_karton': total_karton(karton),
        'notes': sj.notes or '', 'company': get_company_context(),
    }
    template = ensure_default_template(user_id, jenis)
    doc = Document.query.filter_by(document_type=jenis, reference_type='shipping_order', reference_id=sj.id).first()
    baru = doc is None
    if baru:
        doc = Document(document_number=nomor, document_type=jenis, reference_type='shipping_order',
                       reference_id=sj.id, status='generated', created_by=user_id)
        db.session.add(doc)
    doc.document_title = f'{nama} {nomor}'
    doc.reference_number = sj.shipping_number
    doc.template_version_id = template.current_version_id
    doc.document_data = data
    doc.html_content = render_template_version_to_html(template.current_version, data)
    db.session.flush()
    db.session.add(DocumentLog(document_id=doc.id, activity_type='auto_generated' if baru else 'regenerated', user_id=user_id,
                               activity_description=f'{nama} untuk {sj.shipping_number}'))
    db.session.commit()
    return doc


def _nama_user(u):
    return ((u.full_name or u.username) if u else '') or ''


def _penyetuju_cetak(po):
    """Nama + jabatan yang dicetak di kolom "Disetujui oleh,".

    Pakai penyetuju sebenarnya begitu PO disetujui. Selama PO belum disetujui,
    pakai nama bawaan dari pengaturan sistem supaya lembar PO tetap bisa dicetak
    untuk tanda tangan basah.
    """
    u = po.approved_by_user if po.approved_by else None
    if u:
        return _nama_user(u), (u.position or '')
    from models.settings import SystemSetting
    rows = {r.setting_key: (r.setting_value or '').strip()
            for r in SystemSetting.query.filter(SystemSetting.setting_key.in_(
                ['general.po_approver_name', 'general.po_approver_title'])).all()}
    return rows.get('general.po_approver_name', ''), rows.get('general.po_approver_title', '')


def _setelan_nama(*pasangan):
    """Nama + jabatan penanda tangan dari pengaturan sistem.

    Dipakai dokumen yang tidak punya kolom penyetuju sendiri di database
    (Faktur Pembelian, Pencocokan 3 Arah): lembar tetap bisa dicetak lengkap
    untuk tanda tangan basah. Pasangan kunci dicoba berurutan, yang pertama
    terisi dipakai - sehingga cukup mengisi satu nama direktur di Pengaturan
    dan semua dokumen ikut.
    """
    from models.settings import SystemSetting
    semua = [k for pair in pasangan for k in pair]
    rows = {r.setting_key: (r.setting_value or '').strip()
            for r in SystemSetting.query.filter(SystemSetting.setting_key.in_(semua)).all()}
    for nama_key, jabatan_key in pasangan:
        if rows.get(nama_key):
            return rows[nama_key], rows.get(jabatan_key, '')
    return '', ''


def build_po_document_data(po, printed_by=None):
    """Amounts are pre-formatted in the PO's own currency (the render engine's
    'rp' format is IDR-only)."""
    from utils.tax_helpers import ppn_rate_for_code

    supplier = po.supplier
    ccy = (po.currency or 'IDR').upper()
    symbols = {'IDR': 'Rp', 'USD': 'US$', 'EUR': 'EUR', 'CNY': 'CNY', 'JPY': 'JPY', 'SGD': 'S$'}
    words_name = {'IDR': 'rupiah', 'USD': 'dolar Amerika Serikat', 'EUR': 'euro', 'CNY': 'yuan',
                  'JPY': 'yen', 'SGD': 'dolar Singapura'}

    # Mata uang asing dicetak dengan gaya internasional: US$ 23,714.92 - koma
    # ribuan, titik desimal. Gaya Indonesia (23.713,92) di dokumen yang dibaca
    # pemasok Tiongkok atau Eropa bisa terbaca dua puluh tiga ribu ATAU dua
    # puluh tiga koma sekian (Finance, 2026-12-09).
    asing = ccy != 'IDR'

    def money(v, force_decimals=False):
        n = float(v or 0)
        decimals = 2 if (asing or force_decimals or n != int(n)) else 0
        txt = f'{n:,.{decimals}f}'
        if not asing:
            txt = txt.replace(',', '_').replace('.', ',').replace('_', '.')
        return f'{symbols.get(ccy, ccy)} {txt}'

    def rupiah(v):
        """Nilai setara rupiah - selalu gaya Indonesia, apa pun mata uang PO-nya."""
        return 'Rp ' + f'{float(v or 0):,.0f}'.replace(',', '.')

    line_items = []
    for item in po.items:
        line_items.append({
            'no': len(line_items) + 1,
            'code': (item.product.code if item.product else (getattr(item.material, 'code', '') if item.material else '')),
            'item_name': (item.description or (item.product.name if item.product else (item.material.name if item.material else ''))) + (('\n' + item.notes.strip()) if (item.notes or '').strip() else ''),
            'quantity': float(item.quantity),
            'uom': item.uom or '',
            'unit_price_text': money(item.unit_price),
            'subtotal_text': money(item.total_price),
        })

    def fmt_date(d):
        return d.strftime('%d-%m-%Y') if d else ''

    contact = ' | '.join(x for x in [
        f'Attn: {supplier.contact_person}' if supplier and supplier.contact_person else '',
        f'Telp: {supplier.phone or supplier.mobile}' if supplier and (supplier.phone or supplier.mobile) else '',
        supplier.email if supplier and supplier.email else '',
    ] if x)

    rate = float(po.exchange_rate or 1)
    foreign = ccy != 'IDR'
    kurs_text = ''
    if foreign:
        if po.status == 'draft' and not po.manual_exchange_rate:
            kurs_text = 'Rate not locked yet' if asing else 'Kurs belum dikunci'
        else:
            r = float(po.manual_exchange_rate) if (po.status == 'draft' and po.manual_exchange_rate) else rate
            rp_kurs = f'{r:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')
            kurs_text = (f'Rate 1 {ccy} = Rp {rp_kurs}' if asing else f'Kurs 1 {ccy} = Rp {rp_kurs}')

    code = (po.ppn_code or (supplier.ppn_code if supplier else None) or 'Y') if po.is_taxable else None
    tax_pct = ppn_rate_for_code(code) if code else None
    rate_txt = f'{tax_pct:g}'.replace('.', ',') if tax_pct is not None else ''
    inclusive = bool(po.is_taxable and po.tax_inclusive)
    # same wording as the PO form ("Pajak (PPN)" block and its order summary)
    if not po.is_taxable:
        tax_note = 'No tax' if asing else 'Tanpa pajak'
        subtotal_label, tax_label = 'Subtotal', ('VAT' if asing else 'PPN')
    elif inclusive:
        tax_note = (f'Prices include VAT ({code} - {rate_txt}%): VAT is shown separately, the amount payable does not change'
                    if asing else
                    f'Harga sudah termasuk pajak (PPN {code} - {rate_txt}%): PPN dipisahkan dari harga, total pembayaran tidak bertambah')
        subtotal_label, tax_label = (('Taxable base', f'VAT {rate_txt}% (incl.)') if asing
                                     else ('DPP (tanpa PPN)', f'PPN {rate_txt}% (termasuk)'))
    else:
        tax_note = (f'VAT {code} - {rate_txt}% added on top of the prices' if asing
                    else f'PPN {code} - {rate_txt}% ditambahkan di atas harga')
        subtotal_label, tax_label = 'Subtotal', (f'VAT {rate_txt}%' if asing else f'PPN {rate_txt}%')

    # PPN per barang: bila ada baris dengan jenis PPN sendiri (atau tanpa PPN), ringkasan menyebut per barang
    item_codes = {(getattr(i, 'ppn_code', None) or code) for i in (po.items or [])} if po.is_taxable else set()
    if po.is_taxable and any(getattr(i, 'ppn_code', None) for i in (po.items or [])) and len(item_codes) > 1:
        names = {c: ('tanpa PPN' if c == 'N' else f'{c} - {ppn_rate_for_code(c):g}%'.replace('.', ',')) for c in item_codes if c}
        tax_note = 'PPN dihitung per barang (' + ', '.join(sorted(names.values())) + ')' + (': harga barang berPPN sudah termasuk pajak' if inclusive else '')
        tax_label = 'PPN (per barang)'
        if inclusive:
            subtotal_label = 'DPP (tanpa PPN)'

    total = float(po.total_amount or 0)
    idr_text = ''
    if foreign and not (po.status == 'draft' and not po.manual_exchange_rate):
        r = float(po.manual_exchange_rate) if (po.status == 'draft' and po.manual_exchange_rate) else rate
        setara = rupiah(total * r)
        idr_text = ('Equivalent to ' if asing else 'Setara ') + setara
        tax_note += ('. Equivalent to ' if asing else '. Setara ') + setara + f' ({kurs_text})'

    pembuat = po.created_by_user or printed_by
    penyetuju_nama, penyetuju_jabatan = _penyetuju_cetak(po)

    document_data = {
        'document_number': po.po_number,
        'hdr_no': f'No. {po.po_number}',
        'hdr_date': f"Tanggal: {fmt_date(po.order_date)}",
        'hdr_extra': (('Currency: ' if asing else 'Mata Uang: ') + ccy
                      + (f' ({kurs_text})' if kurs_text else '')),
        'document_date': fmt_date(po.order_date),
        'required_date': fmt_date(po.required_date),
        'expected_date': fmt_date(po.expected_date),
        'supplier_name': supplier.company_name if supplier else '',
        'supplier_address': ', '.join(x for x in [supplier.address, supplier.city, supplier.country] if x) if supplier else '',
        'supplier_contact': contact,
        'supplier_tax_id': f'NPWP/Tax ID: {supplier.tax_id}' if supplier and supplier.tax_id else '',
        'supplier_tax_address': (supplier.tax_address or '') if supplier else '',
        'delivery_address': po.delivery_address or '',
        'payment_terms': po.payment_terms or '',
        'notes': po.notes or '',
        'subtotal_text': money(po.subtotal),
        'discount_text': money(po.discount_amount),
        'tax_text': money(po.tax_amount),
        'total_text': money(total),
        'tax_note': tax_note,
        'subtotal_label': subtotal_label,
        'tax_label': tax_label,
        'terbilang': _kata_nilai(total, ccy, asing, words_name),
        'line_items': line_items,
        'prepared_by_name': _nama_user(pembuat),
        'prepared_by_title': (pembuat.position or '') if pembuat else '',
        'approved_by_name': penyetuju_nama,
        'approved_by_title': penyetuju_jabatan,
        'company': get_company_context(),
    }
    return document_data


def build_purchase_invoice_document_data(inv, user_id, item_ids=None):
    """Isi dokumen Faktur Pembelian, dengan pilihan barang mana yang ikut dicetak.

    `item_ids` kosong = seluruh baris (perilaku lama, keluarannya tidak berubah
    sedikit pun). Kalau diisi, hanya baris itu yang masuk dan angkanya dihitung
    ulang DARI BARIS YANG DIPILIH - bukan diambil dari kepala faktur, karena
    nilai faktur penuh di samping daftar barang yang sebagian adalah dokumen
    yang berbohong.

    PPN ikut dari baris terpilih dan tidak pernah dibagi rata: di basis data
    ini tidak ada satu pun faktur pembelian yang PPN-nya cuma ada di kepala
    (dicek 2026-12-09, 25 faktur), jadi menjumlahkan baris selalu benar.

    Cetakan sebagian ditandai di dokumennya - nomor, catatan, dan nilai faktur
    seluruhnya ikut tertulis supaya tidak bisa disangka faktur utuh.
    """
    from models.finance import Account

    ccy = (inv.currency or 'IDR').upper()
    symbols = {'IDR': 'Rp', 'USD': 'US$', 'EUR': 'EUR', 'CNY': 'CNY', 'JPY': 'JPY', 'SGD': 'S$'}
    words_name = {'IDR': 'rupiah', 'USD': 'dolar Amerika Serikat', 'EUR': 'euro', 'CNY': 'yuan', 'JPY': 'yen', 'SGD': 'dolar Singapura'}

    def money(v):
        n = float(v or 0)
        decimals = 2 if (ccy != 'IDR' or n != int(n)) else 0
        txt = f'{n:,.{decimals}f}'.replace(',', '_').replace('.', ',').replace('_', '.')
        return f'{symbols.get(ccy, ccy)} {txt}'

    def fmt_date(d):
        return d.strftime('%d-%m-%Y') if d else ''

    supplier = inv.supplier
    po = inv.purchase_order
    dipilih = set(int(x) for x in item_ids) if item_ids else None
    terpakai = [it for it in inv.items if dipilih is None or it.id in dipilih]
    if dipilih is not None and not terpakai:
        raise ValueError('Pilih minimal satu barang untuk dicetak')
    sebagian = dipilih is not None and len(terpakai) < len(list(inv.items))

    line_items, dpp, tax = [], 0.0, 0.0
    for item in terpakai:
        base = float(item.quantity or 0) * float(item.unit_price or 0) - float(item.discount_amount or 0)
        dpp += base
        tax += float(item.tax_amount or 0)
        master = (item.product.name if item.product else (item.material.name if getattr(item, 'material', None) else ''))
        line_items.append({
            'no': len(line_items) + 1,
            'code': (item.product.code if item.product else (getattr(item.material, 'code', '') if getattr(item, 'material', None) else ((db.session.get(Account, item.account_id).account_code if item.account_id and db.session.get(Account, item.account_id) else '')))),
            'item_name': (item.description or master) + (('\n' + item.notes.strip()) if (item.notes or '').strip() else ''),
            'quantity': float(item.quantity or 0), 'uom': item.uom or '',
            'unit_price_text': money(item.unit_price), 'subtotal_text': money(base),
        })
    total_faktur = float(inv.total_amount or 0)
    if sebagian:
        # Angka cetakan sebagian dihitung dari baris terpilih saja. Potongan di
        # tingkat faktur tidak ikut - potongan itu milik faktur utuh, membaginya
        # ke sebagian baris berarti mengarang angka.
        total = dpp + tax
        potongan = 0.0
    else:
        total = total_faktur
        tax = tax or float(inv.tax_amount or 0)
        potongan = float(inv.discount_amount or 0)
    contact = ' | '.join(x for x in [
        f'Attn: {supplier.contact_person}' if supplier and supplier.contact_person else '',
        f'Telp: {supplier.phone or supplier.mobile}' if supplier and (supplier.phone or supplier.mobile) else '',
        supplier.email if supplier and supplier.email else ''] if x)
    # Faktur pembelian tidak punya kolom penyetuju sendiri; namanya dari pengaturan.
    _pi_penyetuju = _setelan_nama(('general.doc_approver_name', 'general.doc_approver_title'),
                                  ('general.po_approver_name', 'general.po_approver_title'))
    document_data = {
        'document_number': inv.invoice_number,
        'hdr_no': f'No. {inv.invoice_number}',
        'hdr_date': f'Tanggal: {fmt_date(inv.invoice_date)}',
        'hdr_extra': (f'Mata Uang: {ccy}' if not sebagian
                      else f'Mata Uang: {ccy} | CETAKAN SEBAGIAN: {len(terpakai)} dari {len(list(inv.items))} baris'),
        'document_date': fmt_date(inv.invoice_date),
        'due_date': fmt_date(inv.due_date),
        'supplier_invoice_number': inv.supplier_invoice_number or '',
        'supplier_invoice_date': fmt_date(inv.supplier_invoice_date),
        'po_number': po.po_number if po else '',
        'supplier_name': supplier.company_name if supplier else '',
        'supplier_address': getattr(supplier, 'address', '') or '' if supplier else '',
        'supplier_contact': contact,
        'supplier_tax_id': (f'NPWP: {supplier.tax_id}' if supplier and getattr(supplier, 'tax_id', None) else ''),
        'notes': ((inv.notes or '') if not sebagian else
                  ((inv.notes + '\n') if (inv.notes or '').strip() else '')
                  + f'CETAKAN SEBAGIAN - {len(terpakai)} dari {len(list(inv.items))} baris faktur ini. '
                    f'Nilai faktur seluruhnya {money(total_faktur)}.'),
        'subtotal_label': 'Subtotal', 'tax_label': 'PPN',
        'subtotal_text': money(dpp), 'discount_text': money(potongan), 'tax_text': money(tax), 'total_text': money(total),
        'terbilang': (_terbilang(total).strip().capitalize() + ' ' + words_name.get(ccy, ccy)) if total >= 1 else f'Nol {words_name.get(ccy, ccy)}',
        'line_items': line_items,
        # Kolom "Dibuat oleh" dikosongkan untuk ditulis tangan: yang menginput
        # faktur sekarang bukan staf Finance (Pak Giwa membantu), 2026-12-18.
        'prepared_by_name': '',
        'prepared_by_title': '',
        'approved_by_name': _pi_penyetuju[0],
        'approved_by_title': _pi_penyetuju[1],
        'company': get_company_context(),
        'cetakan_sebagian': bool(sebagian),
        'jumlah_baris_dicetak': len(terpakai),
        'jumlah_baris_faktur': len(list(inv.items)),
    }
    return document_data


def generate_purchase_invoice_document(invoice_id, user_id, item_ids=None):
    """Printable Faktur Pembelian (purchase invoice)."""
    from models.finance import Invoice

    inv = db.session.get(Invoice, invoice_id)
    if not inv or inv.invoice_type != 'purchase':
        raise ValueError('Faktur pembelian tidak ditemukan')

    supplier = inv.supplier
    document_data = build_purchase_invoice_document_data(inv, user_id, item_ids)
    sebagian = document_data.get('cetakan_sebagian')
    template = ensure_default_template(user_id, 'purchase_invoice')
    document = Document(
        document_number=generate_number('DOC-PI', Document, 'document_number'),
        document_title=(f'Faktur Pembelian {inv.invoice_number} - {supplier.company_name if supplier else ""}'
                        + (f' (sebagian: {document_data["jumlah_baris_dicetak"]}'
                           f'/{document_data["jumlah_baris_faktur"]} baris)' if sebagian else '')),
        document_type='purchase_invoice',
        template_version_id=template.current_version_id,
        document_data=document_data,
        reference_type='purchase_invoice', reference_id=inv.id, reference_number=inv.invoice_number,
        status='generated', created_by=user_id)
    document.html_content = render_template_version_to_html(template.current_version, document_data)
    db.session.add(document)
    db.session.flush()
    db.session.add(DocumentLog(
        document_id=document.id, activity_type='auto_generated',
        activity_description=(f'Faktur pembelian {inv.invoice_number} dicetak'
                              + (f' - sebagian, {document_data["jumlah_baris_dicetak"]} dari '
                                 f'{document_data["jumlah_baris_faktur"]} baris' if sebagian else '')),
        user_id=user_id))
    db.session.commit()
    return document


def generate_three_way_match_document(invoice_id, user_id):
    """Cetak hasil pencocokan 3 arah (PO, penerimaan barang, faktur) sebagai dokumen lanskap."""
    from models.finance import Invoice
    from routes.purchase_invoice import _compute_three_way_match

    inv = db.session.get(Invoice, invoice_id)
    if not inv or inv.invoice_type != 'purchase':
        raise ValueError('Faktur pembelian tidak ditemukan')
    m = _compute_three_way_match(inv)
    ccy = (inv.currency or 'IDR').upper()
    symbols = {'IDR': 'Rp', 'USD': 'US$', 'EUR': 'EUR', 'CNY': 'CNY', 'JPY': 'JPY', 'SGD': 'S$'}

    def money(v):
        n = float(v or 0)
        txt = f'{n:,.{2 if (ccy != "IDR" or n != int(n)) else 0}f}'.replace(',', '_').replace('.', ',').replace('_', '.')
        return f'{symbols.get(ccy, ccy)} {txt}'

    overall_text = {'matched': 'Cocok', 'discrepancy': 'Ada selisih', 'missing_grn': 'GRN belum ada'}.get(m['overall_status'], m['overall_status'])
    from models.purchasing import PurchaseOrderItem
    for l in m['lines']:
        if not (l.get('item_name') or '').strip():
            poi = db.session.get(PurchaseOrderItem, l['po_item_id'])
            l['item_name'] = (poi.description or (poi.material.name if poi and poi.material else '') or (poi.product.name if poi and poi.product else '')) if poi else ''
    rows = []
    for i, l in enumerate(m['lines'], 1):
        diffs = []
        if abs(l['price_variance']) > 0.01:
            diffs.append(f"Harga {('+' if l['price_variance'] > 0 else '')}{money(l['price_variance'])}")
        if abs(l['qty_vs_grn']) > 0.001:
            diffs.append(f"Qty {('+' if l['qty_vs_grn'] > 0 else '')}{l['qty_vs_grn']:g} vs GRN")
        rows.append({
            'no': i, 'item_name': l['item_name'], 'uom': l['uom'] or '', 'po_qty': l['po_qty'], 'po_price_text': money(l['po_price']),
            'grn_qty': l['grn_accepted'], 'inv_qty': l['inv_qty'], 'inv_price_text': money(l['inv_price']), 'inv_total_text': money(l['inv_total']),
            'diff_text': '; '.join(diffs) or '-', 'status_text': {'matched': 'Cocok', 'discrepancy': 'Selisih'}.get(l['status'], l['status']),
        })
    notes = '\n'.join(f"{r['item_name']}: " + ' | '.join(l['issues']) for r, l in zip(rows, m['lines']) if l['issues'])
    d = lambda x: x.strftime('%d-%m-%Y') if x else ''
    _pencetak = db.session.get(User, user_id)
    _tw_penyetuju = _setelan_nama(('general.doc_approver_name', 'general.doc_approver_title'),
                                  ('general.po_approver_name', 'general.po_approver_title'))
    document_data = {
        'document_number': inv.invoice_number,
        'hdr_no': f'No. Faktur {inv.invoice_number}',
        'hdr_date': f'Tanggal: {d(inv.invoice_date)}',
        'hdr_extra': f'PO: {m["po_number"]}',
        'invoice_number': inv.invoice_number, 'po_number': m['po_number'], 'overall_text': overall_text,
        'supplier_name': m['supplier_name'] or '',
        'summary_line': f"{m['grn_count']} dokumen penerimaan barang | Mata uang {ccy}",
        'lines': rows, 'notes': notes,
        'po_total_text': money(m['po_total_invoiced']), 'invoice_subtotal_text': money(m['invoice_subtotal']),
        'value_diff_text': money(m['invoice_subtotal'] - m['po_total_invoiced']),
        'prepared_by_name': _nama_user(inv.created_by_user or _pencetak),
        'prepared_by_title': ((inv.created_by_user or _pencetak).position or '') if (inv.created_by_user or _pencetak) else '',
        'checked_by_name': _nama_user(_pencetak),
        'checked_by_title': (_pencetak.position or '') if _pencetak else '',
        'approved_by_name': _tw_penyetuju[0],
        'approved_by_title': _tw_penyetuju[1],
        'company': get_company_context(),
    }
    template = ensure_default_template(user_id, 'three_way_match')
    document = Document(
        document_number=generate_number('DOC-3WM', Document, 'document_number'),
        document_title=f'Pencocokan 3 Arah {inv.invoice_number}', document_type='three_way_match',
        template_version_id=template.current_version_id, document_data=document_data,
        reference_type='purchase_invoice', reference_id=inv.id, reference_number=inv.invoice_number,
        status='generated', created_by=user_id)
    document.html_content = render_template_version_to_html(template.current_version, document_data)
    db.session.add(document)
    db.session.flush()
    db.session.add(DocumentLog(document_id=document.id, activity_type='auto_generated',
                               activity_description=f'Pencocokan 3 arah {inv.invoice_number} dicetak', user_id=user_id))
    db.session.commit()
    return document


def generate_grn_document(grn_id, user_id, detail=False):
    """Cetak penerimaan barang. detail=True: satu baris per nomor batch; False: satu baris per barang (batch diringkas)."""
    from models.purchasing import GoodsReceivedNote

    grn = db.session.get(GoodsReceivedNote, grn_id)
    if not grn:
        raise ValueError('GRN tidak ditemukan')

    def name_of(i):
        return (i.item_name or (i.po_item.description if i.po_item and i.po_item.description else None)
                or (i.material.name if i.material else None) or (i.product.name if i.product else None) or '')

    def fmt(n):
        n = float(n or 0)
        return f'{n:,.3f}'.rstrip('0').rstrip('.').replace(',', '_').replace('.', ',').replace('_', '.')

    from routes.purchasing import _display_qty
    groups = {}
    for it in grn.items:
        key = it.po_item_id or (it.material_id, it.product_id, name_of(it))
        groups.setdefault(key, []).append(it)
    rows, n = [], 0
    for items in groups.values():
        if detail:
            for it in items:
                n += 1
                dq, du, _f = _display_qty(it)
                rows.append({'no': n, 'item_name': name_of(it), 'uom': du, 'qty': dq, 'batch_text': it.batch_number or '-'})
        else:
            n += 1
            batches = [b for b in dict.fromkeys(i.batch_number for i in items) if b]
            disp = [_display_qty(i) for i in items]
            same = len({d[1] for d in disp}) == 1
            rows.append({'no': n, 'item_name': name_of(items[0]), 'uom': disp[0][1] if same else items[0].uom,
                         'qty': sum(d[0] for d in disp) if same else sum(float(i.quantity_received or 0) for i in items),
                         'batch_text': (batches[0] if len(batches) == 1 else (f'{len(batches)} batch' if batches else '-'))})
    total = sum(r['qty'] for r in rows)
    d = lambda x: x.strftime('%d-%m-%Y') if x else ''
    document_data = {
        'document_number': grn.grn_number,
        'hdr_no': f'No. {grn.grn_number}', 'hdr_date': f'Tanggal Terima: {d(grn.receipt_date)}',
        'hdr_extra': 'Rincian per nomor batch' if detail else '',
        'supplier_name': grn.supplier.company_name if grn.supplier else '',
        'summary_line': f'Status {grn.status}' + (f' | {len(rows)} baris' if rows else ''),
        'po_number': grn.purchase_order.po_number if grn.purchase_order else 'Tanpa PO',
        'delivery_note': grn.delivery_note_number or '-', 'supplier_invoice_number': grn.supplier_invoice_number or '-',
        'vehicle_driver': ' / '.join(x for x in [grn.vehicle_number, grn.driver_name] if x) or '-',
        'lines': rows, 'total_qty_text': fmt(total), 'notes': grn.notes or '',
        'company': get_company_context(),
    }
    template = ensure_default_template(user_id, 'grn')
    document = Document(
        document_number=generate_number('DOC-GRN', Document, 'document_number'),
        document_title=f'Penerimaan Barang {grn.grn_number}' + (' (rincian batch)' if detail else ''), document_type='grn',
        template_version_id=template.current_version_id, document_data=document_data,
        reference_type='grn', reference_id=grn.id, reference_number=grn.grn_number, status='generated', created_by=user_id)
    document.html_content = render_template_version_to_html(template.current_version, document_data)
    db.session.add(document)
    db.session.flush()
    db.session.add(DocumentLog(document_id=document.id, activity_type='auto_generated',
                               activity_description=f'GRN {grn.grn_number} dicetak' + (' (rincian batch)' if detail else ''), user_id=user_id))
    db.session.commit()
    return document


def generate_purchase_requisition_document(pr_id, user_id):
    """Cetak Bon Permintaan Pembelian (Purchase Request)."""
    from models.purchasing import PurchaseRequisition

    pr = db.session.get(PurchaseRequisition, pr_id)
    if not pr:
        raise ValueError('Permintaan pembelian tidak ditemukan')

    def fmt(n):
        return f'{float(n or 0):,.3f}'.rstrip('0').rstrip('.').replace(',', '_').replace('.', ',').replace('_', '.')

    d = lambda x: x.strftime('%d-%m-%Y') if x else '-'
    rows = []
    for i, it in enumerate(pr.items, 1):
        master = (it.material.name if it.material else (it.product.name if it.product else ''))
        rows.append({'no': i, 'code': it.item_code or (it.material.code if it.material else (it.product.code if it.product else '')),
                     'item_name': it.item_name or master, 'quantity': float(it.quantity or 0), 'uom': it.uom, 'notes': it.notes or '',
                     'qty_text': f'{fmt(it.quantity)} {it.uom}'.strip()})
    names = {}
    for st in pr.approval_steps:
        if st.kind:
            u = st.assigned_user or st.approver
            names[st.kind] = (u.full_name or u.username) if u else ''
    if not names:
        from utils.pr_approval import get_chain
        for link in get_chain():
            u = db.session.get(User, link['user_id'])
            names[link['kind']] = (u.full_name or u.username) if u else ''
    labels = {'low': 'Rendah', 'normal': 'Normal', 'high': 'Tinggi', 'urgent': 'Mendesak'}
    status = {'draft': 'Draf', 'submitted': 'Diajukan', 'approved': 'Disetujui', 'rejected': 'Ditolak', 'converted': 'Jadi PO', 'partially_converted': 'Sebagian jadi PO'}
    document_data = {
        'document_number': pr.pr_number, 'hdr_no': f'No. {pr.pr_number}', 'hdr_date': f'Tanggal: {d(pr.request_date)}', 'hdr_extra': '',
        'requester_name': (pr.requester.full_name or pr.requester.username) if pr.requester else '',
        'department_line': f'Departemen: {pr.department}' if pr.department else '',
        'purpose': pr.purpose or '', 'request_date': d(pr.request_date), 'required_date': d(pr.required_date),
        'priority_label': labels.get(pr.priority, pr.priority or ''), 'status_label': status.get(pr.status, pr.status or ''),
        'mengetahui_name': names.get('mengetahui', ''), 'menyetujui_name': names.get('menyetujui', ''),
        'bagian': pr.department or '', 'bpp_no': pr.pr_number, 'tanggal_text': d(pr.request_date), 'kepada': 'Purchasing',
        'lines': rows, 'notes': pr.notes or '', 'company': get_company_context(),
    }
    template = ensure_default_template(user_id, 'purchase_requisition')
    document = Document(
        document_number=generate_number('DOC-PR', Document, 'document_number'),
        document_title=f'Bon Permintaan Pembelian {pr.pr_number}', document_type='purchase_requisition',
        template_version_id=template.current_version_id, document_data=document_data,
        reference_type='purchase_requisition', reference_id=pr.id, reference_number=pr.pr_number, status='generated', created_by=user_id)
    document.html_content = render_template_version_to_html(template.current_version, document_data)
    db.session.add(document)
    db.session.flush()
    db.session.add(DocumentLog(document_id=document.id, activity_type='auto_generated',
                               activity_description=f'Bon permintaan pembelian {pr.pr_number} dicetak', user_id=user_id))
    db.session.commit()
    return document


def _qty_isian(dasar, uom, entered_qty, entered_uom):
    """'2 ROL (16.000 PCS)' bila diisi dalam satuan lain; selain itu '16.000 PCS'."""
    if entered_uom and entered_qty is not None:
        return f'{_angka_satuan(entered_qty, entered_uom)} ({_angka_satuan(dasar, uom)})'
    return _angka_satuan(dasar, uom)


def _angka_satuan(nilai, uom=''):
    """"8.000 PCS", atau "-" kalau memang belum ada angkanya.

    Nol DITULIS sebagai 0, bukan "-": di kartu gudang nol itu angka yang
    berarti (habis), sedangkan "-" berarti belum diisi.
    """
    if nilai is None:
        return '-'
    teks = f'{float(nilai):,.3f}'.rstrip('0').rstrip('.')
    teks = teks.replace(',', '_').replace('.', ',').replace('_', '.')
    return f'{teks} {uom}'.strip()


def generate_material_issue_document(issue_id, user_id):
    """Cetak Permintaan Barang - meniru bon kertas FRM-PIC-06."""
    from models.material_issue import MaterialIssue
    from models.warehouse import WarehouseZone
    from routes.material_issue import _stok_data

    mi = db.session.get(MaterialIssue, issue_id)
    if not mi:
        raise ValueError('Permintaan barang tidak ditemukan')

    d = lambda x: x.strftime('%d-%m-%Y') if x else '-'
    zona = lambda zid: (db.session.get(WarehouseZone, zid).name
                        if zid and db.session.get(WarehouseZone, zid) else '-')

    rows = []
    for i, it in enumerate(mi.items, 1):
        stok = _stok_data(it)
        rows.append({
            'no': i,
            'item_name': it.description or (it.material.name if it.material else ''),
            'specification': it.specification or '',
            'qty_text': _qty_isian(it.required_quantity, it.uom, it.entered_qty, it.entered_uom),
            'opening_text': _angka_satuan(stok['opening_balance']),
            'issued_text': _angka_satuan(stok['issued_quantity']),
            'closing_text': _angka_satuan(stok['closing_balance']),
        })

    status = {'pending': 'Menunggu persetujuan', 'approved': 'Disetujui',
              'partial': 'Sebagian dikeluarkan', 'issued': 'Sudah dikeluarkan',
              'cancelled': 'Dibatalkan'}
    document_data = {
        'document_number': mi.issue_number,
        'tanggal_text': d(mi.issue_date),
        # Kolom tanda tangan bon kertas dibiarkan KOSONG - yang menekan tombol di
        # sistem (biasanya akun admin/gudang) bukan orang yang menandatangani.
        # Dulu nama admin tercetak di semua kolom (keluhan pemilik 2026-12-14).
        'requester_name': '',
        'approver_name': '',
        'issuer_name': '',
        'from_zone': zona(mi.from_zone_id), 'to_zone': zona(mi.to_zone_id),
        'wo_number': mi.work_order.wo_number if mi.work_order else '-',
        'status_label': status.get(mi.status, mi.status or ''),
        'lines': rows, 'notes': mi.notes or '', 'company': get_company_context(),
    }
    template = ensure_default_template(user_id, 'material_issue')
    document = Document(
        document_number=generate_number('DOC-MI', Document, 'document_number'),
        document_title=f'Permintaan Barang {mi.issue_number}',
        document_type='material_issue', template_version_id=template.current_version_id,
        document_data=document_data, reference_type='material_issue', reference_id=mi.id,
        reference_number=mi.issue_number, status='generated', created_by=user_id)
    document.html_content = render_template_version_to_html(template.current_version, document_data)
    db.session.add(document)
    db.session.flush()
    db.session.add(DocumentLog(document_id=document.id, activity_type='auto_generated',
                               activity_description=f'Permintaan Barang {mi.issue_number} dicetak',
                               user_id=user_id))
    db.session.commit()
    return document


def generate_stock_transfer_document(transfer_id, user_id):
    """Cetak Pemindahan Barang - surat serah terima antar gudang."""
    from models.stock_transfer import StockTransfer
    from models.warehouse import WarehouseLocation

    t = db.session.get(StockTransfer, transfer_id)
    if not t:
        raise ValueError('Pemindahan barang tidak ditemukan')

    d = lambda x: x.strftime('%d-%m-%Y') if x else '-'

    def lokasi(loc_id):
        loc = db.session.get(WarehouseLocation, loc_id) if loc_id else None
        if not loc:
            return '-'
        # Nama gudangnya saja: tiap gudang punya satu lokasi, dan "nama / kode"
        # kepanjangan sampai terpotong di kotak DARI/KE (2026-12-14).
        return loc.zone.name if loc.zone else loc.location_code

    def pihak(loc_id):
        """'Produksi' bila lokasinya Area Produksi, selain itu 'Gudang'."""
        loc = db.session.get(WarehouseLocation, loc_id) if loc_id else None
        return 'Produksi' if (loc and loc.zone and loc.zone.zone_type == 'production') else 'Gudang'

    rows = []
    for i, l in enumerate(t.lines, 1):
        # Barisnya menyimpan kode & nama barangnya sendiri (disalin saat
        # pemindahan dibuat), jadi tidak perlu menengok master - nama yang
        # tercetak pun tetap nama saat barang itu dipindahkan.
        rows.append({
            'no': i, 'item_code': l.item_code or '', 'item_name': l.item_name or '',
            'batch_number': l.batch_number or '-',
            'qty_text': _qty_isian(l.quantity, l.uom, l.entered_qty, l.entered_uom),
            # Belum diterima ditulis "-", bukan 0: nol berarti ditolak semua,
            # sedangkan belum diterima berarti barangnya masih di jalan.
            'received_text': (_angka_satuan(l.received_quantity, l.uom)
                              if float(l.received_quantity or 0) else '-'),
        })

    status = {'draft': 'Draf - belum dikirim', 'shipped': 'Dikirim',
              'partial': 'Diterima sebagian', 'received': 'Diterima seluruhnya',
              'cancelled': 'Dibatalkan', 'returned': 'Dikembalikan'}
    document_data = {
        'document_number': t.transfer_number, 'tanggal_text': d(t.transfer_date),
        'source_number': t.source_number or '-',
        'from_location': lokasi(t.from_location_id), 'to_location': lokasi(t.to_location_id),
        # Yang tercetak BAGIANNYA, bukan nama akun yang menekan tombol (dulu
        # nama admin di semua kolom). Pemilik 2026-12-14: "yang membuat gudang
        # dan yang menerima produksi". Tanda tangan & nama ditulis tangan.
        'shipped_by': pihak(t.from_location_id),
        'received_by': pihak(t.to_location_id),
        'status_label': status.get(t.status, t.status or ''),
        'lines': rows, 'notes': t.notes or '', 'company': get_company_context(),
    }
    template = ensure_default_template(user_id, 'stock_transfer')
    document = Document(
        document_number=generate_number('DOC-ST', Document, 'document_number'),
        document_title=f'Pemindahan Barang {t.transfer_number}',
        document_type='stock_transfer', template_version_id=template.current_version_id,
        document_data=document_data, reference_type='stock_transfer', reference_id=t.id,
        reference_number=t.transfer_number, status='generated', created_by=user_id)
    document.html_content = render_template_version_to_html(template.current_version, document_data)
    db.session.add(document)
    db.session.flush()
    db.session.add(DocumentLog(document_id=document.id, activity_type='auto_generated',
                               activity_description=f'Pemindahan Barang {t.transfer_number} dicetak',
                               user_id=user_id))
    db.session.commit()
    return document


def generate_reimbursement_document(reimb_id, user_id):
    """Cetak Bukti Reimbursement. Wajib ada untuk arsip dan pembayaran."""
    from models.expense import Reimbursement
    from models.finance import Account
    from utils.reimb_approval import get_chain

    r = db.session.get(Reimbursement, reimb_id)
    if not r:
        raise ValueError('Reimbursement tidak ditemukan')
    if r.status != 'paid':
        raise PermissionError('Bukti reimbursement hanya bisa dicetak setelah reimbursement dibayar.')
    d = lambda x: x.strftime('%d-%m-%Y') if x else ''
    rows = []
    for i, e in enumerate(r.expenses, 1):
        rows.append({'no': i, 'tanggal': d(e.expense_date), 'kategori': e.expense_category or '', 'uraian': e.description or '', 'jumlah': float(e.amount or 0)})
    total = float(r.total_amount or 0)
    names = {}
    for st in r.approval_steps:
        u = st.approver or st.assigned_user
        names[st.kind] = (u.full_name or u.username) if u else ''
    if not names:
        for link in get_chain():
            u = db.session.get(User, link['user_id'])
            names[link['kind']] = (u.full_name or u.username) if u else ''
    acc = db.session.get(Account, r.paid_from_account_id) if r.paid_from_account_id else None
    payer = db.session.get(User, r.paid_by) if r.paid_by else None
    period = ' s/d '.join(x for x in [d(r.reimbursement_period_start), d(r.reimbursement_period_end)] if x)
    document_data = {
        'document_number': r.reimbursement_number, 'hdr_no': f'No. {r.reimbursement_number}',
        'hdr_date': f'Tanggal: {d(r.created_at)}', 'hdr_extra': '',
        'employee_name': r.employee_name or '', 'bank_line': ' | '.join(x for x in [r.payment_method, r.bank_name, r.bank_account_number, r.bank_account_name] if x),
        'period_text': period or '-', 'paid_from': f'{acc.account_code} {acc.account_name}' if acc else '-',
        'paid_date_text': d(r.paid_date) or '-', 'payment_reference': r.payment_reference or '-',
        'lines': rows, 'total_amount': total,
        'terbilang': (_terbilang(total).strip().capitalize() + ' rupiah') if total >= 1 else 'Nol rupiah',
        'mengetahui_name': names.get('mengetahui', ''), 'menyetujui_name': names.get('menyetujui', ''),
        'payer_name': (payer.full_name or payer.username) if payer else '', 'notes': r.notes or '', 'company': get_company_context(),
    }
    template = ensure_default_template(user_id, 'reimbursement')
    document = Document(
        document_number=generate_number('DOC-RMB', Document, 'document_number'),
        document_title=f'Bukti Reimbursement {r.reimbursement_number}', document_type='reimbursement',
        template_version_id=template.current_version_id, document_data=document_data,
        reference_type='reimbursement', reference_id=r.id, reference_number=r.reimbursement_number, status='generated', created_by=user_id)
    document.html_content = render_template_version_to_html(template.current_version, document_data)
    db.session.add(document)
    db.session.flush()
    db.session.add(DocumentLog(document_id=document.id, activity_type='auto_generated',
                               activity_description=f'Bukti reimbursement {r.reimbursement_number} dicetak', user_id=user_id))
    db.session.commit()
    return document


def build_so_document_data(so, printed_by=None, dengan_harga=True):
    """Isi cetakan Pesanan Penjualan. Rupiah saja - SO memang selalu IDR.

    `dengan_harga=False` untuk cetakan produksi: harga dan seluruh angka
    rupiah TIDAK ikut dimasukkan ke data dokumennya sama sekali - bukan
    sekadar disembunyikan di tata letak. Dengan begitu mengubah tata letak,
    menyalin dokumennya, atau membaca datanya mentah-mentah tetap tidak
    memunculkan harga (keputusan 2026-12-02: produksi tidak boleh melihat
    harga jual).
    """
    from models.sales import SalesOrderCustomerPO

    pelanggan = so.customer

    def rp(v):
        n = float(v or 0)
        desimal = 2 if n != int(n) else 0
        teks = f'{n:,.{desimal}f}'.replace(',', '_').replace('.', ',').replace('_', '.')
        return f'Rp {teks}'

    def tgl(d):
        return d.strftime('%d-%m-%Y') if d else ''

    # Diurutkan per PO pelanggan dulu, baru nomor baris: MBF/Octenic memecah
    # satu pesanan jadi beberapa PO dan minta qty-nya dirinci ke bawah per PO,
    # bukan satu baris gabungan dengan nomor-nomor PO di pojok kanan atas
    # (Pak Hizkia, 2026-12-02). Baris tanpa nomor PO ditaruh paling akhir.
    #
    # Sejak 15 Des qty lintas PO dijumlahkan jadi SATU baris per produk dan
    # rinciannya dicetak sebagai keterangan di bawah nama barang ("keterangan
    # dipisah, jumlahnya jadi satu"). Baris gabungan diurut menurut PO
    # pertamanya; kolom No. PO-nya berisi jumlah PO.
    def qty_teks(v):
        n = float(v or 0)
        desimal = 2 if n != int(n) else 0
        return f'{n:,.{desimal}f}'.replace(',', '_').replace('.', ',').replace('_', '.')

    def po_kunci(x):
        if x.po_rincian:
            return min((r.get('po_number') or '') for r in x.po_rincian)
        return x.customer_po_number or ''

    termasuk = so.tax_mode == 'include'
    baris = []
    urut = sorted(so.items, key=lambda x: (po_kunci(x) == '', po_kunci(x), x.line_number or 0))
    po_sebelumnya = object()
    for it in urut:
        nama = (it.product.name if it.product else '') or (it.description or '')
        if it.po_rincian:
            nama += ''.join(f"\nPO {r.get('po_number')}: {qty_teks(r.get('qty'))} {it.uom or ''}".rstrip()
                            for r in it.po_rincian)
        if (it.notes or '').strip():
            nama += '\n' + it.notes.strip()
        po_ini = f'{len(it.po_rincian)} PO' if it.po_rincian else (it.customer_po_number or '')
        satu = {
            'no': len(baris) + 1,
            'code': it.product.code if it.product else '',
            'item_name': nama,
            'quantity': float(it.quantity or 0),
            'uom': it.uom or '',
            # Nomornya hanya dicetak di baris pertama tiap PO - baris berikutnya
            # dikosongkan supaya kelompoknya terbaca sebagai satu blok.
            'po_number': '' if po_ini == po_sebelumnya else po_ini,
        }
        po_sebelumnya = po_ini
        if dengan_harga:
            satu['unit_price_text'] = rp(it.unit_price)
            # Sebelum PPN dan diskon, supaya kolomnya berjumlah sama dengan
            # Subtotal; diskon dan PPN punya barisnya sendiri di bawah.
            # Harga termasuk PPN ditulis apa adanya: qty x harga.
            satu['subtotal_text'] = rp(float(it.quantity or 0) * float(it.unit_price or 0) if termasuk
                                       else float(it.total_price or 0) - float(it.tax_amount or 0)
                                       + float(it.discount_amount or 0))
        baris.append(satu)
    ongkir = float(so.shipping_cost or 0)
    ongkir_dpp = ongkir - (float(so.shipping_tax_amount or 0) if termasuk else 0)
    if dengan_harga and ongkir:
        baris.append({'no': len(baris) + 1, 'code': '', 'item_name': 'Ongkos kirim', 'quantity': 1,
                      'uom': '', 'po_number': '', 'unit_price_text': rp(ongkir), 'subtotal_text': rp(ongkir)})

    # Satu SO bisa melayani beberapa PO pelanggan - semuanya dicetak, karena
    # nomor itulah yang disebut pelanggan saat menagih (lihat SalesOrderCustomerPO).
    nomor_po = [p.po_number for p in sorted(so.customer_pos, key=lambda x: x.po_number)]
    if not nomor_po and so.customer_po_number:
        nomor_po = [so.customer_po_number]

    kontak = ' | '.join(x for x in [
        f'Attn: {pelanggan.contact_person}' if pelanggan and pelanggan.contact_person else '',
        f'Telp: {pelanggan.phone}' if pelanggan and getattr(pelanggan, 'phone', None) else '',
        pelanggan.email if pelanggan and getattr(pelanggan, 'email', None) else '',
    ] if x)

    total = float(so.total_amount or 0)
    data = {
        'document_number': so.order_number,
        'hdr_no': f'No. {so.order_number}',
        'hdr_date': f'Tanggal: {tgl(so.order_date)}',
        'hdr_extra': f"Status: {so.status or ''}",
        'document_date': tgl(so.order_date),
        'customer_name': pelanggan.company_name if pelanggan else '',
        'customer_address': ', '.join(x for x in [getattr(pelanggan, 'billing_address', None),
                                                  getattr(pelanggan, 'city', None)] if x) if pelanggan else '',
        'customer_contact': kontak,
        'customer_tax_id': f'NPWP: {pelanggan.tax_id}' if pelanggan and getattr(pelanggan, 'tax_id', None) else '',
        'customer_po_number': ', '.join(nomor_po),
        'required_date': tgl(so.required_date),
        'payment_terms': so.payment_terms or '',
        'delivery_address': so.delivery_address or '',
        'notes': so.notes or '',
        'line_items': baris,
        'prepared_by_name': _nama_user(printed_by),
        'prepared_by_title': (printed_by.position or '') if printed_by else '',
        'company': get_company_context(),
    }
    if dengan_harga:
        # Dijumlahkan dari baris: kolom kepala SO sebelum 15 Des berisi 0.
        tarif = {float(it.tax_percent or 0) for it in so.items}
        pajak = sum(float(it.tax_amount or 0) for it in so.items) + float(so.shipping_tax_amount or 0)
        data.update({
            'subtotal_label': 'DPP' if termasuk else 'Subtotal',
            'subtotal_text': rp(float(so.subtotal or 0) + ongkir_dpp),
            'discount_text': rp(sum(float(it.discount_amount or 0) for it in so.items)),
            'tax_label': (f'PPN {min(tarif):g}%' if len(tarif) == 1 and min(tarif) > 0 and not ongkir else 'PPN')
                         + (' (termasuk)' if termasuk else ''),
            'tax_text': rp(pajak),
            'sembunyikan_baris': [] if pajak else ['tax_text'],
            'total_text': rp(total),
            'tax_note': 'Harga sudah termasuk PPN.' if termasuk else '',
            'terbilang': (_terbilang(total).strip().capitalize() + ' rupiah') if total >= 1 else 'Nol rupiah',
        })
    return data


def generate_sales_order_document(so_id, user_id, untuk_produksi=False):
    """Cetakan Pesanan Penjualan - konfirmasi pesanan untuk pelanggan.

    Sebelum ini SO memang tidak bisa dicetak sama sekali: yang ada cuma Surat
    Jalan dan Faktur, dua-duanya dokumen sesudah barang/tagihan - tidak ada
    satu pun yang menyatakan pesanannya diterima (2026-12-02).
    """
    from models.sales import SalesOrder

    so = db.session.get(SalesOrder, so_id)
    if not so:
        raise ValueError('Sales Order not found')

    jenis = 'sales_order_produksi' if untuk_produksi else 'sales_order'
    template = ensure_default_template(user_id, jenis)
    doc_number = generate_number('DOC-SO', Document, 'document_number')
    data = build_so_document_data(so, printed_by=db.session.get(User, user_id) if user_id else None,
                                  dengan_harga=not untuk_produksi)

    document = Document(
        document_number=doc_number,
        document_title=('Pesanan Penjualan (Produksi) ' if untuk_produksi else 'Pesanan Penjualan ')
                       + so.order_number
                       + (f' - {so.customer.company_name}' if so.customer else ''),
        document_type=jenis,
        template_version_id=template.current_version_id,
        document_data=data,
        reference_type='sales_order',
        reference_id=so.id,
        reference_number=so.order_number,
        status='generated',
        created_by=user_id,
    )
    document.html_content = render_template_version_to_html(template.current_version, data)
    db.session.add(document)
    db.session.flush()
    db.session.add(DocumentLog(
        document_id=document.id, activity_type='auto_generated',
        activity_description=f'Cetakan Pesanan Penjualan {so.order_number}', user_id=user_id))
    db.session.commit()
    return document


def proforma_billing(data):
    """(amount, down payment percent) as printed on a proforma. Those printed
    before 2026-12-24 13:20 stored only the texts, so read the figures back."""
    amount, percent = data.get('billed_amount'), data.get('down_payment_percent')
    if amount is None:
        amount = ''.join(c for c in (data.get('billed_text') or '').split(',')[0] if c.isdigit()) or 0
    if percent is None:
        label = data.get('billed_label') or ''
        percent = label.removeprefix('Uang Muka ').rstrip('%') if label.startswith('Uang Muka ') else 0
    return float(amount), float(percent)


def list_proformas():
    """Every proforma with how far its billing went. Figures are the printed ones;
    the billing state is read live from the order's invoices."""
    from models.finance import Invoice
    from models.sales import SalesOrder

    docs = Document.query.filter_by(document_type='proforma_invoice').order_by(Document.id.desc()).all()
    so_ids = [d.reference_id for d in docs if d.reference_id]
    orders = {o.id: o for o in SalesOrder.query.filter(SalesOrder.id.in_(so_ids or [0]))}
    invoices = {}
    for inv in Invoice.query.filter(Invoice.sales_order_id.in_(so_ids or [0]), Invoice.invoice_type == 'sales',
                                    Invoice.status != 'cancelled').order_by(Invoice.id):
        invoices.setdefault(inv.sales_order_id, []).append(inv)

    rows = []
    for d in docs:
        data = d.document_data or {}
        so = orders.get(d.reference_id)
        billed, percent = proforma_billing(data)
        # A down payment proforma is settled by down payment invoices only.
        related = [i for i in invoices.get(d.reference_id, []) if i.is_down_payment or not percent]
        paid = sum(float(i.paid_amount or 0) for i in related)
        total = sum(float(i.total_amount or 0) for i in related)
        if not so or so.status == 'cancelled':
            state = 'order_cancelled'
        elif not related:
            state = 'no_invoice'
        elif paid >= total - 1:
            state = 'paid'
        else:
            state = 'partly_paid' if paid > 0 else 'invoiced'
        date = data.get('proforma_date') or ''
        rows.append({
            'id': d.id, 'number': d.document_number,
            'date': '-'.join(reversed(date.split('-'))) if date else d.created_at.date().isoformat(),
            'customer_name': data.get('customer_name'), 'customer_po_number': data.get('customer_po_number'),
            'sales_order_id': d.reference_id if so else None, 'order_number': d.reference_number,
            'percent': percent, 'billed_amount': billed,
            'state': state, 'invoice_numbers': [i.invoice_number for i in related],
        })
    return rows


def generate_proforma_document(so_id, user_id, persen=0):
    """Proforma invoice from a sales order: no journal, receivable or tax invoice.

    Billed to the customer on the order. An order keeps one proforma number and
    date; printing again refreshes the contents. `persen` > 0 bills that share
    of the total, PPN included (Giwa, 2026-12-24); 0 bills the whole total.
    """
    from models.finance import SalesAccountSettings
    from models.sales import SalesOrder
    from utils.timezone import get_local_now

    # The row lock keeps two people printing at once from issuing two numbers.
    so = SalesOrder.query.filter_by(id=so_id).with_for_update().first()
    if not so:
        raise ValueError('Sales Order tidak ditemukan')
    if (so.status or '').lower() in ('draft', 'cancelled'):
        raise ValueError('Proforma hanya bisa dibuat dari Sales Order yang sudah disetujui')
    try:
        persen = float(persen or 0)
    except (TypeError, ValueError):
        raise ValueError('Persen uang muka harus angka')
    if not 0 <= persen <= 100:
        raise ValueError('Persen uang muka harus 0 sampai 100')

    document = Document.query.filter_by(document_type='proforma_invoice', reference_type='sales_order',
                                        reference_id=so.id).order_by(Document.id).first()
    tanggal = (document.document_data or {}).get('proforma_date') if document else None
    if not tanggal:
        tanggal = get_local_now().strftime('%d-%m-%Y')
    nomor = document.document_number if document else generate_number('PRO', Document, 'document_number')

    template = ensure_default_template(user_id, 'proforma_invoice')
    data = build_so_document_data(so, printed_by=db.session.get(User, user_id) if user_id else None)
    total = float(so.total_amount or 0)
    sebagian = 0 < persen < 100
    tagihan = round(total * persen / 100) if sebagian else total
    atur = SalesAccountSettings.query.first()
    rekening = (atur.rekening_kwitansi or '').strip() if atur else ''
    data.update({
        'document_number': nomor, 'hdr_no': f'No. {nomor}', 'hdr_date': f'Tanggal: {tanggal}', 'hdr_extra': '',
        'proforma_date': tanggal,
        'payment_terms': SYARAT_BAYAR.get(so.payment_terms or '', so.payment_terms or ''),
        'billed_label': f'Uang Muka {persen:g}%' if sebagian else 'Yang Ditagihkan',
        'billed_text': _rp(tagihan),
        'billed_amount': tagihan,
        'down_payment_percent': persen if sebagian else 0,
        'terbilang': (' '.join(_terbilang(tagihan).split()).capitalize() + ' rupiah') if tagihan >= 1 else 'Nol rupiah',
        'rekening_label': 'Pembayaran dapat ditransfer ke:' if rekening else '',
        'rekening': rekening,
    })
    html = render_template_version_to_html(template.current_version, data)
    judul = f'Proforma Invoice {nomor}' + (f' - {so.customer.company_name}' if so.customer else '')
    baru = document is None
    if baru:
        document = Document(document_number=nomor, document_type='proforma_invoice', document_data=data,
                            reference_type='sales_order', reference_id=so.id, created_by=user_id)
        db.session.add(document)
    document.document_title = judul[:200]
    document.template_version_id = template.current_version_id
    document.document_data = data
    document.html_content = html
    document.reference_number = so.order_number
    document.status = 'generated'
    db.session.flush()
    db.session.add(DocumentLog(
        document_id=document.id, activity_type='auto_generated' if baru else 'regenerated',
        activity_description=f'Proforma {nomor} dari {so.order_number}, ditagihkan {_rp(tagihan)}', user_id=user_id))
    db.session.commit()
    return document


def generate_purchase_order_document(po_id, user_id):
    """Printable Purchase Order."""
    from models.purchasing import PurchaseOrder

    po = db.session.get(PurchaseOrder, po_id)
    if not po:
        raise ValueError('Purchase Order not found')

    # PO bermata uang asing memakai templatenya sendiri - isinya sama persis,
    # hanya bahasanya Inggris (lihat build_po_fx).
    jenis_template = 'purchase_order' if (po.currency or 'IDR').upper() == 'IDR' else 'purchase_order_fx'
    template = ensure_default_template(user_id, jenis_template)
    doc_number = generate_number('DOC-PO', Document, 'document_number')
    document_data = build_po_document_data(po, printed_by=db.session.get(User, user_id) if user_id else None)
    supplier = po.supplier
    document = Document(
        document_number=doc_number,
        document_title=f'PO {po.po_number} - {supplier.company_name if supplier else ""}',
        document_type='purchase_order',
        template_version_id=template.current_version_id,
        document_data=document_data,
        reference_type='purchase_order',
        reference_id=po.id,
        reference_number=po.po_number,
        status='generated',
        created_by=user_id
    )
    document.html_content = render_template_version_to_html(template.current_version, document_data)

    db.session.add(document)
    db.session.flush()

    log = DocumentLog(
        document_id=document.id,
        activity_type='auto_generated',
        activity_description=f'PO document generated from Purchase Order {po.po_number}',
        user_id=user_id
    )
    db.session.add(log)

    db.session.commit()
    return document




_SATUAN = ['', 'satu', 'dua', 'tiga', 'empat', 'lima', 'enam', 'tujuh', 'delapan', 'sembilan', 'sepuluh', 'sebelas']


def refresh_documents_layout(document_type, user_id=None):
    """Re-render already generated documents of one type with the current default
    layout and fresh company header, keeping each document's stored data."""
    template = ensure_default_template(user_id, document_type)
    n = 0
    for doc in Document.query.filter_by(document_type=document_type).all():
        data = dict(doc.document_data or {})
        data['company'] = get_company_context()
        doc.document_data = data
        doc.template_version_id = template.current_version_id
        doc.html_content = render_template_version_to_html(template.current_version, data)
        n += 1
    db.session.commit()
    return n


def refresh_po_documents(user_id=None):
    """Re-render already generated PO documents with the current default layout."""
    from models.purchasing import PurchaseOrder

    template = ensure_default_template(user_id, 'purchase_order')
    n = 0
    for doc in Document.query.filter_by(document_type='purchase_order').all():
        po = db.session.get(PurchaseOrder, doc.reference_id) if doc.reference_id else None
        if not po:
            continue
        data = build_po_document_data(po)
        doc.document_data = data
        doc.template_version_id = template.current_version_id
        doc.html_content = render_template_version_to_html(template.current_version, data)
        n += 1
    db.session.commit()
    return n


_EN_SATUAN = ('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine',
              'ten', 'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen',
              'seventeen', 'eighteen', 'nineteen')
_EN_PULUHAN = ('', '', 'twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety')


def _kata_nilai(total, ccy, asing, words_name):
    """Baris terbilang: bahasa Inggris untuk dokumen bermata uang asing.

    Sen/cent ikut disebut kalau ada - pada dokumen ekspor-impor dua angka di
    belakang koma itu bagian dari nilai yang diverifikasi, bukan pembulatan.
    """
    nama_en = {'USD': 'US Dollars', 'EUR': 'Euro', 'CNY': 'Chinese Yuan',
               'JPY': 'Japanese Yen', 'SGD': 'Singapore Dollars', 'IDR': 'Rupiah'}
    # Nama pecahannya ikut mata uangnya. Dulu ditulis gaya cek Amerika
    # ("and ninety-two/100 US Dollars") - lazim di sana, membingungkan di
    # dokumen ekspor-impor; yang baku menyebut sennya dan ditutup "only",
    # yang gunanya mencegah angka ditambahi (pemilik, 2026-12-09).
    pecahan_en = {'USD': 'cents', 'SGD': 'cents', 'EUR': 'cents', 'CNY': 'fen'}
    if not asing:
        return ((_terbilang(total).strip().capitalize() + ' ' + words_name.get(ccy, ccy))
                if total >= 1 else f'Nol {words_name.get(ccy, ccy)}')
    bulat = int(total)
    sen = int(round((float(total) - bulat) * 100))
    kata = f'{_say_english(bulat).capitalize()} {nama_en.get(ccy, ccy)}'
    pecahan = pecahan_en.get(ccy)
    if sen and pecahan:
        kata += f' and {_say_english(sen)} {pecahan}'
    return kata + ' only'


def _say_english(n):
    """Angka jadi kata bahasa Inggris, untuk dokumen bermata uang asing.

    Pemasok luar negeri tidak membaca "Dua puluh tiga ribu ... dolar Amerika
    Serikat"; baris terbilang itu justru yang dipakai memverifikasi nilainya
    (diminta Finance 2026-12-09).
    """
    n = int(n)
    if n < 0:
        return 'minus ' + _say_english(-n)
    if n < 20:
        return _EN_SATUAN[n]
    if n < 100:
        sisa = n % 10
        return _EN_PULUHAN[n // 10] + (f'-{_EN_SATUAN[sisa]}' if sisa else '')
    for batas, nama in ((1_000_000_000_000, 'trillion'), (1_000_000_000, 'billion'),
                        (1_000_000, 'million'), (1_000, 'thousand'), (100, 'hundred')):
        if n >= batas:
            sisa = n % batas
            depan = f'{_say_english(n // batas)} {nama}'
            return depan + (f' {_say_english(sisa)}' if sisa else '')
    return _EN_SATUAN[n]


def _terbilang(n):
    n = int(n)
    if n < 12:
        return _SATUAN[n]
    if n < 20:
        return _terbilang(n - 10) + ' belas'
    if n < 100:
        return _terbilang(n // 10) + ' puluh' + (' ' + _terbilang(n % 10) if n % 10 else '')
    if n < 200:
        return 'seratus' + (' ' + _terbilang(n - 100) if n > 100 else '')
    if n < 1000:
        return _terbilang(n // 100) + ' ratus' + (' ' + _terbilang(n % 100) if n % 100 else '')
    if n < 2000:
        return 'seribu' + (' ' + _terbilang(n - 1000) if n > 1000 else '')
    if n < 1000000:
        return _terbilang(n // 1000) + ' ribu' + (' ' + _terbilang(n % 1000) if n % 1000 else '')
    if n < 1000000000:
        return _terbilang(n // 1000000) + ' juta' + (' ' + _terbilang(n % 1000000) if n % 1000000 else '')
    if n < 1000000000000:
        return _terbilang(n // 1000000000) + ' miliar' + (' ' + _terbilang(n % 1000000000) if n % 1000000000 else '')
    return _terbilang(n // 1000000000000) + ' triliun' + (' ' + _terbilang(n % 1000000000000) if n % 1000000000000 else '')


def _terbilang_uang(total, ccy='IDR'):
    sebutan = {'IDR': 'rupiah', 'USD': 'dolar Amerika Serikat', 'CNY': 'yuan'}.get(ccy, ccy)
    sen = round((total - int(total)) * 100) if ccy != 'IDR' else 0
    return ((' '.join(_terbilang(total).split()).capitalize() + (f' dan {sen}/100' if sen else '') + f' {sebutan}')
            if total >= 1 else f'Nol {sebutan}')


def _rp(v):
    return 'Rp ' + f"{int(round(v)):,}".replace(',', '.')


BULAN_ID = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus',
            'September', 'Oktober', 'November', 'Desember')


def build_kwitansi_faktur_data(inv):
    """Kwitansi penagihan: nilainya total faktur, dikirim bersama invoice sebelum
    dibayar. Bukti uang yang SUDAH masuk tetap dicetak dari Penerimaan."""
    from utils.uang_muka_penjualan import nomor_po

    ccy = (inv.currency or 'IDR').upper()

    def uang(v):
        return ('Rp ' if ccy == 'IDR' else f'{ccy} ') + f'{float(v or 0):,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')

    if inv.is_down_payment:
        ket = [i.description or '' for i in inv.items]      # sudah memuat persen, barang, dan nomor PO
    else:
        nama = list(dict.fromkeys(n for n in ((i.description or (i.product.name if i.product else '')) for i in inv.items) if n))
        ket = nama[:4] + ([f'dan {len(nama) - 4} barang lainnya'] if len(nama) > 4 else [])
        po = nomor_po(inv.sales_order) if inv.sales_order else ''
        ket += [f'No. PO: {po}'] if po else []
    tgl = inv.invoice_date
    angka = {'subtotal': uang(float(inv.subtotal or 0) - float(inv.discount_amount or 0)), 'dpp': uang(inv.dpp),
             'ppn': uang(inv.tax_amount), 'total': uang(inv.total_amount)}
    return _isi_kwitansi(inv.invoice_number, inv.customer.company_name if inv.customer else '', tgl,
                         ket, angka, float(inv.total_amount or 0), ccy,
                         tanpa_ppn=not float(inv.tax_amount or 0) and not float(inv.down_payment_amount or 0))


def _isi_kwitansi(nomor, pelanggan, tgl, ket, angka, total, ccy='IDR', tanpa_ppn=False):
    from models.finance import SalesAccountSettings

    perusahaan = get_company_context()
    kota = (perusahaan.get('city') or '').strip()
    for awalan in ('Kabupaten ', 'Kab. ', 'Kota '):
        if kota.startswith(awalan):
            kota = kota[len(awalan):]
    atur = SalesAccountSettings.query.first()
    # Rekeningnya rekening Rupiah, jadi tidak dicetak di tagihan valas.
    rekening = (atur.rekening_kwitansi or '').strip() if atur and ccy == 'IDR' else ''
    return {
        'document_number': nomor,
        'customer_name': pelanggan,
        'terbilang_text': f'# {_terbilang_uang(total, ccy).title()} #',
        'rows': [{'tanggal': tgl.strftime('%d-%m-%Y') if tgl else '', 'nomor': nomor,
                  'keterangan': '\n'.join(ket), **angka},
                 {'tanggal': '', 'nomor': '', 'keterangan': 'Jumlah', **angka}],
        'total_text': angka['total'],
        'sembunyikan_kolom': ['dpp', 'ppn'] if tanpa_ppn else [],
        'rekening_label': 'Mohon bantuan Bapak dan Ibu untuk mentransfer pembayaran ke rekening di bawah ini:' if rekening else '',
        'rekening': rekening,
        'tempat_tanggal': ', '.join(x for x in [kota, f'{tgl.day} {BULAN_ID[tgl.month - 1]} {tgl.year}' if tgl else ''] if x),
        'company': perusahaan,
    }


def generate_kwitansi_faktur_document(invoice_id, user_id):
    from models.finance import Invoice

    inv = db.session.get(Invoice, invoice_id)
    if not inv or inv.invoice_type != 'sales':
        raise ValueError('Faktur penjualan tidak ditemukan')
    if inv.status == 'cancelled':
        raise ValueError('Faktur ini sudah dibatalkan, kwitansinya tidak bisa dicetak')
    template = ensure_default_template(user_id, 'kwitansi_faktur')
    data = build_kwitansi_faktur_data(inv)
    document = Document(
        document_number=generate_number('DOC-KWF', Document, 'document_number'),
        document_title=f'Kwitansi {inv.invoice_number}', document_type='kwitansi_faktur',
        template_version_id=template.current_version_id, document_data=data,
        reference_type='invoice', reference_id=inv.id, reference_number=inv.invoice_number,
        status='generated', created_by=user_id)
    document.html_content = render_template_version_to_html(template.current_version, data)
    db.session.add(document)
    db.session.flush()
    db.session.add(DocumentLog(document_id=document.id, activity_type='auto_generated',
                               activity_description=f'Kwitansi dicetak dari faktur {inv.invoice_number}', user_id=user_id))
    db.session.commit()
    return document


def generate_kwitansi_proforma_document(so_id, user_id):
    """Billing receipt for a proforma, sent before the money comes in; posts nothing.

    Figures and customer are the ones printed on the proforma, so the two papers
    always agree. One receipt per proforma: printing again refreshes it.
    """
    from datetime import datetime
    from models.sales import SalesOrder

    so = SalesOrder.query.filter_by(id=so_id).with_for_update().first()
    if not so:
        raise ValueError('Sales Order tidak ditemukan')
    if (so.status or '').lower() == 'cancelled':
        raise ValueError('Sales Order ini sudah dibatalkan, kwitansinya tidak bisa dicetak')
    proforma = Document.query.filter_by(document_type='proforma_invoice', reference_type='sales_order',
                                        reference_id=so.id).order_by(Document.id).first()
    if not proforma:
        raise ValueError('Buat Proforma Invoice dari Sales Order ini dulu, baru cetak kwitansinya')
    isi = proforma.document_data or {}
    kini = build_so_document_data(so)
    if any(isi.get(k) != kini[k] for k in ('customer_name', 'total_text', 'tax_text')):
        raise ValueError('Sales Order berubah sejak proforma dicetak. Buat ulang proformanya dulu, '
                         'supaya nilai kwitansi sama dengan proforma')

    tagihan, persen = proforma_billing(isi)
    total = float(so.total_amount or 0)
    pajak = sum(float(i.tax_amount or 0) for i in so.items) + float(so.shipping_tax_amount or 0)
    ppn = round(pajak * tagihan / total) if total else 0

    def uang(v):
        return f'{_rp(v)},00'

    angka = {'subtotal': uang(total - pajak), 'dpp': uang(tagihan - ppn), 'ppn': uang(ppn), 'total': uang(tagihan)}
    nama = list(dict.fromkeys(n for n in ((b.get('item_name') or '').split('\n')[0] for b in isi.get('line_items') or []) if n))
    ket = ([f'Uang muka {persen:g}%'] if persen else []) + nama[:4]
    if len(nama) > 4:
        ket.append(f'dan {len(nama) - 4} barang lainnya')
    if isi.get('customer_po_number'):
        ket.append(f"No. PO: {isi['customer_po_number']}")
    nomor = proforma.document_number
    data = _isi_kwitansi(nomor, isi.get('customer_name') or '', datetime.strptime(isi['proforma_date'], '%d-%m-%Y'),
                         ket, angka, tagihan, tanpa_ppn=not pajak)

    template = ensure_default_template(user_id, 'kwitansi_proforma')
    document = Document.query.filter_by(document_type='kwitansi_proforma', reference_type='sales_order',
                                        reference_id=so.id).order_by(Document.id).first()
    baru = document is None
    if baru:
        document = Document(document_number=generate_number('DOC-KWP', Document, 'document_number'),
                            document_type='kwitansi_proforma', document_data=data,
                            reference_type='sales_order', reference_id=so.id, created_by=user_id)
        db.session.add(document)
    document.document_title = f'Kwitansi {nomor}'
    document.template_version_id = template.current_version_id
    document.document_data = data
    document.html_content = render_template_version_to_html(template.current_version, data)
    document.reference_number = so.order_number
    document.status = 'generated'
    db.session.flush()
    db.session.add(DocumentLog(document_id=document.id, activity_type='auto_generated' if baru else 'regenerated',
                               activity_description=f'Kwitansi dicetak dari proforma {nomor}', user_id=user_id))
    db.session.commit()
    return document


BULAN_EN = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
            'September', 'October', 'November', 'December')


def _catatan_berbutir(teks):
    """Tiap baris jadi butir; baris yang diakhiri titik dua jadi judul kelompok."""
    hasil = []
    for b in (teks or '').split('\n'):
        b = b.strip().lstrip('•-* ').strip()
        if b:
            hasil.append(('\n' if hasil else '') + b if b.endswith(':') else f'•  {b}')
    return '\n'.join(hasil)


def build_quotation_document_data(q):
    def harga(n):
        utuh, _, pecahan = f'{float(n):,.2f}'.partition('.')
        return 'Rp ' + utuh.replace(',', '.') + (f',{pecahan}' if pecahan != '00' else '')

    return {
        'quote_number': q.quote_number,
        'date_text': f'{BULAN_EN[q.quote_date.month - 1]} {q.quote_date.day}, {q.quote_date.year}',
        'customer_name': q.customer.company_name if q.customer else '',
        'attention': q.attention or '-',
        'line_items': [{
            'no': no, 'item_name': i.description or (i.product.name if i.product else ''),
            'composition': i.composition or '',
            'price_text': f'{harga(i.unit_price)} / {(i.uom or "").lower()}',
        } for no, i in enumerate(sorted(q.items, key=lambda i: i.line_number), 1)],
        'notes_text': _catatan_berbutir(q.notes) or '-',
        'signer_name': q.signer_name or '', 'signer_title': q.signer_title or '',
        'approver_name': q.approver_name or '', 'approver_title': q.approver_title or '',
        'company': get_company_context(),
    }


def generate_quotation_document(quotation_id, user_id):
    from models.sales import Quotation

    q = db.session.get(Quotation, quotation_id)
    if not q:
        raise ValueError('Penawaran tidak ditemukan')
    template = ensure_default_template(user_id, 'quotation')
    data = build_quotation_document_data(q)
    document = Document(
        document_number=generate_number('DOC-QUO', Document, 'document_number'),
        document_title=f'Penawaran {q.quote_number}', document_type='quotation',
        template_version_id=template.current_version_id, document_data=data,
        reference_type='quotation', reference_id=q.id, reference_number=q.quote_number,
        status='generated', created_by=user_id)
    document.html_content = render_template_version_to_html(template.current_version, data)
    db.session.add(document)
    db.session.flush()
    db.session.add(DocumentLog(document_id=document.id, activity_type='auto_generated',
                               activity_description=f'Dicetak dari penawaran {q.quote_number}', user_id=user_id))
    db.session.commit()
    return document


def generate_kwitansi_document(payment_id, user_id):
    """
    Generate a printable Kwitansi (payment receipt) document (Print Template
    Designer Fase 2). Reuses the existing Payment model - no separate
    "receipt" table exists or is needed, payment_type ('receipt'/'payment')
    already distinguishes uang-masuk vs uang-keluar.
    """
    from models.finance import Payment

    payment = db.session.get(Payment, payment_id)
    if not payment:
        raise ValueError('Payment not found')

    from models.finance import Account

    template = ensure_default_template(user_id, 'kwitansi')

    doc_number = generate_number('DOC-KWT', Document, 'document_number')

    party = payment.customer if payment.customer else payment.supplier
    bank = db.session.get(Account, payment.bank_account_id) if payment.bank_account_id else None
    allocations = [{'invoice_number': a.invoice.invoice_number if a.invoice else f'#{a.invoice_id}', 'amount': float(a.amount)}
                   for a in payment.allocations]
    if not allocations and payment.invoice:
        allocations = [{'invoice_number': payment.invoice.invoice_number, 'amount': float(payment.amount or 0)}]
    lines = []
    for l in payment.lines:
        acc = db.session.get(Account, l.account_id)
        lines.append({'account': f'{acc.account_code} - {acc.account_name}' if acc else f'#{l.account_id}',
                      'description': l.description, 'amount': float(l.amount)})
    if not allocations and not lines and payment.contra_account_id:
        acc = db.session.get(Account, payment.contra_account_id)
        lines.append({'account': f'{acc.account_code} - {acc.account_name}' if acc else '-',
                      'description': payment.notes, 'amount': float(payment.amount or 0)})

    amount = float(payment.amount or 0)
    is_receipt = payment.payment_type in ('receipt', 'received') or payment.customer_id is not None
    detail_rows = []
    for a in allocations:
        detail_rows.append({'no': len(detail_rows) + 1, 'uraian': f"Pelunasan {a['invoice_number']}", 'keterangan': '', 'nilai': a['amount']})
    for l in lines:
        detail_rows.append({'no': len(detail_rows) + 1, 'uraian': l['account'], 'keterangan': l['description'] or '', 'nilai': l['amount']})
    document_data = {
        'title': 'BUKTI PENERIMAAN' if is_receipt else 'BUKTI PEMBAYARAN',
        'party_label': 'Diterima dari' if is_receipt else 'Dibayarkan kepada',
        'hdr_no': f'No. {payment.payment_number}',
        'hdr_date': f"Tanggal: {payment.payment_date.strftime('%d-%m-%Y') if payment.payment_date else ''}",
        'detail_rows': detail_rows,
        'sign_1': 'Penerima,',
        'sign_2': 'Pemberi,' if is_receipt else 'Kasir / Keuangan,',
        'sign_3': 'Mengetahui,',
        'document_number': payment.payment_number,
        'document_date': payment.payment_date.strftime('%d-%m-%Y') if payment.payment_date else '',
        'is_receipt': payment.payment_type in ('receipt', 'received') or payment.customer_id is not None,
        'party_name': (party.company_name if hasattr(party, 'company_name') else getattr(party, 'name', '')) if party else (payment.paid_to or ''),
        'amount': amount,
        'terbilang': (_terbilang(amount).strip().capitalize() + ' rupiah') if amount >= 1 else 'Nol rupiah',
        'payment_method': (payment.payment_method or '').replace('_', ' ').title(),
        'reference_number': payment.reference_number or '',
        'bank_account': f'{bank.account_code} - {bank.account_name}' if bank else '',
        'allocations': allocations,
        'lines': lines,
        'notes': payment.notes or '',
        'company': get_company_context(),
    }

    document = Document(
        document_number=doc_number,
        document_title=f'Kwitansi {payment.payment_number}',
        document_type='kwitansi',
        template_version_id=template.current_version_id,
        document_data=document_data,
        reference_type='payment',
        reference_id=payment.id,
        reference_number=payment.payment_number,
        status='generated',
        created_by=user_id
    )
    document.html_content = render_template_version_to_html(template.current_version, document_data)

    db.session.add(document)
    db.session.flush()

    log = DocumentLog(
        document_id=document.id,
        activity_type='auto_generated',
        activity_description=f'Kwitansi generated from Payment {payment.payment_number}',
        user_id=user_id
    )
    db.session.add(log)

    db.session.commit()
    return document


