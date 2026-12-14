"""Bon Permintaan Barang harian - keputusan pemilik 2026-12-14.

Produksi meminta berulang sepanjang hari dari banyak mesin: minta, dikirim
gudang, diterima produksi, lalu minta lagi. Satu bon per hari untuk tiap
gudang -> Area Produksi; permintaan berikutnya DITAMBAHKAN ke bon itu, dan bon
tutup otomatis saat ganti hari.

Dua kesalahan lama yang muncul begitu satu bon memuat barang yang sama dua
kali ikut dijaga di sini:
- penerimaan ditempelkan utuh ke SETIAP baris barang yang sama;
- sisa di layar Pemindahan mengurangkan yang sudah diterima DAN seluruh
  kiriman, jadi barang yang sudah sampai terhitung dua kali.
"""
from datetime import date, datetime, timedelta

import pytest

from models import db


@pytest.fixture
def pabrik(db_session):
    from models.product import Material
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone

    m = Material(code='BON-01', name='Kemasan Bon', material_type='raw_materials',
                 category='packaging', primary_uom='PCS', cost_per_unit=1, is_active=True)
    gudang = WarehouseZone(code='WH-BON', name='Gudang Bon', zone_type='storage', material_type='all')
    area = WarehouseZone(code='AREA-BON', name='Area Bon', zone_type='production', material_type='all')
    area2 = WarehouseZone(code='AREA-BON2', name='Area Bon Dua', zone_type='production', material_type='all')
    db_session.add_all([m, gudang, area, area2])
    db_session.commit()
    lg = WarehouseLocation(zone_id=gudang.id, location_code='BON-G', rack='R', level='L', position='P',
                           capacity=99999, capacity_uom='PCS')
    la = WarehouseLocation(zone_id=area.id, location_code='BON-A', rack='R', level='L', position='P',
                           capacity=99999, capacity_uom='PCS')
    db_session.add_all([lg, la])
    db_session.commit()
    db_session.add(Inventory(material_id=m.id, location_id=lg.id, batch_number='B1', quantity_on_hand=1000,
                             quantity_available=1000, stock_status='available', is_active=True))
    db_session.commit()
    return {'m': m, 'gudang': gudang, 'area': area, 'area2': area2, 'lg': lg, 'la': la}


def _minta(client, h, p, qty=4, area=None, **lain):
    body = {'from_zone_id': p['gudang'].id, 'to_zone_id': (area or p['area']).id,
            'issue_date': date.today().isoformat(),
            'items': [{'material_id': p['m'].id, 'required_quantity': qty, 'uom': 'PCS'}]}
    body.update(lain)
    return client.post('/api/production/material-issues', headers=h, json=body)


def _tambah_barang(client, h, p, bon_id, qty):
    return client.post(f'/api/production/material-issues/{bon_id}/tambah', headers=h,
                       json={'items': [{'material_id': p['m'].id, 'required_quantity': qty, 'uom': 'PCS'}]})


def _kirim_terima(client, h, p, bon_id, qty, terima=None):
    r = client.post('/api/stock-transfers', headers=h, json={
        'source_type': 'material_issue', 'source_id': bon_id,
        'from_location_id': p['lg'].id, 'to_location_id': p['la'].id,
        'lines': [{'material_id': p['m'].id, 'item_name': 'Kemasan Bon', 'quantity': qty, 'batch_number': 'B1'}]})
    assert r.status_code == 201, r.get_json()
    tid = r.get_json()['id']
    assert client.post(f'/api/stock-transfers/{tid}/ship', headers=h, json={}).status_code == 200
    d = client.get(f'/api/stock-transfers/{tid}', headers=h).get_json()
    r = client.post(f'/api/stock-transfers/{tid}/receive', headers=h, json={
        'lines': [{'line_id': l['id'], 'quantity': terima if terima is not None else l['outstanding']}
                  for l in d['lines']]})
    assert r.status_code in (200, 201), r.get_json()
    return tid


def _sisa_di_layar(client, h, bon_id):
    src = client.get('/api/stock-transfers/sources', headers=h).get_json()['sources']
    s = [x for x in src if x['source_type'] == 'material_issue' and x['source_id'] == bon_id]
    return sum(l['quantity'] for l in s[0]['lines']) if s else 0


# ── satu bon per area per hari ──────────────────────────────────────────────

def test_permintaan_kedua_hari_itu_diarahkan_ke_bon_yang_ada(client, auth_headers, pabrik):
    a = _minta(client, auth_headers, pabrik)
    assert a.status_code == 201, a.get_json()
    b = _minta(client, auth_headers, pabrik)
    assert b.status_code == 409
    assert b.get_json()['bon_id'] == a.get_json()['data']['id']


def test_area_lain_boleh_bon_sendiri(client, auth_headers, pabrik):
    assert _minta(client, auth_headers, pabrik).status_code == 201
    assert _minta(client, auth_headers, pabrik, area=pabrik['area2']).status_code == 201


def test_bon_hari_ini_bisa_dicari(client, auth_headers, pabrik):
    bon = _minta(client, auth_headers, pabrik).get_json()['data']
    r = client.get('/api/production/material-issues/bon-hari-ini', headers=auth_headers,
                   query_string={'from_zone_id': pabrik['gudang'].id, 'to_zone_id': pabrik['area'].id})
    assert r.get_json()['bon']['id'] == bon['id']


