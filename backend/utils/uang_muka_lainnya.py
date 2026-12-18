"""Antrean Uang Muka Lainnya per pihak, per akun, per mata uang.

Uang muka lainnya dicatat sebagai baris pembayaran (PaymentLine) pada akun
bernama uang muka/panjar/deposit yang punya pihak: baris positif = uang muka
diberikan, baris negatif = uang muka dipakai (potongan saat melunasi faktur).

Pemakaian diambil dari uang muka TERLAMA dulu (FIFO). Dengan begitu:
- tiap nomor PAY punya sisa sendiri, jadi yang sudah habis tidak ikut disebut
  saat uang muka dipakai lagi (Pak Giwa, 2026-12-18);
- uang muka valas dipotong dengan kurs saat uang mukanya dibayar, dan
  selisihnya terhadap kurs faktur masuk akun Selisih Kurs.
"""
import re

from models import db

POLA_AKUN = re.compile(r'uang\s*muka|panjar|deposit', re.I)


def akun_uang_muka(account):
    return bool(account and POLA_AKUN.search(account.account_name or ''))


def _tanggal(p):
    d = p.payment_date
    return d.date() if hasattr(d, 'date') else d


def susun_antrean(baris):
    """baris: [(PaymentLine, Payment)] satu kelompok. Mengembalikan daftar uang
    muka (baris positif) urut terlama, masing-masing dengan 'sisa' setelah
    semua pemakaian (baris negatif) diambil dari yang terlama."""
    urut = sorted(baris, key=lambda lp: (_tanggal(lp[1]) or 0, lp[1].id, lp[0].id))
    antrean, dipakai, kurs_akhir = [], 0.0, None
    for l, p in urut:
        amt = float(l.amount)
        if amt > 0:
            kurs = float(p.exchange_rate) if p.exchange_rate else None
            if (p.currency or 'IDR').upper() == 'IDR':
                kurs = 1.0
            kurs = kurs or kurs_akhir
            kurs_akhir = kurs or kurs_akhir
            antrean.append({'line_id': l.id, 'payment_id': p.id, 'payment_number': p.payment_number,
                            'date': _tanggal(p).isoformat() if _tanggal(p) else None,
                            'amount': amt, 'rate': kurs, 'sisa': amt, 'description': l.description})
        else:
            dipakai += -amt
    for e in antrean:
        ambil = min(e['sisa'], dipakai)
        e['sisa'] = round(e['sisa'] - ambil, 2)
        dipakai -= ambil
    return antrean


def antrean_pihak(party_type, party_id, account_id, currency):
    from models.finance import Payment, PaymentLine
    q = db.session.query(PaymentLine, Payment).join(Payment, Payment.id == PaymentLine.payment_id).filter(
        Payment.status != 'cancelled', PaymentLine.party_type == party_type,
        PaymentLine.party_id == party_id, PaymentLine.account_id == account_id)
    ccy = (currency or 'IDR').upper()
    baris = [(l, p) for l, p in q.all() if (p.currency or 'IDR').upper() == ccy]
    return susun_antrean(baris)


def pakai(antrean, jumlah, kurs_cadangan):
    """Ambil `jumlah` (mata uang asli) dari antrean, terlama dulu. Mengembalikan
    (nilai Rupiah, [nomor PAY yang terpakai]). Kelebihan di atas sisa antrean
    dinilai dengan kurs_cadangan. Antrean ikut berkurang."""
    sisa, idr, nomor = float(jumlah), 0.0, []
    for e in antrean:
        if sisa <= 0.005:
            break
        if e['sisa'] <= 0.005:
            continue
        ambil = min(e['sisa'], sisa)
        idr += ambil * (e['rate'] or kurs_cadangan)
        e['sisa'] = round(e['sisa'] - ambil, 2)
        sisa -= ambil
        if e['payment_number'] not in nomor:
            nomor.append(e['payment_number'])
    if sisa > 0.005:
        idr += sisa * kurs_cadangan
    return round(idr, 2), nomor
