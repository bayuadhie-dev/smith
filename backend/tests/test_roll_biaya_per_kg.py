"""Kain hasil roll tidak boleh masuk stok bernilai nol.

Masukan Giwa (GMS) 2026-12-07 di laporan Nilai Persediaan: "yg di warna kuning
dari ERP gaada nilainya saya udah munculkan nilainya" - empat baris KAIN
SPUNLACE masuk 408,9 kg dengan Masuk Nilai 0, dan Finance menghitung nilainya
sendiri di Excel.

Sebabnya: `_harga_satuan()` hanya mengenal dua sumber - hitungan BOM SPK dan
harga pokok master produk. Sembilan roll trial di produksi semuanya
`is_trial=True`, `work_order_id=NULL`, dan produk kainnya `cost=0`, jadi
ketiganya kosong dan stoknya masuk tanpa nilai sama sekali.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def kain(db_session):
    from models.product import Product

    p = Product(code='KAIN-UJI', name='KAIN SPUNLACE UJI', material_type='wip',
                primary_uom='KG', is_active=True, cost=0)
    db_session.add(p)
    db_session.commit()
    return p


def _roll(db_session, kain, pembuat, **kw):
    from models.production_roll import ProductionRoll

    uid = pembuat.id if hasattr(pembuat, 'id') else pembuat
    isi = dict(roll_number=db_session.query(ProductionRoll).count() + 1, cycle=1,
               roll_type='main', product_id=kain.id, is_trial=True, produced_at=date.today(),
               gross_weight_kg=50, net_weight_kg=48, grade='A', created_by=uid)
    isi.update(kw)
    r = ProductionRoll(**isi)
    db_session.add(r)
    db_session.commit()
    return r


def test_tanpa_spk_dan_tanpa_harga_master_hasilnya_none(db_session, kain, test_user):
    """Keadaan sembilan roll trial di produksi - inilah yang membuat nilainya 0."""
    from routes.production_roll import _harga_satuan

    assert _harga_satuan(_roll(db_session, kain, test_user)) is None


def test_biaya_yang_diisi_di_roll_dipakai(db_session, kain, test_user):
    from routes.production_roll import _harga_satuan

    r = _roll(db_session, kain, test_user, unit_cost=26813.40)
    assert _harga_satuan(r) == 26813.40


def test_biaya_roll_menang_atas_harga_master(db_session, kain, test_user):
    """Harga master sering tertinggal; yang diisi orang untuk roll itu lebih
    dekat ke kenyataan."""
    from routes.production_roll import _harga_satuan

    kain.cost = 1000
    db.session.commit()

    assert _harga_satuan(_roll(db_session, kain, test_user)) == 1000.0
    assert _harga_satuan(_roll(db_session, kain, test_user, unit_cost=26813.40)) == 26813.40


def test_biaya_nol_atau_kosong_dianggap_tidak_diisi(db_session, kain, test_user):
    """0 bukan "gratis" - itu kolom yang belum diisi. Kalau 0 dipakai apa
    adanya, nilainya tetap nol dan keluhannya tidak terjawab."""
    from routes.production_roll import _biaya_per_kg, _harga_satuan

    assert _biaya_per_kg({'unit_cost': 0}) is None
    assert _biaya_per_kg({'unit_cost': ''}) is None
    assert _biaya_per_kg({'unit_cost': None}) is None
    assert _biaya_per_kg({'unit_cost': '26813.4'}) == 26813.4
    assert _harga_satuan(_roll(db_session, kain, test_user, unit_cost=0)) is None


def test_biaya_negatif_ditolak(db_session, test_user):
    from routes.production_roll import RollError, _biaya_per_kg

    with pytest.raises(RollError):
        _biaya_per_kg({'unit_cost': -5})
    with pytest.raises(RollError):
        _biaya_per_kg({'unit_cost': 'abc'})


def test_nilai_stok_ikut_biaya_rollnya(db_session, kain, test_user):
    """Stok masuk harus membawa nilai, bukan cuma kuantitas."""
    from models.warehouse import WarehouseLocation, WarehouseZone
    from models.wms_advanced import InventoryTransaction
    from routes.production_roll import _masukkan_stok

    zona = WarehouseZone(code='WH-KAIN', name='Gudang Kain Uji', material_type='wip',
                         zone_type='storage')
    db_session.add(zona)
    db_session.commit()
    db_session.add(WarehouseLocation(zone_id=zona.id, location_code='WH-KAIN-01', rack='1',
                                     level='1', position='1', capacity=10000,
                                     capacity_uom='KG', is_active=True))
    db.session.commit()

    r = _roll(db_session, kain, test_user, unit_cost=26813.40, net_weight_kg=48)
    assert _masukkan_stok(r, test_user.id) is True
    db.session.commit()

    t = InventoryTransaction.query.filter_by(reference_type='production_roll',
                                             reference_id=r.id).first()
    assert t is not None, 'mutasi stoknya tidak tercatat'
    assert float(t.unit_cost) == 26813.40
    assert float(t.total_cost) == round(26813.40 * 48, 2)


def test_roll_to_dict_membawa_biayanya(db_session, kain, test_user):
    r = _roll(db_session, kain, test_user, unit_cost=1234.5)
    assert r.to_dict()['unit_cost'] == 1234.5
    assert _roll(db_session, kain, test_user).to_dict()['unit_cost'] is None
