"""Cancelling a shipment returns stock, the SO's shipped quantity and the journal."""
from datetime import date

import pytest

from models import Inventory, db
from tests.test_void_gl import _setup_accounts


@pytest.fixture
def kirim(client, auth_headers, db_session, test_customer, test_product, test_user):
    from models.sales import SalesOrder, SalesOrderItem
    from models.shipping import ShippingOrder
    from models.warehouse import WarehouseLocation, WarehouseZone
    _setup_accounts(db_session)
    so = SalesOrder(order_number='SO-BTL-1', customer_id=test_customer.id, order_date=date.today(), status='confirmed',
                    subtotal=0, total_amount=0, created_by=test_user.id)
    zone = WarehouseZone(code='Z-BTL', name='Zona', zone_type='all', material_type='all')
    db_session.add_all([so, zone])
    db_session.flush()
    loc = WarehouseLocation(zone_id=zone.id, location_code='LOC-BTL', rack='R', level='L', position='P',
                            capacity=1000, capacity_uom='pcs')
    db_session.add_all([loc, SalesOrderItem(order_id=so.id, line_number=1, product_id=test_product.id, quantity=10,
                                            uom='PCS', unit_price=1000, total_price=10000)])
    db_session.flush()
    for batch, qty in (('B1', 3), ('B2', 50)):
        db_session.add(Inventory(product_id=test_product.id, batch_number=batch, quantity_on_hand=qty,
                                 quantity_available=qty, quantity_reserved=0, location_id=loc.id))
        db_session.commit()
    r = client.post('/api/shipping/orders', headers=auth_headers, json={
        'sales_order_id': so.id, 'customer_id': test_customer.id, 'shipping_date': date.today().isoformat(),
        'items': [{'product_id': test_product.id, 'quantity': 4, 'uom': 'PCS'}]})
    assert r.status_code == 201, r.get_json()
    return db.session.get(ShippingOrder, r.get_json()['shipping_id'])


def _stok():
    db.session.expire_all()
    return {i.batch_number: (float(i.quantity_on_hand), float(i.quantity_available)) for i in Inventory.query.all()}


def _batal(client, headers, o):
    return client.put(f'/api/shipping/orders/{o.id}/status', headers=headers, json={'status': 'cancelled'})


def test_stok_dan_qty_so_kembali_ke_batch_asal(client, auth_headers, kirim):
    assert _stok() == {'B1': (0, 0), 'B2': (49, 49)}
    r = _batal(client, auth_headers, kirim)
    assert r.status_code == 200, r.get_json()
    assert _stok() == {'B1': (3, 3), 'B2': (50, 50)}
    assert float(kirim.sales_order.items[0].quantity_shipped) == 0
    assert kirim.status == 'cancelled'


def test_batal_dua_kali_tidak_menambah_stok(client, auth_headers, kirim):
    from utils.shipment_cancel import ShipmentCancelError, cancel_shipment
    _batal(client, auth_headers, kirim)
    _batal(client, auth_headers, kirim)
    with pytest.raises(ShipmentCancelError):
        cancel_shipment(kirim.id, 1)
    assert _stok()['B2'] == (50, 50)


def test_jurnal_hpp_dibalik(client, auth_headers, kirim):
    from models.approval_workflow import PendingJournalEntry
    from models.finance import Account, AccountingEntry
    from utils.finance_helpers import post_pending_journal
    a, b = Account.query.filter_by(is_header=False).limit(2).all()
    AccountingEntry.query.filter_by(reference_type='sales_delivery', reference_id=kirim.id).delete()
    p = PendingJournalEntry(entry_date=date.today(), description='HPP', reference=kirim.shipping_number,
                            lines=[{'account_id': a.id, 'debit': 400, 'credit': 0, 'description': 'x'},
                                   {'account_id': b.id, 'debit': 0, 'credit': 400, 'description': 'x'}],
                            total_debit=400, total_credit=400, created_by=1)
    db.session.add(p)
    db.session.flush()
    post_pending_journal(p.id, posted_by_user_id=1, reference_type='sales_delivery', reference_id=kirim.id)
    db.session.commit()
    assert _batal(client, auth_headers, kirim).status_code == 200
    bersih = {}
    for e in AccountingEntry.query.filter(AccountingEntry.reference_id == kirim.id,
                                          AccountingEntry.reference_type.in_(['sales_delivery', 'void_sales_delivery'])):
        bersih[e.account_id] = bersih.get(e.account_id, 0) + float(e.debit_amount or 0) - float(e.credit_amount or 0)
    assert set(bersih) == {a.id, b.id} and not any(bersih.values())


def test_ditolak_kalau_sudah_masuk_invoice(client, auth_headers, kirim):
    from models.finance import Invoice
    inv = Invoice(invoice_number='INV-BTL', invoice_type='sales', invoice_date=date.today(), status='sent',
                  customer_id=kirim.customer_id)
    db.session.add(inv)
    db.session.flush()
    kirim.invoice_id = inv.id
    db.session.commit()
    r = _batal(client, auth_headers, kirim)
    assert r.status_code == 400 and 'INV-BTL' in r.get_json()['error']
    assert _stok()['B2'] == (49, 49)


def test_hapus_hanya_sesudah_batal(client, auth_headers, kirim):
    from models.shipping import ShippingItem, ShippingOrder
    url, sid = f'/api/shipping/orders/{kirim.id}', kirim.id
    assert client.delete(url, headers=auth_headers).status_code == 400
    assert client.put(url, headers=auth_headers, json={'status': 'cancelled'}).status_code == 400
    assert client.put(url, headers=auth_headers, json={'notes': 'tanpa alasan'}).status_code == 400  # a change needs a reason and an approval
    _batal(client, auth_headers, kirim)
    r = client.delete(url, headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    assert not db.session.get(ShippingOrder, sid) and not ShippingItem.query.filter_by(shipping_id=sid).count()
    assert _stok()['B2'] == (50, 50)


def test_jalur_lama_dari_so_ditutup(client, auth_headers, kirim):
    r = client.post(f'/api/documents/generate-from-sales-order/{kirim.sales_order_id}', headers=auth_headers)
    assert r.status_code == 410
    assert _stok()['B2'] == (49, 49)
