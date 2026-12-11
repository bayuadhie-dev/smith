"""Permintaan dan Pemindahan Barang yang masih draft bisa diubah.

Pemilik 2026-12-11: "untuk permintaan dan perpindahan barang kalo status draft
bisa diedit ya".

Sampai hari itu kedua modul sama sekali tidak punya endpoint ubah - sekali
tersimpan, satu angka salah ketik hanya bisa dibatalkan lalu diketik ulang
dari nol, seluruh barisnya.

Batasnya di dokumen yang BELUM menyentuh stok:
- Permintaan memesan stok FIFO saat di-approve, jadi 'pending' saja.
- Pemindahan memotong stok saat dikirim, jadi 'draft' saja.
"""
from datetime import date, timedelta

import pytest


def _zona(db_session, kode, jenis='storage'):
    from models.warehouse import WarehouseLocation, WarehouseZone

    z = WarehouseZone.query.filter_by(code=kode).first()
    if not z:
        z = WarehouseZone(code=kode, name=f'Gudang {kode}', zone_type=jenis,
                          material_type='raw_materials', capacity=0,
                          capacity_uom='PCS', is_active=True)
        db_session.add(z)
        db_session.commit()
    lok = WarehouseLocation.query.filter_by(location_code=f'{kode}-01').first()
    if not lok:
        lok = WarehouseLocation(zone_id=z.id, location_code=f'{kode}-01', rack='1',
                                level='1', position='1', capacity=0,
                                capacity_uom='PCS', is_active=True)
        db_session.add(lok)
        db_session.commit()
    return z, lok


def _bahan(db_session, kode, nama):
    from models.product import Material

    m = Material(code=kode, name=nama, material_type='raw_materials',
                 category='packaging', primary_uom='PCS', is_active=True)
    db_session.add(m)
    db_session.commit()
    return m


# ── Permintaan Barang ───────────────────────────────────────────────────────

@pytest.fixture
def permintaan(client, auth_headers, db_session):
    za, _ = _zona(db_session, 'UBH-WH')
    zt, _ = _zona(db_session, 'UBH-PROD', jenis='production')
    a = _bahan(db_session, 'UBH-A', 'Barang A')
    b = _bahan(db_session, 'UBH-B', 'Barang B')
    r = client.post('/api/production/material-issues', headers=auth_headers, json={
        'from_zone_id': za.id, 'to_zone_id': zt.id,
        'issue_date': date.today().isoformat(),
        'items': [{'material_id': a.id, 'required_quantity': 10, 'uom': 'PCS'}]})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['data']['id'], za, zt, a, b


def test_draft_permintaan_bisa_diubah_beserta_barisnya(client, auth_headers,
                                                       db_session, permintaan):
    from models.material_issue import MaterialIssue

    mid, za, zt, a, b = permintaan
    r = client.put(f'/api/production/material-issues/{mid}', headers=auth_headers, json={
        'from_zone_id': za.id, 'to_zone_id': zt.id, 'notes': 'dibetulkan',
        'items': [{'material_id': a.id, 'required_quantity': 25, 'uom': 'PCS'},
                  {'material_id': b.id, 'required_quantity': 4, 'uom': 'PCS'}]})
    assert r.status_code == 200, r.get_json()

    mi = MaterialIssue.query.get(mid)
    db_session.refresh(mi)
    assert mi.notes == 'dibetulkan'
    isi = {i.material_id: float(i.required_quantity) for i in mi.items}
    assert isi == {a.id: 25.0, b.id: 4.0}
    # Nomor barisnya ditulis ulang berurutan, bukan menyisakan lubang.
    assert sorted(i.line_number for i in mi.items) == [1, 2]


def test_permintaan_yang_sudah_approve_tidak_bisa_diubah(client, auth_headers,
                                                         db_session, permintaan):
    """Setelah approve stoknya sudah dipesan FIFO.

    Mengubah barisnya di situ meninggalkan pesanan stok yang tidak lagi cocok
    dengan dokumennya - stok tertahan untuk baris yang sudah tidak ada.
    """
    from models.material_issue import MaterialIssue

    mid, za, zt, a, _ = permintaan
    mi = MaterialIssue.query.get(mid)
    mi.status = 'approved'
    db_session.commit()

    r = client.put(f'/api/production/material-issues/{mid}', headers=auth_headers, json={
        'items': [{'material_id': a.id, 'required_quantity': 99, 'uom': 'PCS'}]})
    assert r.status_code == 409
    assert 'draft' in r.get_json()['error']

    db_session.refresh(mi)
    assert float(mi.items[0].required_quantity) == 10.0


