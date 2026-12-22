"""Temporary on/off switch for document approvals.

While it is off, purchase orders, purchase requisitions, sales orders and
stock documents are approved the moment they are submitted, through the same
code the Approve button runs. Payments, expenses, petty cash, leave and QC
release never read this switch.

Every doubt resolves to "approvals on": a missing, unreadable or
user-creatable setting row counts as on.
"""
import json

from models import db
from utils.timezone import get_local_now

KUNCI = 'approval_aktif'
CATATAN_OTOMATIS = 'Disetujui otomatis: persetujuan sedang dinonaktifkan'


def _baris():
    from models.settings import SystemSetting
    return SystemSetting.query.filter_by(setting_key=KUNCI).first()


def _isi(baris):
    # The generic settings endpoints can create editable rows under any key and
    # need far weaker permissions, so only a locked row is trusted.
    if not baris or baris.is_editable:
        return {}
    try:
        isi = json.loads(baris.setting_value or '{}')
    except (TypeError, ValueError):
        return {}
    return isi if isinstance(isi, dict) else {}


def persetujuan_aktif():
    return _isi(_baris()).get('aktif') is not False


def status_saklar():
    isi = _isi(_baris())
    return {'aktif': isi.get('aktif') is not False, 'riwayat': isi.get('riwayat') or []}


def ubah_saklar(aktif, user, alasan=None):
    """Flip the switch and keep who/when/why. Does not commit."""
    from models.settings import SystemSetting
    baris = _baris()
    riwayat = _isi(baris).get('riwayat') or []
    if not baris:
        baris = SystemSetting(setting_key=KUNCI, setting_category='security',
                              setting_name='Persetujuan dokumen aktif', data_type='json',
                              description='Diubah hanya lewat Konfigurasi Approval oleh super admin')
        db.session.add(baris)
    riwayat = [{'aktif': bool(aktif), 'oleh': user.username, 'alasan': alasan or None,
                'waktu': get_local_now().isoformat(timespec='seconds')}] + riwayat
    baris.is_editable = False
    baris.setting_value = json.dumps({'aktif': bool(aktif), 'riwayat': riwayat[:50]})
    baris.updated_by = user.id
    db.session.flush()


def setujui_otomatis(workflow, user_id):
    """Approve a just-submitted workflow when the switch is off.

    Returns True when it was approved. Does not commit, so a refusal (closed
    period) rolls the submission back together with it. The reviewer and
    approver stay empty: nobody checked the document, and the history says so.
    """
    if persetujuan_aktif():
        return False
    from routes.approval_workflow import selesaikan_persetujuan
    selesaikan_persetujuan(workflow, int(user_id), CATATAN_OTOMATIS, otomatis=True)
    return True
