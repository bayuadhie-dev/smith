"""Kapasitas produksi per mesin dan efisiensinya.

Diminta 2026-12-02: "kapasitas produksi per mesin seharusnya ada datanya, dan
ada inputannya, lengkap dengan perhitungan effisiensinya".

Keadaan sebelumnya: kolom machines.capacity_per_hour/capacity_uom ada tapi tidak
pernah dibaca siapa pun; yang dipajang di daftar mesin justru machines.efficiency
dan availability - dua kolom berisi angka tetap bawaan 100 yang tidak dihitung
dari apa pun. Di Fengsheng ketiganya NULL untuk 24 mesin.

Yang dijaga di sini: kapasitas per shift/hari ikut kalender, efisiensi rencana
dari resep, efisiensi nyata + OEE dari catatan produksi shift, dan - paling
penting - kalau datanya belum ada yang keluar SEBAB, bukan angka 0 atau 100.
"""
from datetime import date, time, timedelta

import pytest

from models import db


@pytest.fixture
def mesin(db_session):
    from models.batch_scheduling import GlobalCalendar
    from models.production import Machine

    m = Machine(code='MC-KAP', name='Mesin Uji Kapasitas', machine_type='spunlace',
                status='idle', machine_number='K1', is_active=True)
    db_session.add(m)
    for hari in range(7):
        g = GlobalCalendar.query.filter_by(day_of_week=hari).first()
        if g:
            g.is_working_day, g.shift_count, g.shift_duration_hours = True, 2, 8
        else:
            db_session.add(GlobalCalendar(day_of_week=hari, is_working_day=True, shift_count=2,
                                          shift_duration_hours=8))
    db_session.commit()
    return m


# ── Isian & turunannya ───────────────────────────────────────────────────────

def test_kapasitas_kosong_tidak_dikarang_jadi_nol(db_session, mesin):
    from utils.machine_capacity import kapasitas_mesin

    k = kapasitas_mesin(mesin)

    assert k['kapasitas_per_jam'] is None
    assert k['kapasitas_per_shift'] is None
    assert k['kapasitas_per_hari'] is None


def test_kapasitas_per_shift_dan_per_hari_ikut_kalender(db_session, mesin):
    from utils.machine_capacity import kapasitas_mesin, simpan_kapasitas

    simpan_kapasitas(mesin, {'capacity_per_hour': 800, 'capacity_uom': 'PCK/jam',
                             'target_efficiency': 75})
    db.session.commit()

    k = kapasitas_mesin(mesin)
    assert k['satuan'] == 'PCK'
    assert k['jam_per_shift'] == 8.0 and k['jumlah_shift'] == 2
    assert k['kapasitas_per_shift'] == 6400.0           # 800 x 8 jam
    assert k['kapasitas_per_hari'] == 12800.0           # x 2 shift
    assert k['kapasitas_efektif_per_hari'] == 9600.0    # x target 75%


def test_override_kalender_mesin_mengubah_kapasitas_harinya(db_session, mesin, test_user):
    from models.batch_scheduling import MachineCalendarOverride
    from utils.machine_capacity import kapasitas_mesin, simpan_kapasitas

    simpan_kapasitas(mesin, {'capacity_per_hour': 100, 'capacity_uom': 'KG/jam'})
    besok = date.today() + timedelta(days=1)
    db_session.add(MachineCalendarOverride(machine_id=mesin.id, override_date=besok,
                                           is_working_day=True, shift_count=3,
                                           shift_duration_hours=8, reason='Lembur uji'))
    db.session.commit()

    k = kapasitas_mesin(mesin, tanggal=besok)
    assert k['sumber_kalender'] == 'override'
    assert k['jumlah_shift'] == 3
    assert k['kapasitas_per_hari'] == 2400.0            # 100 x 8 x 3


def test_satuan_wajib_kalau_kapasitasnya_diisi(db_session, mesin):
    from utils.machine_capacity import simpan_kapasitas

    with pytest.raises(ValueError, match='Satuan kapasitas wajib'):
        simpan_kapasitas(mesin, {'capacity_per_hour': 500})


def test_target_efisiensi_di_luar_batas_ditolak(db_session, mesin):
    from utils.machine_capacity import simpan_kapasitas

    with pytest.raises(ValueError, match='antara 1 dan 100'):
        simpan_kapasitas(mesin, {'target_efficiency': 150})


# ── Efisiensi rencana (resep) ────────────────────────────────────────────────

def test_efisiensi_resep_adalah_kecepatan_dibanding_kapasitas(db_session, mesin, test_product):
    from models.batch_scheduling import ProductionRecipe
    from utils.machine_capacity import efisiensi_resep, simpan_kapasitas

    test_product.primary_uom = 'PCK'
    simpan_kapasitas(mesin, {'capacity_per_hour': 1000, 'capacity_uom': 'PCK/jam'})
    db_session.add(ProductionRecipe(product_id=test_product.id, machine_id=mesin.id,
                                    batch_size=5000, rate_per_hour=800, is_default=True,
                                    is_active=True))
    db.session.commit()

    r = efisiensi_resep(mesin)[0]
    assert r['efisiensi'] == 80.0                       # 800 dari 1.000
    assert r['sebab'] is None


