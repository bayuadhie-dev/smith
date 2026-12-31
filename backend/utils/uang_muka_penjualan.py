"""Uang muka (DP) penjualan: invoice DP dan pemotongannya di faktur penjualan.

Keputusan Finance 2026-12-15:
- DP langsung dikenai PPN, jurnalnya dicatat saat invoice DP terbit;
- akun uang muka mengikuti mata uang DP: IDR, USD, atau CNY;
- uang muka dipilih sendiri di faktur penjualan, daftarnya menurut pelanggan.

Contoh SO 261.000.000 + PPN 11%, DP 30%:
    invoice DP : Dr Piutang 86.913.000 / Cr Uang Muka 78.300.000, PPN 8.613.000
    pelunasan  : Dr Piutang 202.797.000, Dr Uang Muka 78.300.000
                 / Cr Penjualan 261.000.000, PPN 20.097.000
"""
import json

from sqlalchemy import func

from models import db
from models.finance import (Invoice, InvoiceDownPaymentUsage, InvoiceItem, SalesAccountSettings,
                            TaxAccountSettings, Account)
from utils.invoice_errors import InvoiceInputError

KOLOM_AKUN = {'IDR': 'akun_uang_muka_pelanggan_id', 'USD': 'akun_uang_muka_pelanggan_usd_id',
              'CNY': 'akun_uang_muka_pelanggan_cny_id'}
MATA_UANG = tuple(KOLOM_AKUN)


def _f(v):
    return float(v or 0)


def mata_uang_dan_kurs(data):
    """(mata uang, kurs ke Rupiah) dari isian; kurs kosong diambil dari kurs berjalan."""
    ccy = str(data.get('currency') or 'IDR').strip().upper()
    if ccy not in MATA_UANG:
        raise InvoiceInputError(f'Mata uang {ccy} belum didukung (pilihan: {", ".join(MATA_UANG)})')
    if ccy == 'IDR':
        return ccy, 1.0
    try:
        kurs = float(data.get('exchange_rate') or 0)
    except (TypeError, ValueError):
        kurs = 0
    if not kurs:
        from utils.exchange_rates import get_current_rate
        kurs = float(get_current_rate(f'{ccy}_IDR') or 0)
    if kurs <= 0:
        raise InvoiceInputError(f'Kurs {ccy} ke Rupiah wajib diisi')
    return ccy, kurs


def akun_uang_muka(ccy):
    from utils.finance_helpers import get_or_create_singleton
    akun_id = getattr(get_or_create_singleton(SalesAccountSettings, commit=False), KOLOM_AKUN[ccy])
    akun = db.session.get(Account, akun_id) if akun_id else None
    if not akun or akun.is_header or not akun.is_active:
        raise InvoiceInputError(f'Akun Uang Muka Pelanggan {ccy} belum diatur. '
                                'Isi di Preferensi Akun > Penjualan.')
    return akun.id


def terpakai(dp_invoice_id):
    """(DPP, PPN) uang muka yang sudah dipotongkan ke faktur."""
    dpp, ppn = db.session.query(func.coalesce(func.sum(InvoiceDownPaymentUsage.amount), 0),
                                func.coalesce(func.sum(InvoiceDownPaymentUsage.tax_amount), 0)).filter(
        InvoiceDownPaymentUsage.dp_invoice_id == dp_invoice_id).one()
    return _f(dpp), _f(ppn)


def sisa(dp):
    dpp, ppn = terpakai(dp.id)
    return round(_f(dp.subtotal) - dpp, 2), round(_f(dp.tax_amount) - ppn, 2)


def tersedia(customer_id):
    """Invoice DP milik pelanggan yang masih bersisa, yang paling lama dulu."""
    hasil = []
    for dp in Invoice.query.filter(Invoice.customer_id == customer_id, Invoice.invoice_type == 'sales',
                                   Invoice.is_down_payment.is_(True), Invoice.status != 'cancelled'
                                   ).order_by(Invoice.invoice_date, Invoice.id).all():
        dpp, ppn = sisa(dp)
        if dpp <= 0.005:
            continue
        hasil.append({
            'id': dp.id, 'invoice_number': dp.invoice_number,
            'invoice_date': dp.invoice_date.isoformat() if dp.invoice_date else None,
            'sales_order_id': dp.sales_order_id,
            'sales_order_number': dp.sales_order.order_number if dp.sales_order else None,
            'currency': dp.currency or 'IDR', 'exchange_rate': _f(dp.exchange_rate) or 1.0,
            'amount': _f(dp.subtotal), 'remaining': dpp, 'remaining_tax': ppn,
            'balance_due': _f(dp.balance_due), 'status': dp.status,
        })
    return hasil


