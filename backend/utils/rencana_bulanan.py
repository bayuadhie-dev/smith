"""Rules of the monthly production plan (owner, 2026-12-30).

- A row is filled from sales orders ticked for production and from the forecast.
- What is already planned cannot be taken again; only the remainder is offered.
- A forecast that became a sales order is not counted twice: orders of the month
  eat the forecast first, and taking an order replaces the forecast already planned.
- A row can never drop below what its SPK have already taken.
"""
import calendar
from datetime import date
from decimal import Decimal

from models import db
from models.production import BillOfMaterials, WorkOrder
from models.product import Product
from models.rencana_bulanan import MonthlyPlanItem, MonthlyPlanSource
from models.sales import ForecastHeader, ForecastLine, ForecastLineMonth, SalesOrder, SalesOrderItem
from utils.hasil_batch import HasilError, _angka, _d, _tanggal, tambah_bulan

NOL = Decimal('0')
SO_TERBUKA = ('confirmed', 'in_production', 'ready', 'partial')


def baca_bulan(teks):
    try:
        t, b = str(teks or '').split('-')[:2]
        return date(int(t), int(b), 1)
    except ValueError:
        raise HasilError('Bulan belum dipilih')


def _satuan_rencana(qty, uom, produk):
    from utils.bom_explosion import _convert_to_uom
    return _d(round(_convert_to_uom(float(qty or 0), uom, produk.primary_uom, None, produk.id), 2))


def jumlah(item):
    return sum((_d(s.quantity) for s in item.sumber), NOL)


def spk_item(item, semua=False):
    q = WorkOrder.query.filter_by(monthly_plan_item_id=item.id)
    return (q if semua else q.filter(WorkOrder.status != 'cancelled')).order_by(WorkOrder.id).all()


def terpakai_spk(item, kecuali=None):
    return sum((_d(w.quantity) for w in spk_item(item) if w.id != kecuali), NOL)


# ───────────────────────── sales order ─────────────────────────
def sisa_so(so_ids=None):
    """{(sales_order_id, product_id): row} of open orders ticked for production, with what is left to plan."""
    q = (db.session.query(SalesOrder, SalesOrderItem, Product)
         .join(SalesOrderItem, SalesOrderItem.order_id == SalesOrder.id)
         .join(Product, Product.id == SalesOrderItem.product_id)
         .filter(SalesOrder.status.in_(SO_TERBUKA), SalesOrder.untuk_produksi.is_(True)))
    if so_ids is not None:
        q = q.filter(SalesOrder.id.in_(so_ids))
    out = {}
    for so, it, p in q.order_by(SalesOrder.required_date, SalesOrder.id).all():
        r = out.setdefault((so.id, p.id), {'so': so, 'produk': p, 'pesanan': NOL, 'terkirim': NOL, 'direncanakan': NOL,
                                           'satuan_so': it.uom})
        r['pesanan'] += _satuan_rencana(it.quantity, it.uom, p)
        r['terkirim'] += _satuan_rencana(it.quantity_shipped, it.uom, p)
    if out:
        for so_id, pid, qty in (db.session.query(MonthlyPlanSource.sales_order_id, MonthlyPlanItem.product_id,
                                                 db.func.sum(MonthlyPlanSource.quantity))
                                .join(MonthlyPlanItem, MonthlyPlanItem.id == MonthlyPlanSource.item_id)
                                .filter(MonthlyPlanSource.sales_order_id.in_({k[0] for k in out}))
                                .group_by(MonthlyPlanSource.sales_order_id, MonthlyPlanItem.product_id)):
            if (so_id, pid) in out:
                out[(so_id, pid)]['direncanakan'] = _d(qty)
    for r in out.values():
        # Shipped from stock needs no production; planned and then shipped is only subtracted once.
        r['sisa'] = max(NOL, r['pesanan'] - max(r['direncanakan'], r['terkirim']))
    return out


