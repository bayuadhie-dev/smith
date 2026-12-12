"""Kolom saldo di layar Pergerakan Stok (/api/warehouse/movements).

Pemilik 2026-12-11 membaca baris penyesuaian sebagai stok yang berkurang:

    TXN-FIX-2010113004  PACKAGING INDOMARET ALCOHOL WIPES 10S  Penyesuaian  239.970

Kolomnya bernama "Kuantitas" dan berisi SELISIH yang ditambahkan, sementara
baris tepat di bawahnya (saldo awal ISOLASI BENING) berisi jumlah penuh. Dua
arti berbeda, satu nama kolom, tanpa saldo apa pun di sampingnya - dan tanpa
tanda + / - yang membedakan masuk dari keluar.

Saldonya tidak dibuat baru di sini: get_running_balances() sudah dipakai layar
WMS dan menyusunnya ulang saat dibaca, per gudang. Yang diuji berkas ini
pemakaiannya di layar ini.
"""
from datetime import datetime, timedelta

import pytest


def _lokasi(db_session, kode):
    from models.warehouse import WarehouseLocation, WarehouseZone

    z = WarehouseZone.query.filter_by(code=kode).first()
    if not z:
        z = WarehouseZone(code=kode, name=f'Gudang {kode}', zone_type='storage',
                          material_type='raw_materials', capacity=0,
                          capacity_uom='PCS', is_active=True)
        db_session.add(z)
        db_session.commit()
    lok = WarehouseLocation.query.filter_by(location_code=f'{kode}-01').first()
    if not lok:
        lok = WarehouseLocation(zone_id=z.id, location_code=f'{kode}-01', rack='1',
                                level='1', position='1', capacity=0,
                                capacity_uom='PCS', is_active=True)
        db_session.add(lok)
        db_session.commit()
    return lok


def _bahan(db_session, kode, nama):
    from models.product import Material

    m = Material(code=kode, name=nama, material_type='raw_materials',
                 category='packaging', primary_uom='PCS', is_active=True)
    db_session.add(m)
    db_session.commit()
    return m


def _txn(db_session, bahan, arah, qty, lok, jam, nomor, jenis='adjustment'):
    from models.wms_advanced import InventoryTransaction

    t = InventoryTransaction(
        transaction_number=nomor, transaction_type=jenis,
        transaction_date=jam, material_id=bahan.id, quantity=qty,
        uom='PCS', direction=arah, status='completed',
        to_location_id=lok.id if arah == 'in' else None,
        from_location_id=None if arah == 'in' else lok.id)
    db_session.add(t)
    db_session.commit()
    return t