def pakai(invoice, permintaan, user_id):
    """Catat pemakaian uang muka di faktur. Mengembalikan (DPP, PPN, [(dpp, kurs DP)])."""
    total_dpp = total_ppn = 0.0
    rincian, sudah = [], set()
    for p in permintaan or []:
        try:
            dp_id, jumlah = int(p['dp_invoice_id']), round(float(p['amount']), 2)
        except (KeyError, TypeError, ValueError):
            raise InvoiceInputError('Data uang muka tidak lengkap')
        if dp_id in sudah:
            raise InvoiceInputError('Uang muka yang sama dipilih dua kali')
        sudah.add(dp_id)
        # Dikunci supaya dua faktur yang dibuat bersamaan tidak memakai sisa yang sama.
        dp = db.session.query(Invoice).filter_by(id=dp_id).with_for_update().first()
        if not dp or not dp.is_down_payment or dp.status == 'cancelled':
            raise InvoiceInputError('Uang muka yang dipilih tidak ditemukan atau sudah dibatalkan')
        if dp.customer_id != invoice.customer_id:
            raise InvoiceInputError(f'Uang muka {dp.invoice_number} milik pelanggan lain')
        if (dp.currency or 'IDR') != (invoice.currency or 'IDR'):
            raise InvoiceInputError(f'Uang muka {dp.invoice_number} bermata uang {dp.currency}, '
                                    f'fakturnya {invoice.currency}')
        sisa_dpp, sisa_ppn = sisa(dp)
        if jumlah <= 0:
            raise InvoiceInputError(f'Nilai uang muka {dp.invoice_number} harus lebih dari 0')
        if jumlah > sisa_dpp + 0.005:
            raise InvoiceInputError(f'Uang muka {dp.invoice_number} tersisa {sisa_dpp:,.2f}, '
                                    f'diminta {jumlah:,.2f}')
        # Pemakaian terakhir mengambil seluruh sisa PPN supaya tidak ada selisih pembulatan.
        habis = abs(jumlah - sisa_dpp) <= 0.005
        ppn = sisa_ppn if habis else round(_f(dp.tax_amount) * jumlah / _f(dp.subtotal), 2)
        db.session.add(InvoiceDownPaymentUsage(dp_invoice_id=dp.id, invoice_id=invoice.id, amount=jumlah,
                                               tax_amount=ppn, created_by=user_id))
        db.session.flush()
        total_dpp += jumlah
        total_ppn += ppn
        rincian.append((jumlah, _f(dp.exchange_rate) or 1.0, dp.invoice_number))
    return round(total_dpp, 2), round(total_ppn, 2), rincian


def pemakaian(invoice_id):
    """Uang muka yang dipotongkan ke faktur ini."""
    return InvoiceDownPaymentUsage.query.filter_by(invoice_id=invoice_id).order_by(InvoiceDownPaymentUsage.id).all()


def dipakai_di(dp_invoice_id):
    return InvoiceDownPaymentUsage.query.filter_by(dp_invoice_id=dp_invoice_id).order_by(
        InvoiceDownPaymentUsage.id).all()


def ke_rupiah(baris, kurs, rincian_dp, akun_dp_id, akun_ppn_id):
    """Jurnal valas -> Rupiah. Uang muka memakai kurs invoice DP-nya sendiri dan
    bedanya masuk Penjualan: bagian yang sudah dibayar di muka diakui dengan
    kurs saat uang muka, jadi tidak timbul selisih kurs."""
    for b in baris:
        if b['account_id'] == akun_dp_id and b.get('uang_muka'):
            continue
        b['debit'], b['credit'] = round(b['debit'] * kurs, 2), round(b['credit'] * kurs, 2)
    penjualan = max((b for b in baris if b['credit'] > 0 and b['account_id'] != akun_ppn_id),
                    key=lambda b: b['credit'])
    penjualan['credit'] = round(penjualan['credit'] + sum(b['debit'] for b in baris)
                                - sum(b['credit'] for b in baris), 2)


