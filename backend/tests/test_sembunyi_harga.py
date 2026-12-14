"""Harga & nilai barang hanya untuk pemegang izin `harga.lihat`.

Presiden Direktur 2026-12-14: gudang tidak boleh melihat nilai harga. Pemilik:
tertutup untuk semua kecuali yang diberi izin; harga beli, nilai stok, dan
harga jual. Kuantitas tetap terlihat.
"""
from datetime import date

import pytest


def _izin(db_session, nama):
    from models.user import Permission

    p = Permission.query.filter_by(name=nama).first()
    if not p:
        res, _, act = nama.partition('.')
        p = Permission(name=nama, resource=res, action=act, is_active=True)
        db_session.add(p)
        db_session.commit()
    return p


def _akun(app, db_session, nama, izin):
    from models.user import Role, RolePermission, User, UserRole

    r = Role(name=f'Peran {nama}', is_active=True)
    db_session.add(r)
    db_session.commit()
    for n in izin:
        db_session.add(RolePermission(role_id=r.id, permission_id=_izin(db_session, n).id))
    u = User(username=nama, email=f'{nama}@harga.test', full_name=nama,
             password_hash=app.bcrypt.generate_password_hash('testpass123').decode('utf-8'),
             is_active=True, is_super_admin=False)
    db_session.add(u)
    db_session.commit()
    db_session.add(UserRole(user_id=u.id, role_id=r.id))
    db_session.commit()
    r = app.test_client().post('/api/auth/login', json={'username': nama, 'password': 'testpass123'})
    return {'Authorization': f'Bearer {r.get_json()["access_token"]}'}


@pytest.fixture
def barang(db_session):
    from models.product import Material

    m = Material(code='HRG-001', name='Barang Berharga', material_type='raw_materials',
                 category='packaging', primary_uom='PCS', cost_per_unit=232.875, is_active=True)
    db_session.add(m)
    db_session.commit()
    return m


# ── penyaringnya sendiri ────────────────────────────────────────────────────

def test_saring_membuang_kolom_harga_bersarang_tapi_kuantitas_tetap():
    from utils.sembunyi_harga import saring

    isi = {'items': [{'name': 'A', 'quantity': 5, 'unit_price': 100, 'total_price': 500,
                      'line': {'cost_per_unit': 9, 'uom': 'PCS'}}],
           'total_amount': 500, 'status': 'approved', 'grand_total': 555}
    hasil = saring(isi)
    assert hasil == {'items': [{'name': 'A', 'quantity': 5, 'line': {'uom': 'PCS'}}],
                     'status': 'approved'}


def test_akhiran_uang_tertangkap_walau_tidak_didaftar():
    """Kolom harga baru di modul baru ikut tertutup tanpa diingat."""
    from utils.sembunyi_harga import saring

    assert saring({'landed_cost': 1, 'freight_amount': 2, 'harga_jual': 3,
                   'quantity_received': 4}) == {'quantity_received': 4}


def test_value_bersebelahan_kuantitas_dianggap_uang():
    """Ringkasan stok, kelas ABC, barang teratas - 'value' di sana adalah rupiah."""
    from utils.sembunyi_harga import saring

    assert saring({'total_on_hand': 5, 'value': 999}) == {'total_on_hand': 5}
    assert saring({'A': {'count': 3, 'value': 1000}}) == {'A': {'count': 3}}
    assert saring({'name': 'X', 'quantity': 2, 'value': 50}) == {'name': 'X', 'quantity': 2}


def test_kolom_bukan_uang_tidak_ikut_hilang():
    """'value' dipakai pilihan dropdown {value,label} - bukan uang."""
    from utils.sembunyi_harga import saring

    isi = {'options': [{'value': 'PCS', 'label': 'PCS'}], 'quantity_available': 3}
    assert saring(isi) == isi


# ── lewat HTTP ──────────────────────────────────────────────────────────────

def test_gudang_tidak_melihat_harga_master_barang(client, app, db_session, barang):
    h = _akun(app, db_session, 'gudangharga', ['materials.view'])
    r = client.get(f'/api/materials/{barang.id}', headers=h)
    assert r.status_code == 200, r.get_json()
    m = r.get_json()['material']
    assert 'cost_per_unit' not in m
    assert m['code'] == 'HRG-001'                 # yang bukan harga tetap ada
    assert r.headers.get('X-Harga-Disembunyikan') == '1'


def test_pemegang_izin_melihat_harga(client, app, db_session, barang):
    h = _akun(app, db_session, 'financeharga', ['materials.view', 'harga.lihat'])
    m = client.get(f'/api/materials/{barang.id}', headers=h).get_json()['material']
    assert m['cost_per_unit'] == pytest.approx(232.88, abs=0.01)


def test_super_admin_selalu_melihat(client, auth_headers, barang):
    m = client.get(f'/api/materials/{barang.id}', headers=auth_headers).get_json()['material']
    assert m['cost_per_unit'] == pytest.approx(232.88, abs=0.01)


def test_uang_milik_karyawan_sendiri_tidak_disaring(client, app, db_session):
    """Biaya yang diajukan karyawan sendiri bukan harga barang."""
    from utils.sembunyi_harga import DIKECUALIKAN

    assert '/api/expenses' in DIKECUALIKAN and '/api/petty-cash' in DIKECUALIKAN


def test_izin_harga_ikut_terkirim_ke_layar(client, app, db_session):
    """Layar menyembunyikan kolomnya dari daftar izin ini - bukan menebak."""
    h = _akun(app, db_session, 'salesharga', ['sales.view', 'harga.lihat'])
    izin = client.get('/api/auth/permissions', headers=h).get_json()['permissions']
    assert 'harga.lihat' in izin


# ── cetakan PDF ─────────────────────────────────────────────────────────────

def _dok(db_session, jenis, nomor):
    from models.document_management import Document

    d = Document(document_number=nomor, document_title=nomor, document_type=jenis,
                 document_data={}, html_content='<p>Harga Rp 232.875</p>', status='generated')
    db_session.add(d)
    db_session.commit()
    return d


def test_cetakan_po_ditolak_tanpa_izin_harga(client, app, db_session):
    """HTML cetakan sudah berisi angka - penyaring JSON tak bisa membuangnya."""
    po = _dok(db_session, 'purchase_order', 'PO-HRG/001')
    h = _akun(app, db_session, 'gudangcetak', ['documents.view'])
    for akhir in ('preview', 'pdf'):
        r = client.get(f'/api/documents/{po.id}/{akhir}', headers=h)
        assert r.status_code == 403, (akhir, r.status_code)
        assert 'Rp 232.875' not in r.get_data(as_text=True)
    r = client.post('/api/documents/generate-from-purchase-order/1', headers=h)
    assert r.status_code == 403


def test_cetakan_tanpa_harga_tetap_bisa(client, app, db_session):
    sj = _dok(db_session, 'stock_transfer', 'KB-HRG/001')
    h = _akun(app, db_session, 'gudangcetak2', ['documents.view'])
    assert client.get(f'/api/documents/{sj.id}/preview', headers=h).status_code == 200


def test_pemegang_izin_bisa_mencetak_po(client, app, db_session):
    po = _dok(db_session, 'purchase_order', 'PO-HRG/002')
    h = _akun(app, db_session, 'belicetak', ['documents.view', 'harga.lihat'])
    r = client.get(f'/api/documents/{po.id}/preview', headers=h)
    assert r.status_code == 200
    assert 'Rp 232.875' in r.get_json()['document']['html_content']