def test_satuan_tak_sebanding_disebut_bukan_dihitung(db_session, mesin, test_product):
    """Kapasitas mesin KG/jam vs produk PCK tidak boleh dibagi begitu saja."""
    from models.batch_scheduling import ProductionRecipe
    from utils.machine_capacity import efisiensi_resep, simpan_kapasitas

    test_product.primary_uom = 'PCK'
    simpan_kapasitas(mesin, {'capacity_per_hour': 1000, 'capacity_uom': 'KG/jam'})
    db_session.add(ProductionRecipe(product_id=test_product.id, machine_id=mesin.id,
                                    batch_size=5000, rate_per_hour=800, is_active=True))
    db.session.commit()

    r = efisiensi_resep(mesin)[0]
    assert r['efisiensi'] is None
    assert 'tidak sebanding' in r['sebab']


def test_tanpa_kapasitas_efisiensi_resep_menyebut_sebabnya(db_session, mesin, test_product):
    from models.batch_scheduling import ProductionRecipe
    from utils.machine_capacity import efisiensi_resep

    db_session.add(ProductionRecipe(product_id=test_product.id, machine_id=mesin.id,
                                    batch_size=5000, rate_per_hour=800, is_active=True))
    db.session.commit()

    r = efisiensi_resep(mesin)[0]
    assert r['efisiensi'] is None
    assert 'Kapasitas mesin belum diisi' in r['sebab']


# ── Efisiensi nyata (catatan shift) ──────────────────────────────────────────

def _shift(db_session, mesin, product, **kw):
    from models.production import ShiftProduction

    isi = dict(production_date=date.today(), shift='shift_1', shift_start=time(7, 0),
               shift_end=time(15, 0), machine_id=mesin.id, product_id=product.id,
               target_quantity=6400, actual_quantity=5600, good_quantity=5600,
               reject_quantity=0, uom='PCK', planned_runtime=480, actual_runtime=420,
               downtime_minutes=60)
    isi.update(kw)
    sp = ShiftProduction(**isi)
    db_session.add(sp)
    db_session.commit()
    return sp


def test_tanpa_catatan_shift_hasilnya_sebab_bukan_angka(db_session, mesin, test_product):
    from utils.machine_capacity import efisiensi_nyata, simpan_kapasitas

    simpan_kapasitas(mesin, {'capacity_per_hour': 800, 'capacity_uom': 'PCK/jam'})
    db.session.commit()

    n = efisiensi_nyata(mesin, date.today() - timedelta(days=30), date.today())

    assert n['ada_data'] is False
    assert 'Belum ada catatan produksi shift' in n['sebab']
    assert 'oee' not in n and 'performa' not in n


def test_ketersediaan_performa_mutu_dan_oee_dari_catatan_nyata(db_session, mesin, test_product):
    from utils.machine_capacity import efisiensi_nyata, simpan_kapasitas

    test_product.primary_uom = 'PCK'
    simpan_kapasitas(mesin, {'capacity_per_hour': 800, 'capacity_uom': 'PCK/jam'})
    _shift(db_session, mesin, test_product)
    db.session.commit()

    n = efisiensi_nyata(mesin, date.today() - timedelta(days=7), date.today())

    assert n['ada_data'] is True and n['jumlah_shift'] == 1
    assert n['jam_rencana'] == 8.0 and n['jam_jalan'] == 7.0
    assert n['ketersediaan'] == 87.5                    # 7 jam dari 8 jam
    assert n['performa'] == 100.0                       # 5.600 dari 800 x 7 jam
    assert n['mutu'] == 100.0
    assert n['oee'] == 87.5
    assert n['hasil_per_jam'] == 800.0


def test_mutu_turun_kalau_ada_reject(db_session, mesin, test_product):
    from utils.machine_capacity import efisiensi_nyata, simpan_kapasitas

    test_product.primary_uom = 'PCK'
    simpan_kapasitas(mesin, {'capacity_per_hour': 800, 'capacity_uom': 'PCK/jam'})
    _shift(db_session, mesin, test_product, actual_quantity=4000, good_quantity=3000,
           reject_quantity=1000)
    db.session.commit()

    n = efisiensi_nyata(mesin, date.today() - timedelta(days=7), date.today())
    assert n['mutu'] == 75.0                            # 3.000 dari 4.000
    assert n['performa'] == 71.43                       # 4.000 dari 5.600


