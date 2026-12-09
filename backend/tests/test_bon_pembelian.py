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
    """Bon yang barangnya SUDAH dibeli sendiri - tanpa akun, tanpa gudang."""
    body = {
        'voucher_date': date.today().isoformat(), 'sudah_dibeli': True,
        'source_type': 'online', 'source_name': 'Tokopedia - Toko Sinar',
        'expense_kind': 'peralatan_kerja', 'settlement_request': 'bayar_sendiri',
        'reference_number': 'INV/TKP/9911', 'notes': 'ditalangi Pak Yanto',
        'items': [
            {'material_id': dunia['bahan'].id, 'quantity': 10, 'unit_price': 50000,
             'notes': 'rayon 1.5D untuk trial'},
            {'item_name': 'Obeng set 12 mata', 'quantity': 2, 'unit_price': 75000,
             'notes': 'mata CRV, untuk mesin 3'},
        ],
    }
    body.update(ubah)
    return client.post('/api/purchase-vouchers', headers=headers, json=body)


def _minta(client, headers, dunia, **ubah):
    """Bon "tolong belikan": belum dibeli, tanpa nota, harga masih perkiraan."""
    body = {
        'voucher_date': date.today().isoformat(), 'sudah_dibeli': False,
        'source_type': 'toko', 'source_name': 'Toko Besi Jaya',
        'expense_kind': 'peralatan_kerja',
        'notes': 'untuk perbaikan mesin 3',
        'items': [{'item_name': 'Obeng set 12 mata', 'quantity': 2, 'unit_price': 75000,
                   'notes': 'mata CRV, minimal 12 mata'}],
    }
    body.update(ubah)
    return client.post('/api/purchase-vouchers', headers=headers, json=body)


def _setujui(client, headers, vid):
    return client.post(f'/api/purchase-vouchers/{vid}/setujui', headers=headers, json={})


def _dibelanjakan(client, headers, vid, harga, **ubah):
    d = client.get(f'/api/purchase-vouchers/{vid}', headers=headers).get_json()
    body = {'prices': {str(b['id']): harga for b in d['items']},
            'settlement_request': 'bayar_sendiri'}
    body.update(ubah)
    return client.post(f'/api/purchase-vouchers/{vid}/dibelanjakan', headers=headers, json=body)


def _bukti_berkas(client, headers, vid, nama='nota.jpg'):
    """Lampirkan foto nota - bukti bahwa belanjanya benar-benar terjadi."""
    import io as _io
    return client.post(f'/api/purchase-vouchers/{vid}/bukti', headers=headers,
                       data={'file': (_io.BytesIO(b'\xff\xd8\xff isi foto nota'), nama)},
                       content_type='multipart/form-data')


def _bukti_tautan(client, headers, vid, url='https://tokopedia.com/pesanan/123'):
    return client.post(f'/api/purchase-vouchers/{vid}/bukti', headers=headers, json={'url': url})


