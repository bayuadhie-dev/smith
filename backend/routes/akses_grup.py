"""Akses Grup: groups, their members and their rights per submenu. Super admin only."""
import re

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from models import db
from models.user import AccessTrial, Role, RoleAccessHistory, User, UserRole
from utils import akses, akses_dampak
from utils.auth_decorators import require_super_admin
from utils.timezone import get_local_now

akses_grup_bp = Blueprint('akses_grup', __name__)
JAM = re.compile(r'([01]\d|2[0-3]):[0-5]\d')


def _grup(r, lengkap=False):
    d = {
        'id': r.id, 'nama': r.name, 'keterangan': r.description or '', 'mode': r.akses_mode,
        'jam_mulai': r.jam_mulai, 'jam_selesai': r.jam_selesai,
        'pengguna': [{'id': ur.user.id, 'nama': ur.user.full_name or ur.user.username, 'username': ur.user.username}
                     for ur in r.users if ur.user and ur.user.is_active and not ur.user.is_super_admin],
    }
    if lengkap:
        d['hak'] = [[a.kunci, a.hak] for a in r.akses if akses.sah(a.kunci, a.hak)]
    return d


def _ambil(gid):
    r = db.session.get(Role, gid)
    return r if r and r.is_active else None


def _salah(pesan, kode=400):
    return jsonify({'error': pesan}), kode


@akses_grup_bp.route('', methods=['GET'])
@jwt_required()
@require_super_admin()
def daftar():
    grup = Role.query.filter_by(is_active=True).order_by(Role.name).all()
    orang = User.query.filter_by(is_active=True).order_by(User.full_name).all()
    return jsonify({
        'grup': [_grup(r) for r in grup],
        'pengguna': [{'id': u.id, 'nama': u.full_name or u.username, 'username': u.username}
                     for u in orang if not u.is_super_admin],
    })


@akses_grup_bp.route('/katalog', methods=['GET'])
@jwt_required()
@require_super_admin()
def katalog():
    p = akses.peta()
    return jsonify({
        'submenu': [{'kunci': x['kunci'], 'modul': x['modul'], 'bagian': x['bagian'], 'nama': x['nama'],
                     'hak': [h for h in akses.HAK if h in p.hak[x['kunci']]], 'sendiri': x['kunci'] in akses.SENDIRI}
                    for x in akses.katalog()],
        'khusus': [{'hak': k, 'nama': v} for k, v in akses.IZIN_KHUSUS.items()],
    })


@akses_grup_bp.route('/<int:gid>', methods=['GET'])
@jwt_required()
@require_super_admin()
def rinci(gid):
    r = _ambil(gid)
    return jsonify(_grup(r, True)) if r else _salah('Grup tidak ditemukan', 404)


@akses_grup_bp.route('/<int:gid>/hak-sekarang', methods=['GET'])
@jwt_required()
@require_super_admin()
def hak_sekarang(gid):
    """Ticks that match what the group's old permissions allow. Nothing is saved."""
    r = _ambil(gid)
    if not r:
        return _salah('Grup tidak ditemukan', 404)
    izin = r.izin_lama if r.akses_mode == 'berlaku' else [rp.permission.name for rp in r.permissions if rp.permission]
    return jsonify({'hak': sorted(map(list, akses.hak_dari_izin(izin or [])))})


