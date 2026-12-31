"""Delete a sales order that is a draft or was cancelled.

A cancelled order can go once nothing real hangs on it: no delivery note, no
invoice and so no payment. Its cancelled production papers are kept and only
let go of the order, so a work order number never disappears from the books.
"""
from models import db


class HapusSOError(Exception):
    pass


def _nomor(baris, kolom):
    return ', '.join(str(getattr(b, kolom)) for b in baris[:3]) + (f' dan {len(baris) - 3} lainnya' if len(baris) > 3 else '')


def penghalang(order):
    """Documents that keep the order from being deleted, as readable text."""
    from models.batch_scheduling import ProductionBatch
    from models.finance import Invoice
    from models.material_issue import MaterialIssue
    from models.production import WorkOrder
    from models.rencana_bulanan import MonthlyPlanSource
    from models.returns import CustomerReturn
    from models.sales import ForecastLineConversion
    from models.shipping import ShippingOrder
    from models.wip_accounting import COGSPosting

    def milik(model):
        return model.query.filter_by(sales_order_id=order.id)

    hasil = []
    for label, baris, kolom in (
        ('surat jalan', milik(ShippingOrder).all(), 'shipping_number'),
        ('faktur', milik(Invoice).all(), 'invoice_number'),
        ('retur', milik(CustomerReturn).all(), 'return_number'),
        ('SPK yang belum dibatalkan', milik(WorkOrder).filter(WorkOrder.status != 'cancelled').all(), 'wo_number'),
        ('batch produksi', milik(ProductionBatch).filter(ProductionBatch.status != 'cancelled').all(), 'batch_number'),
        ('pengeluaran bahan', milik(MaterialIssue).filter(MaterialIssue.status != 'cancelled').all(), 'issue_number'),
    ):
        if baris:
            hasil.append(f'{label} {_nomor(baris, kolom)}')
    if milik(COGSPosting).first():
        hasil.append('jurnal HPP')
    if milik(MonthlyPlanSource).first():
        hasil.append('rencana produksi bulanan')
    if milik(ForecastLineConversion).first():
        hasil.append('realisasi forecast')
    return hasil


def hapus(order):
    """Delete the order. Raises HapusSOError when it may not. No commit."""
    from models.batch_scheduling import ProductionBatch
    from models.material_issue import MaterialIssue
    from models.production import ProductionPlan, WorkOrder
    from models.purchasing import PurchaseRequisition
    from models.sales import Quotation, SalesActivity, SalesOrderItem

    if order.status not in ('draft', 'cancelled'):
        raise HapusSOError('Hanya Sales Order draf atau yang sudah dibatalkan yang bisa dihapus. Batalkan pesanannya dulu.')
    halangan = penghalang(order)
    if halangan:
        raise HapusSOError(f"{order.order_number} tidak bisa dihapus karena masih punya {'; '.join(halangan)}.")
    for model in (ProductionBatch, MaterialIssue, ProductionPlan, WorkOrder, PurchaseRequisition, SalesActivity):
        model.query.filter_by(sales_order_id=order.id).update({'sales_order_id': None}, synchronize_session=False)
    # The quotation can be turned into an order again.
    Quotation.query.filter_by(converted_to_order_id=order.id).update(
        {'converted_to_order_id': None, 'status': 'accepted'}, synchronize_session=False)
    SalesOrderItem.query.filter_by(order_id=order.id).delete()
    db.session.delete(order)
