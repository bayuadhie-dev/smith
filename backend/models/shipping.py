from datetime import datetime
from . import db

class LogisticsProvider(db.Model):
    __tablename__ = 'logistics_providers'
    
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(50), unique=True, nullable=False, index=True)
    company_name = db.Column(db.String(255), nullable=False)
    contact_person = db.Column(db.String(200), nullable=True)
    phone = db.Column(db.String(50), nullable=True)
    email = db.Column(db.String(120), nullable=True)
    service_type = db.Column(db.String(100), nullable=True)  # land, sea, air, courier
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    rating = db.Column(db.String(20), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    shipping_orders = db.relationship('ShippingOrder', back_populates='logistics_provider')

class ShippingOrder(db.Model):
    __tablename__ = 'shipping_orders'
    
    id = db.Column(db.Integer, primary_key=True)
    shipping_number = db.Column(db.String(100), unique=True, nullable=False, index=True)
    sales_order_id = db.Column(db.Integer, db.ForeignKey('sales_orders.id'), nullable=True)  # nullable for QC-based shipping
    work_order_id = db.Column(db.Integer, db.ForeignKey('work_orders.id'), nullable=True)  # Link to Work Order
    qc_inspection_id = db.Column(db.Integer, db.ForeignKey('quality_inspections.id'), nullable=True)  # Link to QC
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=True)  # Link to Sales Invoice (filled when invoice dibuat dari surat jalan ini)
    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'), nullable=False)
    shipping_date = db.Column(db.Date, nullable=False)
    expected_delivery_date = db.Column(db.Date, nullable=True)
    actual_delivery_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(50), nullable=False, default='preparing')  # preparing, packed, shipped, in_transit, delivered, cancelled
    
    # Delivery Method - NEW
    delivery_method = db.Column(db.String(50), nullable=False, default='expedition')  # expedition, self_pickup
    
    # Expedition Info (when delivery_method = 'expedition')
    logistics_provider_id = db.Column(db.Integer, db.ForeignKey('logistics_providers.id'), nullable=True)
    tracking_number = db.Column(db.String(200), nullable=True)
    
    # Vehicle & Driver Info - ENHANCED
    vehicle_number = db.Column(db.String(50), nullable=True)  # Nomor Polisi
    vehicle_type = db.Column(db.String(100), nullable=True)  # Jenis kendaraan (Truck, Van, Motor, dll)
    driver_name = db.Column(db.String(200), nullable=True)
    driver_phone = db.Column(db.String(50), nullable=True)
    driver_id_number = db.Column(db.String(50), nullable=True)  # Nomor KTP Supir - NEW
    driver_license_number = db.Column(db.String(50), nullable=True)  # Nomor SIM - NEW
    
    # Self Pickup Info (when delivery_method = 'self_pickup')
    pickup_person_name = db.Column(db.String(200), nullable=True)  # Nama pengambil
    pickup_person_id = db.Column(db.String(50), nullable=True)  # KTP pengambil
    pickup_person_phone = db.Column(db.String(50), nullable=True)  # Telepon pengambil
    pickup_authorization = db.Column(db.Text, nullable=True)  # Surat kuasa/otorisasi
    
    shipping_address = db.Column(db.Text, nullable=True)
    shipping_cost = db.Column(db.Numeric(15, 2), default=0)
    total_weight = db.Column(db.Numeric(15, 3), default=0)
    total_volume = db.Column(db.Numeric(15, 3), default=0)
    number_of_packages = db.Column(db.Integer, default=0)
    notes = db.Column(db.Text, nullable=True)
    prepared_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    shipped_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)  # User yang mengirim
    received_by = db.Column(db.String(200), nullable=True)  # Nama penerima saat delivered
    received_at = db.Column(db.DateTime, nullable=True)  # Waktu diterima
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    sales_order = db.relationship('SalesOrder', back_populates='shipping_orders')
    invoice = db.relationship('Invoice', foreign_keys=[invoice_id])
    customer = db.relationship('Customer')
    logistics_provider = db.relationship('LogisticsProvider', back_populates='shipping_orders')
    items = db.relationship('ShippingItem', back_populates='shipping_order', cascade='all, delete-orphan')
    tracking = db.relationship('DeliveryTracking', back_populates='shipping_order', cascade='all, delete-orphan')
    prepared_by_user = db.relationship('User', foreign_keys=[prepared_by])
    shipped_by_user = db.relationship('User', foreign_keys=[shipped_by])