def nomor_po(so):
    """Semua nomor PO pelanggan di satu SO - kolom lamanya hanya memuat yang pertama."""
    semua = sorted(p.po_number for p in so.customer_pos)
    return ', '.join(semua) or (so.customer_po_number or '')


def uraian_otomatis(so, persen=0, maks=8):
    """Keterangan baris invoice DP: persen, nama barang, dan nomor PO dari SO-nya,
    supaya tidak diketik ulang (permintaan Yahyu, 2026-12-15)."""
    baris = ['Uang muka' + (f' {persen:g}%' if persen else '')]
    if so:
        # Barang yang sama di beberapa PO cukup disebut sekali.
        nama = list(dict.fromkeys((i.product.name if i.product else '') or (i.description or '') for i in so.items))
        nama = [n for n in nama if n]
        baris += nama[:maks]
        if len(nama) > maks:
            baris.append(f'dan {len(nama) - maks} barang lainnya')
        po = nomor_po(so)
        if po:      # nomor SO sengaja tidak dipakai: pelanggan hanya mengenal nomor PO-nya
            baris.append(f'No. PO: {po}')
    return '\n'.join(baris)


def persen_dari_so(dp):
    """Persen DP terhadap SO-nya, hanya kalau angkanya bulat sampai dua desimal."""
    if not dp.sales_order:
        return None
    dasar = rincian_so(dp.sales_order)['dpp']
    kurs = _f(dp.exchange_rate) or 1.0
    if not dasar:
        return None
    persen = round(_f(dp.subtotal) * kurs / dasar * 100, 2)
    return persen if persen and abs(round(dasar * persen / 100 / kurs, 2) - _f(dp.subtotal)) <= 0.01 else None


def rincian_so(so, kecuali_id=None):
    """Dasar menghitung DP dari SO: DPP (termasuk ongkos kirim), tarif PPN, dan DP yang sudah ada.

    `kecuali_id`: invoice DP yang sedang diubah, supaya nilainya sendiri tidak ikut terhitung.
    """
    ppn = sum(_f(i.tax_amount) for i in so.items) + _f(so.shipping_tax_amount)
    dpp = round(_f(so.total_amount) - ppn, 2)
    sudah = sum(_f(i.subtotal) * (_f(i.exchange_rate) or 1.0) for i in Invoice.query.filter(
        Invoice.sales_order_id == so.id, Invoice.is_down_payment.is_(True), Invoice.status != 'cancelled',
        Invoice.id != (kecuali_id or 0)).all())
    return {'sales_order_id': so.id, 'order_number': so.order_number, 'customer_id': so.customer_id,
            'customer_name': so.customer.company_name if so.customer else None,
            'dpp': dpp, 'tax_amount': round(ppn, 2), 'total_amount': _f(so.total_amount),
            'tax_rate': round(ppn / dpp * 100, 4) if dpp else 0,
            'down_payment_issued': round(sudah, 2), 'payment_terms': so.payment_terms,
            'uraian': uraian_otomatis(so).split('\n')[1:]}


def potret_faktur(i):
    return {'invoice_date': str(i.invoice_date)[:10], 'due_date': str(i.due_date)[:10] if i.due_date else None,
            'payment_terms': i.payment_terms, 'subtotal': _f(i.subtotal), 'tax_amount': _f(i.tax_amount),
            'total_amount': _f(i.total_amount), 'currency': i.currency, 'notes': i.notes,
            'description': '\n'.join(b.description or '' for b in sorted(i.items, key=lambda b: b.line_number))}


def log_terakhir():
    from models.settings_extended import AuditLog
    return db.session.query(func.max(AuditLog.id)).scalar() or 0


