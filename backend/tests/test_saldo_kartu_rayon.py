"""Kolom Saldo Berjalan harus terbaca sama dengan kartu stok tulis tangan.

Kasus nyata rayon (dilaporkan 2026-12-01, gudang: "2308 itu dari mana?").
Kartu Bu Lisa: saldo awal 2.628,7 kg, enam kali keluar ke Gudang Spunlace
(2+18+20+100+60+60 = 260), saldo akhir 2.368,7.

Di sistem tiap pemindahan tercatat dua kaki (keluar dari gudang baku, masuk ke
Gudang Spunlace) dan pemakaian trialnya dicatat terpisah dari Gudang Spunlace.
Selama kedua kaki dihitung sebagai keluar betulan dan masuk betulan, kolomnya
menampilkan saldo DI TENGAH pemindahan - 21/11 terbaca 2.308,7, yaitu angka
sesudah dua pemakaian trial tapi sebelum dua kaki masuknya dihitung. Angka itu
tidak pernah ada di gudang mana pun.

Pemindahan antar gudang sendiri tidak mengubah jumlah barang yang dimiliki,
jadi nilainya nol di kolom ini.
"""
from datetime import datetime

import pytest

# (tanggal, kg) - persis kartu gudang + rekap trial Rasya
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
    """Tulis ulang riwayat rayon apa adanya, termasuk urutannya: pada satu
    tanggal, kaki masuk hasil perbaikan ber-id lebih besar daripada baris
    pemakaian - itulah yang memunculkan 2.308,7."""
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
    return n[0]


def _baris(client, headers, test_material):
    r = client.get(f'/api/wms/transactions?material_id={test_material.id}&per_page=100&sort_dir=asc',
                   headers=headers)
    assert r.status_code == 200, r.get_json()
    return r.get_json()['transactions']


def test_saldo_akhir_sama_dengan_kartu(client, auth_headers, test_material, ledger_rayon):
    baris = _baris(client, auth_headers, test_material)

    assert baris[-1]['running_balance'] == pytest.approx(SALDO_AKHIR_KARTU)


def test_angka_yang_tidak_pernah_ada_tidak_muncul(client, auth_headers, test_material, ledger_rayon):
    """2.308,7 dan 2.248,7 adalah saldo di tengah pemindahan - tidak boleh terbit."""
    baris = _baris(client, auth_headers, test_material)

    saldo = [b['running_balance'] for b in baris]
    assert 2308.7 not in saldo, saldo
    assert 2248.7 not in saldo, saldo


def test_kolomnya_turun_persis_seperti_kartu_tulis_tangan(client, auth_headers, test_material,
                                                          ledger_rayon):
    """Kartu Bu Lisa: 2.626,7 - 2.608,7 - 2.588,7 - 2.488,7 - 2.428,7 - 2.368,7."""
    baris = _baris(client, auth_headers, test_material)

    diharapkan = []
    saldo = SALDO_AWAL
    for _, qty in KARTU:
        saldo -= qty
        diharapkan.append(round(saldo, 1))

    turun = [round(b['running_balance'], 1) for b in baris
             if b['transaction_type'] == 'stock_out']
    assert turun == diharapkan, turun


def test_pemindahan_tidak_menggeser_saldo(client, auth_headers, test_material, ledger_rayon):
    """Barang yang cuma pindah rak: saldonya sama dengan baris sebelumnya."""
    baris = _baris(client, auth_headers, test_material)

    for sebelum, sekarang in zip(baris, baris[1:]):
        if sekarang['transaction_type'] in ('transfer_out', 'transfer_in', 'transfer'):
            assert sekarang['running_balance'] == pytest.approx(sebelum['running_balance']), \
                f"{sekarang['transaction_number']} menggeser saldo"


def test_pemakaian_tetap_memotong_saldo(client, auth_headers, test_material, ledger_rayon):
    """Penjaga arah sebaliknya: jangan sampai semua mutasi ikut dinolkan."""
    baris = _baris(client, auth_headers, test_material)

    pakai = [b for b in baris if b['transaction_type'] == 'stock_out']
    assert len(pakai) == len(KARTU)
    assert pakai[0]['running_balance'] == pytest.approx(SALDO_AWAL - KARTU[0][1])
