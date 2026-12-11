"""Laporan pemisahan tugas - siapa BISA, dan apa yang SUDAH terjadi.

Dua bagian, dan bedanya penting:

1. KAPABILITAS - akun yang izinnya memungkinkan mengajukan sekaligus
   meloloskan jenis dokumen yang sama. Ini risiko, bukan pelanggaran: sejak
   2026-12-11 `utils/sod.py` memblokir orang yang sama di dokumen yang sama.
   Yang dilaporkan di sini rangkap wewenangnya, yang tetap perlu diketahui
   manajemen karena penjagaan runtime hanya menahan dokumen per dokumen.

2. KEJADIAN - dokumen yang pengaju dan penyetujunya benar-benar orang yang
   sama. Ini bukan risiko, ini sudah terjadi. Sebagian besar berasal dari
   sebelum 2026-12-11 waktu tidak ada apa pun yang mencegahnya.

Super admin dilaporkan terpisah dan tidak dihitung sebagai satu temuan biasa:
`is_super_admin` melewati seluruh RBAC, jadi akun itu memegang SEMUA wewenang
di semua modul sekaligus. Menampilkannya sebagai satu baris konflik per modul
akan mengubur kenyataan bahwa akun itu memegang semuanya.

Laporannya membaca, tidak pernah menulis.
"""
from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from models import db
from models.user import Permission, Role, RolePermission, User, UserRole
from utils.auth_decorators import require_permission

sod_bp = Blueprint('sod_report', __name__)

# Aksi yang MEMULAI dokumen - orang yang memegang ini bisa memunculkan
# transaksi ke dalam sistem.
AKSI_MENGAJUKAN = {
    'create', 'edit', 'submit', 'convert', 'adjust', 'process',
    'dispatch', 'transfer', 'replenish', 'schedule', 'release',
}
# Aksi yang MELOLOSKAN dokumen - orang yang memegang ini bisa membuat
# transaksi berlaku: disetujui, terjurnal, terbayar, terkirim, selesai.
AKSI_MELOLOSKAN = {
    'approve', 'replenish_approve', 'post', 'pay', 'confirm',
    'ship', 'complete', 'receive',
}


def _izin_per_role():
    """{role_id: [(resource, action, nama_izin)]} sekali jalan, bukan per user."""
    baris = (db.session.query(RolePermission.role_id, Permission.resource,
                              Permission.action, Permission.name)
             .join(Permission, RolePermission.permission_id == Permission.id)
             .filter(Permission.is_active.is_(True))
             .all())
    hasil = {}
    for role_id, resource, action, nama in baris:
        hasil.setdefault(role_id, []).append((resource, action, nama))
    return hasil


def _kapabilitas():
    """Akun yang bisa mengajukan DAN meloloskan jenis dokumen yang sama."""
    izin_role = _izin_per_role()
    nama_role = {r.id: r.name for r in Role.query.all()}

    peran_user = {}
    for ur in UserRole.query.all():
        peran_user.setdefault(ur.user_id, []).append(ur.role_id)

    temuan, super_admin = [], []
    for u in User.query.filter_by(is_active=True).order_by(User.username).all():
        if getattr(u, 'is_super_admin', False):
            # Dilaporkan terpisah - lihat catatan di kepala berkas.
            super_admin.append({'user_id': u.id, 'username': u.username,
                                'full_name': u.full_name})
            continue

        # Per resource: aksi apa saja yang dipegang, dan lewat role mana.
        mengajukan, meloloskan = {}, {}
        for role_id in peran_user.get(u.id, []):
            for resource, action, _nama in izin_role.get(role_id, []):
                if action in AKSI_MENGAJUKAN:
                    mengajukan.setdefault(resource, {}).setdefault(action, set()).add(role_id)
                elif action in AKSI_MELOLOSKAN:
                    meloloskan.setdefault(resource, {}).setdefault(action, set()).add(role_id)

        bentrok = []
        for resource in sorted(set(mengajukan) & set(meloloskan)):
            role_ids = set()
            for peta in (mengajukan[resource], meloloskan[resource]):
                for ids in peta.values():
                    role_ids |= ids
            bentrok.append({
                'resource': resource,
                'aksi_mengajukan': sorted(mengajukan[resource]),
                'aksi_meloloskan': sorted(meloloskan[resource]),
                'lewat_role': sorted(nama_role.get(i, str(i)) for i in role_ids),
            })

        if bentrok:
            temuan.append({
                'user_id': u.id, 'username': u.username, 'full_name': u.full_name,
                'bentrok': bentrok,
            })

    return temuan, super_admin


