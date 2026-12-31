"""Fill the Akses Grup matrix as a draft: what each role may do today, then the meeting result.

Only rows in role_access are written, and only for groups that have none yet. Modes,
members and permissions stay as they are, so nothing changes for any user until the
super admin switches a group on in Pengaturan > Akses Grup.

  python scripts/isi_akses_grup.py            shows what would be written
  python scripts/isi_akses_grup.py --simpan   writes it
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def rancang(rencana):
    """[(role or new name, rights)] for every active role without a matrix."""
    from models.user import Role
    from utils import akses
    peran = {r.name: r for r in Role.query.filter_by(is_active=True)}
    izin = {n: {rp.permission.name for rp in r.permissions if rp.permission} for n, r in peran.items()}
    modul = {x['kunci']: x['modul'] for x in akses.katalog()}
    hasil = []
    for nama in sorted(set(peran) | set(rencana)):
        if nama in peran and (peran[nama].akses or peran[nama].akses_mode != 'lama'):
            continue
        r = rencana.get(nama)
        if r:
            hilang = (set(r['cabut']) | set(r['lihat_saja'])) - set(modul)
            if hilang or not set(r['dari']) <= set(peran):
                raise SystemExit(f'{nama}: submenu {sorted(hilang)} atau peran {r["dari"]} tidak ada')
            hak = akses.hak_dari_izin(set().union(*(izin[d] for d in r['dari'])))
            hak = {(k, h) for k, h in hak if k not in r['cabut'] and modul.get(k) not in r['cabut_modul']
                   and (k not in r['lihat_saja'] or h == 'lihat')}
            hak |= {(k, 'lihat') for k in r['lihat_saja']} | {tuple(t) for t in r.get('tambah', [])}
        else:
            hak = akses.hak_dari_izin(izin[nama])
        hasil.append((peran.get(nama) or nama, {t for t in hak if akses.sah(*t)}))
    return hasil


def main(simpan):
    from app import create_app
    from models import db
    from models.user import Role
    from utils import akses
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'akses_meeting_2026_12_31.json')) as f:
        rencana = json.load(f)
    with create_app().app_context():
        for role, hak in rancang(rencana):
            baru = isinstance(role, str)
            nama = role if baru else role.name
            print(f"{nama}{' (grup baru)' if baru else ''}: {len({k for k, _h in hak})} submenu, {len(hak)} centang")
            if simpan:
                if baru:
                    role = Role(name=nama, description='Rancangan hasil meeting 31 Des 2026', is_active=True, akses_mode='lama')
                    db.session.add(role)
                    db.session.flush()
                akses.simpan_hak(role, hak)
        if simpan:
            db.session.commit()
        print('Tersimpan sebagai rancangan.' if simpan else 'Belum disimpan. Tambahkan --simpan untuk menulis.')


if __name__ == '__main__':
    main('--simpan' in sys.argv)