def test_baris_yang_sudah_dipesan_menahan_perubahan(client, auth_headers,
                                                    db_session, permintaan):
    """Penjaga kedua: status masih 'pending' tapi barisnya terlanjur dipesan."""
    from models.material_issue import MaterialIssue

    mid, _, _, a, _ = permintaan
    mi = MaterialIssue.query.get(mid)
    mi.items[0].reservation_status = 'reserved'
    db_session.commit()

    r = client.put(f'/api/production/material-issues/{mid}', headers=auth_headers, json={
        'items': [{'material_id': a.id, 'required_quantity': 1, 'uom': 'PCS'}]})
    assert r.status_code == 409


def test_permintaan_kosong_ditolak(client, auth_headers, permintaan):
    mid, _, _, _, _ = permintaan
    r = client.put(f'/api/production/material-issues/{mid}', headers=auth_headers,
                   json={'items': []})
    assert r.status_code == 400


def test_tanggal_masa_depan_ditolak_saat_mengubah(client, auth_headers, permintaan):
    mid, _, _, _, _ = permintaan
    besok = (date.today() + timedelta(days=1)).isoformat()
    r = client.put(f'/api/production/material-issues/{mid}', headers=auth_headers,
                   json={'issue_date': besok})
    assert r.status_code == 400 and 'masa depan' in r.get_json()['error']


def test_nomor_otomatis_ikut_bulan_tanggalnya(client, auth_headers, db_session, permintaan):
    """Nomor otomatis memuat periodenya (MI-202612-00001).

    Dipindah ke bulan lain tanpa diganti, nomornya bertentangan dengan
    tanggalnya sendiri - persis yang dikeluhkan Giwa 2026-12-02.
    """
    from models.material_issue import MaterialIssue

    mid, _, _, _, _ = permintaan
    mi = MaterialIssue.query.get(mid)
    nomor_lama = mi.issue_number
    assert nomor_lama.startswith(f'MI-{mi.issue_date:%Y%m}-')

    bulan_lalu = (date.today().replace(day=1) - timedelta(days=1))
    r = client.put(f'/api/production/material-issues/{mid}', headers=auth_headers,
                   json={'issue_date': bulan_lalu.isoformat()})
    assert r.status_code == 200, r.get_json()

    db_session.refresh(mi)
    assert mi.issue_number != nomor_lama
    assert mi.issue_number.startswith(f'MI-{bulan_lalu:%Y%m}-')


def test_nomor_yang_diketik_sendiri_tidak_diutak_atik(client, auth_headers,
                                                      db_session, permintaan):
    """Nomor dari kertasnya - bukan nomor yang sistem karang."""
    from models.material_issue import MaterialIssue

    mid, _, _, _, _ = permintaan
    mi = MaterialIssue.query.get(mid)
    mi.issue_number = '011/FNI/12/2026'
    db_session.commit()

    bulan_lalu = (date.today().replace(day=1) - timedelta(days=1))
    r = client.put(f'/api/production/material-issues/{mid}', headers=auth_headers,
                   json={'issue_date': bulan_lalu.isoformat()})
    assert r.status_code == 200, r.get_json()

    db_session.refresh(mi)
    assert mi.issue_number == '011/FNI/12/2026'


# ── Pemindahan Barang ───────────────────────────────────────────────────────

@pytest.fixture
def pemindahan(client, auth_headers, db_session):
    _, la = _zona(db_session, 'UBH-KIRIM')
    _, lt = _zona(db_session, 'UBH-TERIMA')
    a = _bahan(db_session, 'UBH-C', 'Barang C')
    b = _bahan(db_session, 'UBH-D', 'Barang D')
    r = client.post('/api/stock-transfers', headers=auth_headers, json={
        'from_location_id': la.id, 'to_location_id': lt.id,
        'transfer_date': date.today().isoformat(),
        'lines': [{'material_id': a.id, 'quantity': 5}]})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['id'], la, lt, a, b