def _lengkapi_bukti(client, headers, vid):
    """Bukti selengkap yang diminta bon bawaan tes ini: online + bayar sendiri,
    jadi butuh tautan DAN berkas."""
    _bukti_tautan(client, headers, vid)
    _bukti_berkas(client, headers, vid)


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
    assert d['status'] == 'dibelikan'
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
    r = _ajukan(client, auth_headers, dunia, items=[{'quantity': 1, 'unit_price': 1000, 'notes': 'x'}])
    assert r.status_code == 400
    assert 'nama barang' in r.get_json()['error'].lower()
    r = _ajukan(client, auth_headers, dunia,
                items=[{'item_name': 'Obeng', 'quantity': 0, 'unit_price': 1000,
                       'notes': 'mata CRV'}])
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
    _lengkapi_bukti(client, auth_headers, vid)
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
    _lengkapi_bukti(client, auth_headers, vid)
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
    _lengkapi_bukti(client, auth_headers, v1)
    r = _proses(client, auth_headers, v1, bank_account_id=dunia['akun']['1101-B'].id,
                lines={'1': {'location_id': dunia['lokasi'].id},
                       '2': {'account_id': dunia['akun']['620201-B'].id}})
    assert r.status_code == 200
    ingat = GlobalAccountDefault.query.filter_by(transaction_key='bon_peralatan_kerja').first()
    assert ingat and ingat.account_id == dunia['akun']['620201-B'].id

    # Bon kedua: Finance tidak menyebut akun apa pun, tapi tetap terjurnal.
    v2 = _ajukan(client, auth_headers, dunia,
                 items=[{'item_name': 'Toolkit jaringan', 'quantity': 1, 'unit_price': 300000,
                         'notes': 'crimping tool + tester'}]
                 ).get_json()['id']
    _lengkapi_bukti(client, auth_headers, v2)
    sebelum = _saldo('620201-B')
    r = _proses(client, auth_headers, v2, bank_account_id=dunia['akun']['1101-B'].id)
    assert r.status_code == 200, r.get_json()
    assert _saldo('620201-B') == pytest.approx(sebelum + 300000)


def test_keperluan_tanpa_akun_memberi_pesan_yang_bisa_dikerjakan(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia, expense_kind='sampling',
                  items=[{'item_name': 'Kain uji', 'quantity': 1, 'unit_price': 50000,
                          'notes': 'spunlace 50 gsm untuk uji'}]
                  ).get_json()['id']
    _lengkapi_bukti(client, auth_headers, vid)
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
                  items=[{'item_name': 'Obeng set', 'quantity': 1, 'unit_price': 120000,
                          'notes': 'mata CRV 12 pcs'}]
                  ).get_json()['id']
    _lengkapi_bukti(client, auth_headers, vid)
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
    _lengkapi_bukti(client, auth_headers, vid)
    sebelum = _saldo(akun_kredit)
    r = _proses(client, auth_headers, vid,
                lines={'1': {'location_id': dunia['lokasi'].id},
                       '2': {'account_id': dunia['akun']['620201-B'].id}}, **tambahan)
    assert r.status_code == 200, r.get_json()
    assert _saldo(akun_kredit) == pytest.approx(sebelum - 650000)


