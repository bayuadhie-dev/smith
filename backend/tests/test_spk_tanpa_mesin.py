"""Daftar "SPK menunggu batch" harus menyebut sebab kalau sebuah SPK belum bisa.

Kejadian 2026-12-02: resep Octenic sudah dibuat benar, SPK dari SO sudah ada,
tapi hasilnya NOL batch tanpa pesan apa pun. Sebabnya satu centang: resepnya
tidak ditandai bawaan, sehingga SPK lahir tanpa mesin, dan SPK tanpa mesin
tidak bisa dihitung batch-nya sama sekali - dulu tanpa meninggalkan jejak.

Sejak perencana otomatis dicabut (PPIC yang memutuskan batch), tempat sebab itu
muncul adalah daftar SPK menunggu di layar Rencana Batch.
"""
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


def _spk(db_session, product_id, mesin=None, qty=300):
    from models.production import WorkOrder

    w = WorkOrder(wo_number=f'WO-TM-{db_session.query(WorkOrder).count() + 1}',
                  product_id=product_id, quantity=qty, uom='PCS', status='planned',
                  machine_id=mesin)
    db_session.add(w)
    db_session.commit()
    return w


def _baris(wo_number):
    from utils.batch_scheduling_algorithm import daftar_spk_menunggu

    return next(x for x in daftar_spk_menunggu() if x['wo_number'] == wo_number)


def test_resep_ada_tapi_tidak_ada_yang_bawaan_disebut_sebabnya(db_session, test_product, pabrik):
    """Sebab yang paling sering - dan yang paling sulit ditebak sendiri."""
    w = _spk(db_session, test_product.id)

    baris = _baris(w.wo_number)

    assert baris['siap'] is False
    assert 'bawaan' in baris['sebab']
    assert baris['qty_sisa'] == 300.0


def test_produk_tanpa_resep_sama_sekali_sebabnya_beda(db_session):
    from models.product import Product

    p = Product(code='FG-TANPA-RESEP', name='Tanpa Resep', material_type='finished_goods',
                primary_uom='PCS', is_active=True)
    db_session.add(p)
    db_session.commit()
    w = _spk(db_session, p.id, qty=10)

    assert 'belum punya resep' in _baris(w.wo_number)['sebab']


def test_mesin_tanpa_nomor_mesin_juga_disebut(db_session, test_product, pabrik):
    """Nomor mesin dipakai menyusun nomor batch, jadi mesin tanpa nomor
    menghalangi - sebabnya harus kelihatan, bukan jadi batch yang gagal lahir."""
    mesin, resep = pabrik
    resep.is_default = True
    mesin.machine_number = None
    w = _spk(db_session, test_product.id, mesin=mesin.id)
    db_session.commit()

    baris = _baris(w.wo_number)
    assert baris['siap'] is False
    assert 'nomor mesin' in baris['sebab']


def test_begitu_resepnya_bawaan_dan_mesin_terisi_spknya_siap(db_session, test_product, pabrik,
                                                             test_user):
    """Sisi sebaliknya - memastikan penjelasannya memang benar."""
    from utils.batch_scheduling_algorithm import buat_batch_manual, hitung_usulan

    mesin, resep = pabrik
    resep.is_default = True
    w = _spk(db_session, test_product.id, mesin=mesin.id)
    db_session.commit()

    baris = _baris(w.wo_number)
    assert baris['siap'] is True and baris['sebab'] is None

    usulan = hitung_usulan(w)['usulan']
    assert len(usulan) == 3                 # 300 / batch 100
    dibuat, _ = buat_batch_manual(w, usulan, test_user.id)
    db.session.commit()
    assert len(dibuat) == 3
