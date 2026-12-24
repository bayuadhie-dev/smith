"""Cancel a shipment: goods go back to the batch and location they left, and the
cost-of-goods journal is reversed. Until 2026-12-24 cancelling only changed the
status, so the stock stayed deducted and the journal stayed posted."""
from models import Inventory, ShippingItem, ShippingOrder, db
from utils.timezone import get_local_now

RETURN_TYPE = 'shipping_cancel'


class ShipmentCancelError(ValueError):
    pass


def _return_stock(order, user_id):
    from models.wms_advanced import InventoryTransaction
    from utils.inventory_helpers import record_inventory_transaction

    # Filtered by number and id: other documents also use reference_type 'sales_order'.
    out = InventoryTransaction.query.filter_by(
        reference_number=order.shipping_number, reference_id=order.id, direction='out').all()
    returned = []
    for t in out:
        qty = float(t.quantity or 0)
        inv = Inventory.query.filter(
            Inventory.product_id == t.product_id, Inventory.material_id == t.material_id,
            Inventory.batch_number == t.batch_number, Inventory.location_id == t.from_location_id,
            Inventory.stock_status.notin_(['quarantine', 'reject']),
        ).order_by(Inventory.is_active.desc(), Inventory.created_at).with_for_update().first()
        if not inv:
            raise ShipmentCancelError(
                f'Baris stok asal batch {t.batch_number or "-"} tidak ditemukan, jadi stoknya tidak bisa dikembalikan')
        inv.quantity_on_hand = float(inv.quantity_on_hand or 0) + qty
        inv.quantity_available = float(inv.quantity_available or 0) + qty
        inv.is_active = True
        inv.updated_at = get_local_now()
        returned.append(record_inventory_transaction(
            transaction_type='stock_in', direction='in', quantity=qty,
            product_id=t.product_id, material_id=t.material_id, to_location_id=t.from_location_id,
            batch_number=t.batch_number, lot_number=t.lot_number,
            reference_type=RETURN_TYPE, reference_id=order.id, reference_number=order.shipping_number,
            unit_cost=t.unit_cost, total_cost=t.total_cost, balance_after=float(inv.quantity_on_hand),
            notes=f'Surat jalan {order.shipping_number} dibatalkan', created_by=user_id))
    return returned


def cancel_shipment(order_id, user_id, reason=None):
    """Raises ShipmentCancelError. Does not commit."""
    from models.finance import Invoice
    from models.production import WorkOrder
    from models.sales import SalesOrderItem
    from utils.finance_helpers import is_period_locked, reverse_accounting_entries

    # Locked and re-read, so a double click cannot return the stock twice.
    order = ShippingOrder.query.filter_by(id=order_id).populate_existing().with_for_update().first()
    if not order:
        raise ShipmentCancelError('Surat jalan tidak ditemukan')
    if order.status == 'cancelled':
        raise ShipmentCancelError('Surat jalan ini sudah dibatalkan')
    if order.status not in ('preparing', 'packed'):
        raise ShipmentCancelError('Barangnya sudah berangkat. Pakai Retur Penjualan untuk barang yang kembali.')
    invoice = db.session.get(Invoice, order.invoice_id) if order.invoice_id else None
    if invoice and invoice.status != 'cancelled':
        raise ShipmentCancelError(f'Surat jalan ini sudah masuk invoice {invoice.invoice_number}. Batalkan invoicenya dulu.')
    today = get_local_now().date()
    if is_period_locked(today):
        raise ShipmentCancelError(f'Periode {today:%Y-%m} sudah ditutup, jurnal pembalik tidak bisa dibuat')

    returned = _return_stock(order, user_id)
    for item in ShippingItem.query.filter_by(shipping_id=order.id):
        so_item = db.session.get(SalesOrderItem, item.sales_order_item_id) if item.sales_order_item_id else None
        if not so_item and order.sales_order_id and item.product_id:
            so_item = SalesOrderItem.query.filter_by(order_id=order.sales_order_id, product_id=item.product_id).first()
        if so_item:
            so_item.quantity_shipped = max(0, float(so_item.quantity_shipped or 0) - float(item.quantity or 0))
    if order.sales_order and order.sales_order.status == 'shipped':
        order.sales_order.status = 'confirmed'
    if order.work_order_id:
        work_order = db.session.get(WorkOrder, order.work_order_id)
        if work_order and work_order.status == 'shipped':
            work_order.status = 'completed'

    entries = reverse_accounting_entries(
        reference_type='sales_delivery', reference_id=order.id, entry_date=today, user_id=user_id,
        description=f'Pembatalan surat jalan {order.shipping_number}' + (f' - {reason}' if reason else ''))
    if entries:
        for t in returned:
            t.accounting_entry_number = entries[0].entry_number.rsplit('-', 1)[0]
            t.accounting_entry_status = 'posted'
    order.status = 'cancelled'
    order.updated_at = get_local_now()
    return order
