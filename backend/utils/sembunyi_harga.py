"""Harga dan nilai barang hanya untuk yang memegang izin `harga.lihat`.

Presiden Direktur 2026-12-14: gudang tidak boleh melihat nilai harga. Diputuskan
pemilik di hari yang sama: TERTUTUP untuk semua akun kecuali yang diberi izin,
dan yang ditutup seluruh rupiah barang - harga beli (PO, penerimaan, faktur
pembelian), harga pokok & nilai persediaan, HPP, harga jual & nilai pengiriman.
Kuantitas tetap terlihat semua.

Kenapa satu penyaring jawaban, bukan tambal per route: harga muncul di sekitar
15 berkas route yang bisa dibuka gudang (dan akan muncul di modul berikutnya).
Menambal satu per satu pasti ada yang terlewat - dan yang terlewat itulah yang
membocorkan harga. Penyaring ini membuang kolom harganya dari SETIAP jawaban
JSON, jadi modul baru ikut tertutup tanpa diingat.

Kolom dibuang, bukan dinolkan: angka 0 di layar akan terbaca "harganya nol",
dan itu kebohongan. Layar membaca ketiadaan kolomnya lalu menampilkan "—".

Super admin selalu melihat, sama seperti require_permission.

Yang dikecualikan: modul uang milik karyawan sendiri (biaya, reimbursement,
kas kecil, gaji, cuti) - di sana "amount" adalah uang yang ia ajukan sendiri,
bukan harga barang - dan setelan/autentikasi.
"""
import re
import json

from flask import g, request

IZIN = 'harga.lihat'

# Nama kolom yang berisi rupiah barang.
KOLOM = frozenset({
    'unit_cost', 'cost_per_unit', 'unit_price', 'price', 'harga', 'harga_satuan',
    'total_value', 'total_cost', 'total_price', 'line_total', 'subtotal',
    'tax_amount', 'total_amount', 'grand_total', 'amount', 'hpp', 'cogs',
    'standard_cost', 'average_cost', 'avg_cost', 'cost', 'nilai',
    'nilai_persediaan', 'stock_value', 'inventory_value', 'selling_price',
    'purchase_price', 'last_price', 'price_list', 'discount_amount',
    'ppn_amount', 'dpp', 'value_idr', 'total_idr', 'base_price',
})
# Akhiran yang selalu berarti uang - menangkap kolom baru tanpa didaftar.
AKHIRAN = ('_price', '_cost', '_amount', '_harga', '_nilai')
AWALAN = ('harga_', 'nilai_')

DIKECUALIKAN = (
    '/api/auth', '/api/expenses', '/api/petty-cash', '/api/hr', '/api/attendance',
    '/api/staff-leave', '/api/settings', '/api/notifications', '/api/pengawasan',
    '/api/email',
)


def _kolom_harga(k):
    k = str(k).lower()
    return k in KOLOM or k.endswith(AKHIRAN) or k.startswith(AWALAN)


# 'value' terlalu umum untuk dibuang begitu saja - dipakai pilihan dropdown
# {value,label}, setelan sistem, grafik. Ia berarti UANG kalau berdampingan
# dengan kuantitas: ringkasan stok {total_on_hand, value}, kelas ABC
# {count, value}, barang teratas {quantity, value}.
SAUDARA_KUANTITAS = frozenset({'qty', 'quantity', 'count', 'uom', 'on_hand', 'total_on_hand',
                               'total_qty', 'total_quantity', 'total_available'})


def saring(isi):
    """Buang kolom harga dari dict/list bersarang. Mengembalikan salinan."""
    if isinstance(isi, dict):
        uang_value = any(str(k).lower() in SAUDARA_KUANTITAS for k in isi)
        return {k: saring(v) for k, v in isi.items()
                if not _kolom_harga(k) and not (uang_value and str(k).lower() == 'value')}
    if isinstance(isi, list):
        return [saring(v) for v in isi]
    return isi


