"""What a change of groups would stop, judged by what people really did.

The audit trail holds every successful request of the last weeks. Replaying it
against the old and the proposed rights shows the work that would be refused
from now on, before anything is saved (2027-01-01: moving an account between
groups had blocked its daily material requests and nobody saw it coming).
"""
from collections import namedtuple
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from flask import current_app
from werkzeug.exceptions import HTTPException

from models import db
from utils import akses

HARI = 60
# One active group as the check sees it: mode, matrix rights, old permission names.
Isi = namedtuple('Isi', 'mode hak izin')


def isi_grup(role, hak=None, mode=None):
    mode = mode or role.akses_mode
    hak = {(a.kunci, a.hak) for a in role.akses} if hak is None else hak
    lama = role.izin_lama if role.akses_mode == 'berlaku' else [rp.permission.name for rp in role.permissions if rp.permission]
    return Isi(mode, hak, akses.izin_dari_hak(hak) if mode == 'berlaku' else set(lama or ()))


def boleh(grup, metode, rute):
    """Would an account in these groups get through? Follows require_permission."""
    izin = akses.peta().izin.get((metode, rute)) or ()
    if not izin:
        return True
    if grup and all(x.mode == 'berlaku' for x in grup):
        p = akses.putusan_hak(set().union(*(x.hak for x in grup)), metode, rute)
        if p is not None:
            return p
    return any(i in x.izin for x in grup for i in izin)


def kebiasaan(user_ids, hari=HARI):
    """{user: {(method, rule): [times, days, last]}} of successful requests."""
    from models.settings_extended import AuditLog
    peta_url = current_app.url_map.bind('')
    kenal, hasil = {}, {u: {} for u in user_ids}
    if not hasil:
        return hasil
    q = db.session.query(AuditLog.user_id, AuditLog.request_method, AuditLog.request_url, AuditLog.timestamp).filter(
        AuditLog.user_id.in_(hasil), AuditLog.status == 'success', AuditLog.request_url.isnot(None),
        AuditLog.timestamp >= datetime.utcnow() - timedelta(days=hari))
    for uid, metode, url, waktu in q.yield_per(5000):
        k = (metode or 'GET', urlsplit(url).path)
        if k not in kenal:
            try:
                kenal[k] = peta_url.match(k[1], method=k[0], return_rule=True)[0].rule
            except HTTPException:
                kenal[k] = None
        if kenal[k]:
            x = hasil[uid].setdefault((k[0], kenal[k]), [0, set(), waktu])
            x[0] += 1
            x[1].add(waktu.date())
            x[2] = max(x[2], waktu)
    return hasil


def hitung(perubahan):
    """perubahan: [(user, groups before, groups after)] -> work that stops, most frequent first."""
    biasa = kebiasaan([u.id for u, _a, _b in perubahan])
    hasil = []
    for user, lama, baru in perubahan:
        henti = {}
        for (metode, rute), (kali, hari, akhir) in biasa[user.id].items():
            if not boleh(lama, metode, rute) or boleh(baru, metode, rute):
                continue
            nama = tuple(akses.nama_submenu(metode, rute)) or (f'{metode} {rute}',)
            x = henti.setdefault(nama, [0, set(), akhir])
            x[0] += kali
            x[1] |= hari
            x[2] = max(x[2], akhir)
        hasil += [{'pengguna': user.full_name or user.username, 'fungsi': list(nama), 'kali': k, 'hari': len(h),
                   'terakhir': t.isoformat() + 'Z'} for nama, (k, h, t) in henti.items()]
    # Somebody without any history cannot be judged; say so instead of showing a clean result.
    kosong = [u.full_name or u.username for u, _a, _b in perubahan if not biasa[u.id]]
    return {'berhenti': sorted(hasil, key=lambda x: (-x['hari'], -x['kali'])), 'tanpa_riwayat': kosong, 'rentang_hari': HARI}
