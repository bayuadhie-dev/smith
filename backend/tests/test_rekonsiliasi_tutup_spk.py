"""Rekonsiliasi pemakaian di Tutup SPK - BOM vs angka dari lembar MBR/PBR.

Pemilik 2026-12-11: "ini MBR dan PBR itu ga perlu ada di ERP, ketika MBR dan
PBR selesai di record manual baru rekonsiliasi terhadap Tutup SPK." Lembarnya
tetap kertas; yang masuk sistem angkanya, dan di sinilah angkanya dibandingkan
ke BOM.

Dua keputusan yang diuji di sini:

1. Angka pemakaian itu SATU angka yang sudah termasuk waste, dan catatan waste
   dipakai MEMECAH angka itu - bukan ditambahkan lagi. Jadi stok tidak boleh
   dipotong dua kali: sekali oleh pemakaian, sekali oleh catatan wastenya.
2. Kolom yield diganti kolom waste = selisih dibagi BOM.
"""
from datetime import date

import pytest


def _spk(db_session, test_product, bahan, rencana, aktual, jumlah_batch=1):
    """Satu SPK dengan beberapa batch, tiap batch satu baris BOM bahan itu."""
    from models.production import Machine, WorkOrder
    from models.batch_scheduling import ProductionBatch, ProductionRecipe
    from models.work_order_bom import WorkOrderBOMItem

    mesin = Machine(code=f'MC-REK-{bahan.id}', name='Mesin rekon',
                    machine_type='test', status='active')
    db_session.add(mesin)
    db_session.commit()

    wo = WorkOrder(wo_number=f'WO-REK-{bahan.id}', product_id=test_product.id,
                   quantity=100, uom='PCS', status='in_progress', machine_id=mesin.id)
    db_session.add(wo)
    db_session.commit()

    resep = ProductionRecipe(product_id=test_product.id, machine_id=mesin.id,
                             batch_size=100, rate_per_hour=10, is_default=True, is_active=True)
    db_session.add(resep)
    db_session.commit()

    batches = []
    for n in range(jumlah_batch):
        b = ProductionBatch(
            batch_number=f'REK-{bahan.id}-{n + 1}', work_order_id=wo.id,
            machine_id=mesin.id, recipe_id=resep.id, scheduled_date=date.today(),
            shift_number=1, sequence_in_shift=n + 1, planned_qty=100, status='approved')
        db_session.add(b)
        db_session.commit()
        batches.append(b)
        db_session.add(WorkOrderBOMItem(
            work_order_id=wo.id, production_batch_id=b.id, line_number=n + 1,
            material_id=bahan.id, item_name=bahan.name, item_type='material',
            quantity_per_unit=1, uom='KG',
            quantity_planned=rencana,
            quantity_actual=aktual[n] if isinstance(aktual, (list, tuple)) else aktual))
        db_session.commit()

    return wo, batches


def _lokasi(db_session, kode):
    from models.warehouse import WarehouseLocation, WarehouseZone

    zona = WarehouseZone.query.filter_by(code=kode).first()
    if not zona:
        zona = WarehouseZone(code=kode, name=f'Zona {kode}', zone_type='storage',
                             material_type='raw_materials', capacity=0,
                             capacity_uom='KG', is_active=True)
        db_session.add(zona)
        db_session.commit()
    lok = WarehouseLocation.query.filter_by(location_code=f'{kode}-01').first()
    if not lok:
        lok = WarehouseLocation(zone_id=zona.id, location_code=f'{kode}-01',
                                rack='1', level='1', position='1',
                                capacity=0, capacity_uom='KG', is_active=True)
        db_session.add(lok)
        db_session.commit()
    return lok


def _waste(db_session, wo, bahan, jumlah, uom='KG', batch=None):
    from models.waste import WasteCategory, WasteRecord

    kat = WasteCategory.query.filter_by(code='REK-WASTE').first()
    if not kat:
        kat = WasteCategory(code='REK-WASTE', name='Waste produksi',
                            waste_type='production_waste', is_active=True)
        db_session.add(kat)
        db_session.commit()
    w = WasteRecord(record_number=f'WR-REK-{bahan.id}-{jumlah}-{uom}',
                    category_id=kat.id, waste_date=date.today(),
                    work_order_id=wo.id,
                    production_batch_id=batch.id if batch else None,
                    material_id=bahan.id, quantity=jumlah, uom=uom)
    db_session.add(w)
    db_session.commit()
    return w