class ShippingItem(db.Model):
    __tablename__ = 'shipping_items'
    
    id = db.Column(db.Integer, primary_key=True)
    shipping_id = db.Column(db.Integer, db.ForeignKey('shipping_orders.id', ondelete='CASCADE'), nullable=False)
    sales_order_item_id = db.Column(db.Integer, db.ForeignKey('sales_order_items.id'), nullable=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)  # kosong = baris jasa/lainnya (surat jalan tanpa SO)
    # Barang yang dijual tapi tercatat sebagai material, bukan produk jadi:
    # waste sliting, drum bekas, sisa packaging. Dulu hanya bisa ditulis sebagai
    # baris keterangan bebas, jadi stoknya tidak pernah berkurang.
    material_id = db.Column(db.Integer, db.ForeignKey('materials.id'), nullable=True)
    description = db.Column(db.String(500), nullable=True)
    quantity = db.Column(db.Numeric(15, 2), nullable=False)
    uom = db.Column(db.String(20), nullable=False)
    batch_number = db.Column(db.String(100), nullable=True)
    package_numbers = db.Column(db.Text, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationships
    shipping_order = db.relationship('ShippingOrder', back_populates='items')
    sales_order_item = db.relationship('SalesOrderItem')
    product = db.relationship('Product')
    material = db.relationship('Material')
    handling_units = db.relationship('HandlingUnit', back_populates='shipping_item', cascade='all, delete-orphan')


class DeliveryNotePrint(db.Model):
    """One print of a delivery note, or one requested change of it (`perubahan` filled in).
    The first print is free; every later print and every change is asked for with a reason
    and approved first (Giwa 2026-12-30, changes 2026-12-31)."""
    __tablename__ = 'delivery_note_prints'

    id = db.Column(db.Integer, primary_key=True)
    shipping_id = db.Column(db.Integer, db.ForeignKey('shipping_orders.id', ondelete='CASCADE'), nullable=False, index=True)
    status = db.Column(db.String(20), nullable=False)  # menunggu, disetujui, ditolak, dicetak; a change: menunggu, diterapkan, ditolak
    perubahan = db.Column(db.JSON(none_as_null=True), nullable=True)  # [{kolom, nama, lama, baru, nilai}]
    cetakan_ke = db.Column(db.Integer, nullable=True)  # filled in when it is printed
    kertas = db.Column(db.String(20), nullable=True)
    alasan = db.Column(db.Text, nullable=True)
    diminta_oleh = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    diminta_pada = db.Column(db.DateTime, nullable=True)
    diputus_oleh = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    diputus_pada = db.Column(db.DateTime, nullable=True)
    catatan = db.Column(db.Text, nullable=True)
    dicetak_oleh = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    dicetak_pada = db.Column(db.DateTime, nullable=True)

    shipping_order = db.relationship('ShippingOrder', backref=db.backref('cetakan', cascade='all, delete-orphan',
                                                                         order_by='DeliveryNotePrint.id'))
    peminta = db.relationship('User', foreign_keys=[diminta_oleh])
    pemutus = db.relationship('User', foreign_keys=[diputus_oleh])
    pencetak = db.relationship('User', foreign_keys=[dicetak_oleh])


class HandlingUnit(db.Model):
    """Satu unit kemasan fisik (pallet/karton besar) dalam satu ShippingItem.

    Dibuat saat packing (bukan saat buat shipping order) karena split pallet
    baru diketahui pas barang benar-benar disusun fisik. quantity adalah
    qty ASLI (pcs/kg), bukan "1 pallet" - supaya pallet yang isinya cuma
    2/3 kapasitas standar tetap tercatat apa adanya; full/partial dihitung
    saat tampil (quantity vs Product.standard_pallet_qty), bukan field
    tersendiri yang harus diisi manual.
    """
    __tablename__ = 'handling_units'

    id = db.Column(db.Integer, primary_key=True)
    hu_number = db.Column(db.String(50), unique=True, nullable=False, index=True)
    shipping_item_id = db.Column(db.Integer, db.ForeignKey('shipping_items.id', ondelete='CASCADE'), nullable=False)
    quantity = db.Column(db.Numeric(15, 2), nullable=False)
    notes = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    shipping_item = db.relationship('ShippingItem', back_populates='handling_units')
    created_by_user = db.relationship('User', foreign_keys=[created_by])

    def to_dict(self):
        item = self.shipping_item
        product = item.product if item else None
        pallet_qty = float(product.standard_pallet_qty) if product and product.standard_pallet_qty else None
        fill_pct = round(float(self.quantity) / pallet_qty * 100, 1) if pallet_qty else None
        return {
            'id': self.id,
            'hu_number': self.hu_number,
            'shipping_item_id': self.shipping_item_id,
            'quantity': float(self.quantity),
            'uom': item.uom if item else None,
            'product_name': product.name if product else None,
            'product_code': product.code if product else None,
            'notes': self.notes,
            'standard_pallet_qty': pallet_qty,
            'fill_percent': fill_pct,
            'is_full_pallet': (fill_pct is not None and fill_pct >= 99.5),
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class DeliveryTracking(db.Model):
    __tablename__ = 'delivery_tracking'
    
    id = db.Column(db.Integer, primary_key=True)
    shipping_id = db.Column(db.Integer, db.ForeignKey('shipping_orders.id', ondelete='CASCADE'), nullable=False)
    tracking_date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    status = db.Column(db.String(50), nullable=False)
    location = db.Column(db.String(200), nullable=True)
    remarks = db.Column(db.Text, nullable=True)
    updated_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationships
    shipping_order = db.relationship('ShippingOrder', back_populates='tracking')
    user = db.relationship('User')
