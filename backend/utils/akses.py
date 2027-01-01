"""Akses Grup: rights per submenu, modelled on Accurate Online.

A group is a Role. Its rights are rows in role_access: (submenu, right).
Rights: lihat, buat, ubah, hapus (the matrix columns) plus setujui, proses and
cetak (single switches). Rows under KHUSUS hold plain permission names such as
harga.lihat.

A role is in one of three modes:
  lama     old permissions decide, the matrix is only a draft
  uji      old permissions decide, what the matrix would refuse is recorded
  berlaku  the matrix decides

The catalog (akses_katalog.json, built by scripts/akses) says which server
functions belong to which submenu. When a role becomes "berlaku" its old
permissions are kept in roles.izin_lama and role_permissions is rewritten from
the matrix, so notifications, reports and buttons that read permission names
keep working.
"""
import json
import os
import re
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache

from flask import current_app, g, has_request_context, request

from models import db

KOLOM = ('lihat', 'buat', 'ubah', 'hapus')
SAKLAR = ('setujui', 'proses', 'cetak')
HAK = KOLOM + SAKLAR
KHUSUS = 'khusus'
MODE = ('lama', 'uji', 'berlaku')
# Rights that belong to no single submenu.
IZIN_KHUSUS = {
    'harga.lihat': 'Lihat harga dan nilai barang',
    'dashboard.finance': 'Lihat angka rupiah di dashboard',
    'pajak.faktur': 'Isi nomor dan tanggal faktur pajak',
    'approval.view': 'Lihat antrean persetujuan dokumen',
    'approval.approve': 'Meninjau dan menyetujui dokumen',
    'approval.reject': 'Menolak dokumen',
}

# Printing goes through /api/documents for most modules: function -> submenu.
CETAK = {
    'generate-from-grn': 'purchasing/grn',
    'generate-from-purchase-order': 'purchasing/orders',
    'generate-from-purchase-requisition': 'purchasing/requisitions',
    'generate-from-purchase-invoice': 'purchasing/invoices',
    'purchase-invoice': 'purchasing/invoices',
    'generate-from-three-way-match': 'purchasing/invoices',
    'generate-from-quotation': 'sales/quotations',
    'generate-from-sales-order': 'sales/orders',
    'generate-sales-order': 'sales/orders',
    'generate-sales-order-produksi': 'sales/orders',
    'generate-from-invoice': 'finance/invoices?scope=sales',
    'generate-kwitansi-from-invoice': 'finance/invoices?scope=sales',
    'generate-from-shipping-order': 'shipping/orders',
    'generate-packing-list': 'shipping/orders',
    'generate-exit-permit': 'shipping/orders',
    'generate-from-stock-transfer': 'warehouse/transfers',
    'generate-from-material-issue': 'warehouse/material-issues',
    'generate-from-payment': 'finance/pembayaran',
    'generate-from-reimbursement': 'finance/expenses',
    'generate-from-work-order': 'production/work-orders',
}


@lru_cache(None)
def katalog():
    with open(os.path.join(os.path.dirname(__file__), 'akses_katalog.json'), encoding='utf-8') as f:
        return json.load(f)


def _polos(rute):
    return re.sub(r'<int:\w+>', '#', re.sub(r'^/api/', '', rute)).rstrip('/')


def hak_fungsi(metode, rute, nama):
    """Which right a server function needs, from its method and name."""
    if metode == 'GET':
        return 'lihat'
    z = f"{nama} {re.sub(r'<[^>]*>', '', rute).rsplit('/api/', 1)[-1]}".lower()
    if re.search(r'approv|setuju|reject|tolak|putuskan|review', z) and 'submit' not in z:
        return 'setujui'
    if metode == 'DELETE' or re.search(r'cancel|batal|void|delete|hapus', z):
        return 'hapus'
    if re.search(r'preview|pratinjau|validate|calculate|compare', z) and 'create' not in z:
        return 'lihat'
    if re.search(r'cetak|print|/generate-', z):
        return 'cetak'
    if metode in ('PUT', 'PATCH'):
        return 'ubah'
    return 'proses' if '<' in rute else 'buat'


def _cocok_pendukung(rute):
    return re.sub(r'<[^>]+>', '*', rute).rstrip('/')


