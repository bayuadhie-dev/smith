"""Read the frontend and list, per sidebar submenu, the read-only API calls its pages make.

A purchase order form needs the supplier list even for someone who may not open
the Suppliers menu. Those reads are kept in the catalog as "pendukung".
Usage: python3 scripts/akses/pendukung.py menu.json > pendukung.json
"""
import json, os, re, sys, collections, functools
SRC = os.path.join(os.path.dirname(__file__), '../../frontend/src')
menu = json.load(open(sys.argv[1]))

def resolve(base, imp):
    p = os.path.normpath(os.path.join(SRC, imp[2:]) if imp.startswith('@/') else os.path.join(os.path.dirname(base), imp))
    for c in (p, p + '.tsx', p + '.ts', p + '/index.tsx', p + '/index.ts'):
        if os.path.isfile(c): return c

@functools.lru_cache(None)
def read(p): return open(p, errors='ignore').read()

URL = re.compile(r"""[`'"](?:\$\{[^}]+\})?((?:/api)?/[a-z][a-z0-9-]+(?:/(?:[A-Za-z0-9_-]+|\$\{[^}]*\}))*)""")
def norm(u):
    u = re.sub(r'\$\{[^}]*\}', '*', u)
    return u if u.startswith('/api/') else '/api' + u

hooks = {}
for root, _, fs in os.walk(SRC):
    for f in fs:
        if not f.endswith('.ts') or 'test' in f: continue
        s = read(os.path.join(root, f))
        if 'builder.query' not in s: continue
        m = list(re.finditer(r'(\w+)\s*:\s*builder\.(query|mutation)', s))
        for a, b in zip(m, m[1:] + [None]):
            if a[2] != 'query': continue
            u = URL.search(s[a.end():b.start() if b else a.end() + 900])
            if u: hooks['use' + a[1][0].upper() + a[1][1:] + 'Query'] = norm(u[1])

SKIP = re.compile(r"/(components/Layout|store|contexts|workspace)/|/services/|/App\.tsx|/components/ui/|/hooks/useDocumentTitle|/hooks/useUrlState|/utils/axiosConfig")
@functools.lru_cache(None)
def calls(p, depth=0):
    s = read(p); out = {norm(u) for u in URL.findall(s)}
    out |= {hooks[h] for h in re.findall(r'\buse\w+Query\b', s) if h in hooks}
    if depth < 4:
        for i in re.findall(r"""(?:from|import\()\s*['"]((?:\.|@/)[^'"]+)['"]""", s):
            q = resolve(p, i)
            if q and not SKIP.search(q): out |= calls(q, depth + 1)
    return out

app = os.path.join(SRC, 'App.tsx'); s = read(app)
def file_of(imp, name=None):
    f = resolve(app, imp)
    if f and name and f.endswith(('/index.ts', '/index.tsx')):
        m = re.search(r"as %s \} from ['\"]([^'\"]+)" % name, read(f)) or re.search(r"\b%s\b[^\n]*from ['\"]([^'\"]+)" % name, read(f))
        if m: return resolve(f, m[1])
    return f
comp = {a: file_of(b) for a, b in re.findall(r"^import (\w+) from ['\"]([^'\"]+)['\"]", s, re.M)}
for a, b, tail in re.findall(r"const (\w+) = lazy\(\(\) => muat\(\(\) =>\s*import\(['\"]([^'\"]+)['\"]\)(.*)", s):
    n = re.search(r'default: \w+\.(\w+)', tail)
    comp[a] = file_of(b, n and n[1])
routes = re.findall(r'<Route path="([^"]+)" element=\{(.*?)\} ?/>', s)
hrefs = {m['href'].split('?')[0].replace('/app', '', 1).strip('/'): None for m in menu}
parents = {h for h in hrefs if any(k and k != h and k.startswith((h or '') + '/') for k in hrefs)}
out = collections.defaultdict(set); miss = []
for path, el in routes:
    own = max((h for h in hrefs if h and (path == h or h not in parents and path.startswith(h + '/'))), key=len, default=None)
    if not own: continue
    for c in re.findall(r'<(\w+)', el):
        f = comp.get(c)
        if f and not SKIP.search(f): out[own] |= calls(f)
        elif c not in ('AdminRoute', 'StaffAdminRoute', 'Navigate'): miss.append((path, c))
print(json.dumps({k: sorted(v) for k, v in sorted(out.items())}, indent=0))
print('hooks', len(hooks), 'menu tanpa halaman', [h for h in hrefs if h and h not in out], 'lewat', miss[:15], file=sys.stderr)
