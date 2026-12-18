"""Masukan Pak Giwa 2026-12-18, PI/26/12/005.

1. Baris silinder (barang biaya, BPB otomatis) mau dipisah ke faktur lain:
   saat faktur diubah tanpa baris itu, BPB otomatisnya tidak boleh dikosongkan,
   supaya faktur silinder berikutnya memakai BPB yang sama, bukan BPB baru.
2. Pencocokan 3 arah membandingkan GRN dalam satuan PO: diterima 30 ROL,
   bukan 240.000 (satuan stok PCS) yang diberi label ROL.
"""
from datetime import date

from models import db
from tests.test_fase11_purchase_invoice_total_price_fallback import _setup_po
from tests.test_terima_satuan_pesan_vs_stok import _lokasi, _terima, po_rol, rol  # noqa: F401
import pytest


def akun_bawaan_isi(db_session):
    from models.finance import Account, GlobalAccountDefault
    for kunci, kode, tipe, normal in (('akun_beban_id', 'T-BEBAN', 'expense', 'debit'),
                                      ('akun_persediaan_id', 'T-PERSEDIAAN', 'asset', 'debit'),
                                      ('gr_ir_clearing', 'T-GRIR', 'liability', 'credit'),
                                      ('accounts_payable', 'T-HUTANG', 'liability', 'credit')):
        if GlobalAccountDefault.query.filter_by(transaction_key=kunci).first():
            continue
        a = Account(account_code=kode, account_name=kode, account_type=tipe, normal_balance=normal, is_active=True)
        db_session.add(a)
        db_session.commit()
        db_session.add(GlobalAccountDefault(transaction_key=kunci, account_id=a.id))
        db_session.commit()


def test_baris_biaya_dipisah_ke_faktur_lain_memakai_bpb_yang_sama(client, auth_headers, db_session):
    from models.product import Material
    from models.purchasing import GoodsReceivedNote, GRNItem, PurchaseOrderItem
    supplier, material, po, po_item = _setup_po(db_session, unit_price=1000, quantity=10)
    akun_bawaan_isi(db_session)
    silinder = Material(code='SIL-1', name='Silinder', material_type='non_inventory', category='Non Persediaan',
                        primary_uom='UNIT', is_active=True)
    db_session.add(silinder)
    db_session.commit()
    poi_sil = PurchaseOrderItem(po_id=po.id, line_number=2, material_id=silinder.id, description='Silinder',
                                quantity=6, uom='UNIT', unit_price=100, total_price=600)
    db_session.add(poi_sil)
    po.status = 'approved'
    db_session.commit()

    def faktur(baris, ganti=None):
        body = {'po_id': po.id, 'supplier_id': supplier.id, 'invoice_date': date.today().isoformat(), 'items': baris}
        if ganti:
            body['replace_invoice_id'] = ganti
        r = client.post('/api/purchasing/purchase-invoices', headers=auth_headers, json=body)
        assert r.status_code == 201, r.get_json()
        return r.get_json()['invoice']['id']

    sil = {'po_item_id': poi_sil.id, 'material_id': silinder.id, 'description': 'Silinder', 'quantity': 6, 'uom': 'UNIT', 'unit_price': 100}
    bahan = {'po_item_id': po_item.id, 'material_id': material.id, 'description': 'Bahan', 'quantity': 10, 'uom': 'KG', 'unit_price': 1000}
    pertama = faktur([bahan, sil])
    bpb = GRNItem.query.filter_by(po_item_id=poi_sil.id).all()
    assert len(bpb) == 1 and float(bpb[0].quantity_received) == 6

    faktur([bahan], ganti=pertama)                    # silinder dikeluarkan dari faktur ini
    db_session.expire_all()
    assert float(GRNItem.query.filter_by(po_item_id=poi_sil.id).one().quantity_received) == 6

    jumlah_bpb = GoodsReceivedNote.query.filter_by(po_id=po.id).count()
    faktur([sil])                                     # faktur silinder sendiri
    assert GoodsReceivedNote.query.filter_by(po_id=po.id).count() == jumlah_bpb
    assert float(db.session.get(PurchaseOrderItem, poi_sil.id).quantity_invoiced) == 6


def test_pencocokan_tiga_arah_memakai_satuan_po(client, auth_headers, db_session, rol, po_rol):
    po, po_item, sup = po_rol
    akun_bawaan_isi(db_session)
    _terima(client, auth_headers, po, po_item, rol, _lokasi(db_session), qty_stok=240000, entered=30)
    r = client.post('/api/purchasing/purchase-invoices', headers=auth_headers, json={
        'po_id': po.id, 'supplier_id': sup.id, 'invoice_date': date.today().isoformat(),
        'items': [{'po_item_id': po_item.id, 'material_id': rol.id, 'quantity': 30, 'uom': 'ROL', 'unit_price': 1863000}]})
    assert r.status_code == 201, r.get_json()
    m = client.get(f"/api/purchasing/purchase-invoices/{r.get_json()['invoice']['id']}/three-way-match", headers=auth_headers).get_json()
    baris = m['lines'][0]
    assert baris['grn_received'] == 30
