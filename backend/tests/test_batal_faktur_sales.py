"""Sales may cancel a sales invoice (not a purchase one); weekly plan reads material stock by material."""
import pytest
from flask_jwt_extended import create_access_token

from tests.test_void_gl import _create_sales_invoice, _setup_accounts


@pytest.fixture
def sales_headers(app, db_session, test_user):
    from models import User
    from models.user import Permission, Role, RolePermission, UserRole
    u = User(username='sales-uji', email='sales-uji@example.com', full_name='Sales', is_active=True)
    u.set_password('uji-saja-123')
    r = Role(name='Sales uji', is_active=True)
    db_session.add_all([u, r])
    db_session.flush()
    for name in ('invoices.create', 'invoices.view'):
        p = Permission.query.filter_by(name=name).first()
        if not p:
            p = Permission(name=name, resource='invoices', module='invoices', action=name.split('.')[1], is_active=True)
            db_session.add(p)
            db_session.flush()
        db_session.add(RolePermission(role_id=r.id, permission_id=p.id))
    db_session.add(UserRole(user_id=u.id, role_id=r.id))
    db_session.commit()
    return {'Authorization': f'Bearer {create_access_token(identity=str(u.id))}'}


def test_sales_cancels_sales_invoice(client, auth_headers, sales_headers, db_session, test_customer, test_product):
    from models.finance import AccountingEntry, Invoice
    _setup_accounts(db_session)
    inv = _create_sales_invoice(client, auth_headers, test_customer.id, test_product.id, qty=5, unit_price=100.0)['invoice_id']
    row = next(i for i in client.get('/api/finance/invoices', headers=sales_headers).get_json()['invoices'] if i['id'] == inv)
    assert row['journaled'] is True
    url = f'/api/finance/invoices/{inv}'
    assert client.delete(url, headers=sales_headers).status_code == 403
    assert client.post(f'{url}/void', headers=sales_headers, json={'reason': ' '}).status_code == 400
    r = client.post(f'{url}/void', headers=sales_headers, json={'reason': 'salah harga'})
    assert r.status_code == 200 and not r.get_json()['deleted'], r.get_json()
    db_session.expire_all()
    assert db_session.get(Invoice, inv).status == 'cancelled'          # kept, so Finance can see it
    rows = AccountingEntry.query.filter(AccountingEntry.reference_id == inv).all()
    assert any('salah harga' in (e.description or '') for e in rows)
    assert sum(float(e.debit_amount or 0) - float(e.credit_amount or 0) for e in rows) == pytest.approx(0)


def test_sales_cannot_cancel_purchase_invoice(client, sales_headers, db_session, test_user):
    from datetime import date
    from models.finance import Invoice
    inv = Invoice(invoice_number='PI-UJI', invoice_type='purchase', invoice_date=date.today(), due_date=date.today(),
                  subtotal=100, total_amount=100, balance_due=100, status='draft', created_by=test_user.id)
    db_session.add(inv)
    db_session.commit()
    r = client.post(f'/api/finance/invoices/{inv.id}/void', headers=sales_headers, json={'reason': 'x'})
    assert r.status_code == 403
    assert db_session.get(Invoice, inv.id).status == 'draft'


def test_weekly_plan_and_mrp_read_material_stock(client, auth_headers, db_session, test_user):
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone
    from routes.weekly_production_plan import check_material_availability
    from tests.test_mrp_lot_sizing import _setup_product_with_bom
    product, material = _setup_product_with_bom(db_session)
    zone = WarehouseZone(code='Z-UJI', name='Uji', material_type='raw_materials')
    db_session.add(zone)
    db_session.flush()
    loc = WarehouseLocation(zone_id=zone.id, location_code='L-UJI', rack='1', level='1', position='1', capacity=1000, capacity_uom='KG')
    db_session.add(loc)
    db_session.flush()

    def stock(qty, status, **owner):
        db_session.add(Inventory(location_id=loc.id, quantity_on_hand=qty, quantity_available=qty, stock_status=status, **owner))
        db_session.commit()
    stock(999, 'available', product_id=product.id)          # must not count as the material's stock
    stock(60, 'available', material_id=material.id)
    stock(500, 'rejected', material_id=material.id)
    status, short = check_material_availability(product.id, 100)
    assert status == 'shortage' and (short[0]['available'], short[0]['shortage']) == (60, 40)
    stock(40, 'available', material_id=material.id)         # a second lot adds up
    assert check_material_availability(product.id, 100) == ('available', [])

    # The MRP screens add up the same lots.
    from routes.mrp import get_current_stock as mrp_stock
    from utils.bom_explosion import get_current_stock
    assert (mrp_stock(material.id), get_current_stock(material_id=material.id)) == (100, 100)
    r = client.post('/api/mrp/check-and-create-po', headers=auth_headers, json={
        'items': [{'product_id': product.id, 'quantity': 130}], 'auto_create_po': False}).get_json()
    assert [x['shortage_quantity'] for x in r['shortage_items']] == [30]