def buang_versi_lama(lama, baru, semula, batas_log, user_id):
    """After an edit only the replacement is kept: attachments and history move to it, with one
    line saying what changed, and the voided version goes together with its two journals."""
    from models.record_attachment import RecordAttachment
    from models.settings_extended import AuditLog
    from utils.finance_helpers import purge_cancelled_invoice

    db.session.refresh(baru)
    sekarang = potret_faktur(baru)
    RecordAttachment.query.filter_by(entity_type='sales_invoice', entity_id=lama.id).update({'entity_id': baru.id})
    # Riwayat lama ikut pindah; catatan teknis penggantiannya (akhiran -V1, batal)
    # tidak, dan diganti satu baris berisi apa yang berubah.
    AuditLog.query.filter(AuditLog.resource_type == 'invoices', AuditLog.resource_id == str(lama.id),
                          AuditLog.id <= batas_log).update({'resource_id': str(baru.id)}, synchronize_session=False)
    beda = {k for k in semula if semula[k] != sekarang[k]}
    if beda:
        db.session.add(AuditLog(user_id=user_id, action='update', resource_type='invoices', resource_id=str(baru.id),
                                old_values=json.dumps({k: semula[k] for k in beda}),
                                new_values=json.dumps({k: sekarang[k] for k in beda}), status='success'))
    purge_cancelled_invoice(lama)


def ubah_invoice_dp(lama, data, user_id):
    """Ubah invoice DP: yang lama dibatalkan (jurnalnya dibalik), penggantinya
    memakai nomor yang sama. Ditolak kalau sudah dibayar atau sudah dipotongkan.
    Tidak melakukan commit."""
    from routes.finance import _void_for_replacement

    if not lama or lama.invoice_type != 'sales' or not lama.is_down_payment:
        raise InvoiceInputError('Invoice DP tidak ditemukan', 404)
    if _f(lama.paid_amount) > 0:
        raise InvoiceInputError('Invoice DP ini sudah dibayar. Batalkan pembayarannya dulu sebelum mengubahnya.')

    semula, batas = potret_faktur(lama), log_terakhir()
    nomor = _void_for_replacement(lama.id, data, user_id)
    baru = buat_invoice_dp({**data, '_faktur_lama': lama}, user_id, nomor=nomor)
    buang_versi_lama(lama, baru, semula, batas, user_id)
    return baru