def test_draft_pemindahan_bisa_diubah_beserta_barisnya(client, auth_headers,
                                                       db_session, pemindahan):
    from models.stock_transfer import StockTransfer

    tid, la, lt, a, b = pemindahan
    r = client.put(f'/api/stock-transfers/{tid}', headers=auth_headers, json={
        'notes': 'salah ketik',
        'lines': [{'material_id': a.id, 'quantity': 7},
                  {'material_id': b.id, 'quantity': 2}]})
    assert r.status_code == 200, r.get_json()

    t = StockTransfer.query.get(tid)
    db_session.refresh(t)
    assert t.notes == 'salah ketik'
    assert {l.material_id: float(l.quantity) for l in t.lines} == {a.id: 7.0, b.id: 2.0}


def test_menyimpan_ulang_tanpa_mengubah_apa_pun_tidak_ditolak(client, auth_headers,
                                                              db_session, pemindahan):
    """Baris draft ini sendiri ikut terhitung di sisa dokumen sumbernya.

    Tanpa dikecualikan, menyimpan ulang dokumen yang sama tanpa mengubah apa
    pun akan ditolak karena sisanya seolah sudah habis terpakai oleh dirinya
    sendiri.
    """
    from models.material_issue import MaterialIssue, MaterialIssueItem
    from models.stock_transfer import StockTransfer

    tid, la, lt, a, _ = pemindahan
    # Dijadikan pemindahan ATAS sebuah permintaan, supaya sisanya diperiksa.
    mi = MaterialIssue(issue_number='MI-UBH-001', trigger_source='manual',
                       issue_date=date.today(), requested_by=1, status='approved')
    db_session.add(mi)
    db_session.flush()
    db_session.add(MaterialIssueItem(material_issue_id=mi.id, line_number=1,
                                     material_id=a.id, description='Barang C',
                                     required_quantity=5, uom='PCS', status='pending'))
    t = StockTransfer.query.get(tid)
    t.source_type, t.source_id, t.source_number = 'material_issue', mi.id, mi.issue_number
    db_session.commit()

    r = client.put(f'/api/stock-transfers/{tid}', headers=auth_headers,
                   json={'lines': [{'material_id': a.id, 'quantity': 5}]})
    assert r.status_code == 200, r.get_json()

    # Dan melebihi sisanya tetap ditolak.
    r = client.put(f'/api/stock-transfers/{tid}', headers=auth_headers,
                   json={'lines': [{'material_id': a.id, 'quantity': 9}]})
    assert r.status_code == 400 and 'sisa' in r.get_json()['error']


def test_pemindahan_yang_sudah_dikirim_tidak_bisa_diubah(client, auth_headers,
                                                         db_session, pemindahan):
    from models.stock_transfer import StockTransfer

    tid, _, _, a, _ = pemindahan
    t = StockTransfer.query.get(tid)
    t.status = 'shipped'
    db_session.commit()

    r = client.put(f'/api/stock-transfers/{tid}', headers=auth_headers,
                   json={'lines': [{'material_id': a.id, 'quantity': 99}]})
    assert r.status_code == 409 and 'draft' in r.get_json()['error']

    db_session.refresh(t)
    assert float(t.lines[0].quantity) == 5.0


def test_dokumen_sumber_tidak_bisa_diganti(client, auth_headers, db_session, pemindahan):
    """Pemindahan atas Permintaan A yang jadi atas Permintaan B itu dokumen
    lain - dan sisa kedua permintaannya ikut bergeser diam-diam."""
    tid, _, _, _, _ = pemindahan
    r = client.put(f'/api/stock-transfers/{tid}', headers=auth_headers,
                   json={'source_type': 'material_issue', 'source_id': 1})
    assert r.status_code == 400 and 'sumber' in r.get_json()['error']


def test_asal_dan_tujuan_sama_ditolak(client, auth_headers, pemindahan):
    tid, la, _, _, _ = pemindahan
    r = client.put(f'/api/stock-transfers/{tid}', headers=auth_headers,
                   json={'from_location_id': la.id, 'to_location_id': la.id})
    assert r.status_code == 400
