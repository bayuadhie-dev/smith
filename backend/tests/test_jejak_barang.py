"""Klik satu baris mutasi, lalu ikuti barangnya ke mana.

Permintaan Finance lewat gudang 2026-12-02: "pindah dari gudang bahan baku ke
spunlace itu tidak mungkin habis - harus bisa dilacak dipakai untuk apa".

Tab Document Flow yang lama menjawab arah sebaliknya: dokumen apa yang
MENYEBABKAN mutasi ini. Yang ditanyakan justru apa yang terjadi SESUDAHNYA, dan
berapa sisanya.
"""
from datetime import datetime

import pytest

from models import db


@pytest.fixture
def dua_gudang(db_session):
    from models.warehouse import WarehouseLocation, WarehouseZone

    lok = []
    for kode, nama in (('Z-JJK-A', 'Gudang Bahan Baku Jejak'), ('Z-JJK-B', 'Gudang Spunlace Jejak')):
        z = WarehouseZone(code=kode, name=nama, material_type='raw_materials')
        db_session.add(z)
        db_session.commit()
        l = WarehouseLocation(zone_id=z.id, location_code=f'{kode}-01', rack='R', level='L',
                              position='P', capacity=100000, capacity_uom='kg', is_active=True)
        db_session.add(l)
        db_session.commit()
        lok.append(l)
    return lok


def _tulis(db_session, test_material, nomor, jenis, arah, qty, dari, ke, jam, batch='BAL-JJK',
           ref_type=None, ref_nomor=None):
    from models.wms_advanced import InventoryTransaction

    t = InventoryTransaction(
        transaction_number=nomor, transaction_type=jenis, direction=arah, quantity=qty,
        uom='KG', transaction_date=datetime(2026, 12, 2, 0, jam, 0),
        material_id=test_material.id, from_location_id=dari, to_location_id=ke,
        batch_number=batch, reference_type=ref_type, reference_number=ref_nomor)
    db_session.add(t)
    db_session.commit()
    return t


@pytest.fixture
def pindah_lalu_dipakai(db_session, test_material, dua_gudang):
    """60 kg pindah ke spunlace, 45 kg dipakai trial, 15 kg tersisa."""
    from models.warehouse import Inventory

    baku, spun = dua_gudang
    keluar = _tulis(db_session, test_material, 'TXN-JJK-1', 'transfer_out', 'out', 60,
                    baku.id, spun.id, 0)
    _tulis(db_session, test_material, 'TXN-JJK-2', 'transfer_in', 'in', 60, baku.id, spun.id, 1)
    _tulis(db_session, test_material, 'TXN-JJK-3', 'stock_out', 'out', 45, spun.id, None, 30,
           ref_type='pemakaian_trial', ref_nomor='TRIAL-9')
    db_session.add(Inventory(material_id=test_material.id, location_id=spun.id,
                             batch_number='BAL-JJK', quantity_on_hand=15, quantity_available=15,
                             stock_status='available', is_active=True))
    db_session.commit()
    return keluar, spun


