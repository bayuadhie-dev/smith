"""Batch Record - catatan pembuatan premix (MBR-IDM-01).

Keputusan pemilik 2026-12-11: "mixing cuma catatan proses". BOM digabung sampai
barang jadi, jadi seluruh komponen dicatat sekali lewat Pemakaian Barang
setelah pengemasan sekunder - tidak ada stok bulk, dan lembar ini TIDAK boleh
menggerakkan stok apa pun.

Angkanya memakai contoh asli dari kertasnya: bets 150 liter, Ethyl Alcohol
78,100% = 117,150 L, CPC 0,150% = 0,225 kg, Grape Flavour 0,050% = 0,075 kg,
Purified Water 21,700% = 32,550 kg.
"""
import itertools
from datetime import date, timedelta

import pytest

from models import db


@pytest.fixture
def formula(client, auth_headers, db_session):
    from models.finance import Account, GlobalAccountDefault
    from models.product import Material

    # Pemotongan kimianya menjurnal Dr BDP / Cr Persediaan, jadi akunnya
    # harus ada - sama seperti Pemakaian Barang biasa.
    akun = {}
    for kode, nama in (('PERS-MBR', 'Persediaan Bahan'), ('WIP-MBR', 'Persediaan BDP')):
        a_ = Account(account_code=kode, account_name=nama, account_type='asset',
                     normal_balance='debit', is_active=True)
        db_session.add(a_)
        akun[kode] = a_
    db_session.commit()
    db_session.add_all([
        GlobalAccountDefault(transaction_key='wip_persediaan', account_id=akun['WIP-MBR'].id),
        GlobalAccountDefault(transaction_key='akun_persediaan_id',
                             account_id=akun['PERS-MBR'].id)])
    db_session.commit()

    bahan = {}
    for kode, nama, satuan in (
            ('KIM-ETA', 'CHEMICAL ETHANOL', 'LTR'),
            ('KIM-CPC', 'CHEMICAL CPC', 'KG'),
            ('KIM-GRP', 'PARFUM GRAPE FLAVOR', 'KG'),
            ('KIM-AQU', 'CHEMICAL AQUADEST', 'KG')):
        m = Material(code=kode, name=nama, material_type='chemical_materials',
                     category='BAHAN KIMIA', primary_uom=satuan, cost_per_unit=1000,
                     is_active=True)
        db_session.add(m)
        bahan[kode] = m
    # Stok kimianya di gudang chemical - menutup lembar MBR memotongnya
    # sebanyak yang ditimbang, jadi tanpa stok lembarnya tidak bisa ditutup.
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone
    zona = WarehouseZone(code='WH-KIM-MBR', name='Gudang Chemical MBR', zone_type='storage',
                         material_type='chemical_materials')
    db_session.add(zona)
    db_session.commit()
    lok = WarehouseLocation(zone_id=zona.id, location_code='KIM-MBR-01', rack='R', level='L',
                            position='P', capacity=99999, capacity_uom='LTR')
    db_session.add(lok)
    db_session.commit()
    for m in bahan.values():
        db_session.add(Inventory(material_id=m.id, location_id=lok.id, batch_number='K-1',
                                 quantity_on_hand=1000, quantity_available=1000,
                                 stock_status='available', is_active=True))
    db_session.commit()

    r = client.post('/api/batch-records/master', headers=auth_headers, json={
        'code': 'MBR-IDM-01', 'title': 'INDOMARET ALCOHOL WIPES',
        'base_code': 'FSI/IDM-001-01/26', 'revision_no': '0',
        'batch_size': 150, 'batch_uom': 'LTR',
        'spec_text': 'pH 5,0 - 6,0 · IR 1,0 - 1,4',
        'adjustment_note': 'Tambahkan Trietanolamin sampai memenuhi spesifikasi.',
        'items': [
            {'material_id': bahan['KIM-ETA'].id, 'percentage': 78.100, 'quantity_std': 117.150},
            {'material_id': bahan['KIM-CPC'].id, 'percentage': 0.150, 'quantity_std': 0.225},
            {'material_id': bahan['KIM-GRP'].id, 'percentage': 0.050, 'quantity_std': 0.075},
            {'material_id': bahan['KIM-AQU'].id, 'percentage': 21.700, 'quantity_std': 32.550},
        ],
        'clearance': [
            {'text': 'Tidak ada material lain di line produksi'},
            {'text': 'Cek kelengkapan material yang akan digunakan'},
            {'text': 'Cek kebersihan mesin mixing, tangki telah disanitasi'},
            {'text': 'Operator memakai alat pengaman lengkap'},
        ],
        'procedure': [
            {'text': 'Timbang semua material sesuai komposisi'},
            {'text': 'Masukkan Purified Water 15% ukuran bets ke tangki utama'},
            {'text': 'Masukkan hasil mixing no.3, bilas Ethyl Alcohol', 'parameter': '5 Menit'},
            {'text': 'Tambahkan Ethyl Alcohol sampai volume', 'parameter': '15 minutes'},
        ],
    })
    assert r.status_code == 201, r.get_json()
    return {'mbr': r.get_json(), 'bahan': bahan, 'lokasi': lok}


