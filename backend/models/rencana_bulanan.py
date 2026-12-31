"""Monthly production plan: one row per product per month, fed by sales orders and the forecast.

The quantity of a row is always the sum of its sources, so nothing is typed twice
and every number can be traced back to an order (owner, 2026-12-30).
"""
from datetime import datetime

from . import db


class MonthlyPlanItem(db.Model):
    __tablename__ = 'monthly_plan_items'

    id = db.Column(db.Integer, primary_key=True)
    bulan = db.Column(db.Date, nullable=False, index=True)  # always day 1
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=False)
    uom = db.Column(db.String(20), nullable=False)
    mulai = db.Column(db.Date, nullable=False)
    selesai = db.Column(db.Date, nullable=False)
    catatan = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    product = db.relationship('Product')
    sumber = db.relationship('MonthlyPlanSource', back_populates='item', cascade='all, delete-orphan',
                             order_by='MonthlyPlanSource.id', lazy='selectin')

    __table_args__ = (db.UniqueConstraint('bulan', 'product_id', name='uq_monthly_plan_bulan_product'),)


class MonthlyPlanSource(db.Model):
    """What a plan row was taken from. sales_order_id NULL = the forecast of that month."""
    __tablename__ = 'monthly_plan_sources'

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey('monthly_plan_items.id', ondelete='CASCADE'), nullable=False,
                        index=True)
    sales_order_id = db.Column(db.Integer, db.ForeignKey('sales_orders.id'), nullable=True, index=True)
    quantity = db.Column(db.Numeric(15, 2), nullable=False)  # in the unit of the plan row

    item = db.relationship('MonthlyPlanItem', back_populates='sumber')
    sales_order = db.relationship('SalesOrder')

    __table_args__ = (db.UniqueConstraint('item_id', 'sales_order_id', name='uq_monthly_plan_source_so'),)
