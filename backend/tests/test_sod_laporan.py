"""Laporan pemisahan tugas - dua bagian yang tidak boleh tertukar.

Kapabilitas = siapa BISA mengajukan sekaligus meloloskan.
Kejadian    = dokumen yang pengaju dan penyetujunya ternyata orang yang sama.

Yang paling mudah salah di laporan semacam ini: akun super admin terbaca
bersih. `is_super_admin` melewati seluruh RBAC, jadi akun itu memegang semua
wewenang tanpa satu pun baris di role_permissions - kalau laporannya hanya
melihat izin, akun paling berwenang di sistem justru tidak muncul.
"""
from datetime import date, datetime


def _izin(db_session, resource, action):
    from models.user import Permission

    nama = f'{resource}.{action}'
    p = Permission.query.filter_by(name=nama).first()
    if not p:
        p = Permission(name=nama, resource=resource, action=action, is_active=True)
        db_session.add(p)
        db_session.commit()
    return p


def _role(db_session, nama, izin):
    from models.user import Role, RolePermission

    r = Role(name=nama, is_active=True)
    db_session.add(r)
    db_session.commit()
    for resource, action in izin:
        db_session.add(RolePermission(role_id=r.id,
                                      permission_id=_izin(db_session, resource, action).id))
    db_session.commit()
    return r


def _akun(app, db_session, nama, roles=(), super_admin=False):
    from models.user import User, UserRole

    u = User(username=nama, email=f'{nama}@lap.test', full_name=nama.title(),
             password_hash=app.bcrypt.generate_password_hash('testpass123').decode('utf-8'),
             is_active=True, is_super_admin=super_admin)
    db_session.add(u)
    db_session.commit()
    for r in roles:
        db_session.add(UserRole(user_id=u.id, role_id=r.id))
    db_session.commit()
    return u


