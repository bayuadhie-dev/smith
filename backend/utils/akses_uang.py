"""Siapa yang boleh melihat angka rupiah.

Dipisah ke sini supaya aturannya satu, bukan ditulis ulang di tiap tempat yang
menampilkan uang. Keputusan pemilik 2026-11-26: status super admin TIDAK membuka
angka rupiah (akun super admin lebih dari satu); yang terbuka tanpa izin hanya
akun pemilik, selebihnya lewat izin `dashboard.finance`.
"""
from utils.pemilik import adalah_pemilik

IZIN_UANG = 'dashboard.finance'


def izin_pengguna(user):
    from utils.auth_decorators import _get_user_permissions
    return _get_user_permissions(user) if user else set()


def boleh_lihat_uang(user, perms=None) -> bool:
    """Angka rupiah lintas perusahaan: kas, piutang, utang, harga, nilai persediaan."""
    if user is None:
        return False
    if adalah_pemilik(user):
        return True
    return IZIN_UANG in (perms if perms is not None else izin_pengguna(user))
