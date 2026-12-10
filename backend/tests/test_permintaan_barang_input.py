"""Cara pengisian Permintaan Barang - keluhan pemilik 2026-12-10:
"cara inoutnya masih ga sama dengan accurate".

Tiga hal yang dijaga di sini, semuanya pernah salah:

1. Pilihan barangnya. Formulirnya memanggil `/api/materials` tanpa `per_page`,
   yang bawaannya **20 baris** - dari 1.400-an barang Fengsheng. Barang yang mau
   diminta hampir pasti tidak ada di pilihannya, tanpa sepatah kata pun di layar.
2. Tanggal dokumennya dibuang. `issue_date` dikirim formulir sejak lama dan di
   route-nya ditimpa `get_local_now()`, jadi permintaan untuk kemarin tersimpan
   bertanggal hari ini - dan nomornya ikut periode hari ini.
3. Baris berbarang tak dikenal dilewati diam-diam (`continue`), jadi dokumennya
   tersimpan dengan baris lebih sedikit dari yang diisi.
"""
from datetime import date, timedelta

import pytest


@pytest.fixture
def dunia(db_session, test_user):
    """Satu SPK yang SPK-nya sudah dicetak (gerbang wajib), BOM-nya terisi."""
    from models.document_management import Document
    from models.product import Material, Product
    from models.production import BillOfMaterials, BOMItem, WorkOrder
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    produk = Product(code='PRD-PMT', name='Tisu Permintaan', material_type='finished_goods',
                     primary_uom='KARTON', is_active=True)
    bahan = [Material(code=f'BHN-PMT-{n:02d}', name=f'Bahan Permintaan {n:02d}',
                      material_type='raw_materials', category='BAHAN BAKU', primary_uom='KG',
                      cost_per_unit=1000, is_active=True) for n in range(1, 26)]
    db_session.add(produk)
    db_session.add_all(bahan)
    db_session.commit()

    zona = WarehouseZone(code='WH-PMT', name='Gudang Permintaan', zone_type='storage',
                         material_type='all')
    db_session.add(zona)
    db_session.commit()
    lok = WarehouseLocation(zone_id=zona.id, location_code='PMT-01', rack='R', level='L',
                            position='P', capacity=99999, capacity_uom='KG')
    db_session.add(lok)
    db_session.commit()
    db_session.add(Inventory(material_id=bahan[0].id, location_id=lok.id, batch_number='PMT-B1',
                             quantity_on_hand=300, quantity_available=300,
                             stock_status='available', is_active=True))

    wo = WorkOrder(wo_number='WO-PMT-1', product_id=produk.id, quantity=10, uom='KARTON',
                   status='released')
    db_session.add(wo)
    db_session.commit()
    # Gerbang wajib: Cetak SPK dulu, baru Permintaan Barang.
    db_session.add(Document(document_number='SPK/PMT/1', document_type='spk', document_data={},
                            reference_type='work_order', reference_id=wo.id, status='generated'))

    bom = BillOfMaterials(bom_number='BOM-PMT-1', product_id=produk.id, is_active=True,
                          batch_size=1, batch_uom='KARTON', created_by=test_user.id)
    db_session.add(bom)
    db_session.commit()
    db_session.add_all([
        BOMItem(bom_id=bom.id, line_number=1, material_id=bahan[0].id, quantity=5, uom='KG',
                conversion_factor=1),
        BOMItem(bom_id=bom.id, line_number=2, material_id=bahan[1].id, quantity=2, uom='KG',
                conversion_factor=1),
    ])
    db_session.commit()
    return {'wo': wo, 'bahan': bahan, 'lok': lok, 'produk': produk, 'zona': zona}


def _minta(client, headers, d, **ubah):
    body = {'work_order_id': d['wo'].id, 'from_zone_id': d['zona'].id,
            'issue_date': date.today().isoformat(),
            'items': [{'material_id': d['bahan'][0].id, 'description': 'Bahan Permintaan 01',
                       'required_quantity': 25, 'uom': 'KG'}]}
    body.update(ubah)
    return client.post('/api/production/material-issues', headers=headers, json=body)


# ── 1. Pilihan barang: semuanya, bukan 20 ────────────────────────────────────