_urut = itertools.count(1)


def _lembar(client, headers, formula, **ubah):
    # Nomor batch adalah IDENTITAS lembarnya (pemilik 2026-12-11: "setiap
    # kopian batch record identitas nyambung ke nomor batch"), jadi selalu
    # terisi kecuali tesnya memang mau menguji yang kosong.
    body = {'mbr_id': formula['mbr']['id'], 'made_on': date.today().isoformat(),
            'batch_number': f'IDM/26/12/{next(_urut):03d}'}
    body.update(ubah)
    return client.post('/api/batch-records', headers=headers, json=body)


# ── Formula baku ────────────────────────────────────────────────────────────

def test_formula_tersimpan_lengkap_dengan_jumlah_kiloannya(client, auth_headers, formula):
    """Pemilik: "sudah diketik juga jumlah kiloan dalam ukuran batch yang baku"."""
    d = client.get(f'/api/batch-records/master/{formula["mbr"]["id"]}',
                   headers=auth_headers).get_json()
    assert d['batch_size'] == 150 and d['batch_uom'] == 'LTR'
    baris = {i['item_name']: i for i in d['items']}
    assert baris['CHEMICAL ETHANOL']['percentage'] == pytest.approx(78.1)
    assert baris['CHEMICAL ETHANOL']['quantity_std'] == pytest.approx(117.15)
    assert baris['CHEMICAL ETHANOL']['uom'] == 'LTR'
    assert sum(i['percentage'] for i in d['items']) == pytest.approx(100.0)
    assert sum(i['quantity_std'] for i in d['items']) == pytest.approx(150.0)
    assert len(d['clearance']) == 4 and len(d['procedure']) == 4
    assert d['procedure'][2]['parameter'] == '5 Menit'


def test_kode_formula_tidak_boleh_kembar(client, auth_headers, formula):
    r = client.post('/api/batch-records/master', headers=auth_headers, json={
        'code': 'MBR-IDM-01', 'title': 'Lain', 'batch_size': 10, 'batch_uom': 'LTR',
        'items': [{'item_name': 'X', 'quantity_std': 10}]})
    assert r.status_code == 409 and 'sudah dipakai' in r.get_json()['error']


def test_awalan_kode_harus_cocok_tahapnya(client, auth_headers):
    """Pemilik: "MBR-nama produk-no urut" / "pbr-nama produk atau brand-no urut".

    Cetakan kemasan bernama MBR- dulu lolos tanpa ada yang menyadarinya.
    """
    dasar = {'title': 'Kemasan Octenic', 'batch_size': 100, 'batch_uom': 'KTN',
             'items': [{'item_name': 'X', 'quantity_std': 100}]}
    r = client.post('/api/batch-records/master', headers=auth_headers,
                    json={**dasar, 'code': 'MBR-MBF-01', 'stage': 'kemasan'})
    assert r.status_code == 400 and 'PBR-' in r.get_json()['error']

    r = client.post('/api/batch-records/master', headers=auth_headers,
                    json={**dasar, 'code': 'PBR-MBF-01', 'stage': 'kemasan'})
    assert r.status_code == 201, r.get_json()
    assert r.get_json()['stage'] == 'kemasan'

    # Dan sebaliknya: cetakan mixing tidak boleh diawali PBR-.
    r = client.post('/api/batch-records/master', headers=auth_headers,
                    json={**dasar, 'code': 'PBR-IDM-02', 'stage': 'mixing'})
    assert r.status_code == 400 and 'MBR-' in r.get_json()['error']


