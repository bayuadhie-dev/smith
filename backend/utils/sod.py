"""Segregation of Duties - orang yang mengajukan tidak boleh menyetujui.

Keputusan pemilik 2026-12-11:

    admin ikut kena        tidak ada pengecualian untuk super admin. Sampai
                           sebelum ini `user_can_act_on()` memulangkan True di
                           baris pertamanya untuk role 'admin', jadi satu akun
                           bisa menembus apa pun.
    reviewer != approver   yang me-review tahap pertama tidak boleh menyetujui
                           tahap kedua, dengan saklar per jenis transaksi
                           (`ApprovalConfiguration.allow_reviewer_as_approver`)
                           untuk dokumen yang orangnya memang cuma satu.
    blokir keras           ditolak 403, bukan peringatan yang boleh dilewati.

Kenapa penolong terpisah dan bukan dekorator: approve di sistem ini bukan satu
gerbang - ada 28 berkas route yang punya approve-nya sendiri, dan bidang
pengajunya beda-beda (`requested_by`, `submitted_by`, `created_by`, dan di Izin
malah `employee_id` yang menunjuk Employee, bukan User). Jadi yang dibagi
pemeriksaannya, sementara tiap route tetap menyebut sendiri siapa pengajunya.

Tiap fungsi memulangkan PESAN kalau dilanggar dan None kalau aman - bukan
melempar exception, karena route-route itu membungkus badannya dengan
`except Exception` yang akan mengubah pelanggaran SoD jadi 500.
"""


def _himpunan(nilai):
    """Kumpulan id user yang dianggap pengaju, tanpa None dan tanpa kembar."""
    if not isinstance(nilai, (list, tuple, set, frozenset)):
        nilai = [nilai]
    hasil = set()
    for x in nilai:
        if x is None or x == '':
            continue
        try:
            hasil.add(int(x))
        except (TypeError, ValueError):
            continue
    return hasil


def id_user_employee(employee_id):
    """User id milik seorang Employee, atau None.

    Izin dan Kas Kecil menyimpan pengajunya sebagai Employee. Karyawan yang
    belum punya akun memulangkan None, dan itu bukan pelanggaran - tidak ada
    akun yang bisa dibandingkan.
    """
    if not employee_id:
        return None
    from models import db
    from models.hr import Employee

    karyawan = db.session.get(Employee, int(employee_id))
    return karyawan.user_id if karyawan else None


def langgar_sendiri(pelaku_id, pengaju, dokumen, tindakan='menyetujui'):
    """Pesan kalau `pelaku_id` termasuk pengajunya, None kalau aman.

    `pengaju` boleh satu id atau beberapa - satu dokumen kadang punya lebih
    dari satu jejak pengaju (mis. Biaya punya `submitted_by` DAN `employee_id`),
    dan cukup salah satunya cocok untuk jadi pelanggaran.
    """
    pelaku = _himpunan(pelaku_id)
    if not pelaku:
        return None
    if pelaku & _himpunan(pengaju):
        return (f'Pemisahan tugas: {dokumen} ini Anda sendiri yang mengajukan, '
                f'jadi tidak boleh Anda yang {tindakan}. Minta orang lain yang '
                f'berwenang.')
    return None


def langgar_workflow(workflow, pelaku_id, tahap, config=None):
    """Pemeriksaan SoD untuk ApprovalWorkflow - dua aturan sekaligus.

    `tahap` 'review' atau 'approval'. Jalur tautan email memakai
    review_core/approve_core yang sama, jadi ikut terjaga tanpa tambahan.
    """
    pesan = langgar_sendiri(
        pelaku_id, workflow.submitted_by,
        f'Dokumen {workflow.transaction_number or workflow.transaction_type}',
        'me-review' if tahap == 'review' else 'menyetujui')
    if pesan:
        return pesan

    if tahap != 'approval':
        return None

    # Saklarnya per jenis transaksi. Tanpa konfigurasi = aturannya berlaku:
    # gagal ke sisi yang aman, sama seperti pemeriksaan role di
    # user_can_act_on() yang juga menolak kalau konfigurasinya belum ada.
    boleh = bool(config is not None and getattr(config, 'allow_reviewer_as_approver', False))
    if boleh:
        return None

    if _himpunan(pelaku_id) & _himpunan(workflow.reviewer_id):
        return ('Pemisahan tugas: Anda yang me-review dokumen ini, jadi '
                'persetujuannya harus orang lain. Kalau jenis transaksi ini '
                'memang hanya ditangani satu orang, nyalakan '
                '"reviewer boleh menyetujui" di Konfigurasi Approval.')
    return None
