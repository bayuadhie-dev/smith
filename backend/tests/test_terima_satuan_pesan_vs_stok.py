"""Penerimaan barang yang satuan pesannya beda dari satuan stoknya.

PO 26-10-OLC-003 memesan 30 ROL @ Rp 1.863.000 = Rp 55.890.000. Satuan stok
barangnya PCS, 1 ROL = 8.000 PCS. Yang tersimpan: 30 - angka ROL di kolom
bersatuan PCS. Stok 240.000 pcs tercatat 30 pcs, dan nilainya Rp 1.863.000 per
PCS, bukan per ROL.

Dua hal yang dibetulkan, dan yang kedua justru dimunculkan oleh yang pertama:

1. Kuantitasnya dikonversi ke satuan dasar barang (layar penerimaan).
2. Harga PO dibagi faktor yang sama. Tanpa ini, begitu kuantitasnya benar
   240.000, nilainya jadi 240.000 x Rp 1.863.000 = Rp 447 MILIAR - di nilai
   persediaan maupun di jurnal GR/IR.
"""
from datetime import date

import pytest


@pytest.fixture
def rol(db_session):
    """Barang bersatuan PCS dengan konversi 1 ROL = 8.000 PCS."""
    from models.product import Material
    from models.uom import UnitOfMeasure, UoMConversion

    m = Material(code='ROL-TEST', name='PACKAGING ROLL UJI', material_type='raw_materials',
                 category='packaging', primary_uom='PCS', is_active=True)
    db_session.add(m)
    db_session.commit()

    satuan = {}
    for kode in ('PCS', 'ROL'):
        u = UnitOfMeasure.query.filter_by(code=kode).first()
        if not u:
            u = UnitOfMeasure(code=kode, name=kode, is_active=True)
            db_session.add(u)
            db_session.commit()
        satuan[kode] = u
    db_session.add(UoMConversion(from_uom_id=satuan['ROL'].id, to_uom_id=satuan['PCS'].id,
                                 conversion_factor=8000, material_id=m.id, is_active=True))
    db_session.commit()
    return m


@pytest.fixture
def po_rol(db_session, rol):
    """PO 30 ROL @ Rp 1.863.000."""
    from models.purchasing import PurchaseOrder, PurchaseOrderItem, Supplier

    sup = Supplier.query.filter_by(code='SUP-ROL').first()
    if not sup:
        sup = Supplier(code='SUP-ROL', company_name='PT Pemasok Roll')
        db_session.add(sup)
        db_session.commit()
    po = PurchaseOrder(po_number='PO-ROL-001', supplier_id=sup.id, order_date=date.today(),
                       status='approved', subtotal=55890000, total_amount=55890000,
                       currency='IDR', exchange_rate=1)
    db_session.add(po)
    db_session.commit()
    it = PurchaseOrderItem(po_id=po.id, line_number=1, material_id=rol.id, quantity=30,
                           uom='ROL', unit_price=1863000, total_price=55890000,
                           description=rol.name)
    db_session.add(it)
    db_session.commit()
    return po, it, sup


def _lokasi(db_session):
    from models.warehouse import WarehouseLocation, WarehouseZone

    z = WarehouseZone.query.filter_by(code='ROL-WH').first()
    if not z:
        z = WarehouseZone(code='ROL-WH', name='Gudang Roll', zone_type='storage',
                          material_type='raw_materials', capacity=0,
                          capacity_uom='PCS', is_active=True)
        db_session.add(z)
        db_session.commit()
    lok = WarehouseLocation.query.filter_by(location_code='ROL-WH-01').first()
    if not lok:
        lok = WarehouseLocation(zone_id=z.id, location_code='ROL-WH-01', rack='1',
                                level='1', position='1', capacity=0,
                                capacity_uom='PCS', is_active=True)
        db_session.add(lok)
        db_session.commit()
    return lok


def _terima(client, auth_headers, po, po_item, rol, lok, qty_stok, entered=None):
    """Satu penerimaan. `qty_stok` dalam satuan stok, `entered` dalam satuan pesan."""
    baris = {'po_item_id': po_item.id, 'material_id': rol.id,
             'quantity_ordered': 30, 'quantity_received': qty_stok,
             'quantity_accepted': qty_stok, 'uom': 'PCS',
             'location_id': lok.id, 'item_name': rol.name}
    if entered is not None:
        baris['entered_qty'] = entered
        baris['entered_uom'] = 'ROL'
    r = client.post('/api/purchasing/grn', headers=auth_headers, json={
        'po_id': po.id, 'supplier_id': po.supplier_id,
        'receipt_date': date.today().isoformat(), 'items': [baris]})
    assert r.status_code in (200, 201), r.get_json()
    return r.get_json()