# Dokumen yang punya jejak pengaju DAN penyetuju di baris yang sama. Hanya
# yang benar-benar menyimpan keduanya - modul yang tidak menyimpan pengajunya
# tidak bisa diperiksa dan TIDAK dihitung bersih (lihat `tidak_terperiksa`).
def _kejadian(batas=200):
    hasil = []

    def tambah(label, baris):
        for d in baris:
            d['dokumen'] = label
            hasil.append(d)

    from models.approval_workflow import ApprovalWorkflow
    from models.expense import Expense, Reimbursement
    from models.hr import Employee, StaffLeaveRequest
    from models.petty_cash import PettyCashReplenishment, PettyCashTransaction
    from models.purchasing import PurchaseRequisition
    from models.stock_opname import StockOpnameOrder

    nama_user = {u.id: (u.full_name or u.username) for u in User.query.all()}

    def baris(q, nomor, pengaju, penyetuju, tahap='disetujui'):
        keluar = []
        for d in q.limit(batas).all():
            keluar.append({
                'nomor': getattr(d, nomor, None),
                'tahap': tahap,
                'oleh': nama_user.get(getattr(d, pengaju), f'user {getattr(d, pengaju)}'),
                'user_id': getattr(d, pengaju),
            })
        return keluar

    W = ApprovalWorkflow
    tambah('Workflow Approval', baris(
        W.query.filter(W.submitted_by.isnot(None), W.approver_id == W.submitted_by),
        'transaction_number', 'submitted_by', 'approver_id'))
    tambah('Workflow Approval (review)', baris(
        W.query.filter(W.submitted_by.isnot(None), W.reviewer_id == W.submitted_by),
        'transaction_number', 'submitted_by', 'reviewer_id', tahap='di-review'))

    P = PurchaseRequisition
    tambah('Permintaan Pembelian', baris(
        P.query.filter(P.requested_by.isnot(None), P.approved_by == P.requested_by),
        'pr_number', 'requested_by', 'approved_by'))

    E = Expense
    tambah('Biaya', baris(
        E.query.filter(E.submitted_by.isnot(None), E.approved_by == E.submitted_by),
        'expense_number', 'submitted_by', 'approved_by'))

    R = Reimbursement
    tambah('Reimbursement', baris(
        R.query.filter(R.submitted_by.isnot(None), R.approved_by == R.submitted_by),
        'reimbursement_number', 'submitted_by', 'approved_by'))

    T = PettyCashTransaction
    tambah('Kas Kecil', baris(
        T.query.filter(T.created_by.isnot(None), T.approved_by == T.created_by),
        'number', 'created_by', 'approved_by'))

    RP = PettyCashReplenishment
    tambah('Pengisian Kas Kecil', baris(
        RP.query.filter(RP.created_by.isnot(None), RP.approved_by == RP.created_by),
        'number', 'created_by', 'approved_by'))

    O = StockOpnameOrder
    tambah('Stok Opname', baris(
        O.query.filter(O.created_by.isnot(None), O.approved_by == O.created_by),
        'opname_number', 'created_by', 'approved_by'))

    # Izin pengajunya Employee, jadi harus lewat user_id karyawannya.
    L = StaffLeaveRequest
    izin = (L.query.join(Employee, L.employee_id == Employee.id)
            .filter(L.approved_by.isnot(None),
                    Employee.user_id.isnot(None),
                    L.approved_by == Employee.user_id)
            .limit(batas).all())
    tambah('Izin', [{
        'nomor': d.request_number, 'tahap': 'disetujui',
        'oleh': nama_user.get(d.approved_by, f'user {d.approved_by}'),
        'user_id': d.approved_by,
    } for d in izin])

    return hasil


# Modul yang tidak menyimpan pengajunya sama sekali tidak bisa diperiksa.
# Disebut terang-terangan: laporan yang diam soal ini terbaca seolah seluruh
# sistem sudah diperiksa.
TIDAK_TERPERIKSA = [
    {'dokumen': 'Purchase Order',
     'sebab': 'baris PO menyimpan created_by, tapi approve-nya lewat Workflow '
              'Approval - sudah terhitung di baris Workflow Approval'},
    {'dokumen': 'DCC, Maintenance, Payroll, Training, Aset',
     'sebab': 'approve-nya ada tapi pengajunya tidak disimpan di baris yang '
              'sama, jadi tidak ada yang bisa dibandingkan'},
    {'dokumen': 'Tutup Batch dan Tutup SPK',
     'sebab': 'tidak punya pengaju - yang menutup mengisi angkanya sendiri; '
              'pemisahannya ada di Material Issue dan QC, bukan di sini'},
]


@sod_bp.route('/laporan', methods=['GET'])
@jwt_required()
@require_permission('settings.view')
def laporan():
    """Laporan pemisahan tugas. Membaca saja."""
    batas = min(request.args.get('batas', 200, type=int), 1000)
    kapabilitas, super_admin = _kapabilitas()
    kejadian = _kejadian(batas)

    per_dokumen = {}
    for k in kejadian:
        per_dokumen[k['dokumen']] = per_dokumen.get(k['dokumen'], 0) + 1

    return jsonify({
        'kapabilitas': kapabilitas,
        'super_admin': super_admin,
        'kejadian': kejadian,
        'kejadian_per_dokumen': [{'dokumen': k, 'jumlah': v}
                                 for k, v in sorted(per_dokumen.items())],
        'tidak_terperiksa': TIDAK_TERPERIKSA,
        'ringkasan': {
            'akun_rangkap': len(kapabilitas),
            'akun_super_admin': len(super_admin),
            'kejadian': len(kejadian),
            'dibatasi': len(kejadian) >= batas,
        },
        'aksi': {
            'mengajukan': sorted(AKSI_MENGAJUKAN),
            'meloloskan': sorted(AKSI_MELOLOSKAN),
        },
    }), 200