# ── Rekap ───────────────────────────────────────────────────────────────────

def test_selisih_dan_waste_persen_dihitung_dari_bom(client, auth_headers, db_session,
                                                    test_product, test_material):
    """Waste% = selisih / BOM - pengganti kolom yield (pemilik 2026-12-11)."""
    wo, _ = _spk(db_session, test_product, test_material, rencana=480, aktual=497.2)

    d = client.get(f'/api/production/work-orders/{wo.id}/rekonsiliasi',
                   headers=auth_headers).get_json()
    r = next(x for x in d['baris'] if x['material_id'] == test_material.id)
    assert r['bom'] == pytest.approx(480.0)
    assert r['pemakaian'] == pytest.approx(497.2)
    assert r['selisih'] == pytest.approx(17.2)
    assert r['waste_persen'] == pytest.approx(3.58, abs=0.01)   # 17,2 / 480


def test_beberapa_batch_direkap_jadi_satu_baris(db_session, client, auth_headers,
                                                test_product, test_material):
    """Satu bahan dipakai di empat batch tetap satu baris di Tutup SPK."""
    wo, _ = _spk(db_session, test_product, test_material, rencana=120,
                 aktual=[124.5, 121.0, 119.5, 132.2], jumlah_batch=4)

    d = client.get(f'/api/production/work-orders/{wo.id}/rekonsiliasi',
                   headers=auth_headers).get_json()
    baris = [x for x in d['baris'] if x['material_id'] == test_material.id]
    assert len(baris) == 1
    assert baris[0]['bom'] == pytest.approx(480.0)
    assert baris[0]['pemakaian'] == pytest.approx(497.2)


def test_batch_yang_belum_diisi_tidak_dihitung_separuh(db_session, client, auth_headers,
                                                       test_product, test_material):
    """Setengah terisi itu belum bisa direkonsiliasi - jangan pura-pura bisa.

    Menjumlahkan yang terisi saja menghasilkan selisih minus besar yang
    terlihat seperti penghematan, padahal cuma angkanya belum masuk.
    """
    wo, _ = _spk(db_session, test_product, test_material, rencana=120,
                 aktual=[124.5, None], jumlah_batch=2)

    d = client.get(f'/api/production/work-orders/{wo.id}/rekonsiliasi',
                   headers=auth_headers).get_json()
    r = next(x for x in d['baris'] if x['material_id'] == test_material.id)
    assert r['belum_diisi'] == 1
    assert r['pemakaian'] is None and r['selisih'] is None
    assert r['waste_persen'] is None
    assert d['total']['belum_diisi'] == 1


# ── Waste sebagai rincian ───────────────────────────────────────────────────

def test_waste_memecah_pemakaian_bukan_menambah(db_session, client, auth_headers,
                                                test_product, test_material):
    """Pemakaian = produk bagus + waste (pemilik 2026-12-11: rincian, bukan tambahan)."""
    wo, _ = _spk(db_session, test_product, test_material, rencana=480, aktual=497.2)
    _waste(db_session, wo, test_material, 17.2)

    d = client.get(f'/api/production/work-orders/{wo.id}/rekonsiliasi',
                   headers=auth_headers).get_json()
    r = next(x for x in d['baris'] if x['material_id'] == test_material.id)
    assert r['waste_tercatat'] == pytest.approx(17.2)
    assert r['produk_bagus'] == pytest.approx(480.0)
    # Pemakaiannya TIDAK bertambah gara-gara waste dicatat.
    assert r['pemakaian'] == pytest.approx(497.2)
    assert r['selisih'] == pytest.approx(17.2)


def test_waste_bersatuan_lain_tidak_dikurangkan_diam_diam(db_session, client, auth_headers,
                                                          test_product, test_material):
    """Formulir waste default KG sementara BOM bisa PCS/ROL.

    Mengurangkan 17 KG dari pemakaian 497 PCS itu angka ngawur yang kelihatan
    rapi - jadi dilaporkan terpisah, bukan dihitung.
    """
    wo, _ = _spk(db_session, test_product, test_material, rencana=480, aktual=497.2)
    _waste(db_session, wo, test_material, 17.2, uom='PCS')

    d = client.get(f'/api/production/work-orders/{wo.id}/rekonsiliasi',
                   headers=auth_headers).get_json()
    r = next(x for x in d['baris'] if x['material_id'] == test_material.id)
    assert r['waste_tercatat'] == 0
    assert r['waste_satuan_beda'] == [{'uom': 'PCS', 'quantity': 17.2}]
    assert r['produk_bagus'] == pytest.approx(497.2)


