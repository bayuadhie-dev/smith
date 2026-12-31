"""Membatalkan SO ikut membatalkan turunan produksinya.

Diminta 2026-12-02: "iya, batalin sekalian rencananya". Sampai hari itu
membatalkan SO cuma mengubah SalesOrder.status: ProductionPlan dan WorkOrder-nya
ditinggal HIDUP, dan batch draft tetap menahan kapasitas shift mesin. Keadaan
nyata di VPS: SO-202612-00001 'cancelled' tapi Rencana Produksi-nya masih
menunjuk ke situ.

Yang dijaga: (1) rencana, SPK, dan batch draft ikut dibatalkan lewat KEDUA pintu
pembatalan; (2) yang produksinya sudah jalan MENOLAK pembatalan, bukan ikut
dibatalkan diam-diam - patokannya sama dengan _find_locked_wo_conflicts.
"""
from datetime import date, timedelta

import pytest

from models import db


@pytest.fixture
def pabrik(db_session, test_product):
    from models.batch_scheduling import GlobalCalendar, ProductionRecipe
    from models.production import Machine

    mesin = Machine(code='MC-BTL', name='Mesin Uji Batal', machine_type='spunlace',
                    status='idle', machine_number='B1', is_active=True)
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
                             rate_per_hour=50, is_default=True, is_active=True)
    db_session.add(resep)
    db_session.commit()
    return mesin, resep


@pytest.fixture
def rantai(db_session, test_product, test_customer, pabrik, test_user):
    """SO confirmed -> 1 Rencana Produksi -> 1 SPK -> 2 batch draft."""
    from models.production import ProductionPlan, WorkOrder
    from models.sales import SalesOrder, SalesOrderItem
    from utils.batch_scheduling_algorithm import buat_batch_manual, hitung_usulan

    mesin, _ = pabrik
    o = SalesOrder(order_number='SO-BTL-1', customer_id=test_customer.id, order_date=date.today(),
                   required_date=date.today() + timedelta(days=10), status='confirmed',
                   total_amount=0)
    db_session.add(o)
    db_session.commit()
    db_session.add(SalesOrderItem(order_id=o.id, line_number=1, product_id=test_product.id,
                                  quantity=200, uom='KG', unit_price=0, total_price=0))
    rencana = ProductionPlan(plan_number='PP-BTL-1', plan_name='Rencana Uji Batal',
                             plan_type='weekly', period_start=date.today(),
                             period_end=date.today() + timedelta(days=7),
                             sales_order_id=o.id, based_on='sales_order',
                             product_id=test_product.id, planned_quantity=200, uom='KG',
                             machine_id=mesin.id, status='approved')
    db_session.add(rencana)
    db_session.commit()
    wo = WorkOrder(wo_number='WO-BTL-1', product_id=test_product.id, quantity=200, uom='KG',
                   status='planned', machine_id=mesin.id, sales_order_id=o.id,
                   production_plan_id=rencana.id)
    db_session.add(wo)
    db.session.commit()
    buat_batch_manual(wo, hitung_usulan(wo)['usulan'], test_user.id)
    db.session.commit()
    return o, rencana, wo


def _segar(obj):
    db.session.refresh(obj)
    return obj


# ── Pembatalan yang bersih ───────────────────────────────────────────────────