def _isi(r, data):
    """Apply the form to a group. Returns an error text or None."""
    if 'nama' in data or r.id is None:
        nama = str(data.get('nama') or '').strip()
        if not nama or len(nama) > 80:
            return 'Nama grup wajib diisi, paling panjang 80 huruf'
        if Role.query.filter(db.func.lower(Role.name) == nama.lower(), Role.id != (r.id or 0)).first():
            return 'Nama grup sudah dipakai'
        r.name = nama
    if 'keterangan' in data:
        r.description = str(data['keterangan'] or '').strip()
    if 'jam_mulai' in data or 'jam_selesai' in data:
        a, b = data.get('jam_mulai') or None, data.get('jam_selesai') or None
        if bool(a) != bool(b) or (a and (not JAM.fullmatch(str(a)) or not JAM.fullmatch(str(b)) or a == b)):
            return 'Isi jam mulai dan jam selesai, dan keduanya harus berbeda'
        r.jam_mulai, r.jam_selesai = a, b
    if r.id is None:
        db.session.add(r)
        db.session.flush()
    if 'pengguna' in data:
        minta = {int(i) for i in data['pengguna'] or []}
        ada = {u.id for u in User.query.filter(User.id.in_(minta), User.is_active.is_(True)) if not u.is_super_admin}
        if minta - ada:
            return 'Ada pengguna yang tidak ditemukan, tidak aktif, atau super admin'
        # Members the screen does not show (inactive or super admin) stay as they are.
        for ur in list(r.users):
            if ur.user and ur.user.is_active and not ur.user.is_super_admin and ur.user_id not in minta:
                db.session.delete(ur)
        punya = {ur.user_id for ur in r.users}
        db.session.add_all(UserRole(user_id=i, role_id=r.id) for i in minta - punya)
    if 'hak' in data:
        hak = {(str(k), str(h)) for k, h in data['hak'] or []}
        if any(not akses.sah(k, h) for k, h in hak):
            return 'Ada hak yang tidak dikenal. Muat ulang halaman lalu coba lagi'
        if r.akses_mode == 'berlaku' and not hak:
            return 'Grup yang sudah berlaku harus punya paling sedikit satu hak'
        akses.simpan_hak(r, hak)
    r.updated_at = get_local_now()
    return None


class _Batal(Exception):
    pass


def _simpan(r, data, kode):
    try:
        with akses.terekam([r], get_jwt_identity()):
            salah = _isi(r, data)
            if salah:
                raise _Batal(salah)
    except _Batal as e:
        salah = str(e)
    except (TypeError, ValueError):
        salah = 'Isian tidak dapat dibaca'
    if salah:
        db.session.rollback()
        return _salah(salah)
    db.session.commit()
    db.session.expire_all()
    return jsonify(_grup(r, True)), kode


@akses_grup_bp.route('', methods=['POST'])
@jwt_required()
@require_super_admin()
def buat():
    # A new group has no old permissions to protect, so the matrix decides at once.
    return _simpan(Role(is_active=True, akses_mode='berlaku', izin_lama=[]), request.get_json(silent=True) or {}, 201)


@akses_grup_bp.route('/<int:gid>', methods=['PUT'])
@jwt_required()
@require_super_admin()
def ubah(gid):
    r = _ambil(gid)
    return _simpan(r, request.get_json(silent=True) or {}, 200) if r else _salah('Grup tidak ditemukan', 404)


@akses_grup_bp.route('/<int:gid>/mode', methods=['PUT'])
@jwt_required()
@require_super_admin()
def mode(gid):
    r = _ambil(gid)
    if not r:
        return _salah('Grup tidak ditemukan', 404)
    baru = (request.get_json(silent=True) or {}).get('mode')
    if baru not in akses.MODE:
        return _salah('Mode tidak dikenal')
    if baru != 'lama' and not r.akses:
        return _salah('Isi dan simpan hak akses grup ini dulu')
    if baru == 'uji' and r.akses_mode != 'uji':
        ids = [ur.user_id for ur in r.users]
        AccessTrial.query.filter(AccessTrial.user_id.in_(ids)).delete(synchronize_session=False)
    with akses.terekam([r], get_jwt_identity()):
        akses.ganti_mode(r, baru)
    db.session.commit()
    return jsonify(_grup(r, True))


@akses_grup_bp.route('/<int:gid>/uji', methods=['GET'])
@jwt_required()
@require_super_admin()
def hasil_uji(gid):
    """What members did during the trial that the matrix would refuse now."""
    r = _ambil(gid)
    if not r:
        return _salah('Grup tidak ditemukan', 404)
    orang = {ur.user_id: ur.user for ur in r.users if ur.user}
    baris = AccessTrial.query.filter(AccessTrial.user_id.in_(orang)).order_by(AccessTrial.terakhir.desc()).limit(500)
    return jsonify({'catatan': [{
        'pengguna': orang[t.user_id].full_name or orang[t.user_id].username,
        'fungsi': akses.nama_submenu(t.metode, t.rute) or [f'{t.metode} {t.rute}'],
        'hari': t.hari, 'terakhir': t.terakhir.isoformat() + 'Z',
    } for t in baris if akses.putusan(orang[t.user_id], t.metode, t.rute) is False]})