def test_kode_tanpa_nomor_urut_ditolak(client, auth_headers):
    """Polanya tiga segmen - "MBR-nama produk-no urut"."""
    r = client.post('/api/batch-records/master', headers=auth_headers, json={
        'code': 'MBR-IDM', 'title': 'Tanpa urut', 'batch_size': 10,
        'batch_uom': 'LTR', 'items': [{'item_name': 'X', 'quantity_std': 10}]})
    assert r.status_code == 400 and 'belum lengkap' in r.get_json()['error']


def test_mbr_dan_pbr_produk_beda_bukan_pasangan(client, auth_headers, formula):
    """Pemilik: "yg kamu lihat bukan pasangannya".

    MBR-IDM-01 itu Indomaret, PBR-MBF-01 itu Mahakam Beta Farma (Octenic) - dua
    produk. Yang memasangkan lembar cuma nomor batch, dan nomor batch yang sama
    boleh dipakai di cetakan berbeda justru supaya bisa dipasangkan.
    """
    pbr = client.post('/api/batch-records/master', headers=auth_headers, json={
        'code': 'PBR-IDM-01', 'title': 'Kemasan Indomaret', 'stage': 'kemasan',
        'batch_size': 100, 'batch_uom': 'KTN',
        'items': [{'item_name': 'KARTON', 'quantity_std': 100}]}).get_json()

    nomor = 'IDM/26/12/900'
    assert _lembar(client, auth_headers, formula, batch_number=nomor).status_code == 201
    r = client.post('/api/batch-records', headers=auth_headers, json={
        'mbr_id': pbr['id'], 'made_on': date.today().isoformat(),
        'batch_number': nomor})
    assert r.status_code == 201, r.get_json()

    d = client.get(f'/api/batch-records?batch_number={nomor}',
                   headers=auth_headers).get_json()
    assert sorted(r['stage'] for r in d['records']) == ['kemasan', 'mixing']


def test_formula_tanpa_ukuran_bets_ditolak(client, auth_headers):
    r = client.post('/api/batch-records/master', headers=auth_headers, json={
        'code': 'MBR-X-01', 'title': 'Tanpa ukuran',
        'items': [{'item_name': 'X', 'quantity_std': 1}]})
    assert r.status_code == 400 and 'Ukuran bets' in r.get_json()['error']


# ── Lembar per bets ─────────────────────────────────────────────────────────

def test_lembar_menyalin_formula_apa_adanya_untuk_ukuran_baku(client, auth_headers, formula):
    r = _lembar(client, auth_headers, formula, batch_number='IDM/26/12/001')
    assert r.status_code == 201, r.get_json()
    d = r.get_json()
    assert d['batch_size'] == 150 and d['status'] == 'draft'
    baris = {i['item_name']: i for i in d['items']}
    assert baris['CHEMICAL ETHANOL']['quantity_std'] == pytest.approx(117.15)
    assert baris['CHEMICAL AQUADEST']['quantity_std'] == pytest.approx(32.55)
    assert len(d['clearance']) == 4 and len(d['procedure']) == 4


def test_bets_setengah_ukuran_diskalakan_bukan_minta_formula_baru(client, auth_headers, formula):
    """Formula ditulis untuk 150 L; bets 75 L tinggal separuhnya."""
    d = _lembar(client, auth_headers, formula, batch_size=75).get_json()
    baris = {i['item_name']: i for i in d['items']}
    assert baris['CHEMICAL ETHANOL']['quantity_std'] == pytest.approx(58.575)
    assert baris['CHEMICAL CPC']['quantity_std'] == pytest.approx(0.1125)
    assert sum(i['quantity_std'] for i in d['items']) == pytest.approx(75.0)


def test_nomor_lembar_ikut_tanggalnya(client, auth_headers, formula):
    kemarin = date.today() - timedelta(days=1)
    d = _lembar(client, auth_headers, formula, made_on=kemarin.isoformat()).get_json()
    assert d['record_number'].startswith(f'BR/{kemarin:%y/%m}/')