def test_pilihan_memuat_semua_barang_aktif_bukan_20_pertama(client, auth_headers, dunia):
    r = client.get('/api/production/material-issues/pilihan', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    kode = {m['code'] for m in r.get_json()['materials']}
    # 25 barang uji dibuat; yang ke-25 pasti di luar halaman pertama `/api/materials`.
    assert 'BHN-PMT-25' in kode
    assert len([k for k in kode if k.startswith('BHN-PMT-')]) == 25


def test_pilihan_menyebut_stok_yang_ada(client, auth_headers, dunia):
    d = client.get('/api/production/material-issues/pilihan', headers=auth_headers).get_json()
    satu = next(m for m in d['materials'] if m['code'] == 'BHN-PMT-01')
    kosong = next(m for m in d['materials'] if m['code'] == 'BHN-PMT-02')
    assert satu['stock_available'] == pytest.approx(300) and satu['uom'] == 'KG'
    assert kosong['stock_available'] == 0


def test_pilihan_memuat_spk_dan_gudang_dalam_satu_panggilan(client, auth_headers, dunia):
    d = client.get('/api/production/material-issues/pilihan', headers=auth_headers).get_json()
    assert any(s['wo_number'] == 'WO-PMT-1' for s in d['work_orders'])
    assert any(l['label'] == 'Gudang Permintaan / PMT-01' for l in d['locations'])
    # GUDANG (zona), bukan lokasi rak - itu yang diminta mengirim di Accurate.
    assert any(z['name'] == 'Gudang Permintaan' for z in d['zones'])


# ── 2. Tombol "Ambil": mengisi formulir dari BOM SPK ─────────────────────────

def test_ambil_bom_menghitung_kebutuhan_dari_jumlah_spk(client, auth_headers, dunia):
    r = client.get(f'/api/production/material-issues/bom-lines/{dunia["wo"].id}',
                   headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    baris = {b['item_code']: b for b in d['lines']}
    assert baris['BHN-PMT-01']['required_quantity'] == pytest.approx(50)   # 5 x 10
    assert baris['BHN-PMT-02']['required_quantity'] == pytest.approx(20)   # 2 x 10
    assert baris['BHN-PMT-01']['stock_available'] == pytest.approx(300)
    assert baris['BHN-PMT-02']['kurang'] == pytest.approx(20), 'stoknya kosong'


def test_ambil_bom_mengurangi_yang_sudah_pernah_diminta(client, auth_headers, dunia):
    """Menekan Ambil dua kali tidak boleh melipatgandakan permintaannya."""
    assert _minta(client, auth_headers, dunia).status_code == 201

    d = client.get(f'/api/production/material-issues/bom-lines/{dunia["wo"].id}',
                   headers=auth_headers).get_json()
    satu = next(b for b in d['lines'] if b['item_code'] == 'BHN-PMT-01')
    assert satu['already_requested'] == pytest.approx(25)
    assert satu['required_quantity'] == pytest.approx(25), 'sisa 50 - 25'


def test_ambil_bom_pada_produk_tanpa_bom_menjawab_dengan_penjelasan(client, auth_headers,
                                                                    db_session, dunia):
    from models.document_management import Document
    from models.product import Product
    from models.production import WorkOrder

    lain = Product(code='PRD-NOBOM', name='Tanpa BOM', material_type='finished_goods',
                   primary_uom='PCS', is_active=True)
    db_session.add(lain)
    db_session.commit()
    wo = WorkOrder(wo_number='WO-NOBOM', product_id=lain.id, quantity=5, uom='PCS',
                   status='released')
    db_session.add(wo)
    db_session.commit()
    db_session.add(Document(document_number='SPK/NOBOM/1', document_type='spk', document_data={},
                            reference_type='work_order', reference_id=wo.id, status='generated'))
    db_session.commit()

    d = client.get(f'/api/production/material-issues/bom-lines/{wo.id}',
                   headers=auth_headers).get_json()
    assert d['lines'] == [] and 'belum punya BOM' in d['message']


def test_ambil_bom_spk_tak_dikenal(client, auth_headers):
    assert client.get('/api/production/material-issues/bom-lines/999999',
                      headers=auth_headers).status_code == 404


# ── 3. Yang diisi di formulir benar-benar tersimpan ─────────────────────────

def test_tanggal_yang_diisi_yang_tersimpan_bukan_hari_ini(client, auth_headers, dunia):
    from models.material_issue import MaterialIssue

    kemarin = date.today() - timedelta(days=1)
    r = _minta(client, auth_headers, dunia, issue_date=kemarin.isoformat())
    assert r.status_code == 201, r.get_json()

    mi = MaterialIssue.query.filter_by(work_order_id=dunia['wo'].id).first()
    assert mi.issue_date.date() == kemarin
    # Nomornya ikut periode tanggal dokumennya, bukan periode hari ini.
    assert kemarin.strftime('%Y%m') in mi.issue_number


def test_tanggal_masa_depan_ditolak(client, auth_headers, dunia):
    besok = (date.today() + timedelta(days=1)).isoformat()
    r = _minta(client, auth_headers, dunia, issue_date=besok)
    assert r.status_code == 400
    assert 'masa depan' in str(r.get_json())


def test_baris_berbarang_tak_dikenal_ditolak_bukan_dibuang(client, auth_headers, dunia):
    """Dulu baris semacam ini dilewati diam-diam: dokumennya tersimpan dengan
    baris lebih sedikit dari yang diisi, dan tidak ada yang tahu."""
    from models.material_issue import MaterialIssue

    r = _minta(client, auth_headers, dunia, items=[
        {'material_id': dunia['bahan'][0].id, 'required_quantity': 10, 'uom': 'KG'},
        {'material_id': 999999, 'required_quantity': 5, 'uom': 'KG'},
    ])
    assert r.status_code == 400
    assert 'Baris 2' in str(r.get_json())
    assert MaterialIssue.query.filter_by(work_order_id=dunia['wo'].id).count() == 0, \
        'dokumennya tidak boleh ikut tersimpan'


def test_jumlah_nol_ditolak(client, auth_headers, dunia):
    r = _minta(client, auth_headers, dunia, items=[
        {'material_id': dunia['bahan'][0].id, 'required_quantity': 0, 'uom': 'KG'}])
    assert r.status_code == 400 and 'lebih dari 0' in str(r.get_json())


def test_tanpa_baris_ditolak(client, auth_headers, dunia):
    r = _minta(client, auth_headers, dunia, items=[])
    assert r.status_code == 400 and 'minimal satu barang' in str(r.get_json())


def test_gudang_yang_diminta_ikut_tersimpan(client, auth_headers, dunia):
    from models.material_issue import MaterialIssue

    r = _minta(client, auth_headers, dunia, items=[
        {'material_id': dunia['bahan'][0].id, 'required_quantity': 10, 'uom': 'KG',
         'warehouse_location_id': dunia['lok'].id, 'notes': 'ambil dari rak depan'}])
    assert r.status_code == 201, r.get_json()
    item = MaterialIssue.query.filter_by(work_order_id=dunia['wo'].id).first().items[0]
    assert item.warehouse_location_id == dunia['lok'].id


def test_nomor_berikutnya_bisa_dilihat_sebelum_disimpan(client, auth_headers, dunia):
    """Di Accurate nomor dokumennya kelihatan sejak formulirnya dibuka, dan ikut
    berubah kalau tanggalnya dipindah ke bulan lain."""
    from models.material_issue import MaterialIssue

    r = client.get('/api/production/material-issues/next-number', headers=auth_headers,
                   query_string={'tanggal': date.today().isoformat()})
    assert r.status_code == 200, r.get_json()
    pratinjau = r.get_json()['next_number']
    assert date.today().strftime('%Y%m') in pratinjau

    # Melihatnya tidak boleh MEMAKAI nomornya.
    assert client.get('/api/production/material-issues/next-number',
                      headers=auth_headers).get_json()['next_number'] == pratinjau

    assert _minta(client, auth_headers, dunia).status_code == 201
    assert MaterialIssue.query.first().issue_number == pratinjau


def test_nomor_berikutnya_ikut_periode_tanggalnya(client, auth_headers):
    lalu = date(date.today().year - 1, 3, 15)
    d = client.get('/api/production/material-issues/next-number', headers=auth_headers,
                   query_string={'tanggal': lalu.isoformat()}).get_json()
    assert lalu.strftime('%Y%m') in d['next_number']


# ── 4. Bentuknya mengikuti Accurate (tangkapan layar Falmaco, 2026-12-10) ────

def test_gudang_pengirim_wajib(client, auth_headers, dunia):
    """Di Accurate, Permintaan "Kirim Barang" menyebut GUDANG yang diminta
    mengirim - itu isian utamanya. Dokumen kita dulu tidak punya tempatnya."""
    r = _minta(client, auth_headers, dunia, from_zone_id=None)
    assert r.status_code == 400
    assert 'gudang yang diminta mengirim' in str(r.get_json())


def test_gudang_tujuan_tidak_boleh_sama_dengan_asal(client, auth_headers, dunia):
    r = _minta(client, auth_headers, dunia, to_zone_id=dunia['zona'].id)
    assert r.status_code == 400
    assert 'tidak boleh sama' in str(r.get_json())


def test_gudangnya_tersimpan_dan_terbaca_lagi(client, auth_headers, db_session, dunia):
    from models.warehouse import WarehouseZone

    area = WarehouseZone(code='AREA-PMT', name='Area Produksi Permintaan',
                         zone_type='production', material_type='all')
    db_session.add(area)
    db_session.commit()

    r = _minta(client, auth_headers, dunia, to_zone_id=area.id)
    assert r.status_code == 201, r.get_json()
    mid = r.get_json()['data']['id']

    d = client.get(f'/api/production/material-issues/{mid}',
                   headers=auth_headers).get_json()['material_issue']
    assert d['from_zone_name'] == 'Gudang Permintaan'
    assert d['to_zone_name'] == 'Area Produksi Permintaan'


def test_tanpa_spk_tetap_boleh_disimpan(client, auth_headers, dunia):
    """Accurate tidak mengenal SPK sama sekali. Permintaan perawatan, sampel,
    atau trial harus bisa dicatat tanpa menunjuk pesanan produksi mana pun.

    Penelusuran biaya ke SPK tidak ikut hilang: yang menempelkan biaya bahan ke
    pesanan produksi adalah Pemakaian Barang, bukan permintaan ini.
    """
    from models.material_issue import MaterialIssue

    r = _minta(client, auth_headers, dunia, work_order_id=None)
    assert r.status_code == 201, r.get_json()
    mi = MaterialIssue.query.filter_by(id=r.get_json()['data']['id']).first()
    assert mi.work_order_id is None and mi.from_zone_id == dunia['zona'].id


def test_nomor_bisa_ditulis_sendiri(client, auth_headers, dunia):
    """Saklar "Nomor #" di Accurate mematikan penomoran otomatis."""
    from models.material_issue import MaterialIssue

    r = _minta(client, auth_headers, dunia, issue_number='011/FNI/12/2026')
    assert r.status_code == 201, r.get_json()
    assert MaterialIssue.query.first().issue_number == '011/FNI/12/2026'


def test_nomor_tulisan_sendiri_yang_kembar_ditolak(client, auth_headers, dunia):
    from models.material_issue import MaterialIssue

    assert _minta(client, auth_headers, dunia, issue_number='SAMA-1').status_code == 201
    r = _minta(client, auth_headers, dunia, issue_number='SAMA-1')
    assert r.status_code == 409 and 'sudah dipakai' in str(r.get_json())
    assert MaterialIssue.query.count() == 1


def test_tgl_diminta_tersimpan_per_baris(client, auth_headers, dunia):
    """Kolom "Tgl Diminta" di Accurate ada PER BARIS: satu permintaan bisa
    memuat bahan yang dipakai hari ini dan kemasan untuk minggu depan."""
    from models.material_issue import MaterialIssue

    besok = (date.today() + timedelta(days=1)).isoformat()
    lusa = (date.today() + timedelta(days=2)).isoformat()
    r = _minta(client, auth_headers, dunia, items=[
        {'material_id': dunia['bahan'][0].id, 'required_quantity': 5, 'uom': 'KG',
         'required_date': besok},
        {'material_id': dunia['bahan'][1].id, 'required_quantity': 7, 'uom': 'KG',
         'required_date': lusa},
    ])
    assert r.status_code == 201, r.get_json()
    item = {i.material_id: i for i in MaterialIssue.query.first().items}
    assert item[dunia['bahan'][0].id].required_date.isoformat() == besok
    assert item[dunia['bahan'][1].id].required_date.isoformat() == lusa


def test_tgl_diminta_kosong_ikut_tanggal_dokumennya(client, auth_headers, dunia):
    from models.material_issue import MaterialIssue

    kemarin = date.today() - timedelta(days=1)
    r = _minta(client, auth_headers, dunia, issue_date=kemarin.isoformat())
    assert r.status_code == 201, r.get_json()
    assert MaterialIssue.query.first().items[0].required_date == kemarin


# ── 5. Blok INVENTORY STOCK DATA pada bon kertas FRM-PIC-06 ─────────────────

def test_opening_balance_dibekukan_dari_stok_gudang_pengirim(client, auth_headers, dunia):
    """Bon kertas Falmaco menulis stok gudang saat permintaan datang. Angkanya
    dibekukan, bukan dihitung ulang - kalau tidak, pembelian yang masuk
    belakangan mengubah angka yang sudah ditandatangani."""
    from models.material_issue import MaterialIssue
    from models.warehouse import Inventory

    r = _minta(client, auth_headers, dunia, items=[
        {'material_id': dunia['bahan'][0].id, 'required_quantity': 25, 'uom': 'KG'}])
    assert r.status_code == 201, r.get_json()
    mid = r.get_json()['data']['id']
    item = MaterialIssue.query.get(mid).items[0]
    assert float(item.opening_balance) == 300

    # Stok gudang bertambah sesudahnya - angka di bon tidak boleh ikut berubah.
    inv = Inventory.query.filter_by(material_id=dunia['bahan'][0].id).first()
    inv.quantity_on_hand = 900
    inv.quantity_available = 900
    from models import db
    db.session.commit()

    d = client.get(f'/api/production/material-issues/{mid}',
                   headers=auth_headers).get_json()['material_issue']
    assert d['items'][0]['opening_balance'] == 300


def test_closing_balance_dan_belum_diberikan_dihitung_seperti_di_kertas(client, auth_headers,
                                                                        dunia, db_session):
    """Opening - Dikeluarkan = Closing, dan Diminta - Dikeluarkan = Belum
    Diberikan. Contoh di kertas: 51 - 4 = 47."""
    from models.material_issue import MaterialIssue

    r = _minta(client, auth_headers, dunia, items=[
        {'material_id': dunia['bahan'][0].id, 'required_quantity': 10, 'uom': 'KG'}])
    mid = r.get_json()['data']['id']

    # Gudang menyerahkan 4 dari 10 (terisi dari Kirim/Terima Barang).
    mi = MaterialIssue.query.get(mid)
    mi.items[0].issued_quantity = 4
    db_session.commit()

    baris = client.get(f'/api/production/material-issues/{mid}',
                       headers=auth_headers).get_json()['material_issue']['items'][0]
    assert baris['opening_balance'] == 300
    assert baris['issued_quantity'] == 4
    assert baris['closing_balance'] == 296
    assert baris['belum_diberikan'] == 6


def test_spesifikasi_tersimpan_per_baris(client, auth_headers, dunia):
    """Kolom "Spesifikasi" di bon kertas - pembeda barang bernama sama."""
    from models.material_issue import MaterialIssue

    r = _minta(client, auth_headers, dunia, items=[
        {'material_id': dunia['bahan'][0].id, 'required_quantity': 5, 'uom': 'KG',
         'specification': '2 inch bening'}])
    assert r.status_code == 201, r.get_json()
    assert MaterialIssue.query.first().items[0].specification == '2 inch bening'


def test_opening_balance_dibaca_dari_gudang_pengirim_bukan_seluruh_pabrik(
        client, auth_headers, dunia, db_session):
    """Stok barang yang sama di gudang LAIN tidak boleh ikut terhitung - yang
    ditulis di bon itu stok gudang yang diminta mengirim."""
    from models.material_issue import MaterialIssue
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    lain = WarehouseZone(code='WH-LAIN', name='Gudang Lain', zone_type='storage',
                         material_type='all')
    db_session.add(lain)
    db_session.commit()
    lok = WarehouseLocation(zone_id=lain.id, location_code='LAIN-01', rack='R', level='L',
                            position='P', capacity=9999, capacity_uom='KG')
    db_session.add(lok)
    db_session.commit()
    db_session.add(Inventory(material_id=dunia['bahan'][0].id, location_id=lok.id,
                             quantity_on_hand=5000, quantity_available=5000,
                             stock_status='available', is_active=True))
    db_session.commit()

    r = _minta(client, auth_headers, dunia, items=[
        {'material_id': dunia['bahan'][0].id, 'required_quantity': 1, 'uom': 'KG'}])
    assert float(MaterialIssue.query.get(r.get_json()['data']['id']).items[0].opening_balance) == 300
