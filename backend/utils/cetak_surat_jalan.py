"""Printing a delivery note: once freely, again only with a reason and an approval (Giwa, 2026-12-30).

Paper: 9.5 x 11 inch continuous paper is three-ply, so one page gives three copies. A4 has no
carbon, so the file carries three copies one after another.
"""
from io import BytesIO

from models import db
from models.document_management import Document, DocumentLog
from models.shipping import DeliveryNotePrint, ShippingOrder
from utils.timezone import get_local_now

KERTAS = {'9.5x11': 'surat_jalan_95x11', 'a4': 'surat_jalan'}
RANGKAP_A4 = 3
SETELAN_PENYETUJU = 'shipping.reprint_approvers'
PENYETUJU_BAWAAN = 'hizkia.wijaya'


class CetakError(ValueError):
    def __init__(self, pesan, status=400):
        super().__init__(pesan)
        self.status = status


def penyetuju():
    """Active users allowed to approve a reprint: usernames, comma separated, in the system settings."""
    from models.settings import SystemSetting
    from models.user import User
    s = SystemSetting.query.filter_by(setting_key=SETELAN_PENYETUJU).first()
    nama = [n.strip() for n in ((s.setting_value if s else None) or PENYETUJU_BAWAAN).split(',') if n.strip()]
    return User.query.filter(User.username.in_(nama), User.is_active.is_(True)).order_by(User.id).all()


def _nama(u):
    return ((u.full_name or u.username) if u else '') or ''


def _iso(t):
    return t.isoformat() if t else None


def _surat_jalan(shipping_id, kunci=False):
    q = ShippingOrder.query.filter_by(id=shipping_id)
    sj = (q.with_for_update().populate_existing() if kunci else q).first()
    if not sj:
        raise CetakError('Surat jalan tidak ditemukan', 404)
    return sj


def _sudah_dicetak(sj):
    return [c for c in sj.cetakan if c.status == 'dicetak']


def _permintaan(sj, *status):
    return next((c for c in reversed(sj.cetakan) if c.perubahan is None and c.status in status), None)


def ke_dict(c):
    return {'id': c.id, 'shipping_id': c.shipping_id, 'nomor': c.shipping_order.shipping_number,
            'pelanggan': c.shipping_order.customer.company_name if c.shipping_order.customer else None,
            'status': c.status, 'perubahan': [{k: b[k] for k in ('nama', 'lama', 'baru')} for b in c.perubahan] if c.perubahan else None,
            'cetakan_ke': c.cetakan_ke, 'kertas': c.kertas, 'alasan': c.alasan,
            'diminta_oleh': _nama(c.peminta), 'diminta_pada': _iso(c.diminta_pada),
            'diputus_oleh': _nama(c.pemutus), 'diputus_pada': _iso(c.diputus_pada), 'catatan': c.catatan,
            'dicetak_oleh': _nama(c.pencetak), 'dicetak_pada': _iso(c.dicetak_pada)}


def keadaan(shipping_id, user_id):
    from utils.ubah_surat_jalan import menunggu
    sj = _surat_jalan(shipping_id)
    cetak, ubah = _sudah_dicetak(sj), menunggu(sj)
    izin, tunggu = _permintaan(sj, 'disetujui'), _permintaan(sj, 'menunggu')
    orang = penyetuju()
    return {'sudah_dicetak': len(cetak), 'ubah_menunggu': ke_dict(ubah) if ubah else None,
            'boleh_cetak': sj.status != 'cancelled' and not ubah and (not cetak or izin is not None),
            'menunggu': ke_dict(tunggu) if tunggu else None, 'penyetuju': [_nama(u) for u in orang],
            'saya_penyetuju': any(u.id == int(user_id) for u in orang),
            'riwayat': [ke_dict(c) for c in reversed(sj.cetakan)]}