# ── tambah baris ────────────────────────────────────────────────────────────

def test_tambah_tidak_menyentuh_baris_lama(client, auth_headers, pabrik):
    from models.material_issue import MaterialIssueItem

    bon = _minta(client, auth_headers, pabrik, qty=4).get_json()['data']['id']
    awal = MaterialIssueItem.query.filter_by(material_issue_id=bon).one()
    beku = float(awal.opening_balance)
    _kirim_terima(client, auth_headers, pabrik, bon, 4)      # stok gudang turun 4

    r = _tambah_barang(client, auth_headers, pabrik, bon, 2)
    assert r.status_code == 201, r.get_json()
    baris = MaterialIssueItem.query.filter_by(material_issue_id=bon).order_by(MaterialIssueItem.line_number).all()
    assert [b.line_number for b in baris] == [1, 2]
    assert float(baris[0].opening_balance) == beku            # tetap beku
    assert float(baris[1].opening_balance) == beku - 4        # stok saat baris ini diminta


def test_bon_kemarin_sudah_tutup(client, auth_headers, pabrik):
    from models.material_issue import MaterialIssue

    bon = _minta(client, auth_headers, pabrik).get_json()['data']['id']
    mi = db.session.get(MaterialIssue, bon)
    mi.issue_date = datetime.now() - timedelta(days=1)
    db.session.commit()
    r = _tambah_barang(client, auth_headers, pabrik, bon, 2)
    assert r.status_code == 409
    assert 'sudah tutup' in str(r.get_json())


def test_ubah_ditolak_setelah_ada_kiriman(client, auth_headers, pabrik):
    bon = _minta(client, auth_headers, pabrik, qty=4).get_json()['data']['id']
    _kirim_terima(client, auth_headers, pabrik, bon, 4)
    r = client.put(f'/api/production/material-issues/{bon}', headers=auth_headers, json={
        'items': [{'material_id': pabrik['m'].id, 'required_quantity': 1, 'uom': 'PCS'}]})
    assert r.status_code == 409


# ── barang yang sama dua kali dalam satu bon ────────────────────────────────

def test_baris_siang_tidak_ikut_terbaca_sudah_diserahkan(client, auth_headers, pabrik):
    from models.material_issue import MaterialIssueItem

    bon = _minta(client, auth_headers, pabrik, qty=4).get_json()['data']['id']
    _kirim_terima(client, auth_headers, pabrik, bon, 4)
    _tambah_barang(client, auth_headers, pabrik, bon, 2)

    pagi, siang = MaterialIssueItem.query.filter_by(material_issue_id=bon).order_by(MaterialIssueItem.line_number).all()
    assert float(pagi.issued_quantity) == 4
    assert float(siang.issued_quantity or 0) == 0
    assert _sisa_di_layar(client, auth_headers, bon) == 2     # yang siang ditawarkan untuk dikirim

    _kirim_terima(client, auth_headers, pabrik, bon, 2)
    db.session.expire_all()
    pagi, siang = MaterialIssueItem.query.filter_by(material_issue_id=bon).order_by(MaterialIssueItem.line_number).all()
    assert float(pagi.issued_quantity) == 4 and float(siang.issued_quantity) == 2
    assert _sisa_di_layar(client, auth_headers, bon) == 0


def test_sisa_di_layar_tidak_menghitung_dua_kali(client, auth_headers, pabrik):
    """Diminta 10, dikirim & diterima 4: sisanya 6, bukan 2."""
    bon = _minta(client, auth_headers, pabrik, qty=10).get_json()['data']['id']
    _kirim_terima(client, auth_headers, pabrik, bon, 4)
    assert _sisa_di_layar(client, auth_headers, bon) == 6


def test_terima_barang_sudah_menjadi_konfirmasi_penerimaan(client, auth_headers, pabrik):
    """Bon 012/FNI/12/2026 sudah diterima lewat Terima Barang tapi layarnya masih
    "Menunggu Konfirmasi Diterima" - layar hanya membaca tombol lama."""
    bon = _minta(client, auth_headers, pabrik, qty=4).get_json()['data']['id']
    _kirim_terima(client, auth_headers, pabrik, bon, 4)
    d = client.get(f'/api/production/material-issues/{bon}', headers=auth_headers).get_json()['material_issue']
    assert d['status'] == 'issued'
    assert d['received_confirmed_at'] and d['received_confirmed_by']
    assert d['received_confirmed_via'].endswith('-1')        # nomor Terima Barang: nomor kirim + "-1"


def test_dikeluarkan_terbaca_dari_kirim_barang(client, auth_headers, pabrik):
    bon = _minta(client, auth_headers, pabrik, qty=4).get_json()['data']['id']
    _kirim_terima(client, auth_headers, pabrik, bon, 4)
    d = client.get(f'/api/production/material-issues/{bon}', headers=auth_headers).get_json()['material_issue']
    assert d['issued_via'] and d['issued_via'].startswith('KB/')
    assert d['issued_via_date']