def boleh_lihat_harga(user):
    if user is None:
        return False
    if getattr(user, 'is_super_admin', False):
        return True
    from utils.auth_decorators import _get_user_permissions
    return IZIN in _get_user_permissions(user)


def _pengguna_saat_ini():
    """User dari JWT, atau None kalau permintaan ini tidak membawa token sah."""
    if hasattr(g, '_harga_user'):
        return g._harga_user
    user = None
    try:
        from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request
        verify_jwt_in_request(optional=True)
        uid = get_jwt_identity()
        if uid is not None:
            from models import db
            from models.user import User
            user = db.session.get(User, int(uid))
    except Exception:
        user = None
    g._harga_user = user
    return user


# Dokumen cetak disimpan sebagai HTML jadi (angka sudah tertanam), jadi
# penyaring JSON tidak bisa membuang harganya. Jenis yang memuat rupiah
# ditolak utuh untuk akun tanpa izin; SJ, SPK, GRN, permintaan & pemindahan
# barang tetap bisa dicetak.
DOKUMEN_BERHARGA = frozenset({'purchase_order', 'purchase_order_fx', 'invoice', 'purchase_invoice',
                              'three_way_match', 'sales_order', 'kwitansi', 'kwitansi_faktur', 'kwitansi_proforma', 'quotation', 'proforma_invoice'})
_JALUR_DOK_ID = re.compile(r'^/api/documents/(\d+)/(preview|pdf|excel|print)/?$')
_JALUR_DOK_BUAT = re.compile(
    r'^/api/documents/(generate-kwitansi-from-(invoice|proforma)|generate-from-(quotation|purchase-order|invoice|purchase-invoice|three-way-match|payment)'
    r'|generate-sales-order|generate-proforma|purchase-invoice)/\d+')


def _dokumen_berharga():
    """True bila permintaan ini membuka/membuat dokumen cetak yang memuat harga."""
    path = request.path
    if _JALUR_DOK_BUAT.match(path):
        return True
    m = _JALUR_DOK_ID.match(path)
    if not m:
        return False
    from models import db
    from models.document_management import Document
    doc = db.session.get(Document, int(m.group(1)))
    return bool(doc and doc.document_type in DOKUMEN_BERHARGA)


def pasang(app):
    @app.before_request
    def _tolak_cetak_berharga():
        if not request.path.startswith('/api/documents/') or request.method == 'OPTIONS':
            return None
        try:
            if not _dokumen_berharga():
                return None
            user = _pengguna_saat_ini()
            if user is None or boleh_lihat_harga(user):
                return None  # tanpa token: route-nya sendiri menjawab 401
        except Exception:
            app.logger.exception('Gerbang cetak harga gagal - cetakan ditahan')
        from flask import jsonify
        r = jsonify({'error': 'Dokumen ini memuat harga. Akun Anda tidak punya izin '
                              '"Lihat Harga & Nilai" - minta ke admin bila perlu.'})
        r.status_code = 403
        return r

    @app.after_request
    def _sembunyikan_harga(resp):
        try:
            if not request.path.startswith('/api/') or request.path.startswith(DIKECUALIKAN):
                return resp
            if resp.mimetype != 'application/json' or resp.direct_passthrough:
                return resp
            user = _pengguna_saat_ini()
            # Tanpa token: route-nya sendiri sudah menolak (401). Yang publik
            # (pengawasan ethanol) dikecualikan di atas.
            if user is None or boleh_lihat_harga(user):
                return resp
            data = resp.get_json(silent=True)
            if data is None:
                return resp
            resp.set_data(json.dumps(saring(data), default=str))
            resp.headers['X-Harga-Disembunyikan'] = '1'
        except Exception:
            # Penyaring tidak boleh menjatuhkan jawaban yang sah - tapi juga
            # tidak boleh diam-diam meloloskan harga. Gagal = jawaban kosong.
            from flask import jsonify
            app.logger.exception('Penyaring harga gagal - jawaban ditahan')
            r = jsonify({'error': 'Data tidak bisa ditampilkan. Hubungi admin.'})
            r.status_code = 500
            return r
        return resp
