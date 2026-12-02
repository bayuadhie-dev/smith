"""Batch dibuat PPIC, bukan oleh sistem.

Desain lama (dicabut 2026-12-02): satu tombol Generate/Re-plan menghapus semua
batch draft lalu menyusunnya ulang sendiri untuk seluruh pabrik. Yang benar:
sistem menghitung perbandingan qty SPK terhadap ukuran batch resep dan
kapasitas mesin per shift, PPIC yang memutuskan kapan batch pindah ke batch
baru, lalu membuat barisnya.

Yang dijaga di sini: perhitungannya tidak menulis apa-apa, pembuatannya menurut
baris PPIC, dan pagar-pagarnya (melebihi sisa SPK, bukan hari kerja, shift yang
tidak ada, nomor batch bentrok).
"""
from datetime import date, timedelta

import pytest

from models import db


@pytest.fixture
def pabrik(db_session, test_product):
    """Satu mesin, kalender 2 shift x 8 jam tiap hari, resep 100 KG @ 25 KG/jam.

    Angka resepnya dipilih supaya hitungannya gampang diperiksa tangan:
    1 batch = 100/25 = 4 jam, jadi 1 shift 8 jam = tepat 2 batch utuh.
    """
    from models.batch_scheduling import GlobalCalendar, ProductionRecipe
    from models.production import Machine

    mesin = Machine(code='MC-PPIC', name='Mesin Uji PPIC', machine_type='spunlace',
                    status='active', machine_number='9')
    db_session.add(mesin)
    db_session.commit()
    for hari in range(7):
        g = GlobalCalendar.query.filter_by(day_of_week=hari).first()
        if g:
            g.is_working_day, g.shift_count, g.shift_duration_hours = True, 2, 8
        else:
            db_session.add(GlobalCalendar(day_of_week=hari, is_working_day=True, shift_count=2,
                                          shift_duration_hours=8))
    resep = ProductionRecipe(product_id=test_product.id, machine_id=mesin.id, batch_size=100,
                             rate_per_hour=25, is_default=True, is_active=True)
    db_session.add(resep)
    db_session.commit()
    return mesin, resep


def _spk(db_session, test_product, mesin, qty=250, **kw):
    from models.production import WorkOrder

    n = db_session.query(WorkOrder).count() + 1
    wo = WorkOrder(wo_number=f'WO-PPIC-{n}', product_id=test_product.id, quantity=qty,
                   uom='KG', status='planned', machine_id=mesin.id, **kw)
    db_session.add(wo)
    db_session.commit()
    return wo


# ── Perhitungan ──────────────────────────────────────────────────────────────

def test_usulan_memakai_perbandingan_qty_batch_dan_kapasitas_shift(db_session, test_product, pabrik):
    from utils.batch_scheduling_algorithm import hitung_usulan

    mesin, _ = pabrik
    wo = _spk(db_session, test_product, mesin, qty=250)

    h = hitung_usulan(wo)

    assert h['siap'] is True
    assert h['jam_per_batch'] == 4.0                 # 100 KG / 25 KG per jam
    assert h['jam_per_shift'] == 8.0
    assert h['qty_per_shift'] == 200.0               # 8 jam x 25 KG
    assert h['batch_per_shift'] == 2.0               # 200 / 100
    assert h['batch_utuh_per_shift'] == 2
    assert h['jumlah_batch'] == 3                    # 250 / 100 -> 2 penuh + sisa
    assert h['qty_batch_terakhir'] == 50.0
    assert [b['planned_qty'] for b in h['usulan']] == [100.0, 100.0, 50.0]
    # 2 batch utuh habiskan shift 1 (8 jam), batch sisa pindah ke shift 2 -
    # inilah titik pindah batch yang sekarang kelihatan dan bisa digeser PPIC.
    assert [b['shift_number'] for b in h['usulan']] == [1, 1, 2]
    assert h['shift'][0]['jam_sisa'] == 0.0
    assert h['shift'][1]['jam_sisa'] == 6.0          # 8 - 2 jam untuk 50 KG


def test_menghitung_usulan_tidak_menulis_batch_apa_pun(db_session, test_product, pabrik):
    """Inti keberatannya: membuka layar tidak boleh melahirkan batch."""
    from models.batch_scheduling import ProductionBatch
    from utils.batch_scheduling_algorithm import hitung_usulan

    mesin, _ = pabrik
    wo = _spk(db_session, test_product, mesin, qty=250)

    hitung_usulan(wo)
    hitung_usulan(wo)
    db.session.commit()

    assert ProductionBatch.query.filter_by(work_order_id=wo.id).count() == 0


