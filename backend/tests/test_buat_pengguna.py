"""Membuat pengguna baru dari layar Pengguna & Peran.

Dua hal hilang diam-diam sampai 2026-11-26, ketahuan waktu membuatkan akun
Manager Accounting:

1. telepon, departemen, dan jabatan diisi di form tapi tidak pernah dibaca
   endpoint-nya - datanya lenyap;
2. peran yang dicentang hanya dipasang kalau penggunanya SUDAH ada, jadi akun
   baru lahir tanpa peran sama sekali. Pemiliknya bisa masuk lalu menemukan
   sistem yang kosong, tanpa pesan apa pun yang menjelaskan.
"""
import pytest

from models import db


@pytest.fixture
def peran_uji(db_session):
    from models.user import Permission, Role, RolePermission
    r = Role(name='Uji Manager Accounting', description='peran uji', is_active=True)
    db_session.add(r)
    db_session.commit()
    p = Permission.query.filter_by(name='finance.view').first()
    if not p:
        p = Permission(name='finance.view', resource='finance', module='finance', action='view', is_active=True)
        db_session.add(p)
        db_session.commit()
    db_session.add(RolePermission(role_id=r.id, permission_id=p.id))
    db_session.commit()
    return r


def test_telepon_departemen_jabatan_ikut_tersimpan(client, auth_headers, db_session):
    from models.user import User

    r = client.post('/api/settings/users', headers=auth_headers, json={
        'username': 'ujiakuntansi', 'email': 'ujiakuntansi@uji.local', 'full_name': 'Uji Akuntansi',
        'password': 'SandiSementara#26', 'phone': '08110000000',
        'department': 'Accounting Finance', 'position': 'Manager',
    })

    assert r.status_code == 201, r.get_json()
    u = User.query.filter_by(username='ujiakuntansi').first()
    assert u.phone == '08110000000'
    assert u.department == 'Accounting Finance'
    assert u.position == 'Manager'
    # Sandi sementara wajib diganti sendiri saat masuk pertama.
    assert u.must_change_password is True


def test_peran_yang_dicentang_terpasang_sejak_awal(client, auth_headers, db_session, peran_uji):
    from models.user import User, UserRole

    r = client.post('/api/settings/users', headers=auth_headers, json={
        'username': 'ujiperan', 'email': 'ujiperan@uji.local', 'full_name': 'Uji Peran',
        'password': 'SandiSementara#26', 'role_ids': [peran_uji.id],
    })

    assert r.status_code == 201, r.get_json()
    u = User.query.filter_by(username='ujiperan').first()
    dipasang = [ur.role_id for ur in UserRole.query.filter_by(user_id=u.id).all()]
    assert dipasang == [peran_uji.id]


def test_peran_yang_tidak_ada_diabaikan_bukan_menggagalkan(client, auth_headers, db_session, peran_uji):
    """Kalau satu id peran sudah dihapus orang lain, akunnya tetap jadi dengan
    peran yang sah - bukan gagal total dan meninggalkan form yang penuh."""
    from models.user import User, UserRole

    r = client.post('/api/settings/users', headers=auth_headers, json={
        'username': 'ujiperan2', 'email': 'ujiperan2@uji.local', 'full_name': 'Uji Peran 2',
        'password': 'SandiSementara#26', 'role_ids': [peran_uji.id, 999999],
    })

    assert r.status_code == 201, r.get_json()
    u = User.query.filter_by(username='ujiperan2').first()
    assert [ur.role_id for ur in UserRole.query.filter_by(user_id=u.id).all()] == [peran_uji.id]