def _txn_masuk(rol):
    from models.wms_advanced import InventoryTransaction

    return (InventoryTransaction.query
            .filter_by(material_id=rol.id, direction='in')
            .order_by(InventoryTransaction.id.desc()).first())


# ── Satuan pesan diterjemahkan ke satuan stok ──────────────────────────────

def test_harga_dibagi_faktor_satuan_bukan_dipakai_apa_adanya(client, auth_headers,
                                                             db_session, rol, po_rol):
    """Rp 1.863.000 itu harga per ROL, bukan per PCS.

    Begitu kuantitasnya benar 240.000, harga PO yang dipakai apa adanya
    menjadikan nilai persediaannya Rp 447 miliar.
    """
    po, po_item, _ = po_rol
    lok = _lokasi(db_session)
    _terima(client, auth_headers, po, po_item, rol, lok, qty_stok=240000, entered=30)

    t = _txn_masuk(rol)
    assert float(t.quantity) == pytest.approx(240000)
    # 55.890.000 / 240.000
    assert float(t.unit_cost) == pytest.approx(232.875, abs=0.001)
    # Dan totalnya tetap sebesar nilai PO-nya, bukan kelipatan 8.000-nya.
    assert float(t.total_cost) == pytest.approx(55890000, abs=1)


def test_tanpa_satuan_kedua_harganya_tidak_diutak_atik(client, auth_headers,
                                                       db_session, rol, po_rol):
    """Penerimaan biasa (satuan pesan = satuan stok) tidak boleh ikut berubah."""
    po, po_item, _ = po_rol
    lok = _lokasi(db_session)
    _terima(client, auth_headers, po, po_item, rol, lok, qty_stok=30)

    t = _txn_masuk(rol)
    assert float(t.quantity) == pytest.approx(30)
    assert float(t.unit_cost) == pytest.approx(1863000)


def test_jurnal_grir_ikut_dibagi_bukan_cuma_nilai_stoknya(client, auth_headers,
                                                          db_session, rol, po_rol):
    """Nilai stok dan jurnalnya dihitung dua kali di dua baris berbeda.

    Membagi salah satunya saja membuat buku besar dan kartu stok berselisih
    8.000 kali lipat - dan selisih itu baru ketahuan saat tutup buku.
    """
    from models.approval_workflow import PendingJournalEntry
    from models.finance import AccountingEntry

    po, po_item, _ = po_rol
    lok = _lokasi(db_session)
    _terima(client, auth_headers, po, po_item, rol, lok, qty_stok=240000, entered=30)

    nilai = [float(e.debit_amount or 0) for e in AccountingEntry.query.all()]
    nilai += [float(p.total_debit or 0) for p in PendingJournalEntry.query.all()]
    membengkak = [n for n in nilai if n > 55890000 * 2]
    assert not membengkak, f'ada jurnal membengkak: {membengkak}'


def test_harga_ikut_berpindah_antar_gudang(client, auth_headers, db_session, rol, po_rol):
    """Barang yang sama tidak boleh berganti nilai cuma karena pindah gudang.

    Pemindahan tidak pernah mengisi unit_cost (44 dari 44 baris di produksi,
    2026-12-12), jadi barang yang tiba di gudang tujuan jatuh ke harga master
    barang - 0 untuk sebagian besar bahan Fengsheng. Dan SEMUA bahan yang
    dipakai produksi berangkat dari Area Produksi, yang isinya datang lewat
    pemindahan: biaya pemakaian bahan ikut tercatat tanpa nilai.
    """
    from models.warehouse import Inventory, WarehouseLocation, WarehouseZone
    from models.wms_advanced import InventoryTransaction
    from utils.fifo_helper import _get_inventory_unit_cost

    po, po_item, _ = po_rol
    asal = _lokasi(db_session)
    _terima(client, auth_headers, po, po_item, rol, asal, qty_stok=240000, entered=30)
    from tests.test_batch_internal import isi_semua
    isi_semua(client, auth_headers)

    zt = WarehouseZone(code='ROL-PROD', name='Area Produksi Roll', zone_type='production',
                       material_type='raw_materials', capacity=0, capacity_uom='PCS',
                       is_active=True)
    db_session.add(zt)
    db_session.commit()
    tujuan = WarehouseLocation(zone_id=zt.id, location_code='ROL-PROD-01', rack='1',
                               level='1', position='1', capacity=0,
                               capacity_uom='PCS', is_active=True)
    db_session.add(tujuan)
    db_session.commit()

    r = client.post('/api/stock-transfers', headers=auth_headers, json={
        'from_location_id': asal.id, 'to_location_id': tujuan.id,
        'lines': [{'material_id': rol.id, 'quantity': 8000}]})
    assert r.status_code == 201, r.get_json()
    tid = r.get_json()['id']
    assert client.post(f'/api/stock-transfers/{tid}/ship', headers=auth_headers,
                       json={}).status_code == 200
    baris_id = client.get(f'/api/stock-transfers/{tid}',
                          headers=auth_headers).get_json()['lines'][0]['id']
    rr = client.post(f'/api/stock-transfers/{tid}/receive', headers=auth_headers,
                     json={'lines': [{'line_id': baris_id, 'quantity': 8000}]})
    assert rr.status_code == 200, rr.get_json()

    masuk = (InventoryTransaction.query
             .filter_by(material_id=rol.id, transaction_type='transfer_in')
             .order_by(InventoryTransaction.id.desc()).first())
    assert masuk is not None
    assert float(masuk.unit_cost) == pytest.approx(232.875, abs=0.001)

    inv = Inventory.query.filter_by(material_id=rol.id, location_id=tujuan.id).first()
    assert inv is not None and float(inv.quantity_on_hand) == pytest.approx(8000)
    # Yang benar-benar dibaca saat bahannya dipakai produksi.
    assert float(_get_inventory_unit_cost(inv)) == pytest.approx(232.875, abs=0.001)