class Peta:
    """Server functions resolved against the running app."""

    def __init__(self, app):
        self.sel = defaultdict(set)         # (method, rule) -> {(submenu, right)}
        self.pendukung = defaultdict(set)   # (GET, rule) -> {submenu}
        self.izin = {}                      # (method, rule) -> permission names
        self.hak = defaultdict(set)         # submenu -> rights it offers
        fungsi = []
        for r in app.url_map.iter_rules():
            if not r.rule.startswith('/api/'):
                continue
            izin = tuple(getattr(app.view_functions.get(r.endpoint), '_izin_diperlukan', ()) or ())
            for m in r.methods - {'HEAD', 'OPTIONS'}:
                self.izin[(m, r.rule)] = izin
                fungsi.append((m, r.rule, r.endpoint.rsplit('.', 1)[-1], _polos(r.rule) + '/', _cocok_pendukung(r.rule)))
        for x in katalog():
            k = x['kunci']
            for p in x['pola']:
                awalan, _, metode = p.partition(':')
                for m, rute, nama, polos, _c in fungsi:
                    cocok = polos == awalan[:-1] if awalan.endswith('$') else polos.startswith(awalan)
                    if cocok and (not metode or m == metode):
                        izin = self.izin[(m, rute)]
                        # A step the old permissions already gave to anyone who may look.
                        baca = izin and all(i.endswith('.view') for i in izin)
                        self.sel[(m, rute)].add((k, 'lihat' if baca else hak_fungsi(m, rute, nama)))
            dukung = set(x['pendukung'])
            for m, rute, _n, _p, c in fungsi:
                if m == 'GET' and c in dukung:
                    self.pendukung[(m, rute)].add(k)
        for m, rute, _n, polos, _c in fungsi:
            bagian = polos.split('/')
            if m == 'POST' and bagian[0] == 'documents' and bagian[1] in CETAK:
                self.sel[(m, rute)] = {(CETAK[bagian[1]], 'cetak')}
        for kunci_fungsi, sel in self.sel.items():
            if self.izin.get(kunci_fungsi):         # open functions offer nothing to switch
                for k, h in sel:
                    self.hak[k].add(h)
        for x in katalog():
            self.hak[x['kunci']].add('lihat')


def peta(app=None):
    app = app or current_app._get_current_object()
    if 'akses_peta' not in app.extensions:
        app.extensions['akses_peta'] = Peta(app)
    return app.extensions['akses_peta']


# --- reading a user's groups -------------------------------------------------

def _peran_aktif(user):
    return [ur.role for ur in user.roles if ur.role and ur.role.is_active]


def model_baru(user):
    """The matrix decides only when every active group of this user is in force."""
    peran = _peran_aktif(user)
    return bool(peran) and all(r.akses_mode == 'berlaku' for r in peran)


def dalam_uji(user):
    peran = _peran_aktif(user)
    return any(r.akses_mode != 'lama' for r in peran) and not model_baru(user)


def hak_user(user):
    """{(submenu, right)} from every active group."""
    from models.user import RoleAccess
    if has_request_context():
        simpan = g.setdefault('_akses_hak', {})
        if user.id in simpan:
            return simpan[user.id]
    ids = [r.id for r in _peran_aktif(user)]
    hasil = {(k, h) for k, h in db.session.query(RoleAccess.kunci, RoleAccess.hak)
             .filter(RoleAccess.role_id.in_(ids))} if ids else set()
    if has_request_context():
        g._akses_hak[user.id] = hasil
    return hasil


def di_luar_jam(user):
    """True when every active group of this user has working hours and none is open now."""
    peran = _peran_aktif(user)
    if not peran or not all(r.jam_mulai and r.jam_selesai for r in peran):
        return False
    from utils.timezone import get_local_now
    kini = get_local_now().strftime('%H:%M')
    return not any(r.jam_mulai <= kini < r.jam_selesai if r.jam_mulai < r.jam_selesai
                   else kini >= r.jam_mulai or kini < r.jam_selesai for r in peran)


def menu_user(user):
    """{href: may open} for the sidebar, None while the old permissions decide."""
    if user.is_super_admin or not model_baru(user):
        return None
    boleh = {k for k, _h in hak_user(user)}
    return {x['href']: x['kunci'] in boleh for x in katalog()}


def putusan(user, metode, rute):
    """True/False when the catalog knows this function, None when it does not."""
    return putusan_hak(hak_user(user), metode, rute)


def putusan_hak(hak, metode, rute):
    p = peta()
    sel = p.sel.get((metode, rute))
    dukung = p.pendukung.get((metode, rute))
    if not sel and not dukung:
        return None
    if any((KHUSUS, i) in hak for i in p.izin.get((metode, rute), ())):
        return True
    if sel and sel & hak:
        return True
    if dukung and any(k in dukung for k, _h in hak):
        return True
    return False if sel else None


def periksa(user, izin_lama_lolos):
    """Final answer for the current request. Called by require_permission."""
    if not request.url_rule:
        return izin_lama_lolos
    if model_baru(user):
        p = putusan(user, request.method, request.url_rule.rule)
        return (izin_lama_lolos if p is None else p) and not milik_orang_lain(user)
    if izin_lama_lolos and dalam_uji(user):
        if putusan(user, request.method, request.url_rule.rule) is False:
            _catat_uji(user)
    return izin_lama_lolos


