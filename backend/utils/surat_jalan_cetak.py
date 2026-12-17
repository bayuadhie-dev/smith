"""Cetakan surat jalan uji coba: surat jalan dot matrix dan packing list.
Tanpa harga. Tata letaknya di utils/default_templates.py, bisa diubah di
Desainer Cetakan."""
from utils.company_context import get_company_context
from utils.default_templates import ensure_default_template
from utils.template_render_engine import render_template_version_to_html

BULAN = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober',
         'November', 'Desember')


def _n(x, d=0):
    x = float(x or 0)
    teks = f'{x:,.{d}f}'.replace(',', '_').replace('.', ',').replace('_', '.')
    return teks.rstrip('0').rstrip(',') if d and ',' in teks else teks


def _data(sj):
    c = sj.customer
    po = sorted({b.po_number for b in sj.baris if b.po_number})
    t = sj.tanggal_kirim
    return {
        'nomor': sj.nomor, 'tanggal_text': f'{t.day} {BULAN[t.month - 1]} {t.year}',
        'po_text': ', '.join(po) or '-', 'pelanggan': c.company_name if c else '',
        'company': get_company_context(),
    }


def _surat_jalan(sj):
    c = sj.customer
    d = _data(sj)
    alamat = (c.shipping_address or c.billing_address or '') if c else ''
    if sj.ekspedisi:
        d.update(kepada=sj.ekspedisi, alamat_kepada='',
                 tujuan_akhir=f"Alamat lengkap tujuan:\n{d['pelanggan']}\n{sj.alamat_tujuan or alamat}")
    else:
        d.update(kepada=d['pelanggan'], alamat_kepada=sj.alamat_tujuan or alamat, tujuan_akhir='')
    d['ekspedisi_text'] = f"Nama  : {sj.ekspedisi or ''}\nSopir : {sj.sopir or ''}\nNo. Polisi : {sj.no_polisi or ''}"
    d['catatan'] = sj.catatan or ''
    baris = []
    if sj.bentuk == 'rinci':
        kelompok = {}
        for b in sj.baris:
            kelompok.setdefault(b.sales_order_item.product_id, []).append(b)
        for daftar in kelompok.values():
            it = daftar[0].sales_order_item
            karton = sum(float(b.karton or 0) for b in daftar)
            baris.append({'no': len([r for r in baris if r['no']]) + 1, 'nama': it.description or it.product.name,
                          'qty': _n(sum(float(b.qty) for b in daftar)), 'uom': daftar[0].uom,
                          'keterangan': f'{_n(karton, 2)} karton' if karton else ''})
            for b in daftar:
                rentang = f'{b.karton_dari}-{b.karton_sampai}' if b.karton_dari and b.karton_sampai else ''
                baris.append({'no': '', 'nama': '   ' + ' '.join(x for x in (f'Batch {b.batch}' if b.batch else '', rentang,
                                                                            f'= {_n(b.karton, 2)} ctn' if b.karton else '') if x),
                              'qty': _n(b.qty), 'uom': b.uom, 'keterangan': f'Exp. {b.exp}' if b.exp else ''})
        d['sembunyikan_kolom'] = ['kode', 'berat', 'kubikasi']
    else:
        for n, b in enumerate(sj.baris, 1):
            it = b.sales_order_item
            baris.append({'no': n, 'kode': it.product.code if it.product else '', 'nama': it.description or it.product.name,
                          'qty': _n(b.qty), 'uom': b.uom, 'berat': f'{_n(b.berat_kg, 2)} kg' if b.berat_kg else '',
                          'kubikasi': f'{_n(b.kubikasi_m3, 2)} m3' if b.kubikasi_m3 else '',
                          'keterangan': f'PO {b.po_number}' if b.po_number else ''})
        tot_kg = sum(float(b.berat_kg or 0) for b in sj.baris)
        baris.append({'no': '', 'nama': f'Total {len(sj.baris)} baris', 'qty': '', 'uom': '',
                      'berat': f'{_n(tot_kg, 2)} kg' if tot_kg else '',
                      'kubikasi': f"{_n(sum(float(b.kubikasi_m3 or 0) for b in sj.baris), 2)} m3", 'keterangan': ''})
    d['baris_cetak'] = baris
    return d


def _packing_list(sj):
    d = _data(sj)
    d['hdr_no'], d['hdr_date'], d['hdr_extra'] = f"Surat Jalan {sj.nomor}", f"Tanggal: {d['tanggal_text']}", ''
    d['baris_cetak'] = [{'no': n, 'nama': b.sales_order_item.description or b.sales_order_item.product.name,
                         'batch': b.batch or '', 'karton': f'{b.karton_dari}-{b.karton_sampai}' if b.karton_dari and b.karton_sampai else '',
                         'jumlah_karton': _n(b.karton, 2) if b.karton else '', 'qty': f'{_n(b.qty)} {b.uom or ""}', 'exp': b.exp or ''}
                        for n, b in enumerate(sj.baris, 1)]
    d['total_karton'] = _n(sum(float(b.karton or 0) for b in sj.baris), 2)
    return d


def html_cetak(sj, jenis, user_id):
    kunci, data = (('surat_jalan_dot_matrix', _surat_jalan(sj)) if jenis == 'surat-jalan'
                   else ('packing_list_sj', _packing_list(sj)))
    template = ensure_default_template(user_id, kunci)
    return render_template_version_to_html(template.current_version, data)