def test_tidak_ada_lagi_tombol_generate_replan(client, auth_headers):
    r = client.post('/api/batch-scheduling/generate-replan', headers=auth_headers, json={})
    assert r.status_code in (404, 405)


def test_sebab_disebut_kalau_resepnya_tidak_ada_yang_bawaan(db_session, test_product, pabrik):
    """SPK tanpa mesin tidak bisa dihitung - sebabnya harus ikut disebut,
    bukan menghasilkan layar kosong (kejadian nyata 2026-12-02)."""
    from utils.batch_scheduling_algorithm import hitung_usulan, ringkas_spk
    from models.production import WorkOrder

    _, resep = pabrik
    resep.is_default = False
    wo = WorkOrder(wo_number='WO-PPIC-NOMESIN', product_id=test_product.id, quantity=100,
                   uom='KG', status='planned', machine_id=None)
    db_session.add(wo)
    db_session.commit()

    h = hitung_usulan(wo)
    assert h['siap'] is False
    assert 'bawaan' in h['sebab']
    assert ringkas_spk(wo)['siap'] is False


# ── Pembuatan ────────────────────────────────────────────────────────────────

def test_ppic_membuat_batch_sesuai_barisnya_sendiri(db_session, test_product, pabrik, test_user):
    """PPIC boleh memecah lain dari usulan - di sini 250 KG jadi 3 batch 90/90/70
    yang semuanya ditaruh di satu shift."""
    from models.batch_scheduling import ProductionBatch
    from utils.batch_scheduling_algorithm import buat_batch_manual

    mesin, _ = pabrik
    wo = _spk(db_session, test_product, mesin, qty=250)
    besok = date.today() + timedelta(days=1)

    dibuat, peringatan = buat_batch_manual(wo, [
        {'planned_qty': 90, 'scheduled_date': besok.isoformat(), 'shift_number': 1},
        {'planned_qty': 90, 'scheduled_date': besok.isoformat(), 'shift_number': 1},
        {'planned_qty': 70, 'scheduled_date': besok.isoformat(), 'shift_number': 1},
    ], test_user.id)
    db.session.commit()

    assert len(dibuat) == 3
    assert [float(b.planned_qty) for b in dibuat] == [90, 90, 70]
    assert [b.sequence_in_shift for b in dibuat] == [1, 2, 3]
    assert all(b.status == 'draft' and b.machine_id == mesin.id for b in dibuat)
    assert len({b.batch_number for b in dibuat}) == 3
    assert ProductionBatch.query.filter_by(work_order_id=wo.id).count() == 3
    # 250 KG / 25 KG per jam = 10 jam di shift berkapasitas 8 jam: diperingatkan,
    # tidak ditolak - PPIC kadang sengaja menumpuk lalu menambah lembur.
    assert any('kapasitas' in p for p in peringatan)


def test_sisa_spk_menyusut_dan_batch_berikutnya_dibatasi_sisanya(db_session, test_product, pabrik,
                                                                 test_user):
    from utils.batch_scheduling_algorithm import buat_batch_manual, hitung_usulan

    mesin, _ = pabrik
    wo = _spk(db_session, test_product, mesin, qty=250)
    besok = date.today() + timedelta(days=1)

    buat_batch_manual(wo, [{'planned_qty': 100, 'scheduled_date': besok.isoformat(),
                            'shift_number': 1}], test_user.id)
    db.session.commit()

    h = hitung_usulan(wo)
    assert h['qty_sudah_dibatch'] == 100.0
    assert h['qty_sisa'] == 150.0
    assert h['jumlah_batch'] == 2                    # 150 -> 100 + 50

    # Sisa 150 - dua batch 100 (masing-masing sah) tetap ditolak karena totalnya 200.
    with pytest.raises(ValueError, match='melebihi sisa SPK'):
        buat_batch_manual(wo, [
            {'planned_qty': 100, 'scheduled_date': besok.isoformat(), 'shift_number': 1},
            {'planned_qty': 100, 'scheduled_date': besok.isoformat(), 'shift_number': 2},
        ], test_user.id)


