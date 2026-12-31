"""Build backend/utils/akses_katalog.json from the sidebar, the page sources and peta.txt.

peta.txt: "/app/href | prefix prefix:GET exact$ ..." - the server functions each submenu owns.
Run after adding or renaming a submenu:
  node scripts/akses/baca_menu.cjs frontend/src/components/Layout/Sidebar.tsx /tmp/menu.json
  python3 scripts/akses/pendukung.py /tmp/menu.json > /tmp/pendukung.json
  python3 scripts/akses/buat_katalog.py /tmp/menu.json /tmp/pendukung.json
"""
import json, os, sys
D = os.path.dirname(os.path.abspath(__file__))
menu, pend = (json.load(open(p)) for p in sys.argv[1:3])
peta = {}
for l in open(D + '/peta.txt', encoding='utf-8'):
    if l.strip(): h, p = l.rstrip('\n').split(' | '); peta[h] = p.split()
khusus = lambda x: x['flags'] and 'butuhHarga' not in x['flags']      # super admin only
lama = [x['href'] for x in menu if x['href'] not in peta and not khusus(x)]
if lama: sys.exit(f'Submenu belum ada di peta.txt: {lama}')
UTAMA = {'/app/shipping/orders': 'Shipping', '/app/production/material-usages': 'Inventory'}
out = []
for x in menu:
    if khusus(x): continue
    modul = x['path'][0] if x['path'] else {'MAIN': 'Utama'}.get(x['g'], x['g'])
    if UTAMA.get(x['href'], modul) != modul: continue
    out.append({'kunci': x['href'].replace('/app/', '', 1) if x['href'] != '/app' else 'dashboard', 'href': x['href'], 'modul': modul,
                'bagian': ' > '.join(x['path'][1:]), 'nama': x['name'], 'pola': peta[x['href']],
                'syarat': sorted(set(x['perms'])), 'syarat_grup': x['show'] or [], 'butuh_harga': 'butuhHarga' in x['flags'],
                'pendukung': [u for u in pend.get(x['href'].split('?')[0].replace('/app', '', 1).strip('/'), []) if not u.startswith('/api/app/')]})
assert len({x['kunci'] for x in out}) == len(out)
json.dump(out, open(D + '/../../backend/utils/akses_katalog.json', 'w'), indent=1, ensure_ascii=False)
print(len(out), 'submenu')