# ───────────────────────── forecast ─────────────────────────
def forecast_bulan(bulan, product_id=None):
    """{product_id: row}: approved forecast of the month minus the orders of that month."""
    q = (db.session.query(ForecastLine.product_id, ForecastLineMonth.quantity)
         .join(ForecastLineMonth, ForecastLineMonth.line_id == ForecastLine.id)
         .join(ForecastHeader, ForecastHeader.id == ForecastLine.header_id)
         .filter(ForecastHeader.status == 'approved', ForecastLineMonth.period == bulan, ForecastLineMonth.quantity > 0))
    if product_id:
        q = q.filter(ForecastLine.product_id == product_id)
    out = {}
    for pid, qty in q.order_by(ForecastHeader.id).all():       # the newest approved forecast wins
        out[pid] = {'produk': db.session.get(Product, pid), 'forecast': _d(qty), 'so': NOL, 'direncanakan': NOL}
    if not out:
        return out
    periode = db.func.coalesce(SalesOrder.required_date, SalesOrder.order_date)
    for it in (SalesOrderItem.query.join(SalesOrder, SalesOrder.id == SalesOrderItem.order_id)
               .filter(SalesOrderItem.product_id.in_(list(out)), SalesOrder.status.notin_(('draft', 'cancelled')),
                       periode >= bulan, periode < tambah_bulan(bulan, 1)).all()):
        r = out[it.product_id]
        r['so'] += _satuan_rencana(it.quantity, it.uom, r['produk'])
    for s in (MonthlyPlanSource.query.join(MonthlyPlanItem, MonthlyPlanItem.id == MonthlyPlanSource.item_id)
              .filter(MonthlyPlanItem.bulan == bulan, MonthlyPlanSource.sales_order_id.is_(None),
                      MonthlyPlanItem.product_id.in_(list(out))).all()):
        out[s.item.product_id]['direncanakan'] += _d(s.quantity)
    for r in out.values():
        r['bersih'] = max(NOL, r['forecast'] - r['so'])
        r['sisa'] = max(NOL, r['bersih'] - r['direncanakan'])
    return out


# ───────────────────────── isi rencana ─────────────────────────
def _baris(bulan, produk, user_id, butuh=None):
    item = MonthlyPlanItem.query.filter_by(bulan=bulan, product_id=produk.id).with_for_update().first()
    if item:
        return item
    akhir = bulan.replace(day=calendar.monthrange(bulan.year, bulan.month)[1])
    mulai = min(max(date.today(), bulan), akhir)
    item = MonthlyPlanItem(bulan=bulan, product_id=produk.id, uom=produk.primary_uom or 'PCS', mulai=mulai,
                           selesai=butuh if butuh and mulai <= butuh <= akhir else akhir, created_by=user_id)
    db.session.add(item)
    db.session.flush()
    return item


def ambil(bulan, daftar, user_id):
    """Take [{sales_order_id | null, product_id, quantity}] into the plan of the month."""
    if not daftar:
        raise HasilError('Belum ada barang yang dipilih')
    ids = {int(d['sales_order_id']) for d in daftar if d.get('sales_order_id')}
    if ids:
        # Two planners taking the same order wait for each other here.
        SalesOrder.query.filter(SalesOrder.id.in_(ids)).order_by(SalesOrder.id).with_for_update().all()
    for d in daftar:
        so_id, pid = int(d.get('sales_order_id') or 0) or None, int(d.get('product_id') or 0)
        r = sisa_so({so_id}).get((so_id, pid)) if so_id else forecast_bulan(bulan, pid).get(pid)
        if not r:
            raise HasilError('Sales order atau forecast yang dipilih sudah tidak bisa direncanakan. Muat ulang halaman.', 409)
        asal = r['so'].order_number if so_id else 'Forecast'
        qty = _angka(d.get('quantity'), f"Jumlah {r['produk'].name}")
        if qty <= 0:
            raise HasilError(f"Jumlah {r['produk'].name} belum diisi")
        if qty > r['sisa']:
            raise HasilError(f"{asal}: {r['produk'].name} tinggal {float(r['sisa']):g} {r['produk'].primary_uom} yang belum "
                             'direncanakan', 409)
        item = _baris(bulan, r['produk'], user_id, r['so'].required_date if so_id else None)
        s = next((x for x in item.sumber if x.sales_order_id == so_id), None)
        if s:
            s.quantity = _d(s.quantity) + qty
        else:
            item.sumber.append(MonthlyPlanSource(sales_order_id=so_id, quantity=qty))
        if so_id:
            _ganti_forecast(item, qty)
        db.session.flush()


