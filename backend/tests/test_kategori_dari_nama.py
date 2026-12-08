"""Kategori barang mengikuti namanya.

Aturan Finance (Giwa, 2026-12-08):
  "Semua chemical dan parfum masuk ke akun perkiraan persediaan bahan baku.
   Akan tetapi untuk kategori nya chemical dan parfum masuk ke kategori bahan
   kimia. Lalu untuk nama barang diawali Ingredient Masuk ke kategori Bahan
   Premix."

Dua hal berbeda yang gampang tertukar: AKUN PERKIRAAN tetap Persediaan Bahan
Baku, yang pindah hanya KATEGORI-nya.
"""
import pytest

from models import db
from utils.helpers import kategori_dari_nama


@pytest.mark.parametrize('nama,harapan', [
    ('CHEMICAL ETHANOL/ETHYL ALCOHOL', 'BAHAN KIMIA'),
    ('Chemical Glycerin', 'BAHAN KIMIA'),
    ('PARFUM BABY LOVE', 'BAHAN KIMIA'),
    ('PARFUM PARFUM AQUA S19', 'BAHAN KIMIA'),
    ('Perfume Rose', 'BAHAN KIMIA'),
    ('INGREDIENTS WETKINS BABY BLUE', 'BAHAN PREMIX'),
    ('Ingredient Octenic', 'BAHAN PREMIX'),
])
def test_nama_menentukan_kategorinya(nama, harapan):
    assert kategori_dari_nama(nama) == harapan


@pytest.mark.parametrize('nama', [
    'VISCOSE RAYON Staple Fibre 1.5D X 38 mm',
    'POLYESTER 1.5DX38MM',
    'PACKAGING OCTENIC BWG 4S',
    '',
    None,
])
def test_nama_lain_tidak_dipaksa_berkategori(nama):
    assert kategori_dari_nama(nama) is None
    assert kategori_dari_nama(nama, bawaan='BAHAN BAKU') == 'BAHAN BAKU'


def test_yang_diketik_orang_menang(client, auth_headers, db_session):
    """Aturan ini nilai BAWAAN, bukan pemaksaan - kalau pengisinya menyebut
    kategori lain, itu yang dipakai."""
    from models.product import Material

    r = client.post('/api/materials', headers=auth_headers, json={
        'code': 'CHM-UJI-1', 'name': 'CHEMICAL UJI SATU', 'material_type': 'chemical_materials',
        'category': 'KATEGORI KHUSUS', 'primary_uom': 'KG'})
    assert r.status_code in (200, 201), r.get_json()
    assert Material.query.filter_by(code='CHM-UJI-1').first().category == 'KATEGORI KHUSUS'


def test_kategori_kosong_diisikan_dari_namanya(client, auth_headers, db_session):
    from models.product import Material

    r = client.post('/api/materials', headers=auth_headers, json={
        'code': 'CHM-UJI-2', 'name': 'CHEMICAL UJI DUA', 'material_type': 'chemical_materials',
        'primary_uom': 'KG'})
    assert r.status_code in (200, 201), r.get_json()
    assert Material.query.filter_by(code='CHM-UJI-2').first().category == 'BAHAN KIMIA'

    r = client.post('/api/materials', headers=auth_headers, json={
        'code': 'ING-UJI-1', 'name': 'INGREDIENTS UJI', 'material_type': 'raw_materials',
        'primary_uom': 'KG'})
    assert r.status_code in (200, 201), r.get_json()
    assert Material.query.filter_by(code='ING-UJI-1').first().category == 'BAHAN PREMIX'


def test_barang_tanpa_aturan_tetap_wajib_berkategori(client, auth_headers, db_session):
    """Jangan sampai aturan ini diam-diam melonggarkan kolom wajib."""
    r = client.post('/api/materials', headers=auth_headers, json={
        'code': 'RM-UJI-9', 'name': 'VISCOSE RAYON UJI', 'material_type': 'raw_materials',
        'primary_uom': 'KG'})
    assert r.status_code == 400
    assert 'category' in r.get_json()['error'].lower()
