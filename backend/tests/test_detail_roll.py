"""Detail satu roll spunlace.

Daftar roll hanya memuat nomor, berat, dan grade. Yang sering ditanya gudang dan
produksi justru tidak ada di baris itu: roll ini dari SPK mana, setelan mesinnya
berapa, dipotong jadi apa saja, dan kainnya sekarang ke mana (keluhan 2026-12-01
"roll spunlace ga bisa diklik untuk memperlihatkan detail roll ya?").

Riwayat stok sengaja dibaca per (produk, nomor batch), bukan per reference_id:
stok roll juga dipotong Surat Jalan, permintaan bahan, dan sliting yang tidak
tahu-menahu soal tabel roll. Tes ini menjaga jalur itu.
"""
from datetime import date

import pytest

from models import db
from models.product import Product
from models.production import WorkOrder


@pytest.fixture
def kain(db_session):
    p = Product(code='FN-DET-50', name='FN Detail 50', material_type='finished_goods',
                primary_uom='KG', is_active=True)
    db_session.add(p)
    db_session.commit()
    db_session.add(WorkOrder(wo_number='NJO-DET-1', product_id=p.id, quantity=1000, uom='KG', status='released'))
    db_session.commit()
    return p


@pytest.fixture
def gudang_kain(db_session):
    from models.warehouse import WarehouseLocation, WarehouseZone
    z = WarehouseZone.query.filter_by(code='WH-KAIN').first()
    if not z:
        z = WarehouseZone(code='WH-KAIN', name='Gudang Kain', material_type='wip', is_active=True)
        db_session.add(z)
        db_session.commit()
        db_session.add(WarehouseLocation(zone_id=z.id, location_code='KAIN-01', rack='R1', level='L1',
                                         position='P1', capacity=100000, capacity_uom='kg', is_active=True))
        db_session.commit()
    return z


def _njo():
    return WorkOrder.query.filter_by(wo_number='NJO-DET-1').first()


def _catat(client, headers, kain, **kw):
    body = {'roll_number': 601, 'product_id': kain.id, 'produced_at': date.today().isoformat(),
            'gross_weight_kg': 130, 'net_weight_kg': 125, 'grade': 'A', 'shift': 'Pagi',
            'work_order_id': _njo().id}
    body.update(kw)
    r = client.post('/api/production/rolls', json=body, headers=headers)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def test_detail_memuat_setelan_mesin_dan_spk(client, auth_headers, kain, gudang_kain):
    roll = _catat(client, auth_headers, kain, roll_number=610, gramasi_gsm=50, width_cm=76,
                  length_m=1000, speed_m_per_min=20, thickness_micron=0.5, notes='warna putih')

    r = client.get(f"/api/production/rolls/{roll['id']}", headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d['display_number'] == '610' and d['work_order_number'] == 'NJO-DET-1'
    assert d['gramasi_gsm'] == 50 and d['width_cm'] == 76 and d['speed_m_per_min'] == 20
    assert d['minutes_per_roll'] == 50          # 1000 m / 20 m per menit
    assert d['shift'] == 'Pagi' and d['notes'] == 'warna putih'
    assert d['created_by_name'] and d['created_at']
    assert d['batch_number'] == '610' and d['stock_remaining_kg'] == 125


def test_riwayat_stok_terbaca_sejak_roll_masuk(client, auth_headers, kain, gudang_kain):
    roll = _catat(client, auth_headers, kain, roll_number=611, net_weight_kg=118)

    d = client.get(f"/api/production/rolls/{roll['id']}", headers=auth_headers).get_json()

    assert len(d['movements']) == 1
    m = d['movements'][0]
    assert m['direction'] == 'in' and m['quantity'] == 118
    assert m['reference_type'] == 'production_roll'
    assert m['location'] and 'Gudang Kain' in m['location']
    assert m['transaction_date'] and m['created_by_name']


def test_kain_yang_dikirim_terlihat_di_riwayat(client, auth_headers, kain, gudang_kain, test_user):
    """Yang ditanya produksi: rollnya sekarang ke mana. Surat Jalan memotong stok
    tanpa menyentuh tabel roll, jadi detailnya harus tetap menemukannya."""
    from utils.inventory_helpers import record_inventory_transaction
    from models.warehouse import Inventory

    roll = _catat(client, auth_headers, kain, roll_number=612, net_weight_kg=100)
    inv = Inventory.query.filter_by(product_id=kain.id, batch_number='612').first()
    inv.quantity_on_hand = 0
    inv.quantity_available = 0
    record_inventory_transaction(transaction_type='stock_out', direction='out', quantity=100,
                                 product_id=kain.id, from_location_id=inv.location_id,
                                 batch_number='612', reference_type='sales_order',
                                 reference_number='SJ-26/12/001', notes='Kirim ke pelanggan',
                                 created_by=test_user.id)
    db.session.commit()

    d = client.get(f"/api/production/rolls/{roll['id']}", headers=auth_headers).get_json()

    assert d['status'] == 'shipped' and d['stock_remaining_kg'] == 0
    keluar = [m for m in d['movements'] if m['direction'] == 'out']
    assert len(keluar) == 1
    assert keluar[0]['reference_number'] == 'SJ-26/12/001'
    assert keluar[0]['reference_type'] == 'sales_order'


def test_potongan_jumbo_roll_ikut_sisa_stoknya(client, auth_headers, kain, gudang_kain):
    induk = _catat(client, auth_headers, kain, roll_number=613, net_weight_kg=120, gross_weight_kg=126)
    client.post(f"/api/production/rolls/{induk['id']}/slit", headers=auth_headers, json={
        'rolls': [{'net_weight_kg': 50}, {'net_weight_kg': 40, 'grade': 'B'}], 'waste_kg': 5,
    })

    d = client.get(f"/api/production/rolls/{induk['id']}", headers=auth_headers).get_json()

    assert [c['display_number'] for c in d['children']] == ['613-1', '613-2']
    assert [c['stock_remaining_kg'] for c in d['children']] == [50, 40]
    assert d['waste_slitting_kg'] == 5
    assert d['stock_remaining_kg'] == 25
    # Sliting memotong stok main roll - mutasinya harus terlihat di riwayat.
    assert any(m['reference_type'] == 'roll_slitting' for m in d['movements'])


def test_jumbo_roll_menunjuk_induknya(client, auth_headers, kain, gudang_kain):
    induk = _catat(client, auth_headers, kain, roll_number=614, net_weight_kg=120)
    anak = client.post(f"/api/production/rolls/{induk['id']}/slit", headers=auth_headers, json={
        'rolls': [{'net_weight_kg': 60}],
    }).get_json()['children'][0]

    d = client.get(f"/api/production/rolls/{anak['id']}", headers=auth_headers).get_json()

    assert d['roll_type'] == 'jumbo'
    assert d['parent_roll_id'] == induk['id'] and d['parent_number'] == '614'
    assert d['children'] == []


def test_roll_yang_tidak_ada_dijawab_404(client, auth_headers):
    r = client.get('/api/production/rolls/999999', headers=auth_headers)

    assert r.status_code == 404
    assert 'tidak ditemukan' in r.get_json()['error'].lower()
