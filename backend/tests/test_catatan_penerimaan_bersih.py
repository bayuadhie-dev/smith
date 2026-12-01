"""Catatan penerimaan barang tidak dititipi kalimat sistem.

Selama gerbang QC penerimaan dimatikan, tiap penerimaan lahir dengan kalimat
"Disetujui otomatis - persetujuan QC penerimaan sedang dinonaktifkan."
di kolom Catatan. Kalimat yang sama terulang di setiap dokumen sampai memenuhi
kolom catatan di layar dan di berkas ekspor; diminta dibuang 2026-12-01.

Yang dijaga: dokumennya tetap langsung disetujui (itu memang maksud saklarnya),
catatan dari gudang tetap tersimpan apa adanya, dan kalimat sistemnya tidak
muncul di mana pun - termasuk di berkas ekspor rincian.
"""
import io
from datetime import date

import pytest

from models import db

KALIMAT = 'Disetujui otomatis'


@pytest.fixture
def pemasok_dan_barang(db_session, test_material):
    from models.purchasing import PurchaseOrder, PurchaseOrderItem, Supplier
    from models.warehouse import WarehouseLocation, WarehouseZone

    sup = Supplier(code='SUP-CAT', company_name='PT Pemasok Catatan', is_active=True)
    zona = WarehouseZone(code='Z-CAT', name='Gudang Catatan Uji', material_type='raw_materials')
    db_session.add_all([sup, zona])
    db_session.commit()
    lok = WarehouseLocation(zone_id=zona.id, location_code='CAT-01', rack='R1', level='L1',
                            position='P1', capacity=10000, capacity_uom='kg', is_active=True)
    db_session.add(lok)
    db_session.commit()
    po = PurchaseOrder(po_number='PO-CAT-001', supplier_id=sup.id, order_date=date(2026, 12, 1),
                       status='confirmed', total_amount=1_000_000)
    db_session.add(po)
    db_session.commit()
    item = PurchaseOrderItem(po_id=po.id, line_number=1, material_id=test_material.id,
                             quantity=100, uom='KG', unit_price=10_000, total_price=1_000_000)
    db_session.add(item)
    db_session.commit()
    return sup, po, item, lok


@pytest.fixture
def tanpa_persetujuan(monkeypatch):
    """Saklar 'persetujuan QC penerimaan' dalam keadaan mati."""
    import routes.purchasing as modul
    monkeypatch.setattr(modul, 'grn_tanpa_persetujuan', lambda: True)


def _terima(client, headers, sup, po, item, lok, catatan=None):
    body = {
        'supplier_id': sup.id, 'po_id': po.id, 'receipt_date': '2026-12-01',
        'items': [{'po_item_id': item.id, 'material_id': item.material_id,
                   'quantity_received': 100, 'quantity_accepted': 100, 'uom': 'KG',
                   'location_id': lok.id}],
    }
    if catatan is not None:
        body['notes'] = catatan
    r = client.post('/api/purchasing/grn', json=body, headers=headers)
    assert r.status_code in (200, 201), r.get_json()
    return r.get_json()


def test_catatan_kosong_tetap_kosong(client, auth_headers, pemasok_dan_barang, tanpa_persetujuan):
    from models.purchasing import GoodsReceivedNote

    sup, po, item, lok = pemasok_dan_barang
    hasil = _terima(client, auth_headers, sup, po, item, lok)

    grn = GoodsReceivedNote.query.filter_by(grn_number=hasil.get('grn_number') or hasil.get('grn', {}).get('grn_number')).first()
    assert grn is not None
    assert not grn.notes
    # Saklarnya tetap bekerja: dokumennya langsung disetujui.
    assert grn.status == 'approved' and grn.approved_at is not None


def test_catatan_gudang_tersimpan_apa_adanya(client, auth_headers, pemasok_dan_barang,
                                             tanpa_persetujuan):
    from models.purchasing import GoodsReceivedNote

    sup, po, item, lok = pemasok_dan_barang
    hasil = _terima(client, auth_headers, sup, po, item, lok, catatan='Karung basah 2 buah')

    nomor = hasil.get('grn_number') or hasil.get('grn', {}).get('grn_number')
    grn = GoodsReceivedNote.query.filter_by(grn_number=nomor).first()
    assert grn.notes == 'Karung basah 2 buah'
    assert KALIMAT not in (grn.notes or '')


def test_kalimat_sistem_tidak_muncul_di_ekspor(client, auth_headers, pemasok_dan_barang,
                                               tanpa_persetujuan):
    from openpyxl import load_workbook

    sup, po, item, lok = pemasok_dan_barang
    _terima(client, auth_headers, sup, po, item, lok)

    r = client.get('/api/purchasing/export/penerimaan-excel', headers=auth_headers)
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.data))['Rincian Penerimaan']
    kepala = [c.value for c in ws[1]]
    kolom = kepala.index('Catatan') + 1
    isi = [ws.cell(row=i, column=kolom).value for i in range(2, ws.max_row + 1)]
    assert all(KALIMAT not in str(v or '') for v in isi), isi


def test_catatan_lama_ikut_dibersihkan():
    """Migrasi f3a71c9d4e26 memakai fungsi ini: kalimatnya hilang, catatan asli
    di depannya tidak ikut hilang, dan yang tersisa kosong jadi NULL."""
    from utils.catatan_grn import KALIMAT_OTOMATIS, tanpa_kalimat_otomatis

    assert tanpa_kalimat_otomatis(KALIMAT_OTOMATIS) is None
    assert tanpa_kalimat_otomatis(f'Karung basah 2 buah\n{KALIMAT_OTOMATIS}') == 'Karung basah 2 buah'
    assert tanpa_kalimat_otomatis(f'{KALIMAT_OTOMATIS}\nSopir bernama Udin') == 'Sopir bernama Udin'
    # Catatan yang tidak mengandung kalimat itu tidak disentuh sama sekali.
    assert tanpa_kalimat_otomatis('Barang utuh') == 'Barang utuh'
    assert tanpa_kalimat_otomatis(None) is None
