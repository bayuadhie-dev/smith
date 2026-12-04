"""Nomor dokumen mengikuti TANGGAL dokumennya, bukan bulan berjalan.

Masukan Giwa (GMS) 2026-12-02 di layar Penerimaan Barang: "ini kan ada inputan
mau backdate, nah nomornya dia kayaknya otomatis ke bulan berjalan. Berarti
harusnya otomatisnya setelah pilih tanggal mas buat semua transaksi."

Dulu generate_number() selalu memakai datetime.now(), jadi penerimaan yang
dibackdate ke bulan lalu tetap bernomor bulan ini - nomornya bertentangan
dengan tanggalnya sendiri, dan urutan dokumen per bulan jadi kacau.
"""
from datetime import date, datetime, timedelta

import pytest

from models import db


def _bulan_lalu():
    hari_ini = date.today()
    return (hari_ini.replace(day=1) - timedelta(days=1))


# ── Inti penomoran ───────────────────────────────────────────────────────────

def test_generate_number_memakai_tanggal_yang_diberikan(db_session):
    from models.purchasing import GoodsReceivedNote
    from utils.helpers import generate_number

    lalu = _bulan_lalu()
    nomor = generate_number('UJI', GoodsReceivedNote, 'grn_number', style='slash',
                            tanggal=datetime(lalu.year, lalu.month, 15))

    assert nomor.startswith(f'UJI-{lalu.strftime("%y")}/{lalu.strftime("%m")}/')


def test_tanpa_tanggal_tetap_memakai_hari_ini(db_session):
    from models.purchasing import GoodsReceivedNote
    from utils.helpers import generate_number

    nomor = generate_number('UJI2', GoodsReceivedNote, 'grn_number', style='slash')
    assert nomor.startswith(f'UJI2-{date.today().strftime("%y/%m")}/')


def test_urutan_terpisah_per_bulan_tidak_saling_memakan(db_session):
    """Dua bulan punya hitungan sendiri - membackdate tidak mengambil nomor
    bulan berjalan, dan sebaliknya."""
    from models.purchasing import GoodsReceivedNote
    from utils.helpers import generate_number

    lalu = _bulan_lalu()
    a = generate_number('UJI3', GoodsReceivedNote, 'grn_number', style='slash',
                        tanggal=datetime(lalu.year, lalu.month, 3))
    b = generate_number('UJI3', GoodsReceivedNote, 'grn_number', style='slash')
    c = generate_number('UJI3', GoodsReceivedNote, 'grn_number', style='slash',
                        tanggal=datetime(lalu.year, lalu.month, 20))

    assert a.endswith('/001') and c.endswith('/002'), 'bulan lalu punya urutan sendiri'
    assert b.endswith('/001'), 'bulan berjalan tidak ikut terpakai'


def test_pratinjau_nomor_juga_ikut_tanggal(db_session):
    from models.purchasing import GoodsReceivedNote
    from utils.helpers import peek_number

    lalu = _bulan_lalu()
    p = peek_number('UJI4', GoodsReceivedNote, 'grn_number', style='slash',
                    tanggal=datetime(lalu.year, lalu.month, 9))
    assert p.startswith(f'UJI4-{lalu.strftime("%y")}/{lalu.strftime("%m")}/')


def test_tanggal_dokumen_membaca_berbagai_bentuk():
    from utils.helpers import tanggal_dokumen

    assert tanggal_dokumen('2026-11-15') == datetime(2026, 11, 15)
    assert tanggal_dokumen('2026-11-15T08:30:00') == datetime(2026, 11, 15)
    assert tanggal_dokumen(date(2026, 11, 15)) == datetime(2026, 11, 15)
    assert tanggal_dokumen(datetime(2026, 11, 15, 8, 30)) == datetime(2026, 11, 15, 8, 30)
    # Yang tidak terbaca jadi None, supaya pemanggil jatuh ke hari ini -
    # bukan ke tanggal tebakan.
    assert tanggal_dokumen('') is None
    assert tanggal_dokumen(None) is None
    assert tanggal_dokumen('bukan tanggal') is None


# ── Lewat layar penerimaan barang ────────────────────────────────────────────

def test_penerimaan_yang_dibackdate_bernomor_bulan_itu(client, auth_headers, db_session,
                                                       test_product):
    """Keluhan aslinya, lewat API yang dipakai layarnya."""
    from models.product import Material
    from models.purchasing import GoodsReceivedNote, Supplier
    from models.warehouse import WarehouseLocation, WarehouseZone

    pemasok = Supplier(code='SUP-NMR', company_name='Pemasok Uji Nomor', is_active=True)
    bahan = Material(code='RM-NMR', name='Bahan Uji Nomor', material_type='raw_materials',
                     category='fiber', primary_uom='KG', is_active=True)
    zona = WarehouseZone(code='Z-NMR', name='Zona Uji Nomor', material_type='raw_materials',
                         zone_type='storage')
    db_session.add_all([pemasok, bahan, zona])
    db_session.commit()
    lokasi = WarehouseLocation(zone_id=zona.id, location_code='Z-NMR-01', rack='1', level='1',
                               position='1', capacity=1000, capacity_uom='KG')
    db_session.add(lokasi)
    db_session.commit()

    lalu = _bulan_lalu()
    tanggal = lalu.replace(day=10).isoformat()
    r = client.post('/api/purchasing/grn', headers=auth_headers, json={
        'supplier_id': pemasok.id,
        'receipt_date': tanggal,
        'items': [{'material_id': bahan.id, 'quantity_received': 100, 'quantity_accepted': 100,
                   'unit_price': 1000, 'uom': 'KG', 'location_id': lokasi.id}],
    })

    assert r.status_code in (200, 201), r.get_json()
    grn = GoodsReceivedNote.query.order_by(GoodsReceivedNote.id.desc()).first()
    assert grn.receipt_date.date() == lalu.replace(day=10)
    assert f'-{lalu.strftime("%y")}/{lalu.strftime("%m")}/' in grn.grn_number, (
        f'nomor {grn.grn_number} tidak mengikuti tanggal {tanggal}')