def _laporan(client, auth_headers):
    r = client.get('/api/sod/laporan', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


# ── Kapabilitas ─────────────────────────────────────────────────────────────

def test_rangkap_mengajukan_dan_meloloskan_terdeteksi(client, auth_headers, app, db_session):
    rangkap = _role(db_session, 'Rangkap PR',
                    [('purchase_requests', 'create'), ('purchase_requests', 'approve')])
    u = _akun(app, db_session, 'lapranckap', [rangkap])

    d = _laporan(client, auth_headers)
    baris = next(x for x in d['kapabilitas'] if x['user_id'] == u.id)
    b = next(x for x in baris['bentrok'] if x['resource'] == 'purchase_requests')
    assert b['aksi_mengajukan'] == ['create']
    assert b['aksi_meloloskan'] == ['approve']
    assert b['lewat_role'] == ['Rangkap PR']


def test_rangkap_lewat_dua_role_terpisah_tetap_terdeteksi(client, auth_headers, app, db_session):
    """Yang berbahaya justru yang tidak kelihatan dari satu role.

    Satu role memberi "buat", role lain memberi "setujui" - masing-masing
    terlihat wajar, gabungannya tidak.
    """
    a = _role(db_session, 'Staf Biaya', [('expense', 'create')])
    b = _role(db_session, 'Penyetuju Biaya', [('expense', 'approve')])
    u = _akun(app, db_session, 'lapduarole', [a, b])

    d = _laporan(client, auth_headers)
    baris = next(x for x in d['kapabilitas'] if x['user_id'] == u.id)
    bentrok = next(x for x in baris['bentrok'] if x['resource'] == 'expense')
    assert bentrok['lewat_role'] == ['Penyetuju Biaya', 'Staf Biaya']


def test_resource_berbeda_bukan_rangkap(client, auth_headers, app, db_session):
    """Membuat PR dan menyetujui Biaya itu dua jenis dokumen - bukan temuan."""
    r = _role(db_session, 'Lintas Modul',
              [('purchase_requests', 'create'), ('expense', 'approve')])
    u = _akun(app, db_session, 'laplintas', [r])

    d = _laporan(client, auth_headers)
    baris = [x for x in d['kapabilitas'] if x['user_id'] == u.id]
    assert baris == []


def test_hanya_meloloskan_bukan_rangkap(client, auth_headers, app, db_session):
    r = _role(db_session, 'Penyetuju Saja', [('expense', 'approve'), ('expense', 'view')])
    u = _akun(app, db_session, 'laployal', [r])

    d = _laporan(client, auth_headers)
    assert [x for x in d['kapabilitas'] if x['user_id'] == u.id] == []


def test_super_admin_dilaporkan_terpisah_bukan_dianggap_bersih(client, auth_headers,
                                                               app, db_session):
    """`is_super_admin` melewati seluruh RBAC - akun itu memegang semuanya.

    Tanpa bagian ini, akun paling berwenang di sistem tidak akan muncul di
    laporan pemisahan tugas sama sekali, karena tidak punya baris izin.
    """
    u = _akun(app, db_session, 'lapbos', super_admin=True)

    d = _laporan(client, auth_headers)
    assert u.id in [x['user_id'] for x in d['super_admin']]
    assert u.id not in [x['user_id'] for x in d['kapabilitas']]
    assert d['ringkasan']['akun_super_admin'] >= 1


# ── Kejadian ────────────────────────────────────────────────────────────────

def test_dokumen_yang_pengaju_dan_penyetujunya_sama_terdaftar(client, auth_headers,
                                                              app, db_session):
    from models.purchasing import PurchaseRequisition

    u = _akun(app, db_session, 'lapsendiri')
    db_session.add(PurchaseRequisition(pr_number='PR-LAP-001', requested_by=u.id,
                                       approved_by=u.id, request_date=date.today(),
                                       status='approved'))
    db_session.add(PurchaseRequisition(pr_number='PR-LAP-002', requested_by=u.id,
                                       approved_by=None, request_date=date.today(),
                                       status='submitted'))
    db_session.commit()

    d = _laporan(client, auth_headers)
    nomor = [k['nomor'] for k in d['kejadian'] if k['dokumen'] == 'Permintaan Pembelian']
    assert 'PR-LAP-001' in nomor
    # Yang belum disetujui siapa pun bukan kejadian.
    assert 'PR-LAP-002' not in nomor


def test_disetujui_orang_lain_bukan_kejadian(client, auth_headers, app, db_session):
    from models.purchasing import PurchaseRequisition

    a = _akun(app, db_session, 'lappengaju')
    b = _akun(app, db_session, 'lappenyetuju')
    db_session.add(PurchaseRequisition(pr_number='PR-LAP-003', requested_by=a.id,
                                       approved_by=b.id, request_date=date.today(),
                                       status='approved'))
    db_session.commit()

    d = _laporan(client, auth_headers)
    nomor = [k['nomor'] for k in d['kejadian']]
    assert 'PR-LAP-003' not in nomor


def test_review_sendiri_ikut_terhitung_terpisah_dari_approve(client, auth_headers,
                                                             app, db_session):
    from models.approval_workflow import ApprovalWorkflow

    u = _akun(app, db_session, 'lapreview')
    db_session.add(ApprovalWorkflow(
        transaction_type='expense', transaction_id=1, transaction_number='WF-LAP-001',
        status='pending_approval', submitted_by=u.id, reviewer_id=u.id,
        submitted_at=datetime.utcnow()))
    db_session.commit()

    d = _laporan(client, auth_headers)
    baris = [k for k in d['kejadian'] if k['nomor'] == 'WF-LAP-001']
    assert [k['tahap'] for k in baris] == ['di-review']


def test_izin_dicocokkan_lewat_akun_karyawannya(client, auth_headers, app, db_session):
    """Pengaju izin itu Employee, penyetujunya User - harus lewat user_id."""
    from models.hr import Employee, StaffLeaveRequest

    u = _akun(app, db_session, 'lapizin')
    kar = Employee(employee_number='LAP-001', first_name='Lap', last_name='Izin',
                   full_name='Lap Izin', user_id=u.id, hire_date=date.today(),
                   status='active')
    db_session.add(kar)
    db_session.commit()
    db_session.add(StaffLeaveRequest(
        request_number='LV-LAP-001', staff_name=kar.full_name, employee_id=kar.id,
        leave_type='annual', start_date=date.today(), end_date=date.today(),
        total_days=1, reason='uji', status='approved', approved_by=u.id))
    db_session.commit()

    d = _laporan(client, auth_headers)
    assert 'LV-LAP-001' in [k['nomor'] for k in d['kejadian'] if k['dokumen'] == 'Izin']


def test_modul_yang_tidak_bisa_diperiksa_disebut(client, auth_headers):
    """Laporan yang diam soal cakupannya terbaca seolah semuanya diperiksa."""
    d = _laporan(client, auth_headers)
    assert len(d['tidak_terperiksa']) >= 3
    assert all(x.get('sebab') for x in d['tidak_terperiksa'])