def _tempel(html, atas='', cap=''):
    """Small line at the top of every page, and a big faint word across it."""
    isi = ''
    if atas:
        isi += (f'<div style="position:fixed; top:2.5mm; left:0; width:100%; text-align:center; font:bold 8pt Arial, sans-serif; '
                f'color:#000;">{atas}</div>')
    if cap:
        isi += (f'<div style="position:fixed; top:110mm; left:0; width:100%; text-align:center; font:bold 60pt Arial, sans-serif; '
                f'color:#bbb; opacity:.45; transform:rotate(-25deg);">{cap}</div>')
    i = html.rfind('</body>')
    return html[:i] + isi + html[i:]


def pratinjau(shipping_id, kertas, user_id):
    from utils.document_generator import html_surat_jalan
    _cek_kertas(kertas)
    _t, _d, html = html_surat_jalan(_surat_jalan(shipping_id), KERTAS[kertas], user_id)
    return _tempel(html, cap='PRATINJAU')


def _cek_kertas(kertas):
    if kertas not in KERTAS:
        raise CetakError('Pilih ukuran kertasnya dulu')


def _pdf(html, kertas, ke):
    from weasyprint import HTML
    ulang = f'CETAK ULANG (cetakan ke-{ke})' if ke > 1 else ''
    if kertas == 'a4':
        lembar = [' &middot; '.join(x for x in (ulang, f'Rangkap {n} dari {RANGKAP_A4}') if x) for n in range(1, RANGKAP_A4 + 1)]
    else:
        lembar = [ulang]
    dok = [HTML(string=_tempel(html, atas=t)).render() for t in lembar]
    buf = BytesIO()
    dok[0].copy([p for d in dok for p in d.pages]).write_pdf(buf)
    buf.seek(0)
    return buf


def cetak(shipping_id, kertas, user_id):
    """(PDF, number) of the one print that is allowed now. Recorded only when the PDF was made."""
    from utils.default_templates import ensure_default_template
    from utils.document_generator import html_surat_jalan
    from utils.helpers import generate_number
    _cek_kertas(kertas)
    # Publishing a new default template commits, which would release the lock taken below.
    ensure_default_template(int(user_id), KERTAS[kertas])
    sj = _surat_jalan(shipping_id, kunci=True)
    if sj.status == 'cancelled':
        raise CetakError('Surat jalan yang sudah dibatalkan tidak bisa dicetak')
    from utils.ubah_surat_jalan import menunggu
    if menunggu(sj):
        raise CetakError('Masih ada perubahan yang menunggu persetujuan. Cetak setelah diputuskan.', 409)
    ke = len(_sudah_dicetak(sj)) + 1
    baris = None
    if ke > 1:
        baris = _permintaan(sj, 'disetujui')
        if not baris:
            raise CetakError(f'{sj.shipping_number} sudah dicetak. Untuk mencetak lagi, ajukan cetak ulang dengan alasannya.', 409)
    template, data, html = html_surat_jalan(sj, KERTAS[kertas], user_id)
    pdf = _pdf(html, kertas, ke)
    now = get_local_now()
    if not baris:
        baris = DeliveryNotePrint(shipping_order=sj)
        db.session.add(baris)
    baris.status, baris.cetakan_ke, baris.kertas = 'dicetak', ke, kertas
    baris.dicetak_oleh, baris.dicetak_pada = int(user_id), now

    # One document per delivery note, not a new number for every click.
    doc = Document.query.filter_by(document_type='surat_jalan', reference_type='shipping_order',
                                   reference_id=sj.id).order_by(Document.id.desc()).first()
    if not doc:
        doc = Document(document_number=generate_number('SJ', Document, 'document_number'), document_type='surat_jalan',
                       reference_type='shipping_order', reference_id=sj.id, created_by=int(user_id))
        db.session.add(doc)
    doc.document_title, doc.reference_number = f'Surat Jalan {sj.shipping_number}', sj.shipping_number
    doc.template_version_id, doc.document_data, doc.html_content = template.current_version_id, data, html
    doc.status, doc.print_count = 'printed', ke
    doc.last_printed_at, doc.printed_by = now, int(user_id)
    db.session.flush()
    db.session.add(DocumentLog(document_id=doc.id, activity_type='printed', user_id=int(user_id),
                               activity_description=f'{sj.shipping_number} dicetak, cetakan ke-{ke}'
                                                    + (f': {baris.alasan}' if baris.alasan else '')))
    db.session.commit()
    return pdf, sj.shipping_number