def test_bon_yang_sudah_diproses_tidak_bisa_diproses_lagi(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    _lengkapi_bukti(client, auth_headers, vid)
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
    _lengkapi_bukti(client, auth_headers, vid)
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
    assert any('menunggu dijurnalkan' in n.title for n in pesan)


def test_penolakan_mengabari_pengajunya_beserta_alasannya(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    client.post(f'/api/purchase-vouchers/{vid}/tolak', headers=auth_headers,
                json={'reason': 'nota tidak terlampir'})
    assert any('nota tidak terlampir' in (n.message or '') for n in _notif(vid))


# ── Bukti belanja ────────────────────────────────────────────────────────────

def test_tanpa_bukti_bon_tidak_bisa_dijurnalkan(client, auth_headers, dunia):
    """Diminta 2026-12-08: "intinya harus ada bukti kalo beneran beli"."""
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    r = _proses(client, auth_headers, vid, bank_account_id=dunia['akun']['1101-B'].id)
    assert r.status_code == 400
    assert 'belum ada buktinya' in r.get_json()['error']


def test_bukti_yang_diminta_mengikuti_cara_belanjanya(client, auth_headers, dunia):
    """Online -> tautan pesanan; toko -> foto nota; bayar sendiri -> invoice."""
    online = _ajukan(client, auth_headers, dunia, settlement_request='kas_bank').get_json()
    assert online['bukti_kurang'] == ['tautan lapak/pesanan online']

    toko = _ajukan(client, auth_headers, dunia, source_type='toko',
                   source_name='Toko Besi Jaya', settlement_request='kas_bank').get_json()
    assert toko['bukti_kurang'] == ['foto nota toko']

    sendiri = _ajukan(client, auth_headers, dunia, source_type='toko',
                      source_name='Toko Besi Jaya').get_json()
    assert sendiri['bukti_kurang'] == [
        'invoice atau nota yang dibayar sendiri (PDF atau tangkapan layar)']


def test_bayar_sendiri_lewat_online_butuh_tautan_dan_berkas(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    assert len(_rincian(client, auth_headers, vid)['bukti_kurang']) == 2
    _bukti_tautan(client, auth_headers, vid)
    assert _rincian(client, auth_headers, vid)['bukti_kurang'] == [
        'invoice atau nota yang dibayar sendiri (PDF atau tangkapan layar)']
    _bukti_berkas(client, auth_headers, vid)
    assert _rincian(client, auth_headers, vid)['bukti_kurang'] == []


def _rincian(client, headers, vid):
    return client.get(f'/api/purchase-vouchers/{vid}', headers=headers).get_json()


def test_berkas_bukti_bisa_dibuka_kembali(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    aid = _bukti_berkas(client, auth_headers, vid, nama='nota_toko.jpg').get_json()['id']
    r = client.get(f'/api/purchase-vouchers/{vid}/bukti/{aid}', headers=auth_headers)
    assert r.status_code == 200
    assert b'isi foto nota' in r.data


def test_jenis_berkas_asing_ditolak(client, auth_headers, dunia):
    import io as _io
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    r = client.post(f'/api/purchase-vouchers/{vid}/bukti', headers=auth_headers,
                    data={'file': (_io.BytesIO(b'MZ'), 'bukti.exe')},
                    content_type='multipart/form-data')
    assert r.status_code == 400
    assert '.exe' in r.get_json()['error']


def test_tautan_harus_alamat_sungguhan(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    r = client.post(f'/api/purchase-vouchers/{vid}/bukti', headers=auth_headers,
                    json={'url': 'tokopedia'})
    assert r.status_code == 400


def test_bukti_bon_yang_sudah_dijurnal_tidak_bisa_dihapus(client, auth_headers, dunia):
    """Bukti bon terjurnal adalah bagian dari jejak audit."""
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    aid = _bukti_berkas(client, auth_headers, vid).get_json()['id']
    _bukti_tautan(client, auth_headers, vid)
    _proses(client, auth_headers, vid, bank_account_id=dunia['akun']['1101-B'].id,
            lines={'1': {'location_id': dunia['lokasi'].id},
                   '2': {'account_id': dunia['akun']['620201-B'].id}})
    r = client.delete(f'/api/purchase-vouchers/{vid}/bukti/{aid}', headers=auth_headers)
    assert r.status_code == 409


def test_bukti_salah_unggah_bisa_dihapus_selama_masih_diajukan(client, auth_headers, dunia):
    vid = _ajukan(client, auth_headers, dunia).get_json()['id']
    aid = _bukti_berkas(client, auth_headers, vid).get_json()['id']
    r = client.delete(f'/api/purchase-vouchers/{vid}/bukti/{aid}', headers=auth_headers)
    assert r.status_code == 200
    assert not any(a['id'] == aid for a in _rincian(client, auth_headers, vid)['attachments'])


# ── Penggantian uang yang ditalangi ──────────────────────────────────────────

def test_talangan_karyawan_dititipkan_ke_alur_reimburse(client, auth_headers, db_session, dunia):
    """Penggantian uang karyawan sudah punya jalurnya (Biaya -> Reimbursement).
    Bon tidak membuat jalur kedua: dia menitipkan klaimnya ke situ sebagai Biaya
    yang sudah disetujui, tanpa menjurnal ulang."""
    from models.expense import Expense
    from models.hr import Employee
    from models.user import User

    pengaju = User.query.filter_by(username='testuser').first() or User.query.first()
    emp = Employee.query.first()
    if not emp:
        emp = Employee(employee_number='EMP-BON', first_name='Yanto', last_name='Bon',
                       full_name='Yanto Bon', status='active', is_active=True)
        db_session.add(emp)
    emp.user_id = pengaju.id
    db.session.commit()

    vid = _ajukan(client, auth_headers, dunia, source_type='toko', source_name='Toko Besi',
                  items=[{'item_name': 'Obeng set', 'quantity': 1, 'unit_price': 120000,
                          'notes': 'mata CRV 12 pcs'}]
                  ).get_json()['id']
    _bukti_berkas(client, auth_headers, vid)
    sebelum = Expense.query.count()
    r = _proses(client, auth_headers, vid, payment_method='talangan_karyawan',
                credit_account_id=dunia['akun']['200004-B'].id,
                lines={'1': {'account_id': dunia['akun']['620201-B'].id}})
    assert r.status_code == 200, r.get_json()
    assert Expense.query.count() == sebelum + 1

    klaim = Expense.query.order_by(Expense.id.desc()).first()
    assert klaim.status == 'approved', 'klaimnya harus siap masuk batch reimburse'
    assert float(klaim.amount) == pytest.approx(120000)
    # Jurnalnya TIDAK diulang: hutang karyawan hanya bertambah sekali.
    assert _saldo('200004-B') == pytest.approx(-120000)


def test_pengaju_tanpa_data_karyawan_diberi_tahu_bukan_didiamkan(client, auth_headers, dunia):
    """Kalau akunnya belum ditautkan ke data karyawan, bonnya tetap terjurnal -
    tapi Finance diberi tahu kenapa penggantiannya belum bisa lewat Reimbursement."""
    from models.hr import Employee

    Employee.query.update({Employee.user_id: None})
    db.session.commit()
    vid = _ajukan(client, auth_headers, dunia, source_type='toko', source_name='Toko Besi',
                  items=[{'item_name': 'Obeng set', 'quantity': 1, 'unit_price': 90000,
                          'notes': 'mata CRV 12 pcs'}]
                  ).get_json()['id']
    _bukti_berkas(client, auth_headers, vid)
    r = _proses(client, auth_headers, vid, payment_method='talangan_karyawan',
                credit_account_id=dunia['akun']['200004-B'].id,
                lines={'1': {'account_id': dunia['akun']['620201-B'].id}})
    assert r.status_code == 200, r.get_json()
    assert 'belum ditautkan ke data karyawan' in (r.get_json().get('catatan_reimburse') or '')


def test_belanja_online_yang_dibayar_perusahaan_cukup_tautannya(client, auth_headers, dunia):
    """Aturan bukti per cara belanja harus sama persis antara layar dan server.
    Layar sempat selalu mewajibkan berkas, jadi bon online yang dibayar
    perusahaan tidak bisa diajukan walau server menerimanya."""
    vid = _ajukan(client, auth_headers, dunia, settlement_request='kas_bank').get_json()['id']
    assert _rincian(client, auth_headers, vid)['bukti_kurang'] == ['tautan lapak/pesanan online']
    _bukti_tautan(client, auth_headers, vid)
    assert _rincian(client, auth_headers, vid)['bukti_kurang'] == []
    r = _proses(client, auth_headers, vid, bank_account_id=dunia['akun']['1101-B'].id,
                lines={'1': {'location_id': dunia['lokasi'].id},
                       '2': {'account_id': dunia['akun']['620201-B'].id}})
    assert r.status_code == 200, r.get_json()


# ── Tahap "minta dibelikan": belum dibeli, belum ada notanya ─────────────────

def test_minta_dibelikan_tidak_perlu_nota(client, auth_headers, dunia):
    """Koreksi pemilik 2026-12-09: "kalo pembelian barang terus harus
    menyertakan setiap nota, bukankah itu malah masuknya reimburse bukan kita
    minta ke perusahaan buat beliin?" Barangnya belum dibeli - notanya memang
    belum ada."""
    r = _minta(client, auth_headers, dunia)
    assert r.status_code == 201, r.get_json()
    d = r.get_json()
    assert d['status'] == 'diminta'
    assert d['bukti_kurang'] == [], 'nota tidak boleh diminta sebelum barangnya dibeli'
    assert d['sudah_dibeli'] is False
    # Harganya masih perkiraan: nilai bon belum ada sampai betul-betul dibelanjakan.
    assert d['total_amount'] == 0
    assert d['items'][0]['estimated_unit_price'] == pytest.approx(75000)
    assert d['items'][0]['unit_price'] == 0


def test_minta_dibelikan_tidak_menanyakan_uangnya_dari_mana(client, auth_headers, dunia):
    """Belum dibeli berarti belum ada uang yang keluar dari kantong siapa pun."""
    r = _minta(client, auth_headers, dunia, settlement_request=None)
    assert r.status_code == 201, r.get_json()


def test_belanja_online_wajib_menyertakan_tautannya_sebelum_disetujui(client, auth_headers, dunia):
    """Tautan bukan bukti di tahap ini - tanpa itu yang belanja harus menebak
    barang mana yang dimaksud."""
    vid = _minta(client, auth_headers, dunia, source_type='online',
                 source_name='Tokopedia').get_json()['id']
    r = _setujui(client, auth_headers, vid)
    assert r.status_code == 400 and 'tautan' in r.get_json()['error'].lower()
    _bukti_tautan(client, auth_headers, vid)
    assert _setujui(client, auth_headers, vid).status_code == 200


def test_permintaan_belum_bisa_dijurnalkan_sebelum_dibelanjakan(client, auth_headers, dunia):
    vid = _minta(client, auth_headers, dunia).get_json()['id']
    r = _proses(client, auth_headers, vid, bank_account_id=dunia['akun']['1101-B'].id)
    assert r.status_code == 409 and 'belum dibeli' in r.get_json()['error'].lower()
    _setujui(client, auth_headers, vid)
    r = _proses(client, auth_headers, vid, bank_account_id=dunia['akun']['1101-B'].id)
    assert r.status_code == 409 and 'belum dibelanjakan' in r.get_json()['error'].lower()


def test_alur_penuh_minta_setujui_belanja_jurnal(client, auth_headers, dunia):
    """Harga sebenarnya boleh beda dari perkiraan - itu gunanya dua tahap."""
    vid = _minta(client, auth_headers, dunia).get_json()['id']
    assert _setujui(client, auth_headers, vid).get_json()['status'] == 'disetujui'

    r = _dibelanjakan(client, auth_headers, vid, 82000, reference_number='NOTA-7781')
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d['status'] == 'dibelikan'
    assert d['total_amount'] == pytest.approx(164000)      # 2 x 82.000, bukan perkiraan 150.000
    assert d['reference_number'] == 'NOTA-7781'
    # Sekarang notanya baru wajib.
    assert d['bukti_kurang'] == ['invoice atau nota yang dibayar sendiri (PDF atau tangkapan layar)']

    _bukti_berkas(client, auth_headers, vid)
    r = _proses(client, auth_headers, vid, payment_method='kas_bank',
                bank_account_id=dunia['akun']['1101-B'].id,
                lines={'1': {'account_id': dunia['akun']['620201-B'].id}})
    assert r.status_code == 200, r.get_json()
    assert _saldo('620201-B') == pytest.approx(164000)


def test_yang_belanja_boleh_orang_lain(client, auth_headers, dunia, db_session):
    """Yang minta dan yang belanja sering bukan orang yang sama."""
    vid = _minta(client, auth_headers, dunia).get_json()['id']
    _setujui(client, auth_headers, vid)
    r = _dibelanjakan(client, auth_headers, vid, 80000)
    assert r.status_code == 200, r.get_json()
    from models.purchase_voucher import PurchaseVoucher
    v = db.session.get(PurchaseVoucher, vid)
    assert v.bought_by is not None and v.bought_at is not None


def test_harga_sebenarnya_wajib_lengkap(client, auth_headers, dunia):
    vid = _minta(client, auth_headers, dunia).get_json()['id']
    _setujui(client, auth_headers, vid)
    r = client.post(f'/api/purchase-vouchers/{vid}/dibelanjakan', headers=auth_headers,
                    json={'prices': {}, 'settlement_request': 'bayar_sendiri'})
    assert r.status_code == 400


def test_permintaan_mengabari_finance_sebagai_permintaan(client, auth_headers, dunia):
    vid = _minta(client, auth_headers, dunia).get_json()['id']
    assert any('menunggu persetujuan' in n.title for n in _notif(vid))
    _setujui(client, auth_headers, vid)
    assert any('disetujui' in n.title for n in _notif(vid)), 'pengajunya harus dikabari'


def test_deskripsi_barang_wajib(client, auth_headers, dunia):
    """Diminta pemilik: yang belanja belum tentu yang minta."""
    r = _minta(client, auth_headers, dunia,
               items=[{'item_name': 'Obeng set', 'quantity': 1, 'unit_price': 75000}])
    assert r.status_code == 400 and 'deskripsi' in r.get_json()['error'].lower()


def test_permintaan_bisa_dibatalkan_pengajunya(client, auth_headers, dunia):
    vid = _minta(client, auth_headers, dunia).get_json()['id']
    r = client.post(f'/api/purchase-vouchers/{vid}/cancel', headers=auth_headers,
                    json={'reason': 'tidak jadi butuh'})
    assert r.status_code == 200 and r.get_json()['status'] == 'cancelled'


def test_minta_dibelikan_boleh_tanpa_harga(client, auth_headers, dunia):
    """Pemilik 2026-12-09: "kalo beli barang dari pemasok ga perlu isi jumlah
    harga karena harga kan yg tau dari Finance/Purchasing"."""
    r = _minta(client, auth_headers, dunia, source_type='supplier',
               supplier_id=dunia['pemasok'].id, source_name='Toko Bon Jaya',
               items=[{'item_name': 'Bearing 6205', 'quantity': 4,
                       'notes': 'merek SKF, untuk mesin spunlace'}])
    assert r.status_code == 201, r.get_json()
    d = r.get_json()
    assert d['status'] == 'diminta'
    assert d['items'][0]['estimated_unit_price'] is None, 'harga kosong jangan jadi 0 karangan'
    assert d['estimated_amount'] == 0


def test_bon_yang_sudah_dibeli_tetap_wajib_berharga(client, auth_headers, dunia):
    r = _ajukan(client, auth_headers, dunia,
                items=[{'item_name': 'Obeng set', 'quantity': 1, 'notes': 'mata CRV'}])
    assert r.status_code == 400
    assert 'harga' in r.get_json()['error'].lower()


def test_permintaan_tanpa_harga_tetap_bisa_diproses_sampai_jurnal(client, auth_headers, dunia):
    vid = _minta(client, auth_headers, dunia, source_type='supplier',
                 supplier_id=dunia['pemasok'].id, source_name='Toko Bon Jaya',
                 items=[{'item_name': 'Bearing 6205', 'quantity': 4,
                         'notes': 'merek SKF'}]).get_json()['id']
    _setujui(client, auth_headers, vid)
    r = _dibelanjakan(client, auth_headers, vid, 125000)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['total_amount'] == pytest.approx(500000)
    _bukti_berkas(client, auth_headers, vid)
    r = _proses(client, auth_headers, vid, payment_method='kas_bank',
                bank_account_id=dunia['akun']['1101-B'].id,
                lines={'1': {'account_id': dunia['akun']['620201-B'].id}})
    assert r.status_code == 200, r.get_json()