def test_tanggal_masa_depan_ditolak(client, auth_headers, formula):
    besok = (date.today() + timedelta(days=1)).isoformat()
    r = _lembar(client, auth_headers, formula, made_on=besok)
    assert r.status_code == 400 and 'masa depan' in r.get_json()['error']


def test_formula_nonaktif_tidak_bisa_dipakai(client, auth_headers, formula):
    client.put(f'/api/batch-records/master/{formula["mbr"]["id"]}', headers=auth_headers,
               json={'is_active': False})
    r = _lembar(client, auth_headers, formula)
    assert r.status_code == 400 and 'tidak aktif' in r.get_json()['error']


# ── Pengisian dan penutupan ─────────────────────────────────────────────────

def _isi_penuh(client, headers, rid, lewati_clearance=False, lewati_timbangan=False):
    d = client.get(f'/api/batch-records/{rid}', headers=headers).get_json()
    body = {
        'items': [{'id': i['id'],
                   'quantity_weighed': None if lewati_timbangan else i['quantity_std'],
                   'material_batch_number': f'B-{i["line_number"]}',
                   'weighed_by': 'Rama', 'checked_by': 'Lisa'} for i in d['items']],
        'steps': [{'id': s['id'], 'done': not lewati_clearance, 'done_by': 'Rama',
                   'verified_by': 'Lisa'} for s in d['clearance']]
        + [{'id': s['id'], 'done': True, 'started_at': '08:00', 'finished_at': '08:20'}
           for s in d['procedure']],
        'result_ph': '5,4', 'result_ir': '1,2',
    }
    return client.put(f'/api/batch-records/{rid}', headers=headers, json=body)


def test_isian_tersimpan_beserta_selisih_timbangannya(client, auth_headers, formula):
    rid = _lembar(client, auth_headers, formula).get_json()['id']
    d = client.get(f'/api/batch-records/{rid}', headers=auth_headers).get_json()
    satu = d['items'][0]

    r = client.put(f'/api/batch-records/{rid}', headers=auth_headers, json={
        'items': [{'id': satu['id'], 'quantity_weighed': 117.3,
                   'material_batch_number': 'ETA/2612/01', 'weighed_by': 'Rama'}],
        'result_ph': '5,4', 'result_ir': '1,2'})
    assert r.status_code == 200, r.get_json()
    baris = r.get_json()['items'][0]
    assert baris['quantity_weighed'] == pytest.approx(117.3)
    assert baris['selisih'] == pytest.approx(0.15)       # 117,30 - 117,15
    assert baris['material_batch_number'] == 'ETA/2612/01'
    assert r.get_json()['result_ph'] == '5,4'


def test_jam_tiap_langkah_tersimpan(client, auth_headers, formula):
    rid = _lembar(client, auth_headers, formula).get_json()['id']
    _isi_penuh(client, auth_headers, rid)
    d = client.get(f'/api/batch-records/{rid}', headers=auth_headers).get_json()
    assert d['procedure'][0]['started_at'] == '08:00'
    assert d['procedure'][0]['finished_at'] == '08:20'


def test_tidak_bisa_ditutup_kalau_line_clearance_belum_lengkap(client, auth_headers, formula):
    """Line clearance ada supaya diperiksa, bukan supaya dilewati."""
    rid = _lembar(client, auth_headers, formula, batch_number='IDM/1').get_json()['id']
    _isi_penuh(client, auth_headers, rid, lewati_clearance=True)
    r = client.post(f'/api/batch-records/{rid}/selesai', headers=auth_headers)
    assert r.status_code == 400 and 'Line clearance belum lengkap' in r.get_json()['error']


def test_tidak_bisa_ditutup_kalau_penimbangan_kosong(client, auth_headers, formula):
    rid = _lembar(client, auth_headers, formula, batch_number='IDM/2').get_json()['id']
    _isi_penuh(client, auth_headers, rid, lewati_timbangan=True)
    r = client.post(f'/api/batch-records/{rid}/selesai', headers=auth_headers)
    assert r.status_code == 400 and 'Penimbangan belum diisi' in r.get_json()['error']


