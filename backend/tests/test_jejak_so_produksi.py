"""Jejak SO -> produksi, dan PR otomatis yang harus bisa diedit.

Ditanya PPIC 2026-12-02: "SO yg turun otomatis ke produksi itu jalannya dari
mana kemana, PPIC sangat bingung, terus PR yg auto dari MRP SO ga bisa diedit".

Dua hal yang dijaga di sini:
1. Jejaknya bisa dibaca: untuk satu SO, Rencana Produksi -> SPK -> Batch, dan
   tiap SPK menyebut SATU langkah berikutnya beserta siapa yang mengerjakan.
   Gerbang yang diam (produk tanpa BOM, resep tanpa bawaan) harus bersuara.
2. PR yang lahir otomatis dari kekurangan bahan SO lahir sebagai DRAFT supaya
   bisa dibetulkan, dan PR 'submitted' yang belum disetujui masih bisa diedit -
   begitu diedit, dikembalikan ke draft supaya approval-nya diajukan ulang
   (dulu PR otomatis masuk 'submitted' tanpa satu pun langkah approval, jadi
   approval berjenjangnya ikut terlompati).
"""
from datetime import date, timedelta

import pytest

from models import db


@pytest.fixture
def pabrik(db_session, test_product):
    from models.batch_scheduling import GlobalCalendar, ProductionRecipe
    from models.production import Machine

    mesin = Machine(code='MC-JJK', name='Mesin Uji Jejak', machine_type='spunlace',
                    status='idle', machine_number='J1', is_active=True)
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
def so(db_session, test_product, test_customer):
    from models.sales import SalesOrder, SalesOrderItem

    o = SalesOrder(order_number='SO-JJK-1', customer_id=test_customer.id,
                   order_date=date.today(), required_date=date.today() + timedelta(days=14),
                   status='confirmed', total_amount=0)
    db_session.add(o)
    db_session.commit()
    db_session.add(SalesOrderItem(order_id=o.id, line_number=1, product_id=test_product.id,
                                  quantity=200, uom='KG', unit_price=1000, total_price=200000))
    db_session.commit()
    return o


def _jejak(client, headers, so_id):
    r = client.get(f'/api/sales/orders/{so_id}/jejak-produksi', headers=headers)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


# ── Jejaknya ─────────────────────────────────────────────────────────────────

def test_so_tanpa_spk_menyebut_qty_yang_belum_turun(client, auth_headers, so, test_product):
    j = _jejak(client, auth_headers, so.id)

    assert j['order_number'] == 'SO-JJK-1'
    assert j['spk'] == [] and j['rencana'] == []
    belum = j['belum_jadi_spk']
    assert len(belum) == 1
    assert belum[0]['qty_belum_spk'] == 200.0
    # Gerbang paling awal dan paling sering diam: produk tanpa BOM aktif.
    assert 'belum punya BOM aktif' in belum[0]['sebab']


def test_spk_tanpa_batch_menunjuk_ke_rencana_batch(client, auth_headers, db_session, so,
                                                   test_product, pabrik):
    from models.production import WorkOrder

    mesin, _ = pabrik
    db_session.add(WorkOrder(wo_number='WO-JJK-1', product_id=test_product.id, quantity=200,
                             uom='KG', status='planned', machine_id=mesin.id,
                             sales_order_id=so.id))
    db_session.commit()

    j = _jejak(client, auth_headers, so.id)

    assert len(j['spk']) == 1
    spk = j['spk'][0]
    assert spk['wo_number'] == 'WO-JJK-1'
    assert spk['batch']['total'] == 0
    assert 'Buat batch' in spk['langkah_berikut']['judul']
    assert spk['langkah_berikut']['siapa'] == 'PPIC'
    assert spk['langkah_berikut']['tautan'] == '/app/production/batch-planning'
    assert j['belum_jadi_spk'] == []


def test_gerbang_resep_tanpa_bawaan_disebut_di_jejaknya(client, auth_headers, db_session, so,
                                                        test_product, pabrik):
    """Gerbang diam nomor dua: SPK ada, tapi mesinnya kosong karena resepnya
    tidak ada yang ditandai bawaan. Jejaknya harus menyebutkannya."""
    from models.production import WorkOrder

    _, resep = pabrik
    resep.is_default = False
    db_session.add(WorkOrder(wo_number='WO-JJK-2', product_id=test_product.id, quantity=200,
                             uom='KG', status='planned', machine_id=None,
                             sales_order_id=so.id))
    db_session.commit()

    spk = _jejak(client, auth_headers, so.id)['spk'][0]

    assert spk['langkah_berikut']['judul'] == 'Belum bisa dibuatkan batch'
    assert 'bawaan' in spk['langkah_berikut']['keterangan']


