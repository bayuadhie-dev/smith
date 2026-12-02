"""Perencanaan Batch harus menyebut SPK yang tidak ikut dijadwalkan.

Kejadian 2026-12-02: resep Octenic sudah dibuat benar, SPK dari SO sudah ada,
tapi Generate/Re-plan menghasilkan NOL batch tanpa pesan apa pun. Sebabnya satu
centang: resepnya tidak ditandai bawaan, sehingga SPK lahir tanpa mesin, dan
SPK tanpa mesin disaring keluar sebelum penjadwalan - dulu tanpa meninggalkan
jejak sama sekali.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def pabrik(db_session, test_product):
    from models.batch_scheduling import GlobalCalendar, ProductionRecipe
    from models.production import Machine

    m = Machine(code='MC-TM', name='Mesin Tanpa Mesin Uji', machine_type='test',
                status='active', machine_number='TM1')
    db_session.add(m)
    db_session.commit()
    for hari in range(7):
        if not GlobalCalendar.query.filter_by(day_of_week=hari).first():
            db_session.add(GlobalCalendar(day_of_week=hari, is_working_day=True, shift_count=2,
                                          shift_duration_hours=8))
    db_session.commit()
    resep = ProductionRecipe(product_id=test_product.id, machine_id=m.id, batch_size=100,
                             rate_per_hour=50, is_default=False, is_active=True)
    db_session.add(resep)
    db_session.commit()
    return m, resep


def _spk(db_session, test_product, mesin=None):
    from models.production import WorkOrder

    w = WorkOrder(wo_number=f'WO-TM-{db_session.query(WorkOrder).count() + 1}',
                  product_id=test_product.id, quantity=300, uom='PCS', status='planned',
                  machine_id=mesin)
    db_session.add(w)
    db_session.commit()
    return w


def test_spk_tanpa_mesin_disebut_beserta_sebabnya(db_session, test_product, pabrik, test_user):
    """Resep ada tapi tidak ada yang bawaan - itu sebab yang paling sering."""
    from utils.batch_scheduling_algorithm import run_generate_replan

    w = _spk(db_session, test_product)

    hasil = run_generate_replan(test_user.id)
    db.session.commit()

    assert hasil['created_count'] == 0
    daftar = hasil['spk_tanpa_mesin']
    assert len(daftar) == 1
    assert daftar[0]['wo_number'] == w.wo_number
    assert 'bawaan' in daftar[0]['reason']


def test_produk_tanpa_resep_sama_sekali_sebabnya_beda(db_session, test_user):
    from models.product import Product
    from utils.batch_scheduling_algorithm import run_generate_replan
    from models.production import WorkOrder

    p = Product(code='FG-TANPA-RESEP', name='Tanpa Resep', material_type='finished_goods',
                primary_uom='PCS', is_active=True)
    db_session.add(p)
    db_session.commit()
    db_session.add(WorkOrder(wo_number='WO-TM-NORESEP', product_id=p.id, quantity=10,
                             uom='PCS', status='planned'))
    db_session.commit()

    hasil = run_generate_replan(test_user.id)
    db.session.commit()

    satu = next(x for x in hasil['spk_tanpa_mesin'] if x['wo_number'] == 'WO-TM-NORESEP')
    assert 'belum punya resep' in satu['reason']


def test_begitu_resepnya_ditandai_bawaan_dan_mesin_terisi_batchnya_jadi(db_session, test_product,
                                                                        pabrik, test_user):
    """Sisi sebaliknya - memastikan penjelasannya memang benar."""
    from utils.batch_scheduling_algorithm import run_generate_replan

    mesin, resep = pabrik
    resep.is_default = True
    w = _spk(db_session, test_product, mesin=mesin.id)
    db_session.commit()

    hasil = run_generate_replan(test_user.id)
    db.session.commit()

    assert hasil['created_count'] == 3        # 300 / batch 100
    assert all(x['wo_number'] != w.wo_number for x in hasil['spk_tanpa_mesin'])