def test_lembar_tanpa_nomor_batch_tidak_pernah_terbit(client, auth_headers, formula):
    """Dulu nomor batch boleh menyusul sampai lembarnya ditutup.

    Pemilik 2026-12-11: "setiap kopian batch record identitas nyambung ke nomor
    batch" - identitas tidak bisa menyusul, jadi pemeriksaannya pindah ke
    penerbitan.
    """
    r = _lembar(client, auth_headers, formula, batch_number='')
    assert r.status_code == 400 and 'Nomor batch' in r.get_json()['error']
    assert _lembar(client, auth_headers, formula, batch_number='   ').status_code == 400


def test_nomor_batch_tidak_boleh_dikosongkan_belakangan(client, auth_headers, formula):
    rid = _lembar(client, auth_headers, formula).get_json()['id']
    r = client.put(f'/api/batch-records/{rid}', headers=auth_headers,
                   json={'batch_number': ''})
    assert r.status_code == 400 and 'Nomor batch' in r.get_json()['error']


def test_satu_nomor_batch_satu_lembar_per_cetakan(client, auth_headers, formula):
    """Kalau identitasnya nomor batch, dua lembar bernomor sama itu kembar."""
    assert _lembar(client, auth_headers, formula, batch_number='IDM/KEMBAR').status_code == 201
    r = _lembar(client, auth_headers, formula, batch_number='IDM/KEMBAR')
    assert r.status_code == 409 and 'sudah punya lembar' in r.get_json()['error']


def test_lembar_bets_yang_sama_bisa_dicari_lewat_nomor_batchnya(client, auth_headers, formula):
    """Itu gunanya identitas bersama: menyandingkan lembar mixing dan kemasan."""
    _lembar(client, auth_headers, formula, batch_number='IDM/CARI/01')
    d = client.get('/api/batch-records?batch_number=IDM/CARI/01',
                   headers=auth_headers).get_json()
    assert [r['batch_number'] for r in d['records']] == ['IDM/CARI/01']


