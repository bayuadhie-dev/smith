"""Kalimat sistem yang dulu dititipkan ke catatan penerimaan barang.

Selama gerbang QC penerimaan dimatikan, tiap penerimaan lahir dengan kalimat
ini di kolom Catatan. Karena terulang di setiap dokumen, kolom catatan di layar
dan di berkas ekspor jadi penuh olehnya sampai catatan asli dari gudang
tenggelam - diminta dibuang 2026-12-01.

Dipakai migrasi f3a71c9d4e26 untuk membersihkan dokumen yang terlanjur punya.
"""

KALIMAT_OTOMATIS = 'Disetujui otomatis - persetujuan QC penerimaan sedang dinonaktifkan.'


def tanpa_kalimat_otomatis(catatan):
    """Buang kalimat itu saja; catatan asli dari gudang tetap utuh.

    Mengembalikan None kalau yang tersisa cuma spasi/baris kosong - supaya
    dokumen yang catatannya memang tidak ada tidak menyimpan string kosong.
    """
    if not catatan or KALIMAT_OTOMATIS not in catatan:
        return catatan
    sisa = catatan.replace(KALIMAT_OTOMATIS, '')
    sisa = '\n'.join(b.rstrip() for b in sisa.splitlines() if b.strip()).strip()
    return sisa or None