def _baris(client, auth_headers, nomor):
    r = client.get('/api/warehouse/movements?per_page=1000', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    cocok = [m for m in r.get_json()['movements'] if m['movement_number'] == nomor]
    assert cocok, f'{nomor} tidak ada di daftar'
    return cocok[0]


# ── Saldo ───────────────────────────────────────────────────────────────────

def test_saldo_menyusul_tiap_baris_bukan_cuma_selisihnya(client, auth_headers, db_session):
    """Kasus persis dari tangkapan layarnya.

    Stok 30 (angka ROLL yang salah masuk kolom PCS), ditambah 239.970, jadi
    240.000. Tanpa kolom saldo, yang terbaca cuma 239.970 - dan itu terlihat
    seperti stoknya sendiri.
    """
    bahan = _bahan(db_session, 'SLD-IDM', 'PACKAGING INDOMARET AW 10S')
    lok = _lokasi(db_session, 'SLD-WH')
    jam = datetime(2026, 12, 1, 8, 0)
    _txn(db_session, bahan, 'in', 30, lok, jam, 'TXN-SLD-001', 'opening_balance')
    _txn(db_session, bahan, 'in', 239970, lok, jam + timedelta(hours=1), 'TXN-SLD-002')

    assert _baris(client, auth_headers, 'TXN-SLD-001')['running_balance'] == pytest.approx(30)
    baris = _baris(client, auth_headers, 'TXN-SLD-002')
    assert baris['running_balance'] == pytest.approx(240000)
    assert baris['quantity'] == pytest.approx(239970)   # selisihnya tetap apa adanya


def test_baris_keluar_mengurangi_saldo(client, auth_headers, db_session):
    bahan = _bahan(db_session, 'SLD-B', 'Barang B')
    lok = _lokasi(db_session, 'SLD-WH2')
    jam = datetime(2026, 12, 2, 8, 0)
    _txn(db_session, bahan, 'in', 1000, lok, jam, 'TXN-SLD-010', 'opening_balance')
    _txn(db_session, bahan, 'out', 250, lok, jam + timedelta(hours=1), 'TXN-SLD-011', 'material_usage')

    baris = _baris(client, auth_headers, 'TXN-SLD-011')
    assert baris['running_balance'] == pytest.approx(750)
    assert baris['direction'] == 'out'


def test_arah_ikut_dikirim_supaya_masuk_dan_keluar_bisa_dibedakan(client, auth_headers,
                                                                  db_session):
    """Dulu keduanya tampil sebagai angka positif yang sama persis."""
    bahan = _bahan(db_session, 'SLD-C', 'Barang C')
    lok = _lokasi(db_session, 'SLD-WH3')
    jam = datetime(2026, 12, 3, 8, 0)
    _txn(db_session, bahan, 'in', 50, lok, jam, 'TXN-SLD-020')
    _txn(db_session, bahan, 'out', 50, lok, jam + timedelta(hours=1), 'TXN-SLD-021')

    masuk = _baris(client, auth_headers, 'TXN-SLD-020')
    keluar = _baris(client, auth_headers, 'TXN-SLD-021')
    assert masuk['quantity'] == keluar['quantity']       # angkanya memang sama
    assert masuk['direction'] == 'in' and keluar['direction'] == 'out'


def test_saldo_per_gudang_bukan_gabungan(client, auth_headers, db_session):
    """Pemindahan antar gudang bukan barang hilang atau barang baru.

    Kartu stok tulis tangan memang per gudang: satu pemindahan muncul sebagai
    pengurangan di kartu gudang asal dan penambahan di kartu gudang tujuan.
    """
    bahan = _bahan(db_session, 'SLD-D', 'Barang D')
    asal = _lokasi(db_session, 'SLD-ASAL')
    tujuan = _lokasi(db_session, 'SLD-TUJUAN')
    jam = datetime(2026, 12, 4, 8, 0)
    _txn(db_session, bahan, 'in', 500, asal, jam, 'TXN-SLD-030', 'opening_balance')
    _txn(db_session, bahan, 'out', 200, asal, jam + timedelta(hours=1), 'TXN-SLD-031', 'transfer_out')
    _txn(db_session, bahan, 'in', 200, tujuan, jam + timedelta(hours=2), 'TXN-SLD-032', 'transfer_in')

    assert _baris(client, auth_headers, 'TXN-SLD-031')['running_balance'] == pytest.approx(300)
    masuk = _baris(client, auth_headers, 'TXN-SLD-032')
    assert masuk['running_balance'] == pytest.approx(200)
    # Gudangnya disebut - tanpa itu dua saldo berbeda di satu daftar
    # tidak terbaca milik gudang yang mana.
    assert masuk['running_balance_location']


def test_baris_tanpa_gudang_tidak_dikarang_saldonya(client, auth_headers, db_session):
    """Penyesuaian lama tidak terikat gudang mana pun.

    Menampilkan angka apa pun di situ berarti mengarang kartu stok yang tidak
    ada - lebih baik kosong, dan layarnya menampilkan "—".
    """
    from models.wms_advanced import InventoryTransaction

    bahan = _bahan(db_session, 'SLD-E', 'Barang E')
    t = InventoryTransaction(
        transaction_number='TXN-SLD-040', transaction_type='adjustment',
        transaction_date=datetime(2026, 12, 5, 8, 0), material_id=bahan.id,
        quantity=10, uom='PCS', direction='in', status='completed')
    db_session.add(t)
    db_session.commit()

    baris = _baris(client, auth_headers, 'TXN-SLD-040')
    assert baris['running_balance_location'] is None


def test_saldonya_angka_yang_sama_dengan_layar_wms(client, auth_headers, db_session):
    """Dua layar membaca buku besar yang sama - saldonya tidak boleh beda.

    Sebelum ini Pergerakan Stok tidak punya saldo sama sekali, jadi tidak ada
    yang bisa berbeda; begitu ditambahkan, dua hitungan terpisah akan jadi dua
    kebenaran. Karena itu keduanya memakai get_running_balances() yang sama.
    """
    from utils.inventory_helpers import get_running_balances

    bahan = _bahan(db_session, 'SLD-F', 'Barang F')
    lok = _lokasi(db_session, 'SLD-WH6')
    jam = datetime(2026, 12, 6, 8, 0)
    _txn(db_session, bahan, 'in', 120, lok, jam, 'TXN-SLD-050', 'opening_balance')
    t2 = _txn(db_session, bahan, 'out', 45, lok, jam + timedelta(hours=1), 'TXN-SLD-051')

    langsung = get_running_balances([t2.id])[t2.id][0]
    assert _baris(client, auth_headers, 'TXN-SLD-051')['running_balance'] == pytest.approx(langsung)
