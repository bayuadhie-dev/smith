"""PR yang belum disetujui harus bisa dihapus, bukan cuma yang draft.

Masukan 2026-12-08: "PR yg auto dari SO ga bisa diedit, ga bisa dihapus juga".
Bagian editnya sudah dibetulkan 2026-12-02 (PR otomatis lahir draft, dan yang
terlanjur 'submitted' tanpa approval boleh diedit). Hapusnya masih mensyaratkan
'draft', jadi PR lama yang terlanjur 'submitted' buntu total - tidak bisa
diperbaiki, tidak bisa dibuang.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def pr(db_session, test_user):
    from models.purchasing import PRItem, PurchaseRequisition

    p = PurchaseRequisition(pr_number='PR-HAPUS-1', requested_by=test_user.id,
                            request_date=date.today(), status='submitted', priority='high')
    db_session.add(p)
    db_session.commit()
    db_session.add(PRItem(pr_id=p.id, line_number=1, item_name='Rayon', quantity=100, uom='KG'))
    db.session.commit()
    return p


def test_pr_submitted_tanpa_approval_bisa_dihapus(client, auth_headers, pr):
    from models.purchasing import PurchaseRequisition

    r = client.delete(f'/api/purchasing/purchase-requisitions/{pr.id}', headers=auth_headers)

    assert r.status_code == 200, r.get_json()
    assert 'PR-HAPUS-1' in r.get_json()['message']
    assert db.session.get(PurchaseRequisition, pr.id) is None


def test_pr_yang_sudah_disetujui_tidak_bisa_dihapus(client, auth_headers, db_session, pr,
                                                    test_user):
    from models.purchasing import PRApproval, PurchaseRequisition

    db_session.add(PRApproval(pr_id=pr.id, approval_level=1, status='approved',
                              approver_id=test_user.id))
    db.session.commit()

    r = client.delete(f'/api/purchasing/purchase-requisitions/{pr.id}', headers=auth_headers)

    assert r.status_code == 400
    assert 'sudah disetujui' in r.get_json()['error']
    assert db.session.get(PurchaseRequisition, pr.id) is not None


def test_pr_yang_sudah_jadi_po_tidak_bisa_dihapus(client, auth_headers, db_session, pr):
    from models.purchasing import PurchaseOrder, Supplier

    s = Supplier(code='SUP-HPS', company_name='Pemasok Hapus', is_active=True)
    db_session.add(s)
    db_session.commit()
    po = PurchaseOrder(po_number='PO-HPS-1', supplier_id=s.id, order_date=date.today(),
                       status='approved', total_amount=0)
    db_session.add(po)
    db_session.commit()
    pr.converted_to_po_id = po.id
    db.session.commit()

    r = client.delete(f'/api/purchasing/purchase-requisitions/{pr.id}', headers=auth_headers)

    assert r.status_code == 400
    assert 'sudah jadi PO' in r.get_json()['error']


def test_catatan_kekurangan_bahan_di_so_tidak_menunjuk_pr_yang_hilang(client, auth_headers,
                                                                      db_session, pr,
                                                                      test_customer):
    """Nomor PR tertulis di catatan SO-nya; kalau PR-nya hilang, SO tidak boleh
    menunjuk nomor yang sudah tidak ada."""
    from models.sales import SalesOrder

    so = SalesOrder(order_number='SO-HPS-1', customer_id=test_customer.id,
                    order_date=date.today(), status='confirmed', total_amount=0)
    db_session.add(so)
    db_session.commit()
    so.material_shortage_note = (f'Bahan baku kurang, PR {pr.pr_number} otomatis dibuat sebagai '
                                 'draft (purchasing perlu memeriksa lalu mengajukannya): '
                                 'Rayon: kurang 100 KG')
    pr.sales_order_id = so.id
    db.session.commit()

    r = client.delete(f'/api/purchasing/purchase-requisitions/{pr.id}', headers=auth_headers)
    assert r.status_code == 200, r.get_json()

    db.session.refresh(so)
    assert 'sudah dihapus' in (so.material_shortage_note or ''), 'SO harus tahu PR-nya hilang'
    assert 'Rayon: kurang 100 KG' in (so.material_shortage_note or ''), (
        'daftar kekurangannya tetap harus terbaca utuh')


def test_layar_diberi_tahu_pr_mana_yang_boleh_dihapus(client, auth_headers, pr):
    r = client.get(f'/api/purchasing/purchase-requisitions/{pr.id}', headers=auth_headers)
    d = r.get_json()

    assert d['bisa_dihapus'] is True
    assert d['bisa_diedit'] is True