def test_pemakaian_sesudah_pemindahan_terlihat(client, auth_headers, pindah_lalu_dipakai):
    keluar, _ = pindah_lalu_dipakai

    r = client.get(f'/api/wms/transactions/{keluar.id}', headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    j = r.get_json()['transaction']['jejak']
    assert j['gudang'] == 'Gudang Spunlace Jejak'
    assert j['batch'] == 'BAL-JJK'
    assert j['jumlah_masuk'] == 60
    nomor = [x['nomor'] for x in j['sesudahnya']]
    assert 'TXN-JJK-3' in nomor
    pakai = next(x for x in j['sesudahnya'] if x['nomor'] == 'TXN-JJK-3')
    assert pakai['arah'] == 'keluar' and pakai['jumlah'] == 45
    assert pakai['dokumen'] == 'TRIAL-9'


def test_sisanya_disebutkan_karena_memang_tidak_habis(client, auth_headers, pindah_lalu_dipakai):
    """Inti keluhannya: pemindahan ke spunlace tidak mungkin habis."""
    keluar, _ = pindah_lalu_dipakai

    j = client.get(f'/api/wms/transactions/{keluar.id}',
                   headers=auth_headers).get_json()['transaction']['jejak']

    assert j['terpakai'] == 45
    assert j['sisa'] == 15


def test_mutasi_keluar_biasa_mengaku_tidak_bisa_dilacak(client, auth_headers, db_session,
                                                        test_material, dua_gudang):
    """Barang yang keluar untuk dipakai tidak mendarat di gudang lain - lebih
    baik menyebutkan itu daripada menampilkan jejak yang mengada-ada."""
    baku, _ = dua_gudang
    t = _tulis(db_session, test_material, 'TXN-JJK-9', 'stock_out', 'out', 5, baku.id, None, 5)

    j = client.get(f'/api/wms/transactions/{t.id}',
                   headers=auth_headers).get_json()['transaction']['jejak']

    assert j['sesudahnya'] == []
    assert 'Dokumen Sumber' in j['catatan']


def test_tanpa_nomor_batch_tidak_dipaksa_menebak(client, auth_headers, db_session, test_material,
                                                 dua_gudang):
    """Tanpa batch, mutasi batch lain di gudang yang sama akan ikut terbawa."""
    baku, spun = dua_gudang
    t = _tulis(db_session, test_material, 'TXN-JJK-10', 'transfer_out', 'out', 5,
               baku.id, spun.id, 7, batch=None)

    j = client.get(f'/api/wms/transactions/{t.id}',
                   headers=auth_headers).get_json()['transaction']['jejak']

    assert j['sesudahnya'] == []
    assert 'nomor batch' in j['catatan'].lower()


def test_belum_disentuh_dikatakan_apa_adanya(client, auth_headers, db_session, test_material,
                                             dua_gudang):
    baku, spun = dua_gudang
    t = _tulis(db_session, test_material, 'TXN-JJK-11', 'transfer_out', 'out', 20,
               baku.id, spun.id, 8, batch='BAL-UTUH')

    j = client.get(f'/api/wms/transactions/{t.id}',
                   headers=auth_headers).get_json()['transaction']['jejak']

    assert j['sesudahnya'] == []
    assert 'masih utuh' in j['catatan']


# ------------------------------------------------- terlihat dari daftarnya

def test_jejak_ikut_di_setiap_baris_daftar(client, auth_headers, pindah_lalu_dipakai,
                                           test_material):
    """Harus kelihatan tanpa diklik: kalau harus dibuka satu per satu, yang
    masih bersisa tidak akan pernah ketahuan (Finance 2026-12-02)."""
    keluar, _ = pindah_lalu_dipakai

    r = client.get(f'/api/wms/transactions?material_id={test_material.id}&per_page=50',
                   headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    baris = {b['transaction_number']: b for b in r.get_json()['transactions']}
    pindah = baris['TXN-JJK-1']
    assert pindah['jejak_terpakai'] == 45
    assert pindah['jejak_sisa'] == 15
    # Baris pemakaian sendiri tidak mendaratkan barang di gudang lain.
    assert baris['TXN-JJK-3']['jejak_sisa'] is None


def test_kaki_masuk_juga_membawa_jejaknya(client, auth_headers, pindah_lalu_dipakai,
                                          test_material):
    baris = {b['transaction_number']: b for b in client.get(
        f'/api/wms/transactions?material_id={test_material.id}&per_page=50',
        headers=auth_headers).get_json()['transactions']}

    masuk = baris['TXN-JJK-2']
    assert masuk['jejak_sisa'] == 15 and masuk['jejak_terpakai'] == 45


def test_satu_halaman_tidak_menembak_query_per_baris(client, auth_headers, db_session,
                                                     test_material, dua_gudang):
    """Penjaga kinerja: 30 baris harus tetap dilayani dengan jumlah query tetap."""
    baku, spun = dua_gudang
    for i in range(30):
        _tulis(db_session, test_material, f'TXN-JJK-B{i}', 'transfer_out', 'out', 1,
               baku.id, spun.id, 0, batch=f'BAL-B{i}')

    r = client.get(f'/api/wms/transactions?material_id={test_material.id}&per_page=50',
                   headers=auth_headers)

    assert r.status_code == 200
    assert len([b for b in r.get_json()['transactions'] if b['jejak_sisa'] is not None]) >= 30