def test_batch_draft_mengarahkan_ke_approve(client, auth_headers, db_session, so, test_product,
                                            pabrik, test_user):
    from models.production import WorkOrder
    from utils.batch_scheduling_algorithm import buat_batch_manual, hitung_usulan

    mesin, _ = pabrik
    wo = WorkOrder(wo_number='WO-JJK-3', product_id=test_product.id, quantity=200, uom='KG',
                   status='planned', machine_id=mesin.id, sales_order_id=so.id)
    db_session.add(wo)
    db_session.commit()
    buat_batch_manual(wo, hitung_usulan(wo)['usulan'], test_user.id)
    db.session.commit()

    spk = _jejak(client, auth_headers, so.id)['spk'][0]

    assert spk['batch']['total'] == 2                 # 200 / batch 100
    assert spk['batch']['qty_dibatch'] == 200.0
    assert 'Approve 2 batch' in spk['langkah_berikut']['judul']


def test_spk_bertingkat_tampil_sebagai_anak_bukan_baris_terpisah(client, auth_headers, db_session,
                                                                 so, test_product, pabrik):
    from models.production import WorkOrder

    mesin, _ = pabrik
    induk = WorkOrder(wo_number='WO-JJK-4', product_id=test_product.id, quantity=200, uom='KG',
                      status='planned', machine_id=mesin.id, sales_order_id=so.id)
    db_session.add(induk)
    db_session.commit()
    db_session.add(WorkOrder(wo_number='WO-JJK-4-WIP', product_id=test_product.id, quantity=200,
                             uom='KG', status='planned', sales_order_id=so.id,
                             parent_wo_id=induk.id, package_role='wip'))
    db_session.commit()

    j = _jejak(client, auth_headers, so.id)

    assert len(j['spk']) == 1                         # hanya induknya di tingkat atas
    assert len(j['spk'][0]['anak']) == 1
    assert j['spk'][0]['anak'][0]['package_role_label'] == 'barang setengah jadi'


# ── PR otomatis ──────────────────────────────────────────────────────────────

def _pr_otomatis(db_session, so, test_user):
    """PR seperti yang dibuat _check_and_create_shortage_pr sebelum 2026-12-02:
    langsung 'submitted' dan tanpa satu pun langkah approval."""
    from models.purchasing import PurchaseRequisition, PRItem

    pr = PurchaseRequisition(pr_number='PR-JJK-1', requested_by=test_user.id,
                             request_date=date.today(), status='submitted', priority='high',
                             sales_order_id=so.id, department='Production (auto)')
    db_session.add(pr)
    db_session.commit()
    db_session.add(PRItem(pr_id=pr.id, line_number=1, item_name='Rayon', quantity=500,
                          uom='KG'))
    db_session.commit()
    return pr


def test_pr_otomatis_dari_so_sekarang_lahir_sebagai_draft(db_session, so, test_product, test_user):
    """Supaya qty/supplier/harga hasil hitungan otomatis bisa dibetulkan, dan
    approval berjenjangnya tidak terlompati."""
    from models.product import Material
    from models.production import BillOfMaterials, BOMItem
    from models.purchasing import PurchaseRequisition
    from utils.sales_order_workflow import _check_and_create_shortage_pr

    bahan = Material(code='RM-JJK', name='Rayon Uji', material_type='raw_materials',
                     category='fiber', primary_uom='KG', is_active=True)
    db_session.add(bahan)
    db_session.commit()
    bom = BillOfMaterials(bom_number='BOM-JJK', product_id=test_product.id, version='1',
                          bom_level='finished_goods', is_active=True, batch_size=1,
                          batch_uom='KG')
    db_session.add(bom)
    db_session.commit()
    db_session.add(BOMItem(bom_id=bom.id, line_number=1, material_id=bahan.id, quantity=2,
                           uom='KG'))
    db_session.commit()

    peringatan = _check_and_create_shortage_pr(so, test_user.id)
    db.session.commit()

    assert peringatan, 'kekurangan bahan seharusnya terdeteksi'
    pr = db.session.get(PurchaseRequisition, peringatan[0]['purchase_requisition_id'])
    assert pr.status == 'draft'
    assert pr.priority == 'high'
    assert pr.sales_order_id == so.id
    assert 'draft' in (so.material_shortage_note or '')