def test_baris_bersatuan_lain_tidak_dijumlahkan_tapi_dilaporkan(db_session, mesin, test_product):
    """Satu mesin bisa memproduksi barang bersatuan beda dalam sebulan.
    Quantity-nya tidak boleh dijumlahkan begitu saja."""
    from utils.machine_capacity import efisiensi_nyata, simpan_kapasitas

    test_product.primary_uom = 'PCK'
    simpan_kapasitas(mesin, {'capacity_per_hour': 800, 'capacity_uom': 'PCK/jam'})
    _shift(db_session, mesin, test_product)
    _shift(db_session, mesin, test_product, shift='shift_2', uom='KG', actual_quantity=99999,
           good_quantity=99999)
    db.session.commit()

    n = efisiensi_nyata(mesin, date.today() - timedelta(days=7), date.today())
    assert n['jumlah_shift'] == 2
    assert n['baris_satuan_lain'] == 1
    assert n['qty'] == 5600.0                           # baris KG tidak ikut
    assert n['performa'] == 100.0


# ── Lewat API ────────────────────────────────────────────────────────────────

def test_lewat_api_simpan_lalu_baca(client, auth_headers, db_session, mesin):
    r = client.put(f'/api/production/machines/{mesin.id}/kapasitas', headers=auth_headers,
                   json={'capacity_per_hour': 792, 'capacity_uom': 'PCK/jam',
                         'target_efficiency': 80})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['machine']['kapasitas_per_shift'] == 6336.0

    r = client.get('/api/production/machines/kapasitas', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    baris = next(x for x in r.get_json()['machines'] if x['machine_id'] == mesin.id)
    assert baris['kapasitas_per_jam'] == 792.0
    assert baris['target_efisiensi'] == 80
    assert baris['nyata']['ada_data'] is False


def test_api_menolak_kapasitas_tanpa_satuan(client, auth_headers, mesin):
    r = client.put(f'/api/production/machines/{mesin.id}/kapasitas', headers=auth_headers,
                   json={'capacity_per_hour': 500})
    assert r.status_code == 400
    assert 'Satuan kapasitas wajib' in r.get_json()['error']


# ── Daftar mesin: tidak lagi melaporkan 100% karangan ────────────────────────

def test_daftar_mesin_tidak_melaporkan_100_persen_tanpa_data(client, auth_headers, mesin):
    """Sebelum 2026-12-02 API menjawab efficiency=100 & availability=100 untuk
    mesin yang kolomnya NULL, dan daftar mesin memajangnya hijau tebal. Itu
    angka yang tidak pernah diukur."""
    r = client.get('/api/production/machines', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    baris = next(x for x in r.get_json()['machines'] if x['id'] == mesin.id)

    assert baris['efficiency'] is None
    assert baris['availability'] is None
    assert baris['oee'] is None
    assert baris['jumlah_shift_tercatat'] == 0
    assert 'Belum ada catatan produksi shift' in baris['efisiensi_sebab']


def test_daftar_mesin_memakai_angka_nyata_begitu_ada_catatan(client, auth_headers, db_session,
                                                             mesin, test_product):
    from utils.machine_capacity import simpan_kapasitas

    test_product.primary_uom = 'PCK'
    simpan_kapasitas(mesin, {'capacity_per_hour': 800, 'capacity_uom': 'PCK/jam'})
    _shift(db_session, mesin, test_product)
    db.session.commit()

    r = client.get('/api/production/machines', headers=auth_headers)
    baris = next(x for x in r.get_json()['machines'] if x['id'] == mesin.id)

    assert baris['availability'] == 87.5                # 7 jam dari 8 jam
    assert baris['efficiency'] == 100.0                 # 5.600 dari 800 x 7 jam
    assert baris['oee'] == 87.5
    assert baris['jumlah_shift_tercatat'] == 1


def test_papan_batch_menyebut_kecepatan_resep_sebagai_persen_kapasitas(db_session, mesin,
                                                                       test_product):
    """Dua layar yang dulu tidak saling tahu: kapasitas mesin dan papan hitung
    batch. Kalau kapasitasnya terisi, papan batch menyebut perbandingannya."""
    from models.production import WorkOrder
    from models.batch_scheduling import ProductionRecipe
    from utils.batch_scheduling_algorithm import hitung_usulan
    from utils.machine_capacity import simpan_kapasitas

    test_product.primary_uom = 'PCK'
    simpan_kapasitas(mesin, {'capacity_per_hour': 1000, 'capacity_uom': 'PCK/jam'})
    db_session.add(ProductionRecipe(product_id=test_product.id, machine_id=mesin.id,
                                    batch_size=2000, rate_per_hour=800, is_default=True,
                                    is_active=True))
    wo = WorkOrder(wo_number='WO-KAP-1', product_id=test_product.id, quantity=4000, uom='PCK',
                   status='planned', machine_id=mesin.id)
    db_session.add(wo)
    db.session.commit()

    catatan = ' '.join(hitung_usulan(wo)['catatan'])
    assert '80.00% dari kapasitas terpasang' in catatan