def test_cancel_membatalkan_rencana_spk_dan_batch_draft(client, auth_headers, rantai):
    from models.batch_scheduling import ProductionBatch

    o, rencana, wo = rantai

    r = client.put(f'/api/sales/orders/{o.id}/cancel', headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d['dibatalkan']['rencana'] == ['PP-BTL-1']
    assert d['dibatalkan']['spk'] == ['WO-BTL-1']
    assert len(d['dibatalkan']['batch']) == 2
    assert 'beserta' in d['message']

    assert _segar(o).status == 'cancelled'
    assert _segar(rencana).status == 'cancelled'
    assert _segar(wo).status == 'cancelled'
    assert ProductionBatch.query.filter_by(work_order_id=wo.id).count() == 2
    assert all(b.status == 'cancelled'
               for b in ProductionBatch.query.filter_by(work_order_id=wo.id))


def test_pintu_kedua_lewat_update_status_juga_membatalkan(client, auth_headers, rantai):
    """Ada dua jalan ke 'cancelled' - dua-duanya harus membereskan turunannya."""
    o, rencana, wo = rantai

    r = client.put(f'/api/sales/orders/{o.id}', headers=auth_headers,
                   json={'status': 'cancelled'})

    assert r.status_code == 200, r.get_json()
    assert _segar(rencana).status == 'cancelled'
    assert _segar(wo).status == 'cancelled'


def test_kapasitas_shift_mesin_kembali_bebas_setelah_dibatalkan(client, auth_headers, db_session,
                                                                rantai, pabrik):
    """Batch draft menahan kapasitas shift. Kalau ditinggal, kapasitasnya tetap
    dianggap terpakai untuk SO yang sudah batal."""
    from utils.batch_scheduling_algorithm import _jam_terpakai_per_shift

    o, _, _ = rantai
    mesin, _r = pabrik
    besok = date.today() + timedelta(days=1)
    sebelum, _ = _jam_terpakai_per_shift(mesin.id, date.today() - timedelta(days=1),
                                         besok + timedelta(days=7))
    assert sum(sebelum.values()) > 0, 'batch draft seharusnya memakai jam'

    client.put(f'/api/sales/orders/{o.id}/cancel', headers=auth_headers)

    sesudah, _ = _jam_terpakai_per_shift(mesin.id, date.today() - timedelta(days=1),
                                         besok + timedelta(days=7))
    assert sum(sesudah.values()) == 0


# ── Yang produksinya sudah jalan: ditolak ────────────────────────────────────

def test_spk_dengan_hasil_produksi_menolak_pembatalan(client, auth_headers, rantai):
    o, rencana, wo = rantai
    wo.quantity_produced = 50
    db.session.commit()

    r = client.put(f'/api/sales/orders/{o.id}/cancel', headers=auth_headers)

    assert r.status_code == 409, r.get_json()
    assert 'sudah ada hasil produksi' in r.get_json()['error']
    # Tidak satu pun yang berubah.
    assert _segar(o).status == 'confirmed'
    assert _segar(rencana).status == 'approved'
    assert _segar(wo).status == 'planned'


def test_batch_yang_sudah_approve_menolak_pembatalan(client, auth_headers, rantai):
    """SPK batch sudah terbit - kertasnya sudah di lantai produksi."""
    from models.batch_scheduling import ProductionBatch

    o, _, wo = rantai
    b = ProductionBatch.query.filter_by(work_order_id=wo.id).first()
    b.status = 'approved'
    db.session.commit()

    r = client.put(f'/api/sales/orders/{o.id}/cancel', headers=auth_headers)

    assert r.status_code == 409, r.get_json()
    assert 'batch sudah di-approve' in r.get_json()['error']
    assert _segar(o).status == 'confirmed'


def test_spk_selesai_menolak_pembatalan(client, auth_headers, rantai):
    o, _, wo = rantai
    wo.status = 'completed'
    db.session.commit()

    r = client.put(f'/api/sales/orders/{o.id}/cancel', headers=auth_headers)

    assert r.status_code == 409
    assert 'SPK sudah selesai' in r.get_json()['error']


def test_pintu_kedua_juga_menolak(client, auth_headers, rantai):
    o, _, wo = rantai
    wo.quantity_produced = 10
    db.session.commit()

    r = client.put(f'/api/sales/orders/{o.id}', headers=auth_headers,
                   json={'status': 'cancelled'})

    assert r.status_code == 409
    assert _segar(o).status == 'confirmed'


# ── Jejaknya ikut bersih ─────────────────────────────────────────────────────

def test_jejak_produksi_tidak_lagi_menunjuk_rencana_yatim(client, auth_headers, rantai):
    o, _, _ = rantai
    client.put(f'/api/sales/orders/{o.id}/cancel', headers=auth_headers)

    j = client.get(f'/api/production/jejak-so/{o.id}', headers=auth_headers).get_json()

    assert all(r['status'] == 'cancelled' for r in j['rencana'])
    assert all(w['status'] == 'cancelled' for w in j['spk'])
    assert j['spk'][0]['langkah_berikut']['judul'] == 'SPK dibatalkan'
    # SPK yang dibatalkan tidak lagi dianggap menutupi qty pesanan.
    assert j['belum_jadi_spk'][0]['qty_belum_spk'] == 200.0
    assert 'dibatalkan' in j['belum_jadi_spk'][0]['sebab']


def test_spk_dibatalkan_tidak_dianggap_menutupi_qty_pesanan(client, auth_headers, db_session,
                                                            rantai):
    """Sisi lain dari perbaikan yang sama: SO masih hidup, SPK-nya dibatalkan
    sendiri - qty-nya harus kembali terlihat belum turun, bukan terlihat aman."""
    o, _, wo = rantai
    wo.status = 'cancelled'
    db.session.commit()

    j = client.get(f'/api/production/jejak-so/{o.id}', headers=auth_headers).get_json()

    assert j['belum_jadi_spk'][0]['qty_belum_spk'] == 200.0
    assert 'belum dicentang' in j['belum_jadi_spk'][0]['sebab'] \
        or 'BOM aktif' in j['belum_jadi_spk'][0]['sebab']
