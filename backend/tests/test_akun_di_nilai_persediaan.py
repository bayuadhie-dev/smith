"""Laporan Nilai Persediaan memuat kode + nama akun perkiraannya.

Diminta Finance 2026-12-08: "minta tambahin kode dan nama akun perkiraannya ya.
Contoh: 100501 - Persediaan Bahan Baku".

Yang penting: akunnya diambil dari resolve_account() yang SAMA dengan yang
dipakai jurnal - bukan ditebak dari jenis barangnya. Kalau dua tempat itu
memakai aturan berbeda, laporan ini akan bercerita lain dari buku besarnya.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def akun(db_session):
    from models.finance import Account, GlobalAccountDefault

    dibuat = {}
    for kode, nama in (('100501-N', 'Persediaan Bahan Baku'),
                       ('100503-N', 'Persediaan Bahan Pembantu')):
        a = Account.query.filter_by(account_code=kode).first()
        if not a:
            a = Account(account_code=kode, account_name=nama, account_type='asset',
                        normal_balance='debit')
            db_session.add(a)
        dibuat[kode] = a
    db_session.commit()
    g = GlobalAccountDefault.query.filter_by(transaction_key='akun_persediaan_id').first()
    if g:
        g.account_id = dibuat['100501-N'].id
    else:
        db_session.add(GlobalAccountDefault(transaction_key='akun_persediaan_id',
                                            account_id=dibuat['100501-N'].id))
    db_session.commit()
    return dibuat


def test_barang_membawa_kode_dan_nama_akunnya(db_session, akun):
    from models.product import Material
    from routes.finance_reports import _inv_items

    rayon = Material(code='RM-AKN', name='Rayon Akun', material_type='raw_materials',
                     category='BAHAN KIMIA', primary_uom='KG', is_active=True)
    plastik = Material(code='PK-AKN', name='Plastik Akun', material_type='packaging_materials',
                       category='BAHAN PEMBANTU', primary_uom='PCS', is_active=True,
                       akun_persediaan_id=akun['100503-N'].id)
    db_session.add_all([rayon, plastik])
    db_session.commit()

    hasil = _inv_items([(None, rayon.id), (None, plastik.id)])

    r = hasil[(None, rayon.id)]
    p = hasil[(None, plastik.id)]
    assert r['account_code'] == '100501-N'
    assert r['account_name'] == 'Persediaan Bahan Baku'
    assert r['account_label'] == '100501-N - Persediaan Bahan Baku'
    # Barang yang akunnya ditetapkan sendiri TIDAK ikut akun bawaan.
    assert p['account_code'] == '100503-N'
    assert p['account_label'] == '100503-N - Persediaan Bahan Pembantu'


def test_akunnya_sama_dengan_yang_dipakai_jurnal(db_session, akun):
    """Inti perbaikan minggu ini: laporan dan jurnal tidak boleh beda aturan."""
    from models.product import Material
    from routes.finance_reports import _inv_items
    from utils.finance_helpers import resolve_account

    bahan = Material(code='CH-AKN', name='Chemical Akun', material_type='chemical_materials',
                     category='BAHAN KIMIA', primary_uom='LTR', is_active=True,
                     akun_persediaan_id=akun['100503-N'].id)
    db_session.add(bahan)
    db_session.commit()

    dari_laporan = _inv_items([(None, bahan.id)])[(None, bahan.id)]['account_id']
    dari_jurnal = resolve_account('akun_persediaan_id', material_id=bahan.id)
    assert dari_laporan == dari_jurnal


def test_barang_tanpa_akun_dilaporkan_kosong_bukan_ditebak(db_session):
    """Kalau tidak ada akun yang bisa diselesaikan, katakan kosong - jangan
    mengarang satu akun supaya kolomnya terisi."""
    from models.finance import GlobalAccountDefault
    from models.product import Material
    from routes.finance_reports import _inv_items

    GlobalAccountDefault.query.filter_by(transaction_key='akun_persediaan_id').delete()
    db.session.commit()

    bahan = Material(code='RM-AKN2', name='Tanpa Akun', material_type='raw_materials',
                     category='BAHAN BAKU', primary_uom='KG', is_active=True)
    db_session.add(bahan)
    db.session.commit()

    meta = _inv_items([(None, bahan.id)])[(None, bahan.id)]
    assert meta['account_id'] is None
    assert meta['account_code'] is None
    assert meta['account_label'] == ''
