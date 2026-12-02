"""Penanda mesin boleh huruf, bukan hanya angka.

Penanda ini dipakai menyusun nomor batch. Dulu kolomnya Integer, dan 13 dari 24
mesin dibiarkan kosong karena namanya memang tidak punya angka tunggal:
"Folding 200 (1)" itu jenis 200 unit ke-1, "Mesin Spunlace" tidak berangka sama
sekali. Mesin tanpa penanda batchnya tidak pernah bisa ditempatkan - termasuk
mesin spunlace yang justru sedang dipakai (2026-12-02).
"""
import pytest

from models import db


@pytest.fixture
def mesin(db_session):
    from models.production import Machine

    m = Machine(code='SPUNLACE-UJI', name='Mesin Spunlace Uji', machine_type='spunlace',
                status='active')
    db_session.add(m)
    db_session.commit()
    return m


def _set(client, headers, machine_id, nilai):
    return client.patch(f'/api/batch-scheduling/machines/{machine_id}/machine-number',
                        json={'machine_number': nilai}, headers=headers)


def test_penanda_huruf_diterima(client, auth_headers, mesin, db_session):
    r = _set(client, auth_headers, mesin.id, 'SPL')

    assert r.status_code == 200, r.get_json()
    db_session.refresh(mesin)
    assert mesin.machine_number == 'SPL'


def test_penanda_dirapikan_jadi_huruf_besar(client, auth_headers, mesin, db_session):
    r = _set(client, auth_headers, mesin.id, '  f200-1 ')

    assert r.status_code == 200
    db_session.refresh(mesin)
    assert mesin.machine_number == 'F200-1'


def test_angka_lama_tetap_jalan(client, auth_headers, mesin, db_session):
    r = _set(client, auth_headers, mesin.id, 7)

    assert r.status_code == 200
    db_session.refresh(mesin)
    assert mesin.machine_number == '7'


def test_spasi_ditolak(client, auth_headers, mesin):
    """Nomor batch memakai spasi sebagai pemisah bagian tanggalnya."""
    r = _set(client, auth_headers, mesin.id, 'F 200')

    assert r.status_code == 400
    assert 'spasi' in r.get_json()['error'].lower()


def test_penanda_kembar_ditolak(client, auth_headers, mesin, db_session):
    from models.production import Machine

    lain = Machine(code='SLIT-UJI', name='Slitting Uji', machine_type='slitting', status='active',
                   machine_number='SPL')
    db_session.add(lain)
    db_session.commit()

    r = _set(client, auth_headers, mesin.id, 'SPL')

    assert r.status_code == 409
    assert 'Slitting Uji' in r.get_json()['error']


def test_dikosongkan_lagi_boleh(client, auth_headers, mesin, db_session):
    _set(client, auth_headers, mesin.id, 'SPL')
    r = _set(client, auth_headers, mesin.id, '')

    assert r.status_code == 200
    db_session.refresh(mesin)
    assert mesin.machine_number is None


def test_nomor_batch_memakai_penanda_huruf(db_session):
    """Yang dituju dari semua ini: batch untuk mesin spunlace akhirnya punya
    nomor, bukan ditandai tidak bisa ditempatkan."""
    from datetime import date
    from utils.batch_scheduling_algorithm import _batch_number

    assert _batch_number('SPL', 1, 2, date(2026, 12, 2)) == 'SPL12 2L 26'
    assert _batch_number('7', 1, 1, date(2026, 12, 2)) == '711 2L 26'
