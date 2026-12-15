"""Satu akun pemilik sistem.

Beberapa hal sengaja dibatasi ke satu akun, bukan ke "semua super admin":
saklar penerimaan tanpa QC (2026-11-25) dan angka rupiah di dasbor utama
(2026-11-26). Alasannya sama: akun super admin bisa lebih dari satu (mis.
`internalaudit`), dan yang dimaksud pemilik waktu bilang "khusus akun saya"
memang satu akun itu saja.

Dipakai bersama supaya namanya tidak tersebar sebagai teks di banyak berkas.
"""

import os

PEMILIK_USERNAME = 'admin'


def adalah_pemilik(user) -> bool:
    return bool(user is not None and getattr(user, 'username', None) == PEMILIK_USERNAME)


def beranda_pemilik_aktif() -> bool:
    """Saklar Beranda Pemilik per server: `BERANDA_PEMILIK=off` di .env.

    Server kantor dimatikan (Bayu, 2026-12-15); yang lain menyala bawaannya.
    """
    return os.getenv('BERANDA_PEMILIK', 'on').strip().lower() not in ('off', '0', 'false', 'mati')
