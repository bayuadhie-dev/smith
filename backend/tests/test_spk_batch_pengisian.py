"""Pengisian SPK per batch: batch yang menerus antar shift harus bisa dipilih.

Ditanya 2026-12-02: "pengisian SPK per batch gimana". Rantainya: PPIC membuat
batch -> approve (SPK batch terbit + bahan di-staging) -> produksi mengisi
catatan shift sambil memilih batch-nya -> realized_qty terhitung ulang -> batch
completed -> Tutup Batch -> Tutup SPK.

Yang rusak dan diperbaiki hari ini: dropdown batch di layar input produksi
disaring `scheduled_date == tanggal AND shift_number == shift`, jadi batch hanya
muncul di shift tempat dia MULAI. Sejak satu batch boleh berjalan melewati batas
shift (resep Octenic 12,07 jam vs shift 8 jam), operator shift kedua tidak bisa
memilih batch yang sedang dia kerjakan sama sekali.
"""
from datetime import date, time, timedelta

import pytest

from models import db


@pytest.fixture
def pabrik(db_session, test_product):
    """Mesin dengan resep 120 KG @ 10 KG/jam = 12 jam per batch, shift 8 jam."""
    from models.batch_scheduling import GlobalCalendar, ProductionRecipe
    from models.production import Machine

    mesin = Machine(code='MC-ISI', name='Mesin Uji Pengisian', machine_type='spunlace',
                    status='idle', machine_number='6', is_active=True)
    db_session.add(mesin)
    db_session.commit()
    for hari in range(7):
        g = GlobalCalendar.query.filter_by(day_of_week=hari).first()
        if g:
            g.is_working_day, g.shift_count, g.shift_duration_hours = True, 2, 8
        else:
            db_session.add(GlobalCalendar(day_of_week=hari, is_working_day=True, shift_count=2,
                                          shift_duration_hours=8))
    resep = ProductionRecipe(product_id=test_product.id, machine_id=mesin.id, batch_size=120,
                             rate_per_hour=10, is_default=True, is_active=True)
    db_session.add(resep)
    db_session.commit()
    return mesin, resep


def _batch(db_session, test_product, pabrik, test_user, qty=120, tanggal=None, shift=1,
           status='approved'):
    from models.production import WorkOrder
    from utils.batch_scheduling_algorithm import buat_batch_manual

    mesin, _ = pabrik
    n = db_session.query(WorkOrder).count() + 1
    wo = WorkOrder(wo_number=f'WO-ISI-{n}', product_id=test_product.id, quantity=qty, uom='KG',
                   status='planned', machine_id=mesin.id)
    db_session.add(wo)
    db_session.commit()
    dibuat, _ = buat_batch_manual(wo, [{
        'planned_qty': qty,
        'scheduled_date': (tanggal or date.today()).isoformat(),
        'shift_number': shift,
    }], test_user.id)
    dibuat[0].status = status
    db.session.commit()
    return wo, dibuat[0]


def _ambil(client, headers, mesin, tanggal, shift):
    r = client.get('/api/batch-scheduling/batches/available-for-shift', headers=headers,
                   query_string={'machine_id': mesin.id, 'date': tanggal.isoformat(),
                                 'shift_number': shift})
    assert r.status_code == 200, r.get_json()
    return r.get_json()['batches']


def test_shift_tempat_batch_mulai_tetap_memunculkannya(client, auth_headers, db_session,
                                                       test_product, pabrik, test_user):
    mesin, _ = pabrik
    _, b = _batch(db_session, test_product, pabrik, test_user, shift=1)

    hasil = _ambil(client, auth_headers, mesin, date.today(), 1)

    assert [x['batch_number'] for x in hasil] == [b.batch_number]
    assert hasil[0]['peran'] == 'mulai'
    assert hasil[0]['remaining_qty'] == 120.0


