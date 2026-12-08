"""Bon Pembelian Barang.

Diminta 2026-12-08: "bikin Bon Pembelian Barang yg bisa menginput barang apa
saja yg dimau bebas tapi bisa juga milih barang dari dropdown, beli dimana,
entah itu dari supplier langsung, online semacam ecommerce atau yg lain,
harganya berapa, keterangannya apa".

Dua keputusan pemilik yang dijaga di sini:
  - barang DARI DAFTAR + ada gudangnya -> masuk stok, dinilai dari harga di bon;
    barang KETIK BEBAS -> langsung jadi biaya, tidak pernah masuk stok.
  - empat cara bayar: kas/bank, talangan karyawan, hutang pemasok, kas kecil.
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


def _bon(client, headers, dunia, **ubah):
    body = {
        'voucher_date': date.today().isoformat(),
        'source_type': 'online', 'source_name': 'Tokopedia - Toko Sinar',
        'payment_method': 'kas_bank', 'bank_account_id': dunia['akun']['1101-B'].id,
        'reference_number': 'INV/TKP/9911', 'notes': 'belanja mendadak',
        'items': [
            {'material_id': dunia['bahan'].id, 'quantity': 10, 'unit_price': 50000,
             'location_id': dunia['lokasi'].id},
            {'item_name': 'Kabel roll 10 meter', 'quantity': 2, 'unit_price': 75000,
             'account_id': dunia['akun']['620107-B'].id, 'notes': 'untuk mesin 3'},
        ],
    }
    body.update(ubah)
    return client.post('/api/purchase-vouchers', headers=headers, json=body)


def _saldo(kode):
    from models.finance import AccountingEntry
    from sqlalchemy import func
    return float(db.session.query(func.coalesce(
        func.sum(AccountingEntry.debit_amount - AccountingEntry.credit_amount), 0)
    ).filter(AccountingEntry.account_code == kode,
             AccountingEntry.status == 'posted').scalar() or 0)


# ── Bentuk dasarnya ──────────────────────────────────────────────────────────

def test_bon_mencampur_barang_daftar_dan_ketik_bebas(client, auth_headers, dunia):
    r = _bon(client, auth_headers, dunia)

    assert r.status_code == 201, r.get_json()
    d = r.get_json()
    assert d['total_amount'] == 650000.0            # 10x50.000 + 2x75.000
    assert d['source_name'] == 'Tokopedia - Toko Sinar'
    assert d['reference_number'] == 'INV/TKP/9911'
    assert len(d['items']) == 2
    daftar, bebas = d['items']
    assert daftar['masuk_stok'] is True and daftar['item_code'] == 'RM-BON'
    assert bebas['masuk_stok'] is False and bebas['item_name'] == 'Kabel roll 10 meter'
    assert bebas['notes'] == 'untuk mesin 3'
    assert d['number'].startswith('BON')


def test_hanya_barang_dari_daftar_yang_menambah_stok(client, auth_headers, dunia):
    from models.wms_advanced import InventoryTransaction

    r = _bon(client, auth_headers, dunia)
    vid = r.get_json()['id']

    mutasi = InventoryTransaction.query.filter_by(reference_type='purchase_voucher',
                                                  reference_id=vid).all()
    assert len(mutasi) == 1, 'barang ketik bebas tidak boleh masuk stok'
    assert mutasi[0].material_id == dunia['bahan'].id
    assert float(mutasi[0].quantity) == 10
    assert float(mutasi[0].unit_cost) == 50000     # dinilai dari harga di bon
    assert float(mutasi[0].total_cost) == 500000


def test_barang_ketik_bebas_tidak_bisa_diberi_gudang(client, auth_headers, dunia):
    """Nama bebas tidak menunjuk barang mana pun - tidak ada yang bisa
    ditambahkan ke stok."""
    r = _bon(client, auth_headers, dunia, items=[
        {'item_name': 'Entah apa', 'quantity': 1, 'unit_price': 1000,
         'location_id': dunia['lokasi'].id}])

    assert r.status_code == 400
    assert 'ketik bebas tidak bisa masuk stok' in r.get_json()['error']


def test_tiap_baris_harus_punya_gudang_atau_akun_beban(client, auth_headers, dunia):
    r = _bon(client, auth_headers, dunia, items=[
        {'item_name': 'Tanpa tujuan', 'quantity': 1, 'unit_price': 1000}])

    assert r.status_code == 400
    assert 'gudang' in r.get_json()['error'] and 'akun beban' in r.get_json()['error']


# ── Jurnalnya ────────────────────────────────────────────────────────────────

def test_jurnalnya_memisahkan_persediaan_dan_biaya(client, auth_headers, dunia):
    awal_kas = _saldo('1101-B')
    awal_persediaan = _saldo('100501-B')
    awal_biaya = _saldo('620107-B')

    _bon(client, auth_headers, dunia)

    assert _saldo('100501-B') == pytest.approx(awal_persediaan + 500000)
    assert _saldo('620107-B') == pytest.approx(awal_biaya + 150000)
    assert _saldo('1101-B') == pytest.approx(awal_kas - 650000)


@pytest.mark.parametrize('cara,akun_kredit', [
    ('kas_bank', '1101-B'),
    ('talangan_karyawan', '200004-B'),
    ('hutang_pemasok', '200001-B'),
])
def test_empat_cara_bayar_mengkredit_akun_yang_benar(client, auth_headers, db_session, dunia,
                                                     cara, akun_kredit):
    tambahan = {'payment_method': cara}
    if cara == 'talangan_karyawan':
        # Tidak perlu menyebut karyawannya - cukup akun hutangnya, siapa yang
        # menalangi ditulis di keterangan bon.
        tambahan.update({'credit_account_id': dunia['akun']['200004-B'].id})
    elif cara == 'hutang_pemasok':
        tambahan.update({'supplier_id': dunia['pemasok'].id, 'source_type': 'supplier'})
        from models.finance import GlobalAccountDefault
        if not GlobalAccountDefault.query.filter_by(transaction_key='accounts_payable').first():
            db_session.add(GlobalAccountDefault(transaction_key='accounts_payable',
                                                account_id=dunia['akun']['200001-B'].id))
            db.session.commit()

    sebelum = _saldo(akun_kredit)
    r = _bon(client, auth_headers, dunia, **tambahan)
    assert r.status_code == 201, r.get_json()
    assert _saldo(akun_kredit) == pytest.approx(sebelum - 650000)


def test_hutang_pemasok_harus_menyebut_pemasoknya(client, auth_headers, dunia):
    r = _bon(client, auth_headers, dunia, payment_method='hutang_pemasok', supplier_id=None)
    assert r.status_code == 400
    assert 'pemasok' in r.get_json()['error'].lower()


# ── Pembatalan ───────────────────────────────────────────────────────────────

def test_membatalkan_membalik_jurnal_dan_mengeluarkan_stoknya(client, auth_headers, dunia):
    from models.wms_advanced import InventoryTransaction

    awal_kas = _saldo('1101-B')
    vid = _bon(client, auth_headers, dunia).get_json()['id']

    r = client.post(f'/api/purchase-vouchers/{vid}/cancel', headers=auth_headers,
                    json={'reason': 'salah toko'})

    assert r.status_code == 200, r.get_json()
    assert r.get_json()['status'] == 'cancelled'
    assert _saldo('1101-B') == pytest.approx(awal_kas), 'jurnalnya harus kembali seperti semula'
    keluar = InventoryTransaction.query.filter_by(reference_type='purchase_voucher_cancel',
                                                  reference_id=vid).all()
    assert len(keluar) == 1 and keluar[0].direction == 'out'


def test_bon_yang_sudah_dibatalkan_tidak_bisa_dibatalkan_lagi(client, auth_headers, dunia):
    vid = _bon(client, auth_headers, dunia).get_json()['id']
    client.post(f'/api/purchase-vouchers/{vid}/cancel', headers=auth_headers, json={})

    r = client.post(f'/api/purchase-vouchers/{vid}/cancel', headers=auth_headers, json={})
    assert r.status_code == 409


# ── Daftar & pilihan ─────────────────────────────────────────────────────────

def test_daftar_tidak_menghitung_yang_dibatalkan(client, auth_headers, dunia):
    _bon(client, auth_headers, dunia)
    vid = _bon(client, auth_headers, dunia).get_json()['id']
    client.post(f'/api/purchase-vouchers/{vid}/cancel', headers=auth_headers, json={})

    d = client.get('/api/purchase-vouchers', headers=auth_headers).get_json()
    assert len(d['vouchers']) == 2
    assert d['total'] == 650000.0, 'bon batal tidak boleh ikut dijumlah'


def test_dropdown_barang_memuat_produk_dan_bahan(client, auth_headers, dunia):
    d = client.get('/api/purchase-vouchers/barang', headers=auth_headers,
                   query_string={'q': 'rayon'}).get_json()
    assert any(x['code'] == 'RM-BON' and x['kind'] == 'material' for x in d['barang'])

    # Tanpa kata kunci pun ada isinya - dropdown kosong membuat orang mengira
    # barangnya memang tidak ada.
    assert client.get('/api/purchase-vouchers/barang', headers=auth_headers).get_json()['barang']


def test_pilihan_formulir_lengkap(client, auth_headers, dunia):
    d = client.get('/api/purchase-vouchers/pilihan', headers=auth_headers).get_json()
    assert [x['key'] for x in d['sumber']] == ['supplier', 'online', 'toko', 'lainnya']
    assert [x['key'] for x in d['cara_bayar']] == ['kas_bank', 'talangan_karyawan',
                                                   'hutang_pemasok', 'kas_kecil']
    assert any(a['code'] == '1101-B' for a in d['akun_kas'])
    assert any(a['code'] == '620107-B' for a in d['akun_beban'])
    assert d['gudang'] and d['suppliers']


def test_hutang_pemasok_tanpa_akun_hutang_memberi_pesan_jelas(client, auth_headers, db_session,
                                                              dunia):
    """Pengaturan yang kurang bukan galat server - orang yang mengisi bon perlu
    tahu persis apa yang harus diatur."""
    from models.finance import GlobalAccountDefault

    GlobalAccountDefault.query.filter_by(transaction_key='accounts_payable').delete()
    dunia['pemasok'].akun_hutang_usaha_id = None
    db.session.commit()

    r = _bon(client, auth_headers, dunia, payment_method='hutang_pemasok',
             supplier_id=dunia['pemasok'].id, source_type='supplier')

    assert r.status_code == 400
    pesan = r.get_json()['error']
    assert 'Akun hutang usaha' in pesan and 'Toko Bon Jaya' in pesan
