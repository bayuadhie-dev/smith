"""Kolom Saldo Berjalan harus terbaca seperti kartu stok tulis tangan gudang.

Kartu gudang itu PER GUDANG. Kartu bahan baku rayon: saldo awal 2.628,7 kg,
enam kali keluar ke Gudang Spunlace (2+18+20+100+60+60), saldo akhir 2.368,7.
Pemakaian trialnya tidak ada di kartu itu - itu kartu Gudang Spunlace.

Dua percobaan sebelumnya salah karena memaksakan satu saldo untuk semua gudang:
 - dihitung penuh: pemindahan terbaca sebagai barang hilang, dan baris di antara
   kedua kakinya memunculkan saldo di tengah pemindahan (2.308,7, 2026-12-01);
 - dinolkan: dua pengambilan berturut-turut jadi bersaldo sama, terbaca seolah
   dirapel jadi satu ("yang lihat stoknya bingung", gudang 2026-12-01).

Yang dijaga di sini: tiap baris menggeser saldo gudangnya sendiri, persis
sebesar qty barisnya.
"""
from datetime import datetime

import pytest

# (tanggal, kg) - kartu gudang rayon + rekap trial Rasya
KARTU = [('2026-11-13', 2), ('2026-11-18', 18), ('2026-11-19', 20),
         ('2026-11-20', 100), ('2026-11-21', 60), ('2026-11-21', 60)]
SALDO_AWAL = 2628.7
SALDO_AKHIR_KARTU = 2368.7


@pytest.fixture
def dua_gudang(db_session):
    from models.warehouse import WarehouseLocation, WarehouseZone

    hasil = []
    for kode, nama in (('Z-BAKU-K', 'Gudang Bahan Baku Uji'), ('Z-SPUN-K', 'Gudang Spunlace Uji')):
        z = WarehouseZone(code=kode, name=nama, material_type='raw_materials')
        db_session.add(z)
        db_session.commit()
        lok = WarehouseLocation(zone_id=z.id, location_code=f'{kode}-01', rack='R1', level='L1',
                                position='P1', capacity=100000, capacity_uom='kg', is_active=True)
        db_session.add(lok)
        db_session.commit()
        hasil.append(lok)
    return hasil


@pytest.fixture
def ledger_rayon(db_session, test_material, dua_gudang):
    """Riwayat rayon apa adanya, termasuk urutan yang dulu memunculkan 2.308,7:
    pada satu tanggal, kaki masuk ber-id lebih besar daripada baris pemakaian."""
    from models.wms_advanced import InventoryTransaction

    baku, spunlace = dua_gudang
    n = [0]

    def tulis(tanggal, jenis, arah, qty, dari=None, ke=None):
        n[0] += 1
        t = InventoryTransaction(
            transaction_number=f'TXN-KARTU-{n[0]:03d}', transaction_type=jenis,
            transaction_date=datetime.fromisoformat(tanggal), material_id=test_material.id,
            quantity=qty, direction=arah, from_location_id=dari, to_location_id=ke,
            batch_number='04 035171')
        db_session.add(t)
        db_session.commit()
        return t

    tulis('2026-11-07', 'stock_in', 'in', SALDO_AWAL, ke=baku.id)
    per_tanggal = {}
    for tgl, qty in KARTU:
        per_tanggal.setdefault(tgl, []).append(qty)
    for tgl in sorted(per_tanggal):
        for qty in per_tanggal[tgl]:
            tulis(tgl, 'transfer_out', 'out', qty, dari=baku.id, ke=spunlace.id)
        for qty in per_tanggal[tgl]:
            tulis(tgl, 'stock_out', 'out', qty, dari=spunlace.id)      # pemakaian trial
        for qty in per_tanggal[tgl]:
            tulis(tgl, 'transfer_in', 'in', qty, dari=baku.id, ke=spunlace.id)
    return baku, spunlace


def _baris(client, headers, test_material, **params):
    ekor = ''.join(f'&{k}={v}' for k, v in params.items())
    r = client.get(f'/api/wms/transactions?material_id={test_material.id}&per_page=100'
                   f'&sort_dir=asc{ekor}', headers=headers)
    assert r.status_code == 200, r.get_json()
    return r.get_json()['transactions']


