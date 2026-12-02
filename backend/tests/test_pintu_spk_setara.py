"""Empat pintu pembuat SPK harus menghasilkan SPK yang setara.

Nomor SPK dari penomoran terpusat berbentuk WO-YYYYMM-00001 (5 angka) dan
dijaga satu penghitung ber-kunci baris, jadi dua klik bersamaan tidak pernah
menghasilkan nomor kembar. Dua pintu yang diperbaiki dulu menghitung sendiri:
schedule grid memakai WO-YYYYMM-0001 (4 angka) dan Weekly Plan memakai
WO-YYYYMMDD-0001 - sama-sama baca-nomor-terakhir-lalu-tambah.

Audit 2026-12-02: dari empat jalur yang membuat Work Order, dua di antaranya
(Jadwal Mingguan lewat schedule grid, dan Weekly Production Plan) menomori
sendiri DAN tidak menyalin BOM master ke SPK-nya. Akibatnya untuk SPK dari
jalur itu: halaman Ubah BOM SPK kosong, dan gerbang Tutup SPK - yang
mensyaratkan pemakaian bahan sesuai BOM - tidak punya apa pun untuk diperiksa.

Yang dijaga di sini: SPK dari jalur mana pun punya salinan BOM-nya sendiri, dan
nomornya keluar dari penomoran terpusat (bukan baca-nomor-terakhir-lalu-tambah,
yang menghasilkan nomor kembar kalau dua orang menekan tombol bersamaan).
"""
import re

import pytest

from models import db

POLA_NOMOR_PUSAT = re.compile(r'^WO-\d{6}-\d{5}$')


@pytest.fixture
def produk_ber_bom(db_session, test_product, test_material):
    from models.production import BillOfMaterials, BOMItem

    bom = BillOfMaterials(bom_number='BOM-PINTU-1', product_id=test_product.id, version='1',
                          batch_size=1, batch_uom='PCS', is_active=True)
    db_session.add(bom)
    db_session.commit()
    db_session.add(BOMItem(bom_id=bom.id, line_number=1, material_id=test_material.id,
                           quantity=2, uom='KG'))
    db_session.commit()
    return test_product, bom


def test_spk_manual_menyalin_bom(client, auth_headers, produk_ber_bom):
    from models.production import WorkOrder
    from models.work_order_bom import WorkOrderBOMItem

    produk, _ = produk_ber_bom
    r = client.post('/api/production/work-orders', headers=auth_headers,
                    json={'product_id': produk.id, 'quantity': 10, 'uom': 'PCS'})

    assert r.status_code in (200, 201), r.get_json()
    wo = db.session.get(WorkOrder, r.get_json()['wo_id'])
    assert WorkOrderBOMItem.query.filter_by(work_order_id=wo.id).count() == 1
    assert POLA_NOMOR_PUSAT.match(wo.wo_number), f'nomor di luar penomoran terpusat: {wo.wo_number}'


def test_spk_dari_jadwal_mingguan_menyalin_bom(client, auth_headers, db_session, produk_ber_bom):
    """Jalur schedule grid - yang dulu tidak menyalin BOM sama sekali."""
    from models.production import Machine, WorkOrder
    from models.work_order_bom import WorkOrderBOMItem
    from routes.schedule_grid import ScheduleGridItem
    from datetime import date

    produk, _ = produk_ber_bom
    mesin = Machine(code='MC-PINTU', name='Mesin Pintu Uji', machine_type='test', status='active',
                    machine_number='PU1')
    db_session.add(mesin)
    db_session.commit()
    item = ScheduleGridItem(machine_id=mesin.id, product_id=produk.id,
                            week_start=date(2026, 12, 7), order_ctn=10, qty_per_ctn=24,
                            status='draft')
    db_session.add(item)
    db_session.commit()

    # Jalur yang benar-benar dipakai layar Jadwal Mingguan. Dua endpoint
    # generate-wo lainnya sudah dipensiunkan dan menjawab 400.
    item.schedule_days = '{"2026-12-08": [1]}'
    item.status = 'approved'
    db_session.commit()
    r = client.post(f'/api/production/schedule-grid/{item.id}/generate-wo-approved',
                    headers=auth_headers)

    assert r.status_code in (200, 201), r.get_json()
    db_session.refresh(item)
    wo = db.session.get(WorkOrder, item.wo_id)
    assert wo is not None
    assert WorkOrderBOMItem.query.filter_by(work_order_id=wo.id).count() == 1, \
        'SPK dari Jadwal Mingguan tidak punya salinan BOM'
    assert POLA_NOMOR_PUSAT.match(wo.wo_number), f'nomor di luar penomoran terpusat: {wo.wo_number}'


def test_dua_tombol_mati_di_layar_jadwal_mingguan(client, auth_headers, db_session,
                                                  produk_ber_bom):
    """Layar Jadwal Mingguan masih memanggil dua endpoint yang sudah
    dipensiunkan, dan pesannya menyuruh memakai "Weekly Production Plan" -
    modul yang tidak punya menu sama sekali dan nol datanya. Tes ini merekam
    keadaan itu apa adanya supaya tidak terlupa (audit 2026-12-02)."""
    from models.production import Machine
    from routes.schedule_grid import ScheduleGridItem
    from datetime import date

    produk, _ = produk_ber_bom
    mesin = Machine(code='MC-MATI', name='Mesin Mati Uji', machine_type='test', status='active')
    db_session.add(mesin)
    db_session.commit()
    item = ScheduleGridItem(machine_id=mesin.id, product_id=produk.id,
                            week_start=date(2026, 12, 7), order_ctn=1, qty_per_ctn=24,
                            status='draft')
    db_session.add(item)
    db_session.commit()

    satu = client.post(f'/api/production/schedule-grid/{item.id}/generate-wo', headers=auth_headers)
    banyak = client.post('/api/production/schedule-grid/generate-wo-batch', headers=auth_headers,
                         json={'target_date': '2026-12-08'})

    assert satu.status_code == 400 and banyak.status_code == 400
    assert 'tidak digunakan' in satu.get_json()['error']