def test_shift_berikutnya_bisa_memilih_batch_yang_masih_berjalan(client, auth_headers, db_session,
                                                                 test_product, pabrik, test_user):
    """Inti perbaikannya. Batch 12 jam yang mulai shift 1 masih berjalan 4 jam
    di shift 2 - dulu operator shift 2 tidak bisa memilihnya sama sekali."""
    mesin, _ = pabrik
    _, b = _batch(db_session, test_product, pabrik, test_user, shift=1)

    hasil = _ambil(client, auth_headers, mesin, date.today(), 2)

    assert [x['batch_number'] for x in hasil] == [b.batch_number]
    assert hasil[0]['peran'] == 'lanjutan'
    assert hasil[0]['shift_number'] == 1          # shift asal tetap dilaporkan


def test_batch_yang_rentangnya_sudah_lewat_tapi_qty_belum_penuh_masih_bisa_diisi(
        client, auth_headers, db_session, test_product, pabrik, test_user):
    mesin, _ = pabrik
    _, b = _batch(db_session, test_product, pabrik, test_user,
                  tanggal=date.today() - timedelta(days=3), shift=1)

    hasil = _ambil(client, auth_headers, mesin, date.today(), 1)

    satu = next(x for x in hasil if x['batch_number'] == b.batch_number)
    assert satu['peran'] == 'tertinggal'


def test_batch_yang_qty_nya_sudah_penuh_tidak_muncul_lagi(client, auth_headers, db_session,
                                                          test_product, pabrik, test_user):
    mesin, _ = pabrik
    _, b = _batch(db_session, test_product, pabrik, test_user,
                  tanggal=date.today() - timedelta(days=3), shift=1)
    b.realized_qty = b.planned_qty
    db.session.commit()

    hasil = _ambil(client, auth_headers, mesin, date.today(), 1)
    assert all(x['batch_number'] != b.batch_number for x in hasil)


def test_batch_yang_jadwalnya_masih_di_depan_belum_muncul(client, auth_headers, db_session,
                                                          test_product, pabrik, test_user):
    mesin, _ = pabrik
    _, b = _batch(db_session, test_product, pabrik, test_user,
                  tanggal=date.today() + timedelta(days=2), shift=1)

    hasil = _ambil(client, auth_headers, mesin, date.today(), 1)
    assert all(x['batch_number'] != b.batch_number for x in hasil)


def test_batch_draft_belum_bisa_diisi_sebelum_di_approve(client, auth_headers, db_session,
                                                         test_product, pabrik, test_user):
    """SPK batch baru terbit saat approve - sebelum itu produksi tidak boleh
    mengisi apa pun ke batch itu."""
    mesin, _ = pabrik
    _, b = _batch(db_session, test_product, pabrik, test_user, status='draft')

    hasil = _ambil(client, auth_headers, mesin, date.today(), 1)
    assert all(x['batch_number'] != b.batch_number for x in hasil)


def test_mengisi_shift_memajukan_batch_sampai_selesai(client, auth_headers, db_session,
                                                      test_product, pabrik, test_user):
    """Rantai penuh: isi shift -> realized_qty terhitung ulang -> status maju."""
    from models.batch_scheduling import ProductionBatch

    mesin, _ = pabrik
    wo, b = _batch(db_session, test_product, pabrik, test_user, qty=120, shift=1)

    def isi(qty, shift):
        r = client.post('/api/production-input/shift-productions', headers=auth_headers, json={
            'production_date': date.today().isoformat(),
            'shift': f'shift_{shift}',
            'machine_id': mesin.id,
            'product_id': test_product.id,
            'work_order_id': wo.id,
            'production_batch_id': b.id,
            'target_quantity': 120,
            'actual_quantity': qty,
            'good_quantity': qty,
            'uom': 'KG',
            'planned_runtime': 480,
            'actual_runtime': 480,
        })
        assert r.status_code in (200, 201), r.get_json()

    isi(80, 1)
    segar = db.session.get(ProductionBatch, b.id)
    assert float(segar.realized_qty) == 80.0
    assert segar.status == 'in_progress'

    # Sisanya dicatat di shift 2 - batch yang sama, shift yang berbeda.
    isi(40, 2)
    segar = db.session.get(ProductionBatch, b.id)
    assert float(segar.realized_qty) == 120.0
    assert segar.status == 'completed'