def test_kartu_gudang_baku_sama_persis_dengan_tulisan_tangan(client, auth_headers, test_material,
                                                             ledger_rayon):
    """2.626,7 - 2.608,7 - 2.588,7 - 2.488,7 - 2.428,7 - 2.368,7."""
    baris = _baris(client, auth_headers, test_material)

    diharapkan, saldo = [], SALDO_AWAL
    for _, qty in KARTU:
        saldo -= qty
        diharapkan.append(round(saldo, 1))

    keluar_baku = [round(b['running_balance'], 1) for b in baris
                   if b['transaction_type'] == 'transfer_out']
    assert keluar_baku == diharapkan
    assert keluar_baku[-1] == SALDO_AKHIR_KARTU


def test_tiap_baris_bergerak_sebesar_qty_nya_sendiri(client, auth_headers, test_material,
                                                     ledger_rayon):
    """Keluhan gudang: dua pengambilan berturut-turut tidak boleh bersaldo sama,
    seolah dirapel jadi satu."""
    baris = _baris(client, auth_headers, test_material)

    terakhir = {}
    for b in baris:
        gudang = b['running_balance_location']
        langkah = b['quantity'] if b['direction'] == 'in' else -b['quantity']
        sebelumnya = terakhir.get(gudang, 0.0)
        assert b['running_balance'] == pytest.approx(sebelumnya + langkah), \
            f"{b['transaction_number']} di {gudang}: {sebelumnya} -> {b['running_balance']}"
        terakhir[gudang] = b['running_balance']


def test_angka_yang_tidak_pernah_ada_tidak_muncul(client, auth_headers, test_material, ledger_rayon):
    """2.308,7 dan 2.248,7 dulu terbit karena saldo dihitung lintas gudang."""
    baris = _baris(client, auth_headers, test_material)

    saldo = [b['running_balance'] for b in baris]
    assert 2308.7 not in saldo and 2248.7 not in saldo, saldo


def test_kartu_gudang_spunlace_habis_lagi_tiap_kali_dipakai(client, auth_headers, test_material,
                                                            ledger_rayon):
    """Bahan yang dipindah ke Gudang Spunlace habis dipakai trial, jadi kartunya
    kembali nol - bukan menumpuk."""
    baris = _baris(client, auth_headers, test_material)

    spunlace = [b for b in baris if b['running_balance_location'] == 'Gudang Spunlace Uji']
    assert spunlace, 'kartu gudang spunlace kosong'
    assert spunlace[-1]['running_balance'] == pytest.approx(0)


def test_saldo_menyebut_gudangnya(client, auth_headers, test_material, ledger_rayon):
    """Tanpa nama gudangnya, saldo per gudang tidak terbaca milik siapa."""
    baris = _baris(client, auth_headers, test_material)

    gudang = {b['running_balance_location'] for b in baris}
    assert gudang == {'Gudang Bahan Baku Uji', 'Gudang Spunlace Uji'}


def test_dua_pengambilan_berurutan_pada_hari_sama(client, auth_headers, db_session, test_material,
                                                  dua_gudang):
    """Kasus polyester yang dikeluhkan: 3.066,7 lalu ambil 8 kg dan 50 kg di hari
    yang sama - harus 3.058,7 lalu 3.008,7, bukan dua-duanya 3.066,7."""
    from models.wms_advanced import InventoryTransaction

    baku, spunlace = dua_gudang
    urut = [('stock_in', 'in', 3066.7, None, baku.id),
            ('transfer_out', 'out', 8, baku.id, spunlace.id),
            ('transfer_out', 'out', 50, baku.id, spunlace.id)]
    for i, (jenis, arah, qty, dari, ke) in enumerate(urut, 1):
        db_session.add(InventoryTransaction(
            transaction_number=f'TXN-POLY-{i:03d}', transaction_type=jenis,
            transaction_date=datetime(2026, 11, 13), material_id=test_material.id,
            quantity=qty, direction=arah, from_location_id=dari, to_location_id=ke))
        db_session.commit()

    baris = _baris(client, auth_headers, test_material)

    assert [round(b['running_balance'], 1) for b in baris] == [3066.7, 3058.7, 3008.7]
