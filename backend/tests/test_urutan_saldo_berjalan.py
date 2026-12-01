"""Urutan baris di layar Transaksi Stok harus sama dengan urutan hitungan saldo.

Dilaporkan 2026-12-01: gudang membaca saldo akhir rayon 2.308,7 di baris teratas
padahal saldo sebenarnya 2.368,7 - "yg bawah-bawah udh betul, tp yg atas salah".

Sebabnya daftar hanya diurutkan `transaction_date`, tanpa pemecah seri. Mutasi
kartu stok, opname, dan pemindahan dicatat bertanggal tengah malam, jadi
belasan baris punya transaction_date yang persis sama dan urutan tampilnya
diserahkan ke database. Sementara kolom Saldo Berjalan dihitung
get_running_balances() dengan urutan (transaction_date, id). Dua urutan berbeda
membuat saldo terlihat melompat dan baris teratas bukan baris terakhir.
"""
from datetime import datetime

import pytest


@pytest.fixture
def lokasi(db_session):
    from models.warehouse import WarehouseLocation, WarehouseZone

    z = WarehouseZone(code='Z-URUT', name='Zona Uji Urutan', material_type='raw_materials')
    db_session.add(z)
    db_session.commit()
    lok = WarehouseLocation(zone_id=z.id, location_code='LOC-URUT', rack='R1', level='L1',
                            position='P1', capacity=100000, capacity_uom='kg', is_active=True)
    db_session.add(lok)
    db_session.commit()
    return lok


@pytest.fixture
def mutasi_sehari(db_session, test_material, lokasi):
    """Tujuh mutasi yang SEMUANYA bertanggal sama - persis seperti mutasi kartu
    stok manual: masuk 2.628,7 lalu pindah gudang (keluar+masuk) dan dipakai."""
    from models.wms_advanced import InventoryTransaction

    tanggal = datetime(2026, 11, 22)
    # Jenisnya sengaja penerimaan dan pemakaian betulan, bukan pemindahan:
    # pemindahan antar gudang bernilai nol di kolom saldo (lihat
    # get_running_balances), jadi tidak bisa dipakai menguji urutan.
    urut = [('in', 2628.7, 'stock_in'), ('out', 100, 'stock_out'), ('in', 100, 'stock_in'),
            ('out', 60, 'stock_out'), ('in', 60, 'stock_in'), ('out', 60, 'stock_out'),
            ('out', 100, 'stock_out')]
    dibuat = []
    for i, (arah, qty, jenis) in enumerate(urut, 1):
        t = InventoryTransaction(
            transaction_number=f'TXN-URUT-{i:03d}', transaction_type=jenis,
            transaction_date=tanggal, material_id=test_material.id, quantity=qty, direction=arah,
            to_location_id=lokasi.id if arah == 'in' else None,
            from_location_id=lokasi.id if arah == 'out' else None,
        )
        db_session.add(t)
        db_session.commit()
        dibuat.append(t)
    return dibuat


def _ambil(client, headers, test_material):
    r = client.get(f'/api/wms/transactions?material_id={test_material.id}&per_page=50', headers=headers)
    assert r.status_code == 200, r.get_json()
    return r.get_json()['transactions']


def test_baris_teratas_memuat_saldo_terakhir(client, auth_headers, test_material, mutasi_sehari):
    baris = _ambil(client, auth_headers, test_material)

    assert len(baris) == 7
    # 2628,7 - 100 + 100 - 60 + 60 - 60 - 100 = 2468,7
    assert baris[0]['running_balance'] == pytest.approx(2468.7)
    assert baris[0]['transaction_number'] == 'TXN-URUT-007'


def test_urutan_tampil_sama_dengan_urutan_saldo(client, auth_headers, test_material, mutasi_sehari):
    """Dibaca dari bawah ke atas, tiap baris harus bergerak persis sebesar
    qty-nya sendiri. Kalau urutannya beda, saldonya terlihat melompat."""
    baris = _ambil(client, auth_headers, test_material)

    dari_bawah = list(reversed(baris))
    sebelumnya = 0.0
    for b in dari_bawah:
        langkah = b['quantity'] if b['direction'] == 'in' else -b['quantity']
        assert b['running_balance'] == pytest.approx(sebelumnya + langkah), \
            f"{b['transaction_number']} melompat: {sebelumnya} -> {b['running_balance']}"
        sebelumnya = b['running_balance']


def test_urutan_naik_juga_konsisten(client, auth_headers, test_material, mutasi_sehari):
    r = client.get(f'/api/wms/transactions?material_id={test_material.id}&per_page=50'
                   f'&sort_dir=asc', headers=auth_headers)

    assert r.status_code == 200
    baris = r.get_json()['transactions']
    assert [b['transaction_number'] for b in baris] == [f'TXN-URUT-{i:03d}' for i in range(1, 8)]
    assert baris[-1]['running_balance'] == pytest.approx(2468.7)


def test_halaman_kedua_menyambung_halaman_pertama(client, auth_headers, test_material, mutasi_sehari):
    """Tanpa pemecah seri, baris yang sama tanggal bisa muncul dua kali di
    halaman berbeda - atau hilang sama sekali."""
    nomor = []
    for halaman in (1, 2):
        r = client.get(f'/api/wms/transactions?material_id={test_material.id}'
                       f'&per_page=4&page={halaman}', headers=auth_headers)
        assert r.status_code == 200
        nomor += [b['transaction_number'] for b in r.get_json()['transactions']]

    assert len(set(nomor)) == 7, nomor
