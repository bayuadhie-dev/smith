"""Requests of 2026-12-31: delete a cancelled order, open a BOM to raw materials,
PPN choice on a down payment invoice, and a receipt read in its order's unit."""
from datetime import date

import pytest

from models import db
from tests.test_invoice_dp_penjualan import _dp, siap, so  # noqa: F401  (fixtures)
from tests.test_terima_satuan_pesan_vs_stok import _lokasi, _terima, po_rol, rol  # noqa: F401  (fixtures)


@pytest.fixture
def so_batal(db_session, so):  # noqa: F811
    from models.production import WorkOrder
    so.status = 'cancelled'
    wo = WorkOrder(wo_number='WO-HAPUS-1', product_id=so.items[0].product_id, quantity=10, uom='PCS',
                   status='cancelled', sales_order_id=so.id)
    db_session.add(wo)
    db_session.commit()
    return so, wo


def test_cancelled_order_is_deleted_and_its_work_order_stays(client, auth_headers, so_batal):
    from models.production import WorkOrder
    from models.sales import SalesOrder, SalesOrderItem
    so_id, wo_id = so_batal[0].id, so_batal[1].id
    r = client.delete(f'/api/sales/orders/{so_id}', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    db.session.expire_all()
    assert db.session.get(SalesOrder, so_id) is None
    assert SalesOrderItem.query.filter_by(order_id=so_id).count() == 0
    wo = db.session.get(WorkOrder, wo_id)
    assert (wo.status, wo.sales_order_id) == ('cancelled', None)


def test_running_work_order_or_delivery_note_blocks_the_deletion(client, auth_headers, db_session, so_batal):
    from models.sales import SalesOrder
    from models.shipping import ShippingOrder
    order, wo = so_batal
    so_id = order.id
    wo.status = 'released'
    db_session.commit()
    r = client.delete(f'/api/sales/orders/{so_id}', headers=auth_headers)
    assert r.status_code == 400 and 'WO-HAPUS-1' in r.get_json()['error']
    wo.status = 'cancelled'
    db_session.add(ShippingOrder(shipping_number='SHP-HAPUS-1', customer_id=order.customer_id, sales_order_id=so_id,
                                 shipping_date=date.today(), status='cancelled'))
    db_session.commit()
    r = client.delete(f'/api/sales/orders/{so_id}', headers=auth_headers)
    assert r.status_code == 400 and 'SHP-HAPUS-1' in r.get_json()['error']
    assert db.session.get(SalesOrder, so_id) is not None


def test_order_with_invoice_or_still_running_is_kept(client, auth_headers, db_session, so):  # noqa: F811
    r = client.delete(f'/api/sales/orders/{so.id}', headers=auth_headers)
    assert r.status_code == 400 and 'Batalkan' in r.get_json()['error']
    nomor = _dp(client, auth_headers, sales_order_id=so.id, percent=10).get_json()['invoice_number']
    so.status = 'cancelled'
    db_session.commit()
    r = client.delete(f'/api/sales/orders/{so.id}', headers=auth_headers)
    assert r.status_code == 400 and nomor in r.get_json()['error']


def test_bom_opens_through_the_fabric_to_raw_materials(client, auth_headers, db_session):
    from models.product import Material, Product
    from models.production import BillOfMaterials, BOMItem
    jadi = Product(code='FG-GLV', name='Glove 4S', material_type='finished_goods', primary_uom='PCK', is_active=True)
    kain = Product(code='WIP-KG', name='Kain Glove', material_type='wip', primary_uom='PCS', is_active=True)
    dot = Material(code='RM-DOT', name='Pearl Dot', material_type='raw_materials', category='x', primary_uom='KG', is_active=True)
    db_session.add_all([jadi, kain, dot])
    db_session.flush()
    atas = BillOfMaterials(bom_number='BOM-GLV', product_id=jadi.id, batch_size=2, batch_uom='CTN', pack_per_carton=39)
    bawah = BillOfMaterials(bom_number='BOM-KG', product_id=kain.id, batch_size=100, batch_uom='PCS')
    db_session.add_all([atas, bawah])
    db_session.flush()
    db_session.add_all([
        BOMItem(bom_id=atas.id, line_number=1, product_id=kain.id, quantity=312, uom='PCS'),
        BOMItem(bom_id=atas.id, line_number=2, material_id=dot.id, quantity=1, uom='KG'),
        BOMItem(bom_id=bawah.id, line_number=1, material_id=dot.id, quantity=5, uom='KG', scrap_percent=10)])
    db_session.commit()

    d = client.get(f'/api/boms/{atas.id}/rincian', headers=auth_headers).get_json()
    assert (d['jumlah'], d['satuan']) == (78, 'PCK')           # one batch: 2 cartons of 39
    assert (d['baris'][0]['bom_number'], d['baris'][0]['isi'][0]['nama']) == ('BOM-KG', 'Pearl Dot')
    assert d['baris'][0]['isi'][0]['jumlah'] == pytest.approx(312 / 100 * 5 * 1.1)
    # Semi-finished goods are opened, so only the raw material is left, summed over both levels.
    assert [(b['kode'], b['jumlah']) for b in d['bahan_baku']] == [('RM-DOT', pytest.approx(18.16))]
    dobel = client.get(f'/api/boms/{atas.id}/rincian?jumlah=156', headers=auth_headers).get_json()
    assert dobel['bahan_baku'][0]['jumlah'] == pytest.approx(36.32)
    assert client.get(f'/api/boms/{atas.id}/rincian?jumlah=-1', headers=auth_headers).status_code == 400


def test_bom_that_uses_itself_does_not_loop(client, auth_headers, db_session):
    from models.product import Product
    from models.production import BillOfMaterials, BOMItem
    a, b = (Product(code=k, name=k, material_type='wip', primary_uom='PCS', is_active=True) for k in ('PUTAR-A', 'PUTAR-B'))
    db_session.add_all([a, b])
    db_session.flush()
    boms = [BillOfMaterials(bom_number=f'BOM-{p.code}', product_id=p.id, batch_size=1, batch_uom='PCS') for p in (a, b)]
    db_session.add_all(boms)
    db_session.flush()
    db_session.add_all([BOMItem(bom_id=boms[0].id, line_number=1, product_id=b.id, quantity=1, uom='PCS'),
                        BOMItem(bom_id=boms[1].id, line_number=1, product_id=a.id, quantity=1, uom='PCS')])
    db_session.commit()
    d = client.get(f'/api/boms/{boms[0].id}/rincian', headers=auth_headers).get_json()
    assert d['baris'][0]['isi'][0]['berulang'] is True


@pytest.mark.parametrize('mode,dpp,ppn,simpan', [('exclude', 1110000, 122100, 'exclude'), ('include', 1000000, 110000, 'exclude'),
                                                 ('none', 1110000, 0, 'none')])
def test_down_payment_ppn_choice(client, auth_headers, siap, mode, dpp, ppn, simpan):  # noqa: F811
    from models.finance import Invoice
    r = _dp(client, auth_headers, customer_id=siap['c'].id, amount=1110000, tax_rate=11, tax_mode=mode)
    assert r.status_code == 201, r.get_json()
    inv = db.session.get(Invoice, r.get_json()['invoice_id'])
    assert (float(inv.subtotal), float(inv.tax_amount), float(inv.total_amount)) == (dpp, ppn, dpp + ppn)
    assert inv.tax_mode == simpan
    assert _dp(client, auth_headers, customer_id=siap['c'].id, amount=1, tax_mode='salah').status_code == 400


def test_percentage_down_payment_counts_the_dpp_whatever_the_choice(client, auth_headers, so):  # noqa: F811
    r = _dp(client, auth_headers, sales_order_id=so.id, percent=10, tax_mode='include')
    assert r.get_json()['total_amount'] == pytest.approx(28971000)


def test_receipt_reads_in_the_unit_of_its_order(client, auth_headers, db_session, po_rol, rol):  # noqa: F811
    from models.purchasing import GRNItem
    po, it, _ = po_rol
    _terima(client, auth_headers, po, it, rol, _lokasi(db_session), 160000, entered=20)
    gi = GRNItem.query.filter_by(po_item_id=it.id).one()

    def tampil():
        b = client.get(f'/api/purchasing/grn/{gi.grn_id}', headers=auth_headers).get_json()['items'][0]
        return b['display_qty'], b['display_uom'], b['display_factor']
    assert tampil() == (20, 'ROL', 8000)
    it.uom = 'ROLL'            # the order's own spelling
    db_session.commit()
    assert tampil() == (20, 'ROLL', 8000)
    it.uom, it.quantity = 'PCS', 240000   # ordered in the stock unit, typed in rolls
    db_session.commit()
    assert tampil() == (160000, 'PCS', 1)
    assert float(gi.quantity_received) == 160000
