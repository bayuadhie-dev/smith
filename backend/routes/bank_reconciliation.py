"""
Bank Reconciliation (2026-09-17) - closes a real SAP FI gap: previously
zero code anywhere matched GL cash/bank postings against actual bank
mutations. Import a bank statement (CSV/Excel export), then manually match
each line against the AccountingEntry that recorded it internally.

Matching is deliberately manual, not auto-applied - a suggested candidate
list is offered (same account, amount, +/-3 days) but the user confirms
each match explicitly, same spirit as this project's other "warn, don't
silently decide" patterns.
"""
import csv
import io
from datetime import datetime, timedelta

import openpyxl
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity

from models import db
from models.finance import Account, AccountingEntry, BankStatement, BankStatementLine
from utils.auth_decorators import require_permission
from utils.timezone import get_local_now

bank_reconciliation_bp = Blueprint('bank_reconciliation', __name__)


def _parse_date(value):
    if value is None or value == '':
        return None
    if isinstance(value, datetime):
        return value.date()
    if hasattr(value, 'year') and hasattr(value, 'month'):  # already a date
        return value
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
        try:
            return datetime.strptime(str(value).strip(), fmt).date()
        except ValueError:
            continue
    return None


def _to_amount(value):
    if value is None or value == '':
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    cleaned = str(value).strip().replace('.', '').replace(',', '.') if ',' in str(value) else str(value).strip().replace(',', '')
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def _parse_rows(file_storage):
    """Accepts .csv or .xlsx. Expected columns (case-insensitive header
    match, order doesn't matter): tanggal/date, keterangan/description,
    debit, kredit/credit — OR a single signed mutasi/amount column."""
    filename = (file_storage.filename or '').lower()
    rows = []

    if filename.endswith('.csv'):
        text = file_storage.read().decode('utf-8-sig', errors='ignore')
        reader = csv.reader(io.StringIO(text))
        raw_rows = list(reader)
    elif filename.endswith(('.xlsx', '.xls')):
        wb = openpyxl.load_workbook(io.BytesIO(file_storage.read()), data_only=True)
        ws = wb.active
        raw_rows = [list(r) for r in ws.iter_rows(values_only=True)]
    else:
        raise ValueError('File harus berformat .csv, .xlsx, atau .xls')

    if not raw_rows:
        return rows

    header = [str(h or '').strip().lower() for h in raw_rows[0]]

    def col_index(*names):
        for name in names:
            if name in header:
                return header.index(name)
        return None

    idx_date = col_index('tanggal', 'date', 'tgl')
    idx_desc = col_index('keterangan', 'description', 'deskripsi', 'uraian')
    idx_ref = col_index('referensi', 'reference', 'no. referensi', 'reference_number')
    idx_debit = col_index('debit', 'debet')
    idx_credit = col_index('kredit', 'credit')
    idx_amount = col_index('mutasi', 'amount', 'jumlah')

    if idx_date is None:
        raise ValueError("Kolom tanggal ('Tanggal'/'Date') tidak ditemukan di baris header")
    if idx_amount is None and idx_debit is None and idx_credit is None:
        raise ValueError("Butuh kolom 'Debit'+'Kredit', atau 1 kolom 'Mutasi'/'Amount' bertanda +/-")

    for r in raw_rows[1:]:
        if not r or all(c is None or str(c).strip() == '' for c in r):
            continue
        line_date = _parse_date(r[idx_date]) if idx_date < len(r) else None
        if not line_date:
            continue

        if idx_amount is not None:
            amount = _to_amount(r[idx_amount]) if idx_amount < len(r) else 0.0
        else:
            debit = _to_amount(r[idx_debit]) if idx_debit is not None and idx_debit < len(r) else 0.0
            credit = _to_amount(r[idx_credit]) if idx_credit is not None and idx_credit < len(r) else 0.0
            amount = credit - debit  # convention: credit(in) positive, debit(out) negative

        if amount == 0:
            continue

        rows.append({
            'line_date': line_date,
            'description': (str(r[idx_desc]).strip() if idx_desc is not None and idx_desc < len(r) and r[idx_desc] is not None else None),
            'reference_number': (str(r[idx_ref]).strip() if idx_ref is not None and idx_ref < len(r) and r[idx_ref] is not None else None),
            'amount': amount,
        })

    return rows


