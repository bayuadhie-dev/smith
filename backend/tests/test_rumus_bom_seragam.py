"""One BOM formula everywhere: the same product written per pack or per carton must give the same need.

Order: 240 packs, 24 per carton. Need: 1 KG per 10 packs = 24 KG, plus 5% scrap = 25.2 KG.
"""
import pytest

from tests.test_mrp_lot_sizing import _confirmed_so, _planned_order_for, _setup_product_with_bom

BOMS = {'per pack': (1, 'PCS', 0.1), 'per 10 packs': (10, 'PCS', 1), 'per carton': (1, 'carton', 2.4), 'per 5 cartons': (5, 'carton', 12)}


@pytest.fixture(params=BOMS)
def dunia(request, db_session, test_user):
    from models.production import BillOfMaterials, WorkOrder
    product, material = _setup_product_with_bom(db_session)
    bom = BillOfMaterials.query.one()
    bom.batch_size, bom.batch_uom, bom.items[0].quantity = BOMS[request.param]
    bom.pack_per_carton, bom.items[0].scrap_percent, bom.items[0].unit_cost = 24, 5, 1000
    so = _confirmed_so(db_session, test_user, product, quantity=240)
    wo = WorkOrder(wo_number='WO-RUMUS', product_id=product.id, quantity=240, uom='PCS', status='planned')
    db_session.add(wo)
    db_session.commit()
    return product, material, bom, so, wo


def test_mrp_screens_agree(client, auth_headers, dunia):
    from utils.mrp_time_phased import _explode_so_materials
    product, material, bom, so, _ = dunia
    need = pytest.approx(25.2)
    assert _explode_so_materials(so) == {material.id: need}
    r = client.get('/api/mrp/requirements?include_forecasts=false', headers=auth_headers).get_json()
    assert [x['total_quantity'] for x in r['requirements']] == [need]
    r = client.post('/api/mrp/check-and-create-po', headers=auth_headers, json={
        'items': [{'product_id': product.id, 'quantity': 240}], 'auto_create_po': False}).get_json()
    assert [x['required_quantity'] for x in r['shortage_items']] == [need]
    r = client.post('/api/mrp/simulation/scenarios', headers=auth_headers, json={
        'scenarios': [{'name': 'A', 'demand_multiplier': 1.0, 'include_forecasts': False}], 'include_forecasts': False})
    assert r.status_code == 200, r.get_json()
    assert '25.2' in r.get_data(as_text=True)
    r = client.get(f'/api/production/boms/{bom.id}/shortage-analysis?production_qty=240', headers=auth_headers)
    assert r.status_code == 200 and '25.2' in r.get_data(as_text=True)


def test_mrp_run_agrees(db_session, dunia):
    from utils.mrp_engine import run_mrp
    _, material, _, _, wo = dunia
    db_session.delete(wo)                          # an open work order firms the demand
    db_session.commit()
    assert _planned_order_for(run_mrp(horizon_weeks=12, include_forecasts=False), material.code)['quantity'] == pytest.approx(25.2)


def test_cost_print_and_reservation_agree(client, auth_headers, dunia):
    from utils.auto_reserve import _get_bom_requirements
    from utils.costing_helper import calculate_standard_costs_from_bom
    from utils.document_generator import _build_spk_bom_rows
    product, _, _, _, wo = dunia
    assert calculate_standard_costs_from_bom(product.id, 240)[0] == pytest.approx(25200)
    assert calculate_standard_costs_from_bom(product.id, 1)[0] == pytest.approx(105)     # cost of one pack, not of one carton
    assert [r['quantity'] for r in _build_spk_bom_rows(product.id, 240)] == [pytest.approx(25.2)]
    assert [x[1] for x in _get_bom_requirements(product.id, 240)] == [pytest.approx(24)]   # scrap left out here
    row = client.get(f'/api/production/work-orders/{wo.id}', headers=auth_headers).get_json()['work_order']['bom_materials'][0]
    assert (row['quantity_per_batch'], row['required_quantity'], row['effective_quantity']) == pytest.approx((0.1, 24, 25.2))