@akses_grup_bp.route('/<int:gid>', methods=['DELETE'])
@jwt_required()
@require_super_admin()
def hapus(gid):
    r = _ambil(gid)
    if not r:
        return _salah('Grup tidak ditemukan', 404)
    if any(ur.user and ur.user.is_active for ur in r.users):
        return _salah('Grup masih punya pengguna. Pindahkan penggunanya dulu')
    with akses.terekam([r], get_jwt_identity()):
        r.is_active = False
    db.session.commit()
    return jsonify({'message': 'Grup dihapus'})


@akses_grup_bp.route('/<int:gid>/riwayat', methods=['GET'])
@jwt_required()
@require_super_admin()
def riwayat(gid):
    """Versions of a group, newest first, each with what changed since the one before."""
    if not _ambil(gid):
        return _salah('Grup tidak ditemukan', 404)
    baris = RoleAccessHistory.query.filter_by(role_id=gid).order_by(RoleAccessHistory.id.desc()).limit(101).all()
    hasil = []
    for i, b in enumerate(baris[:100]):
        kini, lama = b.isi, baris[i + 1].isi if i + 1 < len(baris) else None
        hak, dulu = {tuple(x) for x in kini['hak']}, {tuple(x) for x in lama['hak']} if lama else set()
        hasil.append({
            'id': b.id, 'waktu': b.waktu.isoformat() + 'Z', 'oleh': (b.user.full_name or b.user.username) if b.user else None,
            'awal': bool(kini.get('awal')) or lama is None, 'hak': [list(x) for x in sorted(hak) if akses.sah(*x)], 'jumlah_hak': len(hak),
            'ditambah': [list(x) for x in sorted(hak - dulu)] if lama else [], 'dicabut': [list(x) for x in sorted(dulu - hak)] if lama else [],
            'masuk': sorted(set(kini['pengguna']) - set(lama['pengguna'])) if lama else [],
            'keluar': sorted(set(lama['pengguna']) - set(kini['pengguna'])) if lama else [],
            'lain': [f'{t}: {dari or "-"} > {ke or "-"}' for t, dari, ke in (
                ('Nama', lama['nama'], kini['nama']), ('Pemakaian', lama['mode'], kini['mode']),
                ('Jam', ' sampai '.join(filter(None, lama['jam'])), ' sampai '.join(filter(None, kini['jam'])))) if dari != ke] if lama else [],
        })
    return jsonify({'riwayat': hasil})


@akses_grup_bp.route('/dampak', methods=['POST'])
@jwt_required()
@require_super_admin()
def dampak():
    """What a change would stop, without saving it.

    Group: {grup_id, hak?, pengguna?, mode?}. Account: {user_id, role_ids}."""
    d = request.get_json(silent=True) or {}
    try:
        if d.get('user_id'):
            orang = {int(d['user_id'])}
            tujuan = {next(iter(orang)): {int(i) for i in d.get('role_ids') or []}}
            gid = hak = mode = None
        else:
            r = _ambil(int(d.get('grup_id') or 0))
            if not r:
                return _salah('Grup tidak ditemukan', 404)
            gid, mode = r.id, d.get('mode') or None
            hak = None if d.get('hak') is None else {(str(k), str(h)) for k, h in d['hak']}
            if (mode and mode not in akses.MODE) or (hak and any(not akses.sah(k, h) for k, h in hak)):
                return _salah('Isian tidak dikenal')
            kini = {ur.user_id for ur in r.users}
            minta = kini if d.get('pengguna') is None else {int(i) for i in d['pengguna']}
            orang, tujuan = kini | minta, {}
    except (TypeError, ValueError):
        return _salah('Isian tidak dapat dibaca')
    grup = {r.id: r for r in Role.query.filter_by(is_active=True)}
    biasa = {}

    def isi(i, baru=False):
        k = (i, baru and i == gid)
        if k not in biasa:
            biasa[k] = akses_dampak.isi_grup(grup[i], *((hak, mode) if k[1] else ()))
        return biasa[k]

    perubahan = []
    for u in User.query.filter(User.id.in_(orang), User.is_active.is_(True), User.is_super_admin.is_(False)):
        lama = {ur.role_id for ur in u.roles if ur.role_id in grup}
        baru = (tujuan[u.id] & grup.keys()) if gid is None else (lama | {gid} if u.id in minta else lama - {gid})
        perubahan.append((u, [isi(i) for i in lama], [isi(i, True) for i in baru]))
    return jsonify(akses_dampak.hitung(perubahan))