def buat_invoice_dp(data, user_id, nomor=None):
    """Terbitkan invoice DP + jurnalnya. Tidak melakukan commit."""
    from datetime import datetime
    from models.approval_workflow import PendingJournalEntry
    from models.sales import Customer, SalesOrder
    from utils import generate_number_v2, ppn_penjualan
    from utils.finance_helpers import (get_or_create_singleton, is_period_locked, post_pending_journal,
                                       resolve_accounts_receivable)

    so = None
    if data.get('sales_order_id'):
        # Dikunci: dua DP yang dibuat bersamaan tidak boleh bersama-sama melebihi nilai SO.
        so = db.session.query(SalesOrder).filter_by(id=data['sales_order_id']).with_for_update().first()
        if not so or so.status in ('draft', 'cancelled'):
            raise InvoiceInputError('Sales Order tidak ditemukan, masih draf, atau sudah dibatalkan')
    customer_id = so.customer_id if so else data.get('customer_id')
    if not customer_id or not db.session.get(Customer, customer_id):
        raise InvoiceInputError('Pilih pelanggan')
    try:
        tanggal = datetime.fromisoformat(str(data['invoice_date'])[:10])
        jatuh_tempo = datetime.fromisoformat(str(data['due_date'])[:10]) if data.get('due_date') else None
        persen = float(data.get('percent') or 0)
        dpp = float(data.get('amount') or 0)
        tarif = float(data['tax_rate']) if data.get('tax_rate') not in (None, '') else None
        mode = ppn_penjualan.baca_mode(data.get('tax_mode'))
    except (KeyError, TypeError, ValueError):
        raise InvoiceInputError('Tanggal, angka, atau pilihan PPN uang muka tidak valid')
    if is_period_locked(tanggal.date(), transaction_type='sales_invoice'):
        raise InvoiceInputError(f'Periode {tanggal.strftime("%Y-%m")} sudah ditutup (period-close).')

    ccy, kurs = mata_uang_dan_kurs(data)
    dasar = rincian_so(so) if so else None
    if persen:
        if not so:
            raise InvoiceInputError('DP dalam persen perlu Sales Order. Tanpa Sales Order, isi nilainya.')
        if not 0 < persen <= 100:
            raise InvoiceInputError('Persen DP harus di antara 0 dan 100')
        dpp = dasar['dpp'] * persen / 100 / kurs
    if mode == ppn_penjualan.NONE:
        tarif = 0.0
    elif tarif is None:
        tarif = dasar['tax_rate'] if so else ppn_penjualan.TARIF_UMUM
    if not 0 <= tarif <= 100:
        raise InvoiceInputError('Tarif PPN tidak valid')
    if mode == ppn_penjualan.INCLUDE and not persen:
        # The typed amount is what the customer pays; a percentage already counts the DPP.
        _, _, dpp, ppn = ppn_penjualan.pecah(dpp, 0, tarif, mode)
    else:
        dpp = round(dpp, 2)
        ppn = round(dpp * tarif / 100, 2)
    if dpp <= 0:
        raise InvoiceInputError('Nilai DP harus lebih dari 0')
    if so and dasar['down_payment_issued'] + dpp * kurs > dasar['dpp'] + max(1.0, 0.01 * kurs):
        raise InvoiceInputError(f"DP melebihi nilai {so.order_number}: DPP SO Rp {dasar['dpp']:,.0f}, "
                                f"DP yang sudah terbit Rp {dasar['down_payment_issued']:,.0f}")
    akun_dp = akun_uang_muka(ccy)
    akun_ppn = get_or_create_singleton(TaxAccountSettings, commit=False).akun_ppn_keluaran_id
    if ppn and not akun_ppn:
        raise InvoiceInputError('Akun PPN Keluaran belum diatur. Isi di Preferensi Akun > Pajak.')

    nomor = nomor or generate_number_v2('invoice_dp', 'INV-DP', Invoice, 'invoice_number')
    uraian = (data.get('description') or '').strip() or uraian_otomatis(so, persen)
    inv = Invoice(invoice_number=nomor, invoice_type='sales', is_down_payment=True, invoice_date=tanggal,
                  due_date=jatuh_tempo, customer_id=customer_id, sales_order_id=so.id if so else None,
                  currency=ccy, exchange_rate=kurs, subtotal=dpp, discount_amount=0,
                  # Stored as DPP + PPN, so an amount typed with PPN in it is kept as 'exclude'.
                  tax_mode=mode if mode == ppn_penjualan.NONE else ppn_penjualan.EXCLUDE, tax_amount=ppn,
                  total_amount=round(dpp + ppn, 2), balance_due=round(dpp + ppn, 2), status='sent',
                  payment_terms=data.get('payment_terms'), notes=data.get('notes'), created_by=user_id)
    db.session.add(inv)
    db.session.flush()
    from utils import faktur_pajak, tukar_faktur
    tukar_faktur.bawa(inv, data.get('_faktur_lama'))
    try:
        faktur_pajak.terapkan(inv, data, lama=data.get('_faktur_lama'))
    except ValueError as e:
        raise InvoiceInputError(str(e))
    db.session.add(InvoiceItem(invoice_id=inv.id, line_number=1, description=uraian, quantity=1,
                               unit_price=dpp, discount_percent=0, total_amount=dpp, tax_amount=ppn))

    try:
        akun_piutang = resolve_accounts_receivable(customer_id)
    except ValueError as e:
        raise InvoiceInputError(str(e))
    dpp_rp, ppn_rp = round(dpp * kurs, 2), round(ppn * kurs, 2)
    baris = [{'account_id': akun_piutang, 'debit': round(dpp_rp + ppn_rp, 2), 'credit': 0,
              'description': f'Piutang uang muka - {nomor}'},
             {'account_id': akun_dp, 'debit': 0, 'credit': dpp_rp, 'description': f'Uang muka pelanggan - {nomor}'}]
    if ppn_rp:
        baris.append({'account_id': akun_ppn, 'debit': 0, 'credit': ppn_rp, 'description': f'PPN Keluaran - {nomor}'})
    pj = PendingJournalEntry(workflow_id=None, entry_date=tanggal.date(), description=f'Invoice Uang Muka {nomor}',
                             reference=nomor, lines=baris, total_debit=dpp_rp + ppn_rp,
                             total_credit=dpp_rp + ppn_rp, created_by=user_id)
    db.session.add(pj)
    db.session.flush()
    post_pending_journal(pj.id, posted_by_user_id=user_id, reference_type='sales_invoice', reference_id=inv.id)
    return inv
