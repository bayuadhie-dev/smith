"""Pemisahan tugas - pengaju tidak boleh menyetujui dokumennya sendiri.

Keputusan pemilik 2026-12-11:
    admin ikut kena       tidak ada pengecualian untuk super admin
    reviewer != approver  dengan saklar per jenis transaksi
    blokir keras          403, bukan peringatan

Yang paling penting diuji di sini adalah bagian admin: sebelum ini
`user_can_act_on()` memulangkan True di baris pertamanya untuk role 'admin',
dan `pr_approval.step_action()` serta route Izin melewatkan `is_super_admin`.
Jadi satu akun bisa mengajukan dan menyetujui sendiri di seluruh sistem, dan
kalau pengecualian itu bocor kembali, tes inilah yang menangkapnya.
"""
from datetime import date, datetime

import pytest


def _user(db_session, nama, super_admin=False):
    from models.user import User

    u = User(username=nama, email=f'{nama}@sod.test', full_name=nama.title(),
             is_active=True, is_super_admin=super_admin)
    u.set_password('Rahasia123!')
    db_session.add(u)
    db_session.commit()
    return u


def _token(client, u):
    r = client.post('/api/auth/login', json={'username': u.username,
                                             'password': 'Rahasia123!'})
    assert r.status_code == 200, r.get_json()
    return {'Authorization': f'Bearer {r.get_json()["access_token"]}'}


# ── Penolongnya sendiri ─────────────────────────────────────────────────────

def test_penolong_mengenali_pengaju_dari_beberapa_bidang():
    """Satu dokumen kadang punya lebih dari satu jejak pengaju.

    Biaya menyimpannya di `submitted_by` DAN `employee_id`; cukup salah
    satunya cocok untuk jadi pelanggaran.
    """
    from utils.sod import langgar_sendiri

    assert langgar_sendiri(7, [None, 7], 'Biaya X') is not None
    assert langgar_sendiri(7, [3, None], 'Biaya X') is None
    # Angka dalam bentuk teks tetap dikenali - get_jwt_identity() memulangkan str.
    assert langgar_sendiri('7', [7], 'Biaya X') is not None


def test_pengaju_kosong_bukan_pelanggaran():
    """Pengajuan kiosk tanpa akun tidak punya apa pun untuk dibandingkan."""
    from utils.sod import langgar_sendiri

    assert langgar_sendiri(7, None, 'Izin X') is None
    assert langgar_sendiri(7, [], 'Izin X') is None
    assert langgar_sendiri(7, [None, ''], 'Izin X') is None


# ── Workflow generik ────────────────────────────────────────────────────────

def _workflow(db_session, pengaju_id, reviewer_id=None, status='pending_approval'):
    from models.approval_workflow import ApprovalWorkflow

    w = ApprovalWorkflow(transaction_type='sod_test', transaction_id=1,
                         transaction_number='SOD-001', status=status,
                         current_step='approval' if status == 'pending_approval' else 'review',
                         submitted_by=pengaju_id, submitted_at=datetime.utcnow(),
                         reviewer_id=reviewer_id)
    db_session.add(w)
    db_session.commit()
    return w


def test_pengaju_tidak_bisa_review_dokumennya_sendiri(db_session):
    from utils.sod import langgar_workflow

    w = _workflow(db_session, pengaju_id=5, status='pending_review')
    assert langgar_workflow(w, 5, 'review') is not None
    assert langgar_workflow(w, 6, 'review') is None


def test_reviewer_tidak_bisa_menyetujui_tanpa_saklar(db_session):
    """Tanpa konfigurasi, aturannya BERLAKU - gagal ke sisi yang aman."""
    from utils.sod import langgar_workflow

    w = _workflow(db_session, pengaju_id=5, reviewer_id=6)
    assert langgar_workflow(w, 6, 'approval', None) is not None


def test_saklar_per_jenis_transaksi_membuka_reviewer_jadi_approver(db_session):
    from models.approval_workflow import ApprovalConfiguration
    from utils.sod import langgar_workflow

    w = _workflow(db_session, pengaju_id=5, reviewer_id=6)
    cfg = ApprovalConfiguration(transaction_type='sod_test', reviewer_roles=['x'],
                                approver_roles=['y'], is_active=True,
                                allow_reviewer_as_approver=True)
    db_session.add(cfg)
    db_session.commit()

    assert langgar_workflow(w, 6, 'approval', cfg) is None
    # Saklarnya cuma membuka aturan KEDUA - pengaju tetap tidak boleh.
    assert langgar_workflow(w, 5, 'approval', cfg) is not None


def test_approve_workflow_menolak_pengajunya_walau_super_admin(client, db_session):
    """Inti keputusan 2026-12-11: admin ikut kena.

    `user_can_act_on()` memulangkan True untuk role admin sebelum memeriksa
    apa pun, jadi tanpa pemeriksaan SoD terpisah, akun admin bisa menyetujui
    dokumen yang dia ajukan sendiri.
    """
    bos = _user(db_session, 'sodbos', super_admin=True)
    h = _token(client, bos)
    w = _workflow(db_session, pengaju_id=bos.id, status='pending_approval')

    r = client.post(f'/api/approval/workflows/{w.id}/approve', headers=h, json={})
    assert r.status_code == 403, r.get_json()
    assert 'Pemisahan tugas' in r.get_json()['error']

    db_session.refresh(w)
    assert w.status == 'pending_approval' and w.approver_id is None