def test_lembar_lengkap_bisa_ditutup_dan_terkunci(client, auth_headers, formula):
    rid = _lembar(client, auth_headers, formula, batch_number='IDM/26/12/001').get_json()['id']
    _isi_penuh(client, auth_headers, rid)
    r = client.post(f'/api/batch-records/{rid}/selesai', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['status'] == 'selesai'

    ubah = client.put(f'/api/batch-records/{rid}', headers=auth_headers, json={'notes': 'x'})
    assert ubah.status_code == 409


def test_pembatalan_wajib_beralasan(client, auth_headers, formula):
    rid = _lembar(client, auth_headers, formula).get_json()['id']
    assert client.post(f'/api/batch-records/{rid}/cancel', headers=auth_headers,
                       json={}).status_code == 400
    r = client.post(f'/api/batch-records/{rid}/cancel', headers=auth_headers,
                    json={'reason': 'salah tangki'})
    assert r.status_code == 200 and r.get_json()['status'] == 'dibatalkan'
    assert 'salah tangki' in r.get_json()['notes']


# ── Yang paling penting: tidak menyentuh stok ───────────────────────────────

def test_menutup_lembar_memotong_kimia_sebanyak_yang_DITIMBANG(client, auth_headers,
                                                                formula, db_session):
    """Pemilik 2026-12-11: "Pemakaian Chemical di MBR tidak perlu rekonsiliasi,
    cukup diinput sesuai angka yang ditimbang ke ERP."

    Yang dipotong angka TIMBANGAN, bukan angka formula - kalau formulanya yang
    dipakai, selisih penimbangan tidak akan pernah terlihat di stok.
    """
    from models.warehouse import Inventory

    rid = _lembar(client, auth_headers, formula, batch_number='IDM/26/12/010').get_json()['id']
    d = client.get(f'/api/batch-records/{rid}', headers=auth_headers).get_json()
    eta = next(i for i in d['items'] if i['item_name'] == 'CHEMICAL ETHANOL')

    body = {
        'items': [{'id': i['id'],
                   # Ethanol ditimbang LEBIH dari formulanya (117,15 jadi 120).
                   'quantity_weighed': 120 if i['id'] == eta['id'] else i['quantity_std'],
                   'material_batch_number': 'K-1'} for i in d['items']],
        'steps': [{'id': s['id'], 'done': True} for s in d['clearance'] + d['procedure']],
    }
    client.put(f'/api/batch-records/{rid}', headers=auth_headers, json=body)
    r = client.post(f'/api/batch-records/{rid}/selesai', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['usage_number'], 'dokumen Pemakaian Barang-nya tidak terbentuk'

    sisa = sum(float(i.quantity_on_hand or 0) for i in Inventory.query.filter_by(
        material_id=formula['bahan']['KIM-ETA'].id).all())
    assert sisa == pytest.approx(880), '1000 - 120 (yang ditimbang), bukan 1000 - 117,15'


def test_pemakaiannya_lewat_dokumen_pemakaian_barang_yang_sama(client, auth_headers, formula):
    """Bukan jalur potong-stok tersendiri: satu tempat melihat "bahan ini
    keluar ke mana", dan jurnalnya ikut terbentuk di sana."""
    from models.material_usage import MaterialUsage

    rid = _lembar(client, auth_headers, formula, batch_number='IDM/26/12/011').get_json()['id']
    _isi_penuh(client, auth_headers, rid)
    r = client.post(f'/api/batch-records/{rid}/selesai', headers=auth_headers)
    assert r.status_code == 200, r.get_json()

    u = MaterialUsage.query.filter_by(usage_number=r.get_json()['usage_number']).one()
    assert 'IDM/26/12/011' in u.notes
    assert len(u.items) == 4, 'keempat kimianya ikut tercatat'


def test_kimia_tanpa_stok_menahan_penutupan_dengan_pesan_yang_jelas(client, auth_headers,
                                                                    formula, db_session):
    from models.warehouse import Inventory

    for inv in Inventory.query.filter_by(material_id=formula['bahan']['KIM-CPC'].id).all():
        inv.quantity_on_hand = 0
        inv.quantity_available = 0
    db_session.commit()

    rid = _lembar(client, auth_headers, formula, batch_number='IDM/26/12/012').get_json()['id']
    _isi_penuh(client, auth_headers, rid)
    r = client.post(f'/api/batch-records/{rid}/selesai', headers=auth_headers)
    assert r.status_code == 409
    assert 'CHEMICAL CPC' in r.get_json()['error']


def test_kain_dan_kemasan_tidak_disentuh_di_lembar_mixing(client, auth_headers, formula,
                                                          db_session):
    """Keduanya direkonsiliasi di PBR dan dicatat sekali sesudah pengemasan
    sekunder - lembar mixing tidak boleh ikut memotongnya."""
    from models.product import Material
    from models.warehouse import Inventory

    kain = Material(code='KAIN-MBR', name='KAIN SPUNLACE', material_type='raw_materials',
                    category='BAHAN BAKU', primary_uom='KG', cost_per_unit=1, is_active=True)
    db_session.add(kain)
    db_session.commit()
    db_session.add(Inventory(material_id=kain.id, location_id=formula['lokasi'].id,
                             quantity_on_hand=700, quantity_available=700,
                             stock_status='available', is_active=True))
    db_session.commit()

    # Kain ditambahkan ke formulanya, lalu lembarnya dijalankan sampai ditutup.
    m = client.get(f'/api/batch-records/master/{formula["mbr"]["id"]}',
                   headers=auth_headers).get_json()
    client.put(f'/api/batch-records/master/{formula["mbr"]["id"]}', headers=auth_headers, json={
        'items': [{'material_id': i['material_id'], 'percentage': i['percentage'],
                   'quantity_std': i['quantity_std'], 'uom': i['uom']} for i in m['items']]
        + [{'material_id': kain.id, 'quantity_std': 20, 'uom': 'KG'}]})

    rid = _lembar(client, auth_headers, formula, batch_number='IDM/26/12/013').get_json()['id']
    _isi_penuh(client, auth_headers, rid)
    assert client.post(f'/api/batch-records/{rid}/selesai',
                       headers=auth_headers).status_code == 200

    sisa = sum(float(i.quantity_on_hand or 0) for i in
               Inventory.query.filter_by(material_id=kain.id).all())
    assert sisa == pytest.approx(700), 'kain tidak boleh berkurang di lembar mixing'