def test_qty_di_atas_ukuran_batch_ditolak(db_session, test_product, pabrik, test_user):
    from utils.batch_scheduling_algorithm import buat_batch_manual

    mesin, _ = pabrik
    wo = _spk(db_session, test_product, mesin, qty=250)
    besok = date.today() + timedelta(days=1)

    with pytest.raises(ValueError, match='melebihi ukuran batch'):
        buat_batch_manual(wo, [{'planned_qty': 150, 'scheduled_date': besok.isoformat(),
                                'shift_number': 1}], test_user.id)


def test_hari_libur_dan_shift_yang_tidak_ada_ditolak(db_session, test_product, pabrik, test_user):
    from models.batch_scheduling import ExceptionCalendar
    from utils.batch_scheduling_algorithm import buat_batch_manual

    mesin, _ = pabrik
    wo = _spk(db_session, test_product, mesin, qty=250)
    besok = date.today() + timedelta(days=1)
    db_session.add(ExceptionCalendar(exception_date=besok, is_working_day=False, reason='Libur uji'))
    db_session.commit()

    with pytest.raises(ValueError, match='bukan hari kerja'):
        buat_batch_manual(wo, [{'planned_qty': 100, 'scheduled_date': besok.isoformat(),
                                'shift_number': 1}], test_user.id)

    lusa = date.today() + timedelta(days=2)
    with pytest.raises(ValueError, match='shift 3 tidak ada'):
        buat_batch_manual(wo, [{'planned_qty': 100, 'scheduled_date': lusa.isoformat(),
                                'shift_number': 3}], test_user.id)


def test_lewat_tanggal_dibutuhkan_diperingatkan_bukan_ditolak(db_session, test_product, pabrik,
                                                              test_user):
    from utils.batch_scheduling_algorithm import buat_batch_manual

    mesin, _ = pabrik
    wo = _spk(db_session, test_product, mesin, qty=100,
              required_date=date.today() + timedelta(days=1))
    jauh = date.today() + timedelta(days=5)

    dibuat, peringatan = buat_batch_manual(wo, [{'planned_qty': 100,
                                                 'scheduled_date': jauh.isoformat(),
                                                 'shift_number': 1}], test_user.id)
    db.session.commit()

    assert dibuat[0].is_over_capacity_warning is True
    assert any('tanggal dibutuhkan' in p for p in peringatan)


# ── Lewat API ────────────────────────────────────────────────────────────────