def test_waste_tanpa_bahan_dilaporkan_bukan_dibuang(db_session, client, auth_headers,
                                                    test_product, test_material):
    """Sampai 2026-12-11 formulir waste Tutup SPK tidak pernah mengirim material_id.

    Catatan lama itu tidak bisa dipecah per bahan - harus kelihatan, bukan
    hilang tanpa jejak dari tabelnya.
    """
    from models.waste import WasteCategory, WasteRecord

    wo, _ = _spk(db_session, test_product, test_material, rencana=480, aktual=497.2)
    kat = WasteCategory(code='REK-LAMA', name='Waste lama',
                        waste_type='production_waste', is_active=True)
    db_session.add(kat)
    db_session.commit()
    db_session.add(WasteRecord(record_number='WR-REK-LAMA', category_id=kat.id,
                               waste_date=date.today(), work_order_id=wo.id,
                               quantity=5, uom='KG'))
    db_session.commit()

    d = client.get(f'/api/production/work-orders/{wo.id}/rekonsiliasi',
                   headers=auth_headers).get_json()
    assert [w['record_number'] for w in d['waste_tanpa_bahan']] == ['WR-REK-LAMA']


# ── Stok tidak dipotong dua kali ───────────────────────────────────────────

def test_waste_spk_tidak_memotong_stok_lagi(client, auth_headers, db_session,
                                            test_product, test_material):
    """Stoknya sudah keluar lewat pemakaian yang SUDAH termasuk waste.

    Jalur pemotongan FIFO di create_waste_record() belum pernah jalan karena
    tidak ada formulir yang mengirim material_id; begitu kolom bahan
    ditambahkan ke formulir Tutup SPK, tanpa penjagaan ini stoknya dobel.
    """
    from models.warehouse import Inventory

    wo, batches = _spk(db_session, test_product, test_material, rencana=480, aktual=497.2)
    lok = _lokasi(db_session, 'REK-WH')
    stok = Inventory(material_id=test_material.id, location_id=lok.id,
                     quantity_on_hand=1000, quantity_available=1000,
                     min_stock_level=0, max_stock_level=0)
    db_session.add(stok)
    db_session.commit()
    sebelum = float(stok.quantity_on_hand)

    from models.waste import WasteCategory
    kat = WasteCategory(code='REK-POTONG', name='Waste produksi',
                        waste_type='production_waste', is_active=True)
    db_session.add(kat)
    db_session.commit()

    r = client.post('/api/waste/records', headers=auth_headers, json={
        'category_id': kat.id, 'waste_date': date.today().isoformat(),
        'work_order_id': wo.id, 'production_batch_id': batches[0].id,
        'material_id': test_material.id, 'quantity': 17.2, 'uom': 'KG'})
    assert r.status_code == 201, r.get_json()

    db_session.refresh(stok)
    assert float(stok.quantity_on_hand) == pytest.approx(sebelum)


def test_waste_di_luar_spk_tetap_memotong_stok(client, auth_headers, db_session,
                                               test_material):
    """Rusak di gudang tidak punya dokumen pemakaian apa pun.

    Di situ catatan wastenya satu-satunya yang mengeluarkannya dari stok, jadi
    pemotongan harus tetap jalan - penjagaannya soal SPK, bukan soal waste.
    """
    from models.warehouse import Inventory
    from models.waste import WasteCategory

    lok = _lokasi(db_session, 'REK-WH2')
    stok = Inventory(material_id=test_material.id, location_id=lok.id,
                     quantity_on_hand=500, quantity_available=500,
                     min_stock_level=0, max_stock_level=0)
    db_session.add(stok)
    db_session.commit()

    kat = WasteCategory(code='REK-GUDANG', name='Rusak di gudang',
                        waste_type='general_waste', is_active=True)
    db_session.add(kat)
    db_session.commit()

    r = client.post('/api/waste/records', headers=auth_headers, json={
        'category_id': kat.id, 'waste_date': date.today().isoformat(),
        'material_id': test_material.id, 'quantity': 10, 'uom': 'KG'})
    assert r.status_code == 201, r.get_json()

    total = sum(float(i.quantity_on_hand) for i in
                Inventory.query.filter_by(material_id=test_material.id).all())
    assert total < 500 + 1e-6