def _alasan(teks, nama):
    teks = (teks or '').strip()
    if len(teks) < 5:
        raise CetakError(f'{nama} belum diisi, tulis paling sedikit 5 huruf')
    return teks


def _kabari(orang, judul, isi, sj, url=None):
    """A failed notification must not undo a decision that is already saved."""
    from utils.send_notification import send_notification
    for uid in orang:
        if uid:
            try:
                send_notification(uid, judul, isi, category='shipping', priority='high',
                                  action_url=url or f'/app/shipping/orders/{sj.id}', reference_type='shipping_order', reference_id=sj.id)
            except Exception:
                db.session.rollback()


def ajukan(shipping_id, alasan, user_id):
    sj = _surat_jalan(shipping_id, kunci=True)
    if sj.status == 'cancelled':
        raise CetakError('Surat jalan yang sudah dibatalkan tidak bisa dicetak')
    if not _sudah_dicetak(sj):
        raise CetakError('Surat jalan ini belum pernah dicetak, langsung cetak saja')
    if _permintaan(sj, 'menunggu', 'disetujui'):
        raise CetakError('Cetak ulang surat jalan ini sudah diajukan', 409)
    alasan = _alasan(alasan, 'Alasan cetak ulang')
    # Whoever asks cannot approve their own request.
    orang = [u.id for u in penyetuju() if u.id != int(user_id)]
    if not orang:
        raise CetakError('Belum ada penyetuju cetak ulang yang aktif selain kamu. Hubungi admin sistem.', 409)
    c = DeliveryNotePrint(shipping_order=sj, status='menunggu', alasan=alasan, diminta_oleh=int(user_id), diminta_pada=get_local_now())
    db.session.add(c)
    db.session.commit()
    _kabari(orang, f'Cetak ulang {sj.shipping_number}', f'{_nama(c.peminta)} minta cetak ulang surat jalan. Alasan: {alasan}', sj,
            url='/app/shipping/cetak-ulang')
    return c


def putuskan(cid, setuju, catatan, user_id):
    c = DeliveryNotePrint.query.filter_by(id=cid).with_for_update().populate_existing().first()
    if not c:
        raise CetakError('Permintaan tidak ditemukan', 404)
    if int(user_id) not in [u.id for u in penyetuju()]:
        raise CetakError('Hanya penyetuju surat jalan yang bisa memutuskan', 403)
    if c.diminta_oleh == int(user_id):
        raise CetakError('Permintaan sendiri harus diputuskan orang lain', 403)
    if c.status != 'menunggu':
        raise CetakError('Permintaan ini sudah diputuskan', 409)
    c.catatan = (catatan or '').strip() or None if setuju else _alasan(catatan, 'Alasan penolakan')
    if setuju and c.perubahan:
        from utils.ubah_surat_jalan import terapkan
        terapkan(c)
    c.status = ('diterapkan' if c.perubahan else 'disetujui') if setuju else 'ditolak'
    c.diputus_oleh, c.diputus_pada = int(user_id), get_local_now()
    db.session.commit()
    sj = c.shipping_order
    hal, hasil = (('Perubahan', 'Surat jalan sudah diubah sesuai permintaan.') if c.perubahan
                  else ('Cetak ulang', 'Surat jalan bisa dicetak satu kali lagi.'))
    _kabari([c.diminta_oleh], f"{hal} {sj.shipping_number} {'disetujui' if setuju else 'ditolak'}",
            hasil if setuju else f'Alasan: {c.catatan}', sj)
    return c


def daftar():
    """Requests only, waiting ones first."""
    q = DeliveryNotePrint.query.filter(DeliveryNotePrint.diminta_pada.isnot(None))
    return q.order_by((DeliveryNotePrint.status != 'menunggu'), DeliveryNotePrint.id.desc()).limit(200).all()