def test_lewat_api_daftar_menunggu_lalu_usulan_lalu_buat(client, auth_headers, db_session,
                                                         test_product, pabrik):
    mesin, _ = pabrik
    wo = _spk(db_session, test_product, mesin, qty=250)

    r = client.get('/api/batch-scheduling/work-orders-menunggu', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    baris = next(x for x in r.get_json()['work_orders'] if x['work_order_id'] == wo.id)
    assert baris['qty_sisa'] == 250.0 and baris['siap'] is True

    r = client.get(f'/api/batch-scheduling/work-orders/{wo.id}/usulan-batch', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    usulan = r.get_json()['usulan']
    assert len(usulan) == 3

    r = client.post(f'/api/batch-scheduling/work-orders/{wo.id}/batches', headers=auth_headers,
                    json={'batches': [{k: u[k] for k in ('planned_qty', 'scheduled_date',
                                                         'shift_number')} for u in usulan]})
    assert r.status_code == 201, r.get_json()
    assert len(r.get_json()['batches']) == 3

    # Sudah habis dibatch -> hilang dari daftar menunggu.
    r = client.get('/api/batch-scheduling/work-orders-menunggu', headers=auth_headers)
    assert all(x['work_order_id'] != wo.id for x in r.get_json()['work_orders'])


# ── Batch yang lebih panjang dari satu shift ─────────────────────────────────

@pytest.fixture
def pabrik_batch_panjang(db_session, test_product):
    """Keadaan nyata Octenic di MC 7 (2026-12-02): 1 batch 12,07 jam sementara
    1 shift 8 jam. Di sini disederhanakan jadi batch 12 jam / shift 8 jam.

    Aturan "satu batch tidak boleh lewat shift" akan membuat resep seperti ini
    tidak pernah bisa ditempatkan sama sekali - itulah sebabnya batch boleh
    berjalan menerus, dan shift yang dicatat adalah shift tempat dia MULAI.
    """
    from models.batch_scheduling import GlobalCalendar, ProductionRecipe
    from models.production import Machine

    mesin = Machine(code='MC-PJG', name='Mesin Batch Panjang', machine_type='spunlace',
                    status='active', machine_number='8')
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
                             rate_per_hour=10, is_default=True, is_active=True)   # 12 jam/batch
    db_session.add(resep)
    db_session.commit()
    return mesin, resep


def test_batch_lebih_panjang_dari_shift_tetap_bisa_ditempatkan(db_session, test_product,
                                                               pabrik_batch_panjang):
    from utils.batch_scheduling_algorithm import hitung_usulan

    mesin, _ = pabrik_batch_panjang
    wo = _spk(db_session, test_product, mesin, qty=240)

    h = hitung_usulan(wo)

    assert h['jam_per_batch'] == 12.0
    assert h['jam_per_shift'] == 8.0
    assert h['batch_utuh_per_shift'] == 0
    # Yang penting: usulannya TIDAK kosong. Dua batch tetap keluar.
    assert h['jumlah_batch'] == 2
    assert len(h['usulan']) == 2
    assert h['belum_tertampung'] == 0
    assert all(u['lewat_shift'] for u in h['usulan']), 'batch 12 jam pasti melewati shift 8 jam'
    # Batch pertama mulai shift 1 dan selesai di shift 2 hari yang sama (8+4).
    satu = h['usulan'][0]
    assert satu['shift_number'] == 1
    assert satu['selesai_shift'] == 2 and satu['selesai_tanggal'] == satu['scheduled_date']
    # Batch kedua mulai di shift 2 (sisa 4 jam) dan menerus ke hari berikutnya.
    dua = h['usulan'][1]
    assert dua['shift_number'] == 2
    assert dua['selesai_tanggal'] > dua['scheduled_date']
    # Catatannya menyebut keadaan itu apa adanya, bukan "0 batch per shift".
    assert any('lebih panjang dari 1 shift' in c for c in h['catatan'])


def test_batch_panjang_disimpan_dengan_tanggal_selesai_yang_benar(db_session, test_product,
                                                                  pabrik_batch_panjang, test_user):
    from utils.batch_scheduling_algorithm import buat_batch_manual, hitung_usulan

    mesin, _ = pabrik_batch_panjang
    wo = _spk(db_session, test_product, mesin, qty=120)

    dibuat, peringatan = buat_batch_manual(wo, hitung_usulan(wo)['usulan'], test_user.id)
    db.session.commit()

    b = dibuat[0]
    assert b.planned_end_datetime.date() == b.scheduled_date      # 12 jam = shift 1 + 4 jam shift 2
    assert any('menerus ke shift berikutnya' in p for p in peringatan)


# ── Backdate ─────────────────────────────────────────────────────────────────

def test_tanggal_lampau_diterima_dan_nomornya_ikut_backdate(db_session, test_product, pabrik,
                                                            test_user):
    """PPIC kadang memasukkan batch yang produksinya sudah lewat (2026-12-02:
    "nomor batch emang mau di backdate dulu"). Nomor batch disusun dari tanggal
    batch, jadi membackdate tanggalnya cukup - tidak perlu mengetik nomornya."""
    from utils.batch_scheduling_algorithm import buat_batch_manual

    mesin, _ = pabrik
    wo = _spk(db_session, test_product, mesin, qty=100)

    dibuat, _ = buat_batch_manual(wo, [{'planned_qty': 100, 'scheduled_date': '2026-08-27',
                                        'shift_number': 1}], test_user.id)
    db.session.commit()

    # Format nomor: <nomor mesin><urut><shift> <hari><huruf bulan> <tahun 2 angka>.
    # H = bulan ke-8, jadi 27 Agustus 2026 -> "27H 26".
    assert dibuat[0].batch_number == '911 27H 26'
    assert dibuat[0].scheduled_date == date(2026, 8, 27)


def test_usulan_bisa_dihitung_mulai_tanggal_lampau(db_session, test_product, pabrik):
    from utils.batch_scheduling_algorithm import hitung_usulan

    mesin, _ = pabrik
    wo = _spk(db_session, test_product, mesin, qty=200)

    h = hitung_usulan(wo, mulai=date(2026, 8, 26))

    assert h['usulan'][0]['scheduled_date'] == '2026-08-26'
    assert h['usulan'][0]['batch_number'].endswith('26H 26')