# --- only your own transactions ----------------------------------------------
# As in Accurate: Buat, Ubah or Hapus without Lihat means "your own documents only".
# Whoever approves or processes a document has to see everybody's.

SENDIRI = {
    'sales/quotations': ('models.sales', 'Quotation', 'prepared_by', '/api/sales/quotations/<int:'),
    'sales/orders': ('models.sales', 'SalesOrder', 'created_by', '/api/sales/orders/<int:'),
    'purchasing/requisitions': ('models.purchasing', 'PurchaseRequisition', 'requested_by', '/api/purchasing/purchase-requisitions/<int:'),
}


def hanya_sendiri(user, kunci):
    if not user or user.is_super_admin or not model_baru(user):
        return False
    punya = {h for k, h in hak_user(user) if k == kunci}
    return bool(punya & {'buat', 'ubah', 'hapus'}) and not punya & {'lihat', 'setujui', 'proses'}


def _model_sendiri(kunci):
    from importlib import import_module
    modul, kelas, kolom, _awal = SENDIRI[kunci]
    model = getattr(import_module(modul), kelas)
    return model, getattr(model, kolom)


def saring_sendiri(query, kunci):
    """Narrow a list to the current user's own documents when that is all they may see."""
    from flask_jwt_extended import get_jwt_identity
    from models.user import User
    user = db.session.get(User, int(get_jwt_identity()))
    return query.filter(_model_sendiri(kunci)[1] == user.id) if hanya_sendiri(user, kunci) else query


def milik_orang_lain(user):
    """True when this request opens, changes or prints a document the user may not see."""
    rute, isi = request.url_rule.rule, request.view_args or {}
    nomor = next((v for v in isi.values() if isinstance(v, int)), None)
    if nomor is None:
        return False
    bagian = rute.split('/')
    cetak = CETAK.get(bagian[3]) if len(bagian) > 3 and bagian[2] == 'documents' else None
    for kunci, (_m, _k, _c, awal) in SENDIRI.items():
        if (kunci == cetak or rute.startswith(awal)) and hanya_sendiri(user, kunci):
            model, kolom = _model_sendiri(kunci)
            pemilik = db.session.query(kolom).filter(model.id == nomor).first()
            return pemilik is not None and pemilik[0] != user.id
    return False


def nama_submenu(metode, rute):
    nama = {x['kunci']: f"{x['modul']} > {x['nama']}" for x in katalog()}
    return sorted({f'{nama[k]} ({h})' for k, h in peta().sel.get((metode, rute), ()) if k in nama})


def _catat_uji(user):
    """Remember what the matrix would have refused. Never disturbs the request."""
    kunci = (user.id, request.method, request.url_rule.rule, datetime.utcnow().date())
    sudah = current_app.extensions.setdefault('akses_uji_sudah', set())
    if kunci in sudah:
        return
    if len(sudah) > 20000:
        sudah.clear()
    sudah.add(kunci)
    try:
        from models.user import AccessTrial
        t = AccessTrial.__table__
        with db.engine.begin() as c:
            ubah = c.execute(t.update().where(t.c.user_id == user.id, t.c.metode == kunci[1], t.c.rute == kunci[2])
                             .values(terakhir=datetime.utcnow(), hari=t.c.hari + 1))
            if not ubah.rowcount:
                c.execute(t.insert().values(user_id=user.id, metode=kunci[1], rute=kunci[2], hari=1,
                                            pertama=datetime.utcnow(), terakhir=datetime.utcnow()))
    except Exception:
        current_app.logger.exception('Catatan uji hak akses gagal disimpan')


# --- translating between the two models --------------------------------------

def izin_dari_hak(hak):
    """Permission names a set of rights stands for."""
    p = peta()
    menurut = {x['kunci']: x for x in katalog()}
    hasil = {h for k, h in hak if k == KHUSUS}
    pilihan = []
    for k, _h in hak:
        if k in menurut:
            hasil |= {f'{s}.view' for s in menurut[k]['syarat'] if k != 'hr/petty-cash'}
    for fungsi, sel in p.sel.items():
        izin = p.izin.get(fungsi)
        for k, h in (sel & hak) if izin else ():
            if h == 'lihat':
                # Looking must never hand out purchasing.create and the like.
                izin = [i for i in izin if i.endswith('.view')]
            if len(izin) == 1:
                hasil.add(izin[0])
            elif izin:
                pilihan.append((izin, menurut[k]['syarat'] if k in menurut else ()))
    # "purchasing.create or warehouse.create": one is enough, and it should be the
    # one that belongs to the submenu.
    for izin, syarat in pilihan:
        if not hasil & set(izin):
            hasil.add(next((i for i in izin if i.split('.')[0] in syarat), izin[0]))
    return hasil


