"""SPK batch untuk produksi yang tidak berangkat dari Sales Order.

Ditanya 2026-12-01: "pembuatan spk batch tanpa SO bisa?". Rantainya SPK/WO ->
batch (diputuskan PPIC) -> approve -> SPK batch, dan tidak satu pun langkah itu
membaca sales_order_id. Yang benar-benar menentukan bukan SO, melainkan mesin
dan resep produk+mesin: tanpa keduanya SPK-nya tidak bisa dihitung batch-nya.

Tes ini menjaga keduanya sekaligus - yang boleh (tanpa SO) dan yang memang jadi
penghalang (tanpa resep) - supaya penambahan syarat baru di kemudian hari tidak
diam-diam mewajibkan SO.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def pabrik(db_session, test_product):
    """Satu mesin, resep aktif, dan kalender kerja 3 shift x 8 jam tiap hari."""
    from models.batch_scheduling import GlobalCalendar, ProductionRecipe
    from models.production import Machine

    mesin = Machine(code='MC-SO', name='Mesin Uji Tanpa SO', machine_type='spunlace', status='active',
                    machine_number=1)
    db_session.add(mesin)
    db_session.commit()
    resep = ProductionRecipe(product_id=test_product.id, machine_id=mesin.id, batch_size=60,
                             rate_per_hour=10, is_default=True, is_active=True)
    db_session.add(resep)
    for hari in range(7):
        if not GlobalCalendar.query.filter_by(day_of_week=hari).first():
            db_session.add(GlobalCalendar(day_of_week=hari, is_working_day=True, shift_count=3,
                                          shift_duration_hours=8))
    db_session.commit()
    return mesin, resep


def _buat_spk(client, headers, test_product, **kw):
    body = {'product_id': test_product.id, 'quantity': 120, 'uom': 'KG'}
    body.update(kw)
    r = client.post('/api/production/work-orders', json=body, headers=headers)
    assert r.status_code in (200, 201), r.get_json()
    from models.production import WorkOrder
    wo = db.session.get(WorkOrder, r.get_json()['wo_id'])
    return wo


def test_spk_boleh_dibuat_tanpa_menunjuk_so(client, auth_headers, test_product, pabrik):
    wo = _buat_spk(client, auth_headers, test_product)

    assert wo.sales_order_id is None
    assert wo.status == 'planned'
    # Mesin ikut terisi sendiri dari resep bawaan produk - tanpa itu WO-nya
    # tidak akan terbaca perencana batch.
    assert wo.machine_id == pabrik[0].id


def test_perhitungan_batch_tidak_peduli_ada_so_atau_tidak(client, auth_headers, test_product,
                                                          pabrik, test_user):
    from models.batch_scheduling import ProductionBatch
    from utils.batch_scheduling_algorithm import buat_batch_manual, hitung_usulan

    wo = _buat_spk(client, auth_headers, test_product, quantity=120)

    h = hitung_usulan(wo)
    assert h['siap'] is True, h.get('sebab')
    assert h['jumlah_batch'] == 2            # 120 kg / batch 60 kg
    buat_batch_manual(wo, h['usulan'], test_user.id)
    db.session.commit()

    batch = ProductionBatch.query.filter_by(work_order_id=wo.id).order_by(ProductionBatch.id).all()
    assert [float(b.planned_qty) for b in batch] == [60, 60]
    assert all(b.status == 'draft' and b.machine_id == pabrik[0].id for b in batch)
    assert all(b.scheduled_date is not None for b in batch), 'batch tidak dapat jadwal'


def test_approve_menerbitkan_spk_batch_meski_tanpa_so(client, auth_headers, test_product, pabrik,
                                                      test_user):
    from models.batch_scheduling import ProductionBatch
    from models.document_management import Document
    from utils.batch_scheduling_algorithm import buat_batch_manual, hitung_usulan

    wo = _buat_spk(client, auth_headers, test_product, quantity=60)
    buat_batch_manual(wo, hitung_usulan(wo)['usulan'], test_user.id)
    db.session.commit()
    batch = ProductionBatch.query.filter_by(work_order_id=wo.id).first()

    r = client.post('/api/batch-scheduling/batches/approve', headers=auth_headers,
                    json={'batch_ids': [batch.id]})

    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d['errors'] == [], d['errors']
    assert len(d['approved']) == 1
    dok = db.session.get(Document, d['approved'][0]['spk_document_id'])
    assert dok is not None and dok.document_type == 'spk_batch'
    assert dok.document_data['batch_number'] == batch.batch_number
    # Nomor SPK/WO tetap tercetak di SPK batch walau tidak ada SO di belakangnya.
    assert dok.document_data['work_order_number'] == wo.wo_number
    assert ProductionBatch.query.get(batch.id).status == 'approved'


def test_tanpa_resep_produk_mesin_batchnya_dihalangi_dan_disebutkan(client, auth_headers,
                                                                    test_product, pabrik, test_user):
    """Penghalang yang sebenarnya - bukan SO. Kalau resepnya dimatikan, SPK-nya
    tidak bisa dihitung dan alasannya harus ikut disebut, bukan hilang diam-diam."""
    import pytest

    from models.batch_scheduling import ProductionBatch
    from utils.batch_scheduling_algorithm import buat_batch_manual, hitung_usulan

    wo = _buat_spk(client, auth_headers, test_product, quantity=60)
    pabrik[1].is_active = False
    db.session.commit()

    h = hitung_usulan(wo)
    assert h['siap'] is False
    assert 'resep' in h['sebab'].lower()
    with pytest.raises(ValueError):
        buat_batch_manual(wo, [{'planned_qty': 60, 'scheduled_date': date.today().isoformat(),
                                'shift_number': 1}], test_user.id)
    assert ProductionBatch.query.filter_by(work_order_id=wo.id).count() == 0


def test_mesin_tanpa_nomor_mesin_juga_menghalangi(client, auth_headers, test_product, pabrik, test_user):
    """Penghalang kedua: nomor mesin dipakai menyusun nomor batch, jadi mesin
    tanpa nomor membuat batchnya tidak bisa dibuat - alasannya disebutkan."""
    from utils.batch_scheduling_algorithm import hitung_usulan

    wo = _buat_spk(client, auth_headers, test_product, quantity=60)
    pabrik[0].machine_number = None
    db.session.commit()

    h = hitung_usulan(wo)
    assert h['siap'] is False
    assert 'nomor mesin' in h['sebab'].lower()