def test_biaya_per_pcs_terbaca_fifo(client, auth_headers, db_session, rol, po_rol):
    """Yang membaca harga ini FIFO saat bahannya dipakai.

    Kalau baris masuknya tidak berharga, FIFO diam-diam jatuh ke harga master
    barang - yang untuk barang ini 0, jadi pemakaiannya tercatat tanpa biaya
    sama sekali.
    """
    from models.warehouse import Inventory
    from utils.fifo_helper import _get_inventory_unit_cost

    po, po_item, _ = po_rol
    lok = _lokasi(db_session)
    _terima(client, auth_headers, po, po_item, rol, lok, qty_stok=240000, entered=30)

    inv = Inventory.query.filter_by(material_id=rol.id, location_id=lok.id).first()
    assert inv is not None
    assert float(_get_inventory_unit_cost(inv)) == pytest.approx(232.875, abs=0.001)


# ── Yang tercatat di PO memakai satuan PO (Fengsheng, 2026-12-30) ──────────

@pytest.mark.parametrize('satuan_po', ['ROL', 'ROLL'])
def test_diterima_di_po_memakai_satuan_po(client, auth_headers, db_session, rol, po_rol, satuan_po):
    """PO 60 ROLL, datang 55 ROL: PO masih kurang 5, bukan lebih 274.940.

    ROLL di PO dan ROL di konversi barang adalah satuan yang sama.
    """
    po, po_item, _ = po_rol
    po_item.uom = satuan_po
    db_session.commit()
    lok = _lokasi(db_session)

    _terima(client, auth_headers, po, po_item, rol, lok, qty_stok=200000, entered=25)
    d = client.get(f'/api/purchasing/purchase-orders/{po.id}', headers=auth_headers).get_json()
    assert d['items'][0]['quantity_received'] == pytest.approx(25)
    assert d['status'] == 'partial'
    terbuka = client.get('/api/purchasing/purchase-orders?status=approved,partial&receivable=1',
                         headers=auth_headers).get_json()['purchase_orders']
    assert po.id in [p['id'] for p in terbuka]

    _terima(client, auth_headers, po, po_item, rol, lok, qty_stok=40000, entered=5)
    d = client.get(f'/api/purchasing/purchase-orders/{po.id}', headers=auth_headers).get_json()
    assert d['items'][0]['quantity_received'] == pytest.approx(30)
    assert d['status'] == 'received'


def test_tanpa_catatan_isian_memakai_konversi_barang(client, auth_headers, db_session, rol, po_rol):
    """Baris yang dipecah per batch kehilangan jumlah ketikannya; konversi barang yang dipakai."""
    from models.purchasing import GRNItem
    from routes.purchasing import _sync_po_received

    po, po_item, _ = po_rol
    lok = _lokasi(db_session)
    _terima(client, auth_headers, po, po_item, rol, lok, qty_stok=200000, entered=25)
    gi = GRNItem.query.filter_by(po_item_id=po_item.id).one()
    gi.entered_qty = gi.entered_uom = None
    db_session.flush()
    _sync_po_received(po.id)
    assert float(po_item.quantity_received) == pytest.approx(25)