def test_review_workflow_menolak_pengajunya_walau_super_admin(client, db_session):
    bos = _user(db_session, 'sodbos2', super_admin=True)
    h = _token(client, bos)
    w = _workflow(db_session, pengaju_id=bos.id, status='pending_review')

    r = client.post(f'/api/approval/workflows/{w.id}/review', headers=h, json={})
    assert r.status_code == 403
    assert 'Pemisahan tugas' in r.get_json()['error']

    db_session.refresh(w)
    assert w.status == 'pending_review' and w.reviewer_id is None


# ── Konfigurasi approval: sebelumnya hanya bisa dibaca ──────────────────────

def test_konfigurasi_bisa_dibuat_dan_diubah_dari_api(client, db_session):
    """Tabelnya cuma punya GET sampai 2026-12-11.

    Akibatnya saklar pemisahan tugas - dan seluruh daftar role per tahap -
    tidak bisa disetel kecuali lewat database, dan di VPS isinya nol baris.
    """
    from models.user import Role

    bos = _user(db_session, 'sodcfg', super_admin=True)
    db_session.add(Role(name='finance_manager', description='Manajer Finance'))
    db_session.commit()
    h = _token(client, bos)

    r = client.post('/api/approval/configurations', headers=h, json={
        'transaction_type': 'expense', 'require_review': False,
        'require_approval': True, 'approver_roles': ['finance_manager']})
    assert r.status_code == 201, r.get_json()
    cid = r.get_json()['id']
    assert r.get_json()['allow_reviewer_as_approver'] is False

    r = client.put(f'/api/approval/configurations/{cid}', headers=h,
                   json={'allow_reviewer_as_approver': True})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['allow_reviewer_as_approver'] is True

    # Jenis yang sama tidak boleh dua konfigurasi - gerbangnya memakai
    # .first(), jadi yang kedua akan diam-diam tidak pernah terpakai.
    r = client.post('/api/approval/configurations', headers=h, json={
        'transaction_type': 'expense', 'require_approval': True,
        'approver_roles': ['finance_manager']})
    assert r.status_code == 409


def test_role_yang_tidak_ada_ditolak(client, db_session):
    """Role salah ketik membuat gerbangnya menolak semua orang, dan pesannya
    cuma menyebut daftar role yang mustahil cocok."""
    bos = _user(db_session, 'sodcfg2', super_admin=True)
    h = _token(client, bos)

    r = client.post('/api/approval/configurations', headers=h, json={
        'transaction_type': 'payment', 'require_review': False,
        'require_approval': True, 'approver_roles': ['finace_manager']})
    assert r.status_code == 400
    assert 'tidak dikenal' in r.get_json()['error']


def test_tahap_dinyalakan_tanpa_role_ditolak(client, db_session):
    """Tahap tanpa role = dokumen yang mandek selamanya."""
    bos = _user(db_session, 'sodcfg3', super_admin=True)
    h = _token(client, bos)

    r = client.post('/api/approval/configurations', headers=h, json={
        'transaction_type': 'payment', 'require_review': True,
        'reviewer_roles': [], 'require_approval': False})
    assert r.status_code == 400
    assert 'kosong' in r.get_json()['error']


# ── Tujuh modul rawan ───────────────────────────────────────────────────────

def test_pr_tidak_bisa_disetujui_pengajunya_walau_super_admin(client, db_session):
    from models.purchasing import PurchaseRequisition

    bos = _user(db_session, 'sodpr', super_admin=True)
    h = _token(client, bos)
    pr = PurchaseRequisition(pr_number='PR-SOD-001', requested_by=bos.id,
                             request_date=date.today(), status='submitted')
    db_session.add(pr)
    db_session.commit()

    r = client.post(f'/api/purchasing/purchase-requisitions/{pr.id}/approve', headers=h, json={})
    assert r.status_code == 403, r.get_json()
    assert 'Pemisahan tugas' in r.get_json()['error']

    db_session.refresh(pr)
    assert pr.status == 'submitted'


def test_opname_tidak_bisa_disetujui_pembuatnya(client, db_session):
    """Opname satu-satunya jalur yang mengubah kuantitas stok tanpa dokumen
    pergerakan barang - menghitung dan menyetujui sendiri berarti stok bisa
    disesuaikan sendiri tanpa mata kedua."""
    from models.stock_opname import StockOpnameOrder

    bos = _user(db_session, 'sodopname', super_admin=True)
    h = _token(client, bos)
    o = StockOpnameOrder(opname_number='SO-SOD-001', scheduled_date=date.today(),
                         status='completed', created_by=bos.id)
    db_session.add(o)
    db_session.commit()

    r = client.put(f'/api/stock-opname/orders/{o.id}/approve', headers=h,
                   json={'create_adjustments': False})
    assert r.status_code == 403, r.get_json()
    assert 'Pemisahan tugas' in r.get_json()['error']

    db_session.refresh(o)
    assert o.status == 'completed'