# ─────────────────────────────────────────────────────────────────────────────
# Rekonsiliasi per BULAN (2026-12-11)
#
# Cara kerja yang diminta pemilik, dan memang begitu orang keuangan
# mengerjakannya: buka mutasi satu rekening untuk SATU BULAN, bandingkan dengan
# rekening koran di tangan, centang yang cocok. Rekening korannya diunggah satu
# berkas per bank per bulan.
#
# Alur impor-lalu-cocokkan di bawah tetap ada untuk yang rekening korannya bisa
# diekspor rapi; keduanya memakai tanda yang SAMA (`AccountingEntry.reconciled`),
# jadi tidak ada dua versi kebenaran soal baris mana yang sudah direkon.
# ─────────────────────────────────────────────────────────────────────────────

def _rentang_bulan(bulan):
    """'YYYY-MM' jadi (tanggal awal, tanggal akhir) bulan itu."""
    try:
        tahun, bln = (int(x) for x in str(bulan).split('-')[:2])
        awal = datetime(tahun, bln, 1).date()
    except (ValueError, TypeError):
        raise ValueError('Bulan tidak terbaca. Formatnya YYYY-MM, mis. 2026-12')
    akhir = (datetime(tahun + (bln == 12), (bln % 12) + 1, 1).date() - timedelta(days=1))
    return awal, akhir


def _akun_kas_bank(account_id):
    akun = db.session.get(Account, int(account_id)) if account_id else None
    if not akun:
        raise ValueError('Rekening tidak ditemukan')
    if not akun.is_cash_bank:
        raise ValueError(f'{akun.account_name} bukan rekening Kas/Bank')
    return akun