def _ganti_forecast(item, masuk):
    """An order that arrives after its forecast was planned replaces it instead of adding to it."""
    f = next((x for x in item.sumber if x.sales_order_id is None), None)
    if not f:
        return
    r = forecast_bulan(item.bulan, item.product_id).get(item.product_id)
    batas = min(_d(f.quantity), r['bersih'] if r else NOL)
    f.quantity = max(_d(f.quantity) - masuk, batas)
    if f.quantity <= 0:
        item.sumber.remove(f)


def cek_cukup_untuk_spk(item):
    pakai = terpakai_spk(item)
    if jumlah(item) < pakai:
        raise HasilError(f'{item.product.name}: {float(pakai):g} {item.uom} sudah masuk SPK, rencananya tidak bisa lebih '
                         'kecil dari itu. Kecilkan atau batalkan SPK-nya dulu.', 409)


def ubah(item, d):
    if 'mulai' in d:
        item.mulai = _tanggal(d['mulai'], 'Tanggal rencana', boleh_depan=True)
    if 'selesai' in d:
        item.selesai = _tanggal(d['selesai'], 'Tanggal selesai', boleh_depan=True)
    if item.selesai < item.mulai:
        raise HasilError('Tanggal selesai tidak boleh sebelum tanggal rencana')
    if 'catatan' in d:
        item.catatan = (d['catatan'] or '').strip() or None
    for b in d.get('sumber') or []:
        s = next((x for x in item.sumber if x.id == b.get('id')), None)
        if not s:
            raise HasilError('Asal rencana tidak ditemukan. Muat ulang halaman.', 409)
        qty = _angka(b.get('quantity'), 'Jumlah')
        tambah = qty - _d(s.quantity)
        if tambah > 0:
            r = (sisa_so({s.sales_order_id}).get((s.sales_order_id, item.product_id)) if s.sales_order_id
                 else forecast_bulan(item.bulan, item.product_id).get(item.product_id))
            sisa = r['sisa'] if r else NOL
            if tambah > sisa:
                raise HasilError(f'Paling banyak {float(_d(s.quantity) + sisa):g} {item.uom}, sesuai sisa yang belum '
                                 'direncanakan', 409)
        if qty <= 0:
            item.sumber.remove(s)
        else:
            s.quantity = qty
        db.session.flush()
    cek_cukup_untuk_spk(item)


def hapus(item):
    ada = spk_item(item)
    if ada:
        raise HasilError(f'{item.product.name} sudah punya SPK {ada[0].wo_number}. Batalkan SPK-nya dulu.', 409)
    WorkOrder.query.filter_by(monthly_plan_item_id=item.id).update({'monthly_plan_item_id': None},
                                                                   synchronize_session=False)
    db.session.delete(item)


# ───────────────────────── SO dibatalkan ─────────────────────────
def spk_penahan_so(order_id):
    """SPK that still need the quantity this order brought into the plan."""
    out = []
    for s in MonthlyPlanSource.query.filter_by(sales_order_id=order_id).all():
        if jumlah(s.item) - _d(s.quantity) < terpakai_spk(s.item):
            out += spk_item(s.item)
    return out


def lepas_so(order_id):
    """Take the order out of every plan. Returns the product names that changed."""
    nama = []
    for s in MonthlyPlanSource.query.filter_by(sales_order_id=order_id).all():
        item = s.item
        nama.append(item.product.name)
        item.sumber.remove(s)
        if not item.sumber and not spk_item(item):
            hapus(item)
    db.session.flush()
    return nama


def punya_bom(product_ids):
    return {p for (p,) in db.session.query(BillOfMaterials.product_id).filter(
        BillOfMaterials.product_id.in_(list(product_ids)), BillOfMaterials.is_active.is_(True))}