def test_orang_lain_tetap_bisa_menyetujui(client, db_session):
    """Penjagaannya soal SIAPA, bukan memblokir approve secara umum."""
    from models.stock_opname import StockOpnameOrder

    pengaju = _user(db_session, 'sodstaf')
    penyetuju = _user(db_session, 'sodatasan', super_admin=True)
    h = _token(client, penyetuju)
    o = StockOpnameOrder(opname_number='SO-SOD-002', scheduled_date=date.today(),
                         status='completed', created_by=pengaju.id)
    db_session.add(o)
    db_session.commit()

    r = client.put(f'/api/stock-opname/orders/{o.id}/approve', headers=h,
                   json={'create_adjustments': False})
    assert r.status_code == 200, r.get_json()


def test_step_action_pr_berjenjang_menolak_pengajunya(db_session):
    """Jalur berjenjang melewatkan is_super_admin untuk pemeriksaan role,
    jadi SoD-nya harus diperiksa terpisah di situ juga."""
    from models.purchasing import PurchaseRequisition, PRApproval
    from utils import pr_approval

    bos = _user(db_session, 'sodprstep', super_admin=True)
    pr = PurchaseRequisition(pr_number='PR-SOD-002', requested_by=bos.id,
                             request_date=date.today(), status='submitted')
    db_session.add(pr)
    db_session.commit()
    db_session.add(PRApproval(pr_id=pr.id, approval_level=1, status='pending',
                              assigned_user_id=bos.id))
    db_session.commit()

    hasil, status = pr_approval.step_action(pr.id, 1, bos.id, 'approve')
    assert status == 403, hasil
    assert 'Pemisahan tugas' in hasil['error']

    # Menolak PR sendiri tidak dilarang - itu membatalkan dokumennya sendiri.
    hasil, status = pr_approval.step_action(pr.id, 1, bos.id, 'reject',
                                            rejection_reason='salah ketik')
    assert status == 200, hasil


def test_manager_tidak_bisa_menyetujui_izinnya_sendiri(client, db_session):
    """Kasus paling nyata: seorang manager mengajukan izin.

    Langkah pertama izin ditetapkan ke manager departemennya - kalau yang
    mengajukan adalah manager itu sendiri, dia lolos pemeriksaan
    `is_the_manager` dan tanpa SoD bisa menyetujui izinnya sendiri.
    """
    from models.hr import Department, Employee, StaffLeaveRequest

    bos = _user(db_session, 'sodmgr')
    dep = Department(name='Gudang SoD', code='SOD-WH')
    db_session.add(dep)
    db_session.commit()
    kar = Employee(employee_number='SOD-010', first_name='Pak', last_name='Manager',
                   full_name='Pak Manager', user_id=bos.id, department_id=dep.id,
                   hire_date=date.today(), status='active')
    db_session.add(kar)
    db_session.commit()

    izin = StaffLeaveRequest(
        request_number='LV-SOD-010', staff_name=kar.full_name, employee_id=kar.id,
        leave_type='annual', start_date=date.today(), end_date=date.today(),
        total_days=1, reason='uji SoD', status='pending',
        manager_status='pending', required_manager_id=kar.id)
    db_session.add(izin)
    db_session.commit()

    h = _token(client, bos)
    r = client.post(f'/api/staff-leave/manager-approve/{izin.id}', headers=h,
                    json={'decision': 'approved'})
    assert r.status_code == 403, r.get_json()
    assert 'Pemisahan tugas' in r.get_json()['error']

    db_session.refresh(izin)
    assert izin.manager_status == 'pending'


def test_izin_tidak_bisa_disetujui_pengajunya_sendiri(client, db_session):
    """Pengajunya Employee, bukan User - jadi harus dilacak lewat user_id-nya."""
    from models.hr import Department, Employee, StaffLeaveRequest

    bos = _user(db_session, 'sodizin', super_admin=True)
    dep = Department(name='Produksi SoD', code='SOD-PRD')
    db_session.add(dep)
    db_session.commit()
    kar = Employee(employee_number='SOD-001', first_name='Bos', last_name='SoD',
                   full_name='Bos SoD', user_id=bos.id, department_id=dep.id,
                   hire_date=date.today(), status='active')
    db_session.add(kar)
    db_session.commit()

    izin = StaffLeaveRequest(
        request_number='LV-SOD-001', staff_name=kar.full_name,
        employee_id=kar.id, leave_type='annual', start_date=date.today(),
        end_date=date.today(), total_days=1, reason='uji SoD',
        status='pending', manager_status='skipped')
    db_session.add(izin)
    db_session.commit()

    h = _token(client, bos)
    r = client.post(f'/api/staff-leave/approve/{izin.id}', headers=h, json={})
    assert r.status_code == 403, r.get_json()
    assert 'Pemisahan tugas' in r.get_json()['error']

    db_session.refresh(izin)
    assert izin.status == 'pending'
