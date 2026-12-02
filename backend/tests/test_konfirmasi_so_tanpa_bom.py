"""Konfirmasi SO untuk produk yang belum punya BOM.

Dilaporkan 2026-12-02: layar cuma menulis "Tidak ada item yang berhasil masuk
Planning Produksi" tanpa menyebut sebabnya, padahal backend sudah mengirim
alasannya per barang. Tes ini menjaga alasan itu tetap terkirim, dan menjaga
hal yang lebih penting: SO tidak boleh tertinggal setengah jalan.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def so_tanpa_bom(db_session, test_product):
    from models import Customer
    from models.sales import SalesOrder, SalesOrderItem

    c = Customer(code='C-NOBOM', company_name='PT Tanpa BOM', is_active=True)
    db_session.add(c)
    db_session.commit()
    so = SalesOrder(order_number='SO-NOBOM-1', customer_id=c.id, order_date=date(2026, 12, 2),
                    status='draft', total_amount=0)
    db_session.add(so)
    db_session.commit()
    db_session.add(SalesOrderItem(order_id=so.id, line_number=1, product_id=test_product.id,
                                  quantity=100, uom='PCS', unit_price=1000, total_price=100000))
    db_session.commit()
    return so


def test_alasannya_ikut_terkirim_bukan_cuma_kalimat_umum(client, auth_headers, so_tanpa_bom,
                                                         test_product):
    r = client.post(f'/api/sales/orders/{so_tanpa_bom.id}/confirm-and-start-production',
                    headers=auth_headers)

    assert r.status_code == 400
    d = r.get_json()
    assert 'Planning Produksi' in d['error']
    # Yang menentukan: alasan per barang, supaya layar bisa menyebut sebabnya.
    assert d['failed_items'], d
    satu = d['failed_items'][0]
    assert satu['product_name'] == test_product.name
    assert 'BOM' in satu['reason']


def test_so_tidak_tertinggal_setengah_jalan(client, auth_headers, so_tanpa_bom, db_session):
    """Dua langkah dalam satu transaksi: gagal di langkah kedua harus
    membatalkan langkah pertama juga, bukan meninggalkan SO berstatus
    confirmed tanpa SPK."""
    from models.production import ProductionPlan, WorkOrder
    from models.sales import SalesOrder

    client.post(f'/api/sales/orders/{so_tanpa_bom.id}/confirm-and-start-production',
                headers=auth_headers)

    db_session.expire_all()
    so = db_session.get(SalesOrder, so_tanpa_bom.id)
    assert so.status == 'draft'
    assert ProductionPlan.query.filter_by(sales_order_id=so.id).count() == 0
    assert WorkOrder.query.filter_by(sales_order_id=so.id).count() == 0


def test_dengan_bom_jalan_sampai_spk(client, auth_headers, so_tanpa_bom, test_product, db_session):
    """Sisi sebaliknya: begitu BOM-nya ada, rantainya jalan."""
    from models.production import BillOfMaterials, WorkOrder
    from models.sales import SalesOrder

    db_session.add(BillOfMaterials(bom_number='BOM-NOBOM-1', product_id=test_product.id,
                                   version='1', batch_size=1, batch_uom='PCS', is_active=True))
    db_session.commit()

    r = client.post(f'/api/sales/orders/{so_tanpa_bom.id}/confirm-and-start-production',
                    headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    db_session.expire_all()
    assert db_session.get(SalesOrder, so_tanpa_bom.id).status == 'in_production'
    assert WorkOrder.query.filter_by(sales_order_id=so_tanpa_bom.id).count() == 1
