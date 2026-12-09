"""Material tanpa pemasok harus bisa disimpan.

Layar Material Baru memakai `supplier_id: 0` sebagai nilai awal "belum
dipilih" dan mengirimnya apa adanya. Postgres menolaknya - tidak ada pemasok
bernomor 0 - dan yang sampai ke pemakai cuma "Request failed with status code
500" berisi potongan SQL, padahal dia tidak salah apa-apa (Finance 2026-12-09,
gagal membuat ISOLASI BENING 2 INCH).
"""
import pytest

from models import db


@pytest.fixture
def isian():
    return {
        'code': 'UJI-PMK-1', 'name': 'Isolasi Uji', 'description': '',
        'material_type': 'packaging_materials', 'category': 'Packaging',
        'primary_uom': 'PCS', 'secondary_uom': '', 'cost_per_unit': 0,
        'min_stock_level': 0, 'max_stock_level': 0, 'reorder_point': 0,
        'lead_time_days': 0, 'is_active': True, 'is_hazardous': False,
        'storage_conditions': '', 'expiry_days': 0,
        'safety_stock_qty': None, 'safety_stock_days': None,
        'is_excluded_from_mrp': False, 'supplier_id': 0,
    }


def test_supplier_nol_dianggap_belum_dipilih(client, auth_headers, isian):
    from models.product import Material

    r = client.post('/api/materials/', headers=auth_headers, json=isian)
    assert r.status_code == 201, r.get_json()
    m = db.session.get(Material, r.get_json()['material_id'])
    assert m.supplier_id is None, '0 bukan pemasok, itu "belum dipilih"'
    assert m.primary_uom == 'PCS'


def test_supplier_kosong_juga_diterima(client, auth_headers, isian):
    isian.update({'code': 'UJI-PMK-2', 'supplier_id': ''})
    assert client.post('/api/materials/', headers=auth_headers, json=isian).status_code == 201


def test_mengubah_satuan_tidak_terhalang_supplier_nol(client, auth_headers, isian):
    """Keluhan aslinya: satuan ISOLASI BENING 2 INCH (OCTENIC) tidak bisa
    diubah dari PIECE ke PCS."""
    from models.product import Material

    isian.update({'code': 'UJI-PMK-3', 'primary_uom': 'PIECE'})
    mid = client.post('/api/materials/', headers=auth_headers, json=isian).get_json()['material_id']
    r = client.put(f'/api/materials/{mid}', headers=auth_headers,
                   json={**isian, 'primary_uom': 'PCS', 'supplier_id': 0})
    assert r.status_code == 200, r.get_json()
    assert db.session.get(Material, mid).primary_uom == 'PCS'


def test_pemasok_yang_tidak_ada_diberi_pesan_bukan_galat_sql(client, auth_headers, isian):
    isian.update({'code': 'UJI-PMK-4', 'supplier_id': 999999})
    r = client.post('/api/materials/', headers=auth_headers, json=isian)
    assert r.status_code == 400, r.get_json()
    pesan = r.get_json()['error']
    assert 'pemasok' in pesan.lower()
    assert 'psycopg2' not in pesan and 'INSERT INTO' not in pesan
