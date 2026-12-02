"""Daftar Tutup Batch.

Diminta 2026-12-02: Tutup Batch dulu hanya bisa dicapai dari tautan di halaman
Tutup SPK, yang sendirinya lewat detail SPK - praktis tersembunyi dari Admin
Closing yang justru memakainya tiap hari. Sekarang ada di menu Produksi, dengan
tiga saringan: siap ditutup, masih berjalan, sudah ditutup.

Yang dijaga: endpoint-nya memberi kolom yang dibutuhkan layar itu (mesin, shift,
satuan) dan saringan admin_closed benar-benar menyaring.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def batch(db_session, test_product):
    from models.batch_scheduling import ProductionBatch, ProductionRecipe
    from models.production import Machine, WorkOrder

    mesin = Machine(code='MC-TTP', name='Mesin Uji Tutup', machine_type='spunlace',
                    status='idle', machine_number='T1', is_active=True)
    db_session.add(mesin)
    db_session.commit()
    resep = ProductionRecipe(product_id=test_product.id, machine_id=mesin.id, batch_size=100,
                             rate_per_hour=50, is_default=True, is_active=True)
    wo = WorkOrder(wo_number='WO-TTP-1', product_id=test_product.id, quantity=200, uom='KG',
                   status='in_progress', machine_id=mesin.id)
    db_session.add_all([resep, wo])
    db_session.commit()

    dibuat = []
    for i, (status, ditutup) in enumerate([('completed', False), ('in_progress', False),
                                           ('completed', True)], start=1):
        b = ProductionBatch(batch_number=f'T1{i}1 2L 26', work_order_id=wo.id,
                            machine_id=mesin.id, recipe_id=resep.id,
                            scheduled_date=date.today(), shift_number=1, sequence_in_shift=i,
                            planned_qty=100, realized_qty=100 if status == 'completed' else 40,
                            status=status, admin_closed=ditutup)
        db_session.add(b)
        dibuat.append(b)
    db_session.commit()
    return mesin, wo, dibuat


def test_daftarnya_memberi_mesin_shift_dan_satuan(client, auth_headers, batch):
    mesin, wo, dibuat = batch

    r = client.get('/api/production/batches/records', headers=auth_headers,
                   query_string={'per_page': 1000})
    assert r.status_code == 200, r.get_json()
    baris = next(x for x in r.get_json()['items'] if x['batch_number'] == dibuat[0].batch_number)

    assert baris['machine_code'] == mesin.code
    assert baris['shift_number'] == 1
    assert baris['uom'] == 'KG'
    assert baris['wo_number'] == wo.wo_number


def test_saringan_belum_ditutup_menyaring(client, auth_headers, batch):
    _, _, dibuat = batch

    r = client.get('/api/production/batches/records', headers=auth_headers,
                   query_string={'per_page': 1000, 'admin_closed': 'false'})
    nomor = [x['batch_number'] for x in r.get_json()['items']]

    assert dibuat[0].batch_number in nomor        # completed, belum ditutup
    assert dibuat[1].batch_number in nomor        # masih berjalan
    assert dibuat[2].batch_number not in nomor    # sudah ditutup


def test_saringan_sudah_ditutup_menyaring(client, auth_headers, batch):
    _, _, dibuat = batch

    r = client.get('/api/production/batches/records', headers=auth_headers,
                   query_string={'per_page': 1000, 'admin_closed': 'true'})
    nomor = [x['batch_number'] for x in r.get_json()['items']]

    assert nomor == [dibuat[2].batch_number]