def hak_dari_izin(izin):
    """First fill of the matrix: what these permissions allow today."""
    izin, p = set(izin), peta()
    tampak = set()
    for x in katalog():
        if x['butuh_harga'] and 'harga.lihat' not in izin:
            continue
        if x['kunci'] != 'hr/petty-cash' and x['syarat_grup'] and not any(f'{m}.view' in izin for m in x['syarat_grup']):
            continue
        # Finance and the factory manager approve petty cash although the menu hides it from them.
        if all(f'{m}.view' in izin for m in x['syarat']) or (x['kunci'] == 'hr/petty-cash' and 'petty_cash.view' in izin):
            tampak.add(x['kunci'])
    hak = {(k, 'lihat') for k in tampak}
    # One right covers several functions. Tick it when at least half are allowed today.
    boleh, semua = defaultdict(int), defaultdict(int)
    biasa = izin - set(IZIN_KHUSUS)
    for fungsi, sel in p.sel.items():
        perlu = set(p.izin.get(fungsi) or ())
        for kh in sel if perlu else ():
            semua[kh] += 1
            boleh[kh] += bool(biasa & perlu)
    hak |= {kh for kh, n in boleh.items() if n and n * 2 >= semua[kh] and kh[0] in tampak}
    return hak | {(KHUSUS, i) for i in IZIN_KHUSUS if i in izin}


def sah(kunci, hak):
    if kunci == KHUSUS:
        return hak in IZIN_KHUSUS
    return hak in peta().hak.get(kunci, ())


def simpan_hak(role, hak):
    from models.user import RoleAccess
    RoleAccess.query.filter_by(role_id=role.id).delete()
    db.session.add_all(RoleAccess(role_id=role.id, kunci=k, hak=h) for k, h in sorted(hak))
    db.session.flush()
    if has_request_context():
        g.pop('_akses_hak', None)
    if role.akses_mode == 'berlaku':
        _tulis_izin(role, izin_dari_hak(hak))


def _tulis_izin(role, nama):
    from models.user import Permission, RolePermission
    RolePermission.query.filter_by(role_id=role.id).delete()
    for p in Permission.query.filter(Permission.name.in_(nama), Permission.is_active.is_(True)):
        db.session.add(RolePermission(role_id=role.id, permission_id=p.id))
    db.session.flush()


def ganti_mode(role, mode):
    """Switch a group between the old permissions and the matrix. Does not commit."""
    if mode not in MODE:
        raise ValueError('Mode tidak dikenal')
    if mode == role.akses_mode:
        return
    if mode == 'berlaku':
        role.izin_lama = sorted(rp.permission.name for rp in role.permissions if rp.permission)
        role.akses_mode = mode
        _tulis_izin(role, izin_dari_hak({(a.kunci, a.hak) for a in role.akses}))
    else:
        if role.akses_mode == 'berlaku':
            _tulis_izin(role, role.izin_lama or [])
            role.izin_lama = None
        role.akses_mode = mode
    db.session.expire(role, ['permissions'])


# --- history of a group ------------------------------------------------------

def potret(role):
    from models.user import RoleAccess, User, UserRole
    db.session.flush()
    orang = (db.session.query(User.username).join(UserRole, UserRole.user_id == User.id)
             .filter(UserRole.role_id == role.id).order_by(User.username))
    return {'nama': role.name, 'mode': role.akses_mode, 'jam': [role.jam_mulai, role.jam_selesai], 'aktif': bool(role.is_active),
            'pengguna': [u for u, in orang],
            'hak': sorted([k, h] for k, h in db.session.query(RoleAccess.kunci, RoleAccess.hak).filter_by(role_id=role.id))}


@contextmanager
def terekam(roles, pelaku_id):
    """Keep what the groups looked like before and after the block. The caller commits."""
    from models.user import RoleAccessHistory, User
    roles = [r for r in roles if r]
    lama = {r.id: potret(r) for r in roles if r.id}
    yield
    pelaku = db.session.get(User, int(pelaku_id)) if pelaku_id else None
    oleh = pelaku.id if pelaku and pelaku.catat_aktivitas else None
    kini = datetime.utcnow()
    for r in roles:
        baru = potret(r)
        if baru == lama.get(r.id):
            continue
        if r.id in lama and not RoleAccessHistory.query.filter_by(role_id=r.id).first():
            db.session.add(RoleAccessHistory(role_id=r.id, user_id=None, waktu=r.updated_at or kini, isi={**lama[r.id], 'awal': True}))
            db.session.flush()
        db.session.add(RoleAccessHistory(role_id=r.id, user_id=oleh, waktu=kini, isi=baru))
