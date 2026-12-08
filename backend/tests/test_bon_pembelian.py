"""Bon Pembelian Barang - dua peran, dua langkah.

Diminta 2026-12-08: "bikin Bon Pembelian Barang yg bisa menginput barang apa
saja yg dimau bebas tapi bisa juga milih barang dari dropdown, beli dimana,
entah itu dari supplier langsung, online semacam ecommerce atau yg lain,
harganya berapa, keterangannya apa".

Dirombak hari yang sama setelah koreksi pemilik: "emang kalo yg input staff
admin biasa butuh barang misal toolkit network/obeng set/buat sampling gimana?
masa harus ngisi dari kas apa?/bayar sendiri dulu?". Yang dijaga di sini:

  - MENGAJUKAN bon tidak butuh izin pembelian/keuangan, tidak menyentuh buku
    besar, dan tidak pernah meminta akun perkiraan atau gudang;
  - MEMPROSES bon (akun, gudang, jurnal, stok) hanya milik Finance;
  - akun biaya terisi sendiri dari keperluan belanjanya, dan pilihan Finance
    yang pertama diingat untuk bon berikutnya;
  - barang KETIK BEBAS tidak pernah bisa masuk stok, barang DARI DAFTAR bisa.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def dunia(db_session):
    from models.finance import Account, GlobalAccountDefault
    from models.product import Material
    from models.purchasing import Supplier
    from models.warehouse import WarehouseLocation, WarehouseZone

    akun = {}
    for kode, nama, jenis, kas in (('1101-B', 'Kas Besar', 'asset', True),
                                   ('100501-B', 'Persediaan Bahan Baku', 'asset', False),
                                   ('620107-B', 'Biaya ATK', 'expense', False),
                                   ('620201-B', 'Biaya Peralatan Kerja', 'expense', False),
                                   ('200004-B', 'Hutang Lain-Lain', 'liability', False),
                                   ('200001-B', 'Hutang Usaha', 'liability', False)):
        a = Account.query.filter_by(account_code=kode).first()
        if not a:
            a = Account(account_code=kode, account_name=nama, account_type=jenis,
                        normal_balance='debit' if jenis == 'asset' else 'credit',
                        is_cash_bank=kas, is_active=True)
            db_session.add(a)
        akun[kode] = a
    db_session.commit()
    if not GlobalAccountDefault.query.filter_by(transaction_key='akun_persediaan_id').first():
        db_session.add(GlobalAccountDefault(transaction_key='akun_persediaan_id',
                                            account_id=akun['100501-B'].id))
    db_session.commit()

    zona = WarehouseZone(code='Z-BON', name='Gudang Bon', material_type='raw_materials',
                         zone_type='storage', is_active=True)
    db_session.add(zona)
    db_session.commit()
    lok = WarehouseLocation(zone_id=zona.id, location_code='Z-BON-01', rack='1', level='1',
                            position='1', capacity=9999, capacity_uom='KG', is_active=True)
    bahan = Material(code='RM-BON', name='Rayon Bon', material_type='raw_materials',
                     category='BAHAN BAKU', primary_uom='KG', is_active=True)
    pemasok = Supplier(code='SUP-BON', company_name='Toko Bon Jaya', is_active=True)
    db_session.add_all([lok, bahan, pemasok])
    db.session.commit()
    return {'akun': akun, 'lokasi': lok, 'bahan': bahan, 'pemasok': pemasok}


def _ajukan(client, headers, dunia, **ubah):
    """Bon sebagaimana diisi orang yang belanja: tanpa akun, tanpa gudang."""
    body = {
        'voucher_date': date.today().isoformat(),
        'source_type': 'online', 'source_name': 'Tokopedia - Toko Sinar',
        'expense_kind': 'peralatan_kerja', 'settlement_request': 'bayar_sendiri',
        'reference_number': 'INV/TKP/9911', 'notes': 'ditalangi Pak Yanto',
        'items': [
            {'material_id': dunia['bahan'].id, 'quantity': 10, 'unit_price': 50000},
            {'item_name': 'Obeng set 12 mata', 'quantity': 2, 'unit_price': 75000,
             'notes': 'untuk mesin 3'},
        ],
    }
    body.update(ubah)
    return client.post('/api/purchase-vouchers', headers=headers, json=body)


def _proses(client, headers, vid, **ubah):
    body = {'payment_method': 'kas_bank'}
    body.update(ubah)
    return client.post(f'/api/purchase-vouchers/{vid}/proses', headers=headers, json=body)


def _saldo(kode):
    from sqlalchemy import func

    from models.finance import AccountingEntry
    return float(db.session.query(func.coalesce(
        func.sum(AccountingEntry.debit_amount - AccountingEntry.credit_amount), 0)
    ).filter(AccountingEntry.account_code == kode,
             AccountingEntry.status == 'posted').scalar() or 0)


def _stok(dunia):
    from models.warehouse import Inventory
    rows = Inventory.query.filter_by(material_id=dunia['bahan'].id).all()
    return sum(float(r.quantity_on_hand or 0) for r in rows)


# ── Langkah 1: pengajuan ─────────────────────────────────────────────────────

def test_mengajukan_bon_tidak_minta_akun_atau_gudang(client, auth_headers, dunia):
    r = _ajukan(client, auth_headers, dunia)
    assert r.status_code == 201, r.get_json()
    d = r.get_json()
    assert d['status'] == 'diajukan'
    assert d['total_amount'] == pytest.approx(650000)
    assert d['expense_kind_label'] == 'Peralatan dan perkakas kerja'
    # Tidak satu pun baris punya akun atau gudang - itu belum diputuskan.
    assert all(b['account_id'] is None and b['location_id'] is None for b in d['items'])


def test_bon_yang_diajukan_belum_menyentuh_buku_besar(client, auth_headers, dunia):
    sebelum_kas, sebelum_stok = _saldo('1101-B'), _stok(dunia)
    r = _ajukan(client, auth_headers, dunia)
    assert r.status_code == 201
    assert r.get_json()['journal_number'] is None
    assert _saldo('1101-B') == pytest.approx(sebelum_kas)
    assert _saldo('620201-B') == 0
    assert _stok(dunia) == pytest.approx(sebelum_stok)


def test_keperluan_dan_uang_dari_mana_wajib_diisi(client, auth_headers, dunia):
    r = _ajukan(client, auth_headers, dunia, expense_kind=None)
    assert r.status_code == 400
    assert 'keperluan' in r.get_json()['error'].lower()
    r = _ajukan(client, auth_headers, dunia, settlement_request=None)
    assert r.status_code == 400
    assert 'uangnya dari mana' in r.get_json()['error'].lower()


def test_ditagih_pemasok_harus_menyebut_pemasoknya(client, auth_headers, dunia):
    r = _ajukan(client, auth_headers, dunia, settlement_request='tagih_pemasok')
    assert r.status_code == 400
    assert 'pemasok' in r.get_json()['error'].lower()


def test_nama_barang_dan_nilai_tetap_diperiksa(client, auth_headers, dunia):
    r = _ajukan(client, auth_headers, dunia, items=[{'quantity': 1, 'unit_price': 1000}])
    assert r.status_code == 400
    assert 'nama barang' in r.get_json()['error'].lower()
    r = _ajukan(client, auth_headers, dunia,
                items=[{'item_name': 'Obeng', 'quantity': 0, 'unit_price': 1000}])
    assert r.status_code == 400


def test_formulir_pengaju_tidak_dikirimi_daftar_akun(client, auth_headers, dunia):
    """Yang mengisi bon tidak butuh daftar akun; yang memproses butuh. Akun
    hanya ikut terkirim kalau pemakainya boleh memproses."""
    r = client.get('/api/purchase-vouchers/pilihan', headers=auth_headers)
    assert r.status_code == 200
    d = r.get_json()
    assert [k['key'] for k in d['keperluan']][:2] == ['peralatan_kerja', 'perlengkapan_kantor']
    assert len(d['uang_dari']) == 4
    assert ('akun_beban' in d) is d['boleh_proses']


# ── Langkah 2: Finance memproses ─────────────────────────────────────────────

def test_memproses_membentuk_jurnal_dan_memasukkan_stok(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    sebelum_kas, sebelum_stok = _saldo('1101-B'), _stok(dunia)
    r = _proses(client, auth_headers, vid, bank_account_id=dunia['akun']['1101-B'].id,
                lines={'1': {'location_id': dunia['lokasi'].id},
                       '2': {'account_id': dunia['akun']['620201-B'].id}})
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d['status'] == 'posted' and d['journal_number']
    # Bahan dari daftar -> persediaan + stok; obeng ketik bebas -> biaya.
    assert _saldo('100501-B') == pytest.approx(500000)
    assert _saldo('620201-B') == pytest.approx(150000)
    assert _saldo('1101-B') == pytest.approx(sebelum_kas - 650000)
    assert _stok(dunia) == pytest.approx(sebelum_stok + 10)


def test_barang_ketik_bebas_tidak_bisa_diberi_gudang(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    r = _proses(client, auth_headers, vid, bank_account_id=dunia['akun']['1101-B'].id,
                lines={'1': {'location_id': dunia['lokasi'].id},
                       '2': {'location_id': dunia['lokasi'].id}})
    assert r.status_code == 400
    assert 'belum terdaftar' in r.get_json()['error']


def test_akun_biaya_terisi_dari_keperluan_dan_diingat(client, auth_headers, dunia):
    """Finance memilih akun sekali; bon berikutnya dengan keperluan sama tidak
    perlu dipilihkan lagi."""
    from models.finance import GlobalAccountDefault

    v1 = _ajukan(client, auth_headers, dunia).get_json()['id']
    r = _proses(client, auth_headers, v1, bank_account_id=dunia['akun']['1101-B'].id,
                lines={'1': {'location_id': dunia['lokasi'].id},
                       '2': {'account_id': dunia['akun']['620201-B'].id}})
    assert r.status_code == 200
    ingat = GlobalAccountDefault.query.filter_by(transaction_key='bon_peralatan_kerja').first()
    assert ingat and ingat.account_id == dunia['akun']['620201-B'].id

    # Bon kedua: Finance tidak menyebut akun apa pun, tapi tetap terjurnal.
    v2 = _ajukan(client, auth_headers, dunia,
                 items=[{'item_name': 'Toolkit jaringan', 'quantity': 1, 'unit_price': 300000}]
                 ).get_json()['id']
    sebelum = _saldo('620201-B')
    r = _proses(client, auth_headers, v2, bank_account_id=dunia['akun']['1101-B'].id)
    assert r.status_code == 200, r.get_json()
    assert _saldo('620201-B') == pytest.approx(sebelum + 300000)


def test_keperluan_tanpa_akun_memberi_pesan_yang_bisa_dikerjakan(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia, expense_kind='sampling',
                  items=[{'item_name': 'Kain uji', 'quantity': 1, 'unit_price': 50000}]
                  ).get_json()['id']
    r = _proses(client, auth_headers, vid, bank_account_id=dunia['akun']['1101-B'].id)
    assert r.status_code == 400
    pesan = r.get_json()['error']
    assert 'belum dipetakan' in pesan and 'sampling' in pesan.lower()


def test_cara_bayar_mengikuti_jawaban_pengaju_kalau_finance_diam(client, auth_headers, dunia):
    """Staff menjawab "saya bayar sendiri dulu" -> kreditnya hutang ke karyawan,
    tanpa Finance harus memilih cara bayar lagi."""
    from models.finance import GlobalAccountDefault

    db.session.add(GlobalAccountDefault(transaction_key='hutang_karyawan',
                                        account_id=dunia['akun']['200004-B'].id))
    db.session.commit()
    vid = _ajukan(client, auth_headers, dunia,
                  items=[{'item_name': 'Obeng set', 'quantity': 1, 'unit_price': 120000}]
                  ).get_json()['id']
    r = client.post(f'/api/purchase-vouchers/{vid}/proses', headers=auth_headers,
                    json={'lines': {'1': {'account_id': dunia['akun']['620201-B'].id}}})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['payment_method'] == 'talangan_karyawan'
    assert _saldo('200004-B') == pytest.approx(-120000)


@pytest.mark.parametrize('cara,akun_kredit', [
    ('kas_bank', '1101-B'),
    ('talangan_karyawan', '200004-B'),
    ('hutang_pemasok', '200001-B'),
])
def test_cara_bayar_mengkredit_akun_yang_benar(client, auth_headers, db_session, dunia,
                                               cara, akun_kredit):
    tambahan, ajuan = {'payment_method': cara}, {}
    if cara == 'kas_bank':
        tambahan['bank_account_id'] = dunia['akun']['1101-B'].id
    elif cara == 'talangan_karyawan':
        tambahan['credit_account_id'] = dunia['akun']['200004-B'].id
    else:
        ajuan = {'supplier_id': dunia['pemasok'].id, 'source_type': 'supplier'}
        from models.finance import GlobalAccountDefault
        if not GlobalAccountDefault.query.filter_by(transaction_key='accounts_payable').first():
            db_session.add(GlobalAccountDefault(transaction_key='accounts_payable',
                                                account_id=dunia['akun']['200001-B'].id))
            db.session.commit()

    vid = _ajukan(client, auth_headers, dunia, **ajuan).get_json()['id']
    sebelum = _saldo(akun_kredit)
    r = _proses(client, auth_headers, vid,
                lines={'1': {'location_id': dunia['lokasi'].id},
                       '2': {'account_id': dunia['akun']['620201-B'].id}}, **tambahan)
    assert r.status_code == 200, r.get_json()
    assert _saldo(akun_kredit) == pytest.approx(sebelum - 650000)


def test_bon_yang_sudah_diproses_tidak_bisa_diproses_lagi(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    _proses(client, auth_headers, vid, bank_account_id=dunia['akun']['1101-B'].id,
            lines={'1': {'location_id': dunia['lokasi'].id},
                   '2': {'account_id': dunia['akun']['620201-B'].id}})
    r = _proses(client, auth_headers, vid, bank_account_id=dunia['akun']['1101-B'].id)
    assert r.status_code == 409


def test_menolak_bon_wajib_beralasan(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    r = client.post(f'/api/purchase-vouchers/{vid}/tolak', headers=auth_headers, json={})
    assert r.status_code == 400
    r = client.post(f'/api/purchase-vouchers/{vid}/tolak', headers=auth_headers,
                    json={'reason': 'nota tidak terlampir'})
    assert r.status_code == 200
    d = r.get_json()
    assert d['status'] == 'ditolak' and d['reject_reason'] == 'nota tidak terlampir'
    assert d['journal_number'] is None


# ── Pembatalan ───────────────────────────────────────────────────────────────

def test_membatalkan_bon_yang_baru_diajukan_tidak_menyentuh_jurnal(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    r = client.post(f'/api/purchase-vouchers/{vid}/cancel', headers=auth_headers,
                    json={'reason': 'salah ketik'})
    assert r.status_code == 200
    assert r.get_json()['status'] == 'cancelled'
    assert _saldo('1101-B') == 0


def test_membatalkan_bon_terjurnal_membalik_jurnal_dan_stoknya(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    _proses(client, auth_headers, vid, bank_account_id=dunia['akun']['1101-B'].id,
            lines={'1': {'location_id': dunia['lokasi'].id},
                   '2': {'account_id': dunia['akun']['620201-B'].id}})
    kas, stok = _saldo('1101-B'), _stok(dunia)
    r = client.post(f'/api/purchase-vouchers/{vid}/cancel', headers=auth_headers,
                    json={'reason': 'barang dikembalikan ke toko'})
    assert r.status_code == 200
    assert r.get_json()['status'] == 'cancelled'
    assert _saldo('1101-B') == pytest.approx(kas + 650000)
    assert _stok(dunia) == pytest.approx(stok - 10)


def test_bon_yang_sudah_dibatalkan_tidak_bisa_dibatalkan_lagi(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    client.post(f'/api/purchase-vouchers/{vid}/cancel', headers=auth_headers, json={})
    r = client.post(f'/api/purchase-vouchers/{vid}/cancel', headers=auth_headers, json={})
    assert r.status_code == 409


# ── Daftar & dropdown ────────────────────────────────────────────────────────

def test_daftar_tidak_menghitung_yang_dibatalkan_dan_ditolak(client, auth_headers, dunia):
    v1 = _ajukan(client, auth_headers, dunia).get_json()['id']
    v2 = _ajukan(client, auth_headers, dunia).get_json()['id']
    client.post(f'/api/purchase-vouchers/{v1}/cancel', headers=auth_headers, json={})
    client.post(f'/api/purchase-vouchers/{v2}/tolak', headers=auth_headers,
                json={'reason': 'dobel'})
    r = client.get('/api/purchase-vouchers', headers=auth_headers)
    assert r.status_code == 200
    assert r.get_json()['total'] == pytest.approx(0)


def test_dropdown_barang_memuat_produk_dan_bahan(client, auth_headers, dunia):
    r = client.get('/api/purchase-vouchers/barang?q=Rayon Bon', headers=auth_headers)
    assert r.status_code == 200
    kode = [b['code'] for b in r.get_json()['barang']]
    assert 'RM-BON' in kode


# ── Pemberitahuan ────────────────────────────────────────────────────────────

def _notif(vid):
    from models.notification import Notification
    return Notification.query.filter_by(reference_type='purchase_voucher',
                                        reference_id=vid).all()


def test_bon_yang_diajukan_mengabari_yang_boleh_memproses(client, auth_headers, dunia):
    """Tanpa ini bon menumpuk di halaman yang mungkin tidak dibuka siapa pun,
    dan yang menalangi uangnya tidak tahu harus menagih siapa."""
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    pesan = _notif(vid)
    assert pesan, 'tidak ada pemberitahuan terkirim saat bon diajukan'
    assert any('menunggu diproses' in n.title for n in pesan)


def test_penolakan_mengabari_pengajunya_beserta_alasannya(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    client.post(f'/api/purchase-vouchers/{vid}/tolak', headers=auth_headers,
                json={'reason': 'nota tidak terlampir'})
    assert any('nota tidak terlampir' in (n.message or '') for n in _notif(vid))