@bank_reconciliation_bp.route('/rekening', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def daftar_rekening():
    """Rekening kas/bank yang bisa direkonsiliasi."""
    akun = (Account.query.filter(Account.is_cash_bank.is_(True), Account.is_active.is_(True))
            .order_by(Account.account_code).all())
    return jsonify({'accounts': [{'id': a.id, 'code': a.account_code, 'name': a.account_name}
                                 for a in akun]}), 200


@bank_reconciliation_bp.route('/mutasi', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def mutasi_bulanan():
    """Mutasi satu rekening untuk satu BULAN, beserta tanda rekonsiliasinya."""
    try:
        akun = _akun_kas_bank(request.args.get('account_id'))
        awal, akhir = _rentang_bulan(request.args.get('bulan'))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    baris = (AccountingEntry.query
             .filter(AccountingEntry.account_id == akun.id,
                     AccountingEntry.status == 'posted',
                     AccountingEntry.entry_date >= awal,
                     AccountingEntry.entry_date <= akhir)
             .order_by(AccountingEntry.entry_date, AccountingEntry.id).all())

    # Saldo awal bulan = seluruh mutasi terposting sebelum tanggal 1.
    saldo_awal = float(db.session.query(db.func.coalesce(db.func.sum(
        AccountingEntry.debit_amount - AccountingEntry.credit_amount), 0)).filter(
        AccountingEntry.account_id == akun.id, AccountingEntry.status == 'posted',
        AccountingEntry.entry_date < awal).scalar() or 0)

    hasil, saldo = [], saldo_awal
    masuk = keluar = sudah = belum = 0.0
    for e in baris:
        d, k = float(e.debit_amount or 0), float(e.credit_amount or 0)
        saldo += d - k
        masuk += d
        keluar += k
        if e.reconciled:
            sudah += d - k
        else:
            belum += d - k
        hasil.append({
            'id': e.id, 'entry_number': e.entry_number,
            'entry_date': e.entry_date.isoformat() if e.entry_date else None,
            'description': e.description, 'reference_number': e.reference_number,
            'debit': d, 'credit': k, 'saldo': round(saldo, 2),
            'reconciled': bool(e.reconciled),
            'reconciled_at': e.reconciled_at.isoformat() if e.reconciled_at else None,
            'reconciled_by': (e.reconciled_by_user.full_name or e.reconciled_by_user.username)
            if e.reconciled_by_user else None,
        })

    koran = (BankStatement.query
             .filter(BankStatement.account_id == akun.id,
                     BankStatement.period_start <= akhir,
                     BankStatement.period_end >= awal,
                     BankStatement.file_path.isnot(None))
             .order_by(BankStatement.id.desc()).first())

    return jsonify({
        'account': {'id': akun.id, 'code': akun.account_code, 'name': akun.account_name},
        'bulan': f'{awal:%Y-%m}', 'periode': {'awal': awal.isoformat(), 'akhir': akhir.isoformat()},
        'entries': hasil,
        'ringkasan': {
            'saldo_awal': round(saldo_awal, 2), 'masuk': round(masuk, 2),
            'keluar': round(keluar, 2), 'saldo_akhir': round(saldo, 2),
            'sudah_rekon': round(sudah, 2), 'belum_rekon': round(belum, 2),
            'jumlah_baris': len(hasil),
            'baris_sudah_rekon': sum(1 for x in hasil if x['reconciled']),
        },
        'rekening_koran': {
            'id': koran.id, 'nama_berkas': koran.source_filename,
            'ukuran': koran.file_size, 'notes': koran.notes,
            'diunggah': koran.imported_at.isoformat() if koran.imported_at else None,
        } if koran else None,
    }), 200


@bank_reconciliation_bp.route('/mutasi/tandai', methods=['POST'])
@jwt_required()
@require_permission('finance.create')
def tandai_rekon():
    """Centang / lepas centang "sudah rekon" pada beberapa baris sekaligus."""
    d = request.get_json() or {}
    ids = d.get('entry_ids') or []
    if not ids:
        return jsonify({'error': 'Belum ada baris yang dipilih'}), 400
    tandai = bool(d.get('reconciled', True))

    user_id = get_jwt_identity()
    sekarang = get_local_now()
    baris = AccountingEntry.query.filter(AccountingEntry.id.in_(ids)).all()
    if len(baris) != len(set(ids)):
        return jsonify({'error': 'Ada baris jurnal yang tidak ditemukan'}), 404

    for e in baris:
        if not (e.account and e.account.is_cash_bank):
            return jsonify({'error': f'{e.entry_number} bukan mutasi rekening Kas/Bank'}), 400
        e.reconciled = tandai
        e.reconciled_at = sekarang if tandai else None
        e.reconciled_by = user_id if tandai else None
        if not tandai:
            e.bank_statement_id = None

    db.session.commit()
    kata = 'ditandai sudah rekon' if tandai else 'dilepas tandanya'
    return jsonify({'message': f'{len(baris)} baris {kata}', 'count': len(baris)}), 200


@bank_reconciliation_bp.route('/rekening-koran', methods=['POST'])
@jwt_required()
@require_permission('finance.create')
def unggah_rekening_koran():
    """Simpan berkas rekening koran: satu per bank per bulan."""
    import os

    from flask import current_app
    from werkzeug.utils import secure_filename

    if 'file' not in request.files:
        return jsonify({'error': 'Berkasnya belum dipilih'}), 400
    try:
        akun = _akun_kas_bank(request.form.get('account_id'))
        awal, akhir = _rentang_bulan(request.form.get('bulan'))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    berkas = request.files['file']
    nama = secure_filename(berkas.filename or '')
    if not nama:
        return jsonify({'error': 'Nama berkasnya tidak terbaca'}), 400

    folder = os.path.join(current_app.config.get('UPLOAD_FOLDER', 'uploads'), 'rekening_koran')
    os.makedirs(folder, exist_ok=True)
    simpan = os.path.join(folder, f'{akun.account_code}_{awal:%Y%m}_{nama}')
    berkas.save(simpan)

    # Satu berkas per bank per bulan: yang lama diganti, tidak ditumpuk.
    lama = BankStatement.query.filter(BankStatement.account_id == akun.id,
                                      BankStatement.period_start == awal,
                                      BankStatement.period_end == akhir).first()
    if lama:
        if lama.file_path and lama.file_path != simpan and os.path.exists(lama.file_path):
            try:
                os.remove(lama.file_path)
            except OSError:
                pass
        koran = lama
    else:
        koran = BankStatement(account_id=akun.id, period_start=awal, period_end=akhir)
        db.session.add(koran)

    koran.source_filename = berkas.filename
    koran.file_path = simpan
    koran.file_size = os.path.getsize(simpan)
    koran.notes = (request.form.get('notes') or '').strip() or None
    koran.imported_by = get_jwt_identity()
    koran.imported_at = get_local_now()
    db.session.commit()

    return jsonify({'message': f'Rekening koran {akun.account_name} {awal:%m/%Y} tersimpan',
                    'id': koran.id, 'nama_berkas': koran.source_filename,
                    'ukuran': koran.file_size}), 201


@bank_reconciliation_bp.route('/rekening-koran/<int:koran_id>/berkas', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def unduh_rekening_koran(koran_id):
    import os

    from flask import send_file

    koran = db.session.get(BankStatement, koran_id)
    if not koran or not koran.file_path:
        return jsonify({'error': 'Rekening koran tidak ditemukan'}), 404
    if not os.path.exists(koran.file_path):
        return jsonify({'error': 'Berkasnya tidak ada lagi di server'}), 404
    return send_file(koran.file_path, as_attachment=True,
                     download_name=koran.source_filename or os.path.basename(koran.file_path))


@bank_reconciliation_bp.route('/statements', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def list_statements():
    statements = BankStatement.query.order_by(BankStatement.period_start.desc()).all()
    return jsonify({'statements': [{
        'id': s.id,
        'account_id': s.account_id,
        'account_name': s.account.account_name if s.account else None,
        'period_start': s.period_start.isoformat(),
        'period_end': s.period_end.isoformat(),
        'source_filename': s.source_filename,
        'imported_at': s.imported_at.isoformat(),
        'total_lines': len(s.lines),
        'matched_lines': sum(1 for l in s.lines if l.is_matched),
    } for s in statements]}), 200


@bank_reconciliation_bp.route('/statements', methods=['POST'])
@jwt_required()
@require_permission('finance.create')
def import_statement():
    if 'file' not in request.files:
        return jsonify({'error': 'File tidak ditemukan'}), 400

    account_id = request.form.get('account_id')
    if not account_id:
        return jsonify({'error': 'account_id (rekening kas/bank) wajib diisi'}), 400

    account = db.session.get(Account, int(account_id))
    if not account:
        return jsonify({'error': 'Akun tidak ditemukan'}), 404
    if not account.is_cash_bank:
        return jsonify({'error': 'Akun yang dipilih bukan akun Kas/Bank (is_cash_bank)'}), 400

    file = request.files['file']
    try:
        rows = _parse_rows(file)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    if not rows:
        return jsonify({'error': 'Tidak ada baris mutasi valid yang bisa dibaca dari file ini'}), 400

    dates = [r['line_date'] for r in rows]
    statement = BankStatement(
        account_id=account.id,
        period_start=min(dates),
        period_end=max(dates),
        source_filename=file.filename,
        imported_by=get_jwt_identity(),
        imported_at=get_local_now(),
    )
    db.session.add(statement)
    db.session.flush()

    for r in rows:
        db.session.add(BankStatementLine(
            statement_id=statement.id,
            line_date=r['line_date'],
            description=r['description'],
            reference_number=r['reference_number'],
            amount=r['amount'],
        ))

    db.session.commit()
    return jsonify({
        'message': f'{len(rows)} baris mutasi berhasil diimpor',
        'statement_id': statement.id,
        'lines_imported': len(rows),
    }), 201


@bank_reconciliation_bp.route('/statements/<int:statement_id>/lines', methods=['GET'])
@jwt_required()
@require_permission('finance.view')
def get_statement_lines(statement_id):
    statement = db.session.get(BankStatement, statement_id)
    if not statement:
        return jsonify({'error': 'Statement not found'}), 404

    only_unmatched = request.args.get('unmatched_only', 'false').lower() == 'true'
    lines = statement.lines
    if only_unmatched:
        lines = [l for l in lines if not l.is_matched]

    result = []
    for line in sorted(lines, key=lambda l: l.line_date):
        candidates = []
        matched_entry = None
        if line.is_matched and line.matched_accounting_entry_id:
            e = db.session.get(AccountingEntry, line.matched_accounting_entry_id)
            if e:
                matched_entry = {
                    'id': e.id,
                    'entry_number': e.entry_number,
                    'entry_date': e.entry_date.isoformat(),
                    'description': e.description,
                    'debit_amount': float(e.debit_amount or 0),
                    'credit_amount': float(e.credit_amount or 0),
                }
        if not line.is_matched:
            already_matched_ids = {
                l.matched_accounting_entry_id for l in statement.lines if l.matched_accounting_entry_id
            }
            date_from = line.line_date - timedelta(days=3)
            date_to = line.line_date + timedelta(days=3)
            target_amount = abs(float(line.amount))
            # Cash/bank is an asset account - a debit increases its balance
            # (money in, positive statement line) and a credit decreases it
            # (money out, negative line). This was previously inverted, so
            # every real match (e.g. a receipt line vs the AR-Cash debit
            # side of its journal) was silently never found.
            debit_or_credit = AccountingEntry.debit_amount if line.amount > 0 else AccountingEntry.credit_amount

            query = AccountingEntry.query.filter(
                AccountingEntry.account_id == statement.account_id,
                AccountingEntry.entry_date >= date_from,
                AccountingEntry.entry_date <= date_to,
                debit_or_credit == target_amount,
                *_unreconcilable_filters(),
            )
            if already_matched_ids:
                query = query.filter(~AccountingEntry.id.in_(already_matched_ids))

            candidates = [{
                'id': e.id,
                'entry_number': e.entry_number,
                'entry_date': e.entry_date.isoformat(),
                'description': e.description,
                'debit_amount': float(e.debit_amount or 0),
                'credit_amount': float(e.credit_amount or 0),
            } for e in query.limit(5).all()]

        result.append({
            'id': line.id,
            'line_date': line.line_date.isoformat(),
            'description': line.description,
            'reference_number': line.reference_number,
            'amount': float(line.amount),
            'is_matched': line.is_matched,
            'matched_accounting_entry_id': line.matched_accounting_entry_id,
            'matched_entry': matched_entry,
            'suggested_matches': candidates,
        })

    return jsonify({
        'statement': {
            'id': statement.id,
            'account_name': statement.account.account_name if statement.account else None,
            'period_start': statement.period_start.isoformat(),
            'period_end': statement.period_end.isoformat(),
        },
        'lines': result,
        'total_lines': len(statement.lines),
        'matched_lines': len([l for l in statement.lines if l.is_matched]),
    }), 200


def _unreconcilable_filters():
    """A voided transaction never reached the bank: hide its journal, the reversing journal and drafts."""
    from models.finance import Payment
    cancelled_payment_ids = db.session.query(Payment.id).filter(Payment.status == 'cancelled')
    return (
        AccountingEntry.status == 'posted',
        db.or_(AccountingEntry.reference_type.is_(None), ~AccountingEntry.reference_type.like('void\\_%', escape='\\')),
        db.or_(
            AccountingEntry.reference_type != 'payment',
            AccountingEntry.reference_id.is_(None),
            ~AccountingEntry.reference_id.in_(cancelled_payment_ids),
        ),
    )


def _is_voided_entry(entry):
    from models.finance import Payment
    if (entry.reference_type or '').startswith('void_'):
        return True
    if entry.reference_type == 'payment' and entry.reference_id:
        p = db.session.get(Payment, entry.reference_id)
        return bool(p and p.status == 'cancelled')
    return False


def _sync_payment_cleared(entry):
    """Payment berstatus 'cleared' selama salah satu jurnalnya sudah dicocokkan dengan mutasi bank;
    kembali 'pending' kalau semua kecocokannya dibatalkan."""
    if not entry or entry.reference_type != 'payment' or not entry.reference_id:
        return
    from models.finance import Payment
    payment = db.session.get(Payment, entry.reference_id)
    if not payment or payment.status not in ('pending', 'cleared'):
        return
    entry_ids = [e.id for e in AccountingEntry.query.filter_by(reference_type='payment', reference_id=payment.id).all()]
    matched = BankStatementLine.query.filter(
        BankStatementLine.matched_accounting_entry_id.in_(entry_ids), BankStatementLine.is_matched == True,
    ).first() if entry_ids else None
    payment.status = 'cleared' if matched else 'pending'


@bank_reconciliation_bp.route('/lines/<int:line_id>/match', methods=['POST'])
@jwt_required()
@require_permission('finance.edit')
def match_line(line_id):
    """Manually confirm a match between a bank statement line and a real
    AccountingEntry - never automatic, always an explicit user action."""
    line = db.session.get(BankStatementLine, line_id)
    if not line:
        return jsonify({'error': 'Line not found'}), 404
    if line.is_matched:
        return jsonify({'error': 'Baris ini sudah dicocokkan - unmatch dulu untuk mengganti'}), 400

    data = request.get_json() or {}
    accounting_entry_id = data.get('accounting_entry_id')
    if not accounting_entry_id:
        return jsonify({'error': 'accounting_entry_id wajib diisi'}), 400

    entry = db.session.get(AccountingEntry, accounting_entry_id)
    if not entry:
        return jsonify({'error': 'AccountingEntry not found'}), 404

    # Validasi kecocokan (sebelumnya entri jurnal apa pun diterima: akun lain,
    # nilai berbeda, atau yang sudah dipakai baris lain).
    statement = db.session.get(BankStatement, line.statement_id)
    if entry.status != 'posted':
        return jsonify({'error': 'Hanya entri jurnal berstatus posted yang bisa dicocokkan'}), 400
    if _is_voided_entry(entry):
        return jsonify({'error': 'Entri ini berasal dari transaksi yang sudah dibatalkan (void), tidak bisa dicocokkan dengan rekening koran'}), 400
    if statement and entry.account_id != statement.account_id:
        return jsonify({'error': 'Entri jurnal ini bukan milik akun Kas/Bank rekening koran tersebut'}), 400
    entry_net = float(entry.debit_amount or 0) - float(entry.credit_amount or 0)  # + masuk, - keluar
    if abs(entry_net - float(line.amount)) > 0.01:
        return jsonify({'error': f'Nilai tidak sama: baris bank Rp{float(line.amount):,.2f}, entri jurnal Rp{entry_net:,.2f}'}), 400
    already = BankStatementLine.query.filter(
        BankStatementLine.matched_accounting_entry_id == entry.id,
        BankStatementLine.is_matched == True,
        BankStatementLine.id != line.id,
    ).first()
    if already:
        return jsonify({'error': 'Entri jurnal ini sudah dicocokkan dengan baris bank lain'}), 400

    line.is_matched = True
    line.matched_accounting_entry_id = entry.id
    line.matched_by = get_jwt_identity()
    line.matched_at = get_local_now()
    # Tandanya ikut menempel di MUTASI BUKU - itu tanda yang sama yang
    # dicentang dari layar rekonsiliasi bulanan. Tanpa ini, satu baris bisa
    # terbaca "sudah dicocokkan" di satu layar dan "belum" di layar sebelahnya.
    entry.reconciled = True
    entry.reconciled_at = line.matched_at
    entry.reconciled_by = line.matched_by
    entry.bank_statement_id = line.statement_id
    db.session.flush()
    _sync_payment_cleared(entry)
    db.session.commit()

    return jsonify({'message': 'Baris berhasil dicocokkan', 'line_id': line.id}), 200


@bank_reconciliation_bp.route('/lines/<int:line_id>/unmatch', methods=['POST'])
@jwt_required()
@require_permission('finance.edit')
def unmatch_line(line_id):
    line = db.session.get(BankStatementLine, line_id)
    if not line:
        return jsonify({'error': 'Line not found'}), 404

    entry = db.session.get(AccountingEntry, line.matched_accounting_entry_id) if line.matched_accounting_entry_id else None
    line.is_matched = False
    line.matched_accounting_entry_id = None
    line.matched_by = None
    line.matched_at = None
    if entry:
        entry.reconciled = False
        entry.reconciled_at = None
        entry.reconciled_by = None
        entry.bank_statement_id = None
    db.session.flush()
    _sync_payment_cleared(entry)
    db.session.commit()

    return jsonify({'message': 'Kecocokan dibatalkan', 'line_id': line.id}), 200


@bank_reconciliation_bp.route('/statements/<int:statement_id>', methods=['DELETE'])
@jwt_required()
@require_permission('finance.delete')
def delete_statement(statement_id):
    """Delete an imported statement (e.g. wrong file) - blocked if any line
    already has a confirmed match, to avoid silently orphaning a real
    reconciliation decision."""
    statement = db.session.get(BankStatement, statement_id)
    if not statement:
        return jsonify({'error': 'Statement not found'}), 404

    if any(l.is_matched for l in statement.lines):
        return jsonify({'error': 'Tidak bisa dihapus - ada baris yang sudah dicocokkan. Unmatch semua baris dulu.'}), 400

    db.session.delete(statement)
    db.session.commit()
    return jsonify({'message': 'Statement deleted'}), 200
