"""Unduhan Excel master barang.

Diminta 2026-11-26: "export data master barang ke excel rapi". Ekspor lama
mengikuti template impor Accurate - 36 kolom, judul bahasa template - jadi
dibuat berkas terpisah yang memang untuk dibaca orang.

Yang dijaga: berkasnya benar-benar Excel, isinya produk DAN bahan, dan kolom
harga tidak ikut untuk pengguna yang tidak berhak melihat angka rupiah.
"""
import io

import pytest
from openpyxl import load_workbook

from models import db


@pytest.fixture
def barang(db_session):
    from models.product import Material, Product
    p = Product(code='FG-UJI-01', name='Wet Tissue Uji 80s', material_type='finished_goods',
                primary_uom='PCS', cost=1250, price=2000, is_active=True)
    m = Material(code='RM-UJI-01', name='Spunlace Uji 40gsm', material_type='raw_materials',
                 category='BAHAN BAKU', primary_uom='KG', cost_per_unit=27500, is_active=True)
    db_session.add_all([p, m])
    db_session.commit()
    return p, m


def _buka(respon):
    assert respon.status_code == 200, respon.get_json() if respon.is_json else respon.status_code
    assert 'spreadsheetml' in respon.mimetype
    return load_workbook(io.BytesIO(respon.data))


def test_berisi_produk_dan_bahan_dalam_satu_berkas(client, auth_headers, barang):
    wb = _buka(client.get('/api/master-data/barang-excel', headers=auth_headers))

    assert wb.sheetnames == ['Semua Barang', 'Produk', 'Bahan', 'Info']
    semua = [[c.value for c in r] for r in wb['Semua Barang'].iter_rows()]
    kode = [b[0] for b in semua[1:]]
    assert 'FG-UJI-01' in kode and 'RM-UJI-01' in kode
    # Judul kolom bahasa orang, bukan nama kolom tabel.
    assert semua[0][:4] == ['Kode', 'Nama Barang', 'Golongan', 'Jenis']
    # Baris judul dibekukan dan penyaring menyala - itu yang bikin "rapi".
    assert wb['Semua Barang'].freeze_panes == 'A2'
    assert wb['Semua Barang'].auto_filter.ref


def test_stok_dihitung_dari_seluruh_gudang(client, auth_headers, barang, db_session):
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone
    produk, _ = barang
    z = WarehouseZone(code='WH-EX', name='Gudang Ekspor', zone_type='storage', material_type='all')
    db_session.add(z)
    db_session.commit()
    for kode, jumlah in (('EX-01', 120), ('EX-02', 80)):
        lok = WarehouseLocation(zone_id=z.id, location_code=kode, rack='R', level='L', position='P',
                                capacity=1000, capacity_uom='PCS')
        db_session.add(lok)
        db_session.commit()
        db_session.add(Inventory(product_id=produk.id, location_id=lok.id, quantity_on_hand=jumlah,
                                 quantity_available=jumlah, stock_status='available', is_active=True))
    db_session.commit()

    wb = _buka(client.get('/api/master-data/barang-excel', headers=auth_headers))
    kepala = [c.value for c in wb['Produk'][1]]
    baris = next(r for r in wb['Produk'].iter_rows(min_row=2, values_only=True) if r[0] == 'FG-UJI-01')
    assert baris[kepala.index('Stok Saat Ini')] == 200     # dua lokasi dijumlahkan


def test_harga_tidak_ikut_untuk_yang_tidak_berhak(client, app, db_session, barang):
    """Aturan 26 November 2026: angka rupiah hanya untuk yang berhak. Berkas
    unduhan gampang diteruskan ke mana-mana, jadi penyaringnya ikut ke sini."""
    from models.user import Permission, Role, RolePermission, User, UserRole

    peran = Role(name='Uji Gudang Ekspor', is_active=True)
    db_session.add(peran)
    db_session.commit()
    for nama in ('products.view', 'materials.view', 'warehouse.view'):
        p = Permission.query.filter_by(name=nama).first()
        if not p:
            modul, aksi = nama.split('.')
            p = Permission(name=nama, resource=modul, module=modul, action=aksi, is_active=True)
            db_session.add(p)
            db_session.commit()
        db_session.add(RolePermission(role_id=peran.id, permission_id=p.id))
    u = User(username='ujigudangekspor', email='gudang@uji.local', full_name='Gudang Uji',
             password_hash=app.bcrypt.generate_password_hash('ujicoba123').decode('utf-8'), is_active=True)
    db_session.add(u)
    db_session.commit()
    db_session.add(UserRole(user_id=u.id, role_id=peran.id))
    db_session.commit()

    masuk = client.post('/api/auth/login', json={'username': 'ujigudangekspor', 'password': 'ujicoba123'})
    h = {'Authorization': f"Bearer {masuk.json['access_token']}"}

    wb = _buka(client.get('/api/master-data/barang-excel', headers=h))
    kepala = [c.value for c in wb['Semua Barang'][1]]
    assert not [k for k in kepala if k and ('Harga' in k or 'Biaya' in k)], kepala
    isi = [str(c.value) for r in wb['Semua Barang'].iter_rows(min_row=2) for c in r]
    assert '27500' not in isi and '1250' not in isi