def test_pr_submitted_tanpa_approval_masih_bisa_diedit_dan_kembali_ke_draft(
        client, auth_headers, db_session, so, test_user):
    from models.purchasing import PurchaseRequisition

    pr = _pr_otomatis(db_session, so, test_user)

    r = client.put(f'/api/purchasing/purchase-requisitions/{pr.id}', headers=auth_headers,
                   json={'items': [{'item_name': 'Rayon', 'quantity': 300, 'uom': 'KG',
                                    'estimated_unit_price': 12000}]})

    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d['status'] == 'draft'
    assert 'dikembalikan ke draft' in d['pesan']
    assert d['items'][0]['quantity'] == 300.0
    segar = db.session.get(PurchaseRequisition, pr.id)
    assert segar.status == 'draft'


def test_pr_yang_sudah_disetujui_tetap_tidak_bisa_diedit(client, auth_headers, db_session, so,
                                                         test_user):
    from models.purchasing import PRApproval

    pr = _pr_otomatis(db_session, so, test_user)
    db_session.add(PRApproval(pr_id=pr.id, approval_level=1, status='approved',
                              approver_id=test_user.id))
    db.session.commit()

    r = client.put(f'/api/purchasing/purchase-requisitions/{pr.id}', headers=auth_headers,
                   json={'purpose': 'coba ubah'})

    assert r.status_code == 400
    assert 'sudah disetujui' in r.get_json()['error']


def test_layar_diberi_tahu_pr_mana_yang_boleh_diedit(client, auth_headers, db_session, so,
                                                     test_user):
    pr = _pr_otomatis(db_session, so, test_user)

    r = client.get(f'/api/purchasing/purchase-requisitions/{pr.id}', headers=auth_headers)
    d = r.get_json()

    assert d['bisa_diedit'] is True
    assert d['edit_mengembalikan_ke_draft'] is True


def test_jejak_so_ikut_menyebut_pr_otomatisnya(client, auth_headers, db_session, so, test_user):
    pr = _pr_otomatis(db_session, so, test_user)

    j = _jejak(client, auth_headers, so.id)

    assert len(j['purchase_requisition']) == 1
    assert j['purchase_requisition'][0]['pr_number'] == pr.pr_number
    assert j['purchase_requisition'][0]['bisa_diedit'] is True


# ── Sebab harus selalu ada ───────────────────────────────────────────────────

def test_so_dibatalkan_sebabnya_disebut(client, auth_headers, db_session, so):
    """Keadaan nyata di VPS 2026-12-02: SO dibatalkan, SPK-nya ikut hilang,
    Rencana Produksi-nya tertinggal. Panel tidak boleh diam di situ."""
    so.status = 'cancelled'
    db.session.commit()

    b = _jejak(client, auth_headers, so.id)['belum_jadi_spk'][0]
    assert 'dibatalkan' in b['sebab']


def test_so_belum_dikonfirmasi_sebabnya_disebut(client, auth_headers, db_session, so):
    so.status = 'draft'
    db.session.commit()

    b = _jejak(client, auth_headers, so.id)['belum_jadi_spk'][0]
    assert 'belum dikonfirmasi' in b['sebab']


def test_bom_ada_tapi_produksi_belum_dijalankan_sebabnya_disebut(client, auth_headers, db_session,
                                                                 so, test_product):
    """Jangan diam hanya karena gerbang BOM-nya lolos."""
    from models.product import Material
    from models.production import BillOfMaterials, BOMItem

    bahan = Material(code='RM-JJK2', name='Rayon Uji 2', material_type='raw_materials',
                     category='fiber', primary_uom='KG', is_active=True)
    db_session.add(bahan)
    db_session.commit()
    bom = BillOfMaterials(bom_number='BOM-JJK2', product_id=test_product.id, version='1',
                          bom_level='finished_goods', is_active=True, batch_size=1,
                          batch_uom='KG')
    db_session.add(bom)
    db_session.commit()
    db_session.add(BOMItem(bom_id=bom.id, line_number=1, material_id=bahan.id, quantity=2,
                           uom='KG'))
    db.session.commit()

    b = _jejak(client, auth_headers, so.id)['belum_jadi_spk'][0]
    assert 'belum dicentang' in b['sebab']
    so.untuk_produksi = True
    db.session.commit()
    b = _jejak(client, auth_headers, so.id)['belum_jadi_spk'][0]
    assert 'Rencana Bulanan' in b['sebab']
