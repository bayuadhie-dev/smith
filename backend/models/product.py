from datetime import datetime
from . import db

class Material(db.Model):
    __tablename__ = 'materials'

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(100), unique=True, nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False, index=True)
    description = db.Column(db.Text, nullable=True)
    material_type = db.Column(db.String(50), nullable=False)  # raw_materials, packaging_materials, chemical_materials, finished_goods
    category = db.Column(db.String(100), nullable=False)  # specific category within type
    primary_uom = db.Column(db.String(20), nullable=False)  # Kg, Meter, Liter, etc.
    secondary_uom = db.Column(db.String(20), nullable=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey('suppliers.id'), nullable=True)
    cost_per_unit = db.Column(db.Numeric(15, 2), nullable=False, default=0)
    min_stock_level = db.Column(db.Numeric(15, 2), default=0)
    max_stock_level = db.Column(db.Numeric(15, 2), default=0)
    reorder_point = db.Column(db.Numeric(15, 2), default=0)
    lead_time_days = db.Column(db.Integer, default=0)
    # "Minimum Beli" from the standard Accurate master data export (2026-09-11) -
    # previously present in the source Excel (100% filled) but never imported
    # anywhere; used by the MRP engine's lot-sizing (rounds a shortage up to
    # this quantity) instead of the sparser per-supplier-contract MOQ.
    min_order_qty = db.Column(db.Numeric(15, 2), nullable=True)
    # SAP-equivalence plan item #4 (2026-10-05): lot-sizing procedure code
    # used by utils.mrp_engine.run_mrp() when turning a net shortage into a
    # planned-order quantity/date. 'EX' (lot-for-lot, the longstanding
    # default/unchanged behavior) rounds only to min_order_qty above.
    # 'FX' (fixed lot size) instead rounds up to the nearest multiple of
    # fixed_lot_size below, ignoring min_order_qty. 'WB'/'MB' (weekly/monthly
    # lot size) keep EX's per-bucket net/round behavior but then POOL the
    # resulting planned orders that land in the same real calendar
    # week/month into a single consolidated order - see
    # _pool_planned_orders() in mrp_engine.py.
    lot_sizing_procedure = db.Column(db.String(2), nullable=False, default='EX', server_default='EX')
    # Only meaningful when lot_sizing_procedure='FX'. NULL/0 falls back to
    # EX behavior for that material (silently - not an error - since a
    # planner may switch a material to FX before filling this in).
    fixed_lot_size = db.Column(db.Numeric(15, 2), nullable=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    is_hazardous = db.Column(db.Boolean, default=False, nullable=False)
    storage_conditions = db.Column(db.Text, nullable=True)  # temperature, humidity requirements
    expiry_days = db.Column(db.Integer, nullable=True)  # shelf life in days

    # Safety Stock (proactive buffer from Rolling Forecast) - manual entry by master data staff.
    # NULL = not used for this material, falls back to MRP-only behavior (not the same as 0).
    # Distinct from min_stock_level/reorder_point above, which are reactive warehouse-report
    # thresholds only - unrelated to MRP/forecast calculation.
    safety_stock_qty = db.Column(db.Numeric(15, 2), nullable=True)
    safety_stock_days = db.Column(db.Integer, nullable=True)  # horizon used to match relevant forecasts
    is_excluded_from_mrp = db.Column(db.Boolean, default=False, nullable=False)  # skip MRP + Safety Stock entirely (staff hold)

    # ===== Master Data page fields =====
    kelompok = db.Column(db.String(100), nullable=True)  # free-text tag from Excel "Kelompok" column
    ppn_code = db.Column(db.String(5), nullable=True)  # Excel "PPN" column: Y=11%, A=1.1%, B=1.2%, L=12% (see utils/tax_helpers.py)
    erp_approval = db.Column(db.Boolean, default=True, nullable=False)  # True: incoming batches start as quarantine (needs QC release); False: auto-released

    # ===== Data tambahan dari file Barang & Jasa Accurate =====
    barcode = db.Column(db.String(100), nullable=True, index=True)   # UPC/Barcode
    brand = db.Column(db.String(100), nullable=True)                 # Merek Barang
    item_length_m = db.Column(db.Numeric(10, 3), nullable=True)
    item_width_m = db.Column(db.Numeric(10, 3), nullable=True)
    item_height_m = db.Column(db.Numeric(10, 3), nullable=True)
    item_weight_kg = db.Column(db.Numeric(10, 3), nullable=True)
    require_batch = db.Column(db.Boolean, nullable=False, default=False, server_default='false')    # "Menggunakan No. Seri" (tipe batch)
    # Receipts wait in quarantine until QC gives the internal batch number (utils/batch_internal.py).
    wajib_batch_qc = db.Column(db.Boolean, nullable=False, default=True, server_default='true')
    require_expiry = db.Column(db.Boolean, nullable=False, default=False, server_default='false')   # "Pakai tanggal kadaluarsa"

    # Account Preferences (Barang & Jasa, per-item override), same 3-level fallback pattern as Product
    akun_persediaan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_penjualan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_retur_penjualan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_diskon_penjualan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_barang_terkirim_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_hpp_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_retur_pembelian_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_beban_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_pembelian_belum_tertagih_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    supplier = db.relationship('Supplier', back_populates='materials')
    inventory_items = db.relationship('Inventory', back_populates='material')
    purchase_order_items = db.relationship('PurchaseOrderItem', back_populates='material')
    bom_items = db.relationship('BOMItem', back_populates='material')  # BOM Integration
    
    def __repr__(self):
        return f'<Material {self.code} - {self.name}>'

class ProductCategory(db.Model):
    __tablename__ = 'product_categories'

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(50), unique=True, nullable=False, index=True)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    parent_id = db.Column(db.Integer, db.ForeignKey('product_categories.id'), nullable=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    parent = db.relationship('ProductCategory', remote_side=[id], backref='children')
    products = db.relationship('Product', back_populates='category')

class Product(db.Model):
    __tablename__ = 'products'

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(100), unique=True, nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False, index=True)
    description = db.Column(db.Text, nullable=True)
    category_id = db.Column(db.Integer, db.ForeignKey('product_categories.id'), nullable=True)
    nonwoven_category = db.Column(db.String(100), nullable=True)  # Wet Tissue, Dry Tissue, etc.
    primary_uom = db.Column(db.String(20), nullable=False)  # Meter, Kg, Roll, etc.
    secondary_uom = db.Column(db.String(20), nullable=True)
    price = db.Column(db.Numeric(15, 2), nullable=False, default=0)
    cost = db.Column(db.Numeric(15, 2), nullable=False, default=0)
    material_type = db.Column(db.String(50), nullable=False)  # finished_goods, raw_materials, packaging_materials, chemical_materials
    min_stock_level = db.Column(db.Numeric(15, 2), default=0)
    max_stock_level = db.Column(db.Numeric(15, 2), default=0)
    reorder_point = db.Column(db.Numeric(15, 2), default=0)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    is_sellable = db.Column(db.Boolean, default=True, nullable=False)
    is_purchasable = db.Column(db.Boolean, default=True, nullable=False)
    is_producible = db.Column(db.Boolean, default=False, nullable=False)
    lead_time_days = db.Column(db.Integer, default=0)  # order-to-delivery lead time to customer
    # "Minimum Beli" from the standard Accurate master data export - see the
    # same field on Material for the full rationale.
    min_order_qty = db.Column(db.Numeric(15, 2), nullable=True)
    # Kapasitas standar 1 pallet produk ini, dalam primary_uom - dipakai
    # cuma untuk label "full/partial pallet" pada Handling Unit saat
    # packing/shipping (lihat models/shipping.py HandlingUnit). Optional -
    # kalau NULL, HU tetap bisa dibuat, cuma tanpa label persentase isi.
    standard_pallet_qty = db.Column(db.Numeric(15, 2), nullable=True)

    # ===== Master Data page fields =====
    kelompok = db.Column(db.String(100), nullable=True)  # free-text tag from Excel "Kelompok" column
    ppn_code = db.Column(db.String(5), nullable=True)  # Excel "PPN" column: Y=11%, A=1.1%, B=1.2%, L=12% (see utils/tax_helpers.py)
    erp_approval = db.Column(db.Boolean, default=True, nullable=False)  # True: incoming batches start as quarantine (needs QC release); False: auto-released
    self_life_days = db.Column(db.Integer, nullable=True)  # shelf life for finished goods / components
    retest_period_days = db.Column(db.Integer, nullable=True)  # shorter re-test window for WIP (Barang Dalam Penyelesaian)

    # ===== Data tambahan dari file Barang & Jasa Accurate =====
    barcode = db.Column(db.String(100), nullable=True, index=True)   # UPC/Barcode
    brand = db.Column(db.String(100), nullable=True)                 # Merek Barang
    item_length_m = db.Column(db.Numeric(10, 3), nullable=True)
    item_width_m = db.Column(db.Numeric(10, 3), nullable=True)
    item_height_m = db.Column(db.Numeric(10, 3), nullable=True)
    item_weight_kg = db.Column(db.Numeric(10, 3), nullable=True)
    require_batch = db.Column(db.Boolean, nullable=False, default=False, server_default='false')    # "Menggunakan No. Seri" (tipe batch)
    # Receipts wait in quarantine until QC gives the internal batch number (utils/batch_internal.py).
    wajib_batch_qc = db.Column(db.Boolean, nullable=False, default=True, server_default='true')
    require_expiry = db.Column(db.Boolean, nullable=False, default=False, server_default='false')   # "Pakai tanggal kadaluarsa"

    # ===== Account Preferences (Barang & Jasa 9-slot, per-item override) =====
    # All nullable: 3-level fallback is item override (here) -> category default
    # (category_account_defaults) -> global default (global_account_defaults).
    akun_persediaan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_penjualan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_retur_penjualan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_diskon_penjualan_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_barang_terkirim_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_hpp_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_retur_pembelian_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_beban_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    akun_pembelian_belum_tertagih_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # ===== Merged from products_new =====
    # Physical Properties
    gramasi = db.Column(db.Float, nullable=True)  # GSM
    cd = db.Column(db.Float, nullable=True)
    md = db.Column(db.Float, nullable=True)
    # Packaging
    sheet_per_pack = db.Column(db.String(20), nullable=True)
    pack_per_karton = db.Column(db.String(20), nullable=True)
    berat_kering = db.Column(db.String(20), nullable=True)
    # Batch
    ratio = db.Column(db.Float, nullable=True)
    ingredient = db.Column(db.Float, nullable=True)
    ukuran_batch_vol = db.Column(db.Float, nullable=True)
    ukuran_batch_ctn = db.Column(db.Float, nullable=True)
    # Material
    spunlace = db.Column(db.String(50), nullable=True)
    rayon = db.Column(db.Float, nullable=True)
    polyester = db.Column(db.Float, nullable=True)
    es = db.Column(db.Float, nullable=True)
    # Slitting
    slitting_cm = db.Column(db.Float, nullable=True)
    lebar_mr_net_cm = db.Column(db.Float, nullable=True)
    lebar_mr_gross_cm = db.Column(db.Float, nullable=True)
    keterangan_slitting = db.Column(db.String(100), nullable=True)
    # EPD Machine
    no_mesin_epd = db.Column(db.String(50), nullable=True)
    speed_epd_pack_menit = db.Column(db.String(20), nullable=True)
    # Fabric
    meter_kain = db.Column(db.Float, nullable=True)
    kg_kain = db.Column(db.Float, nullable=True)
    # Material Requirements
    kebutuhan_rayon_kg = db.Column(db.Float, nullable=True)
    kebutuhan_polyester_kg = db.Column(db.Float, nullable=True)
    kebutuhan_es_kg = db.Column(db.Float, nullable=True)
    # Production Process
    process_produksi = db.Column(db.String(200), nullable=True)
    # Paket pengerjaan satu FG: produk Ingredient, WIP (WIPC=Cutting, WIPP=Perforating), dan WASTE-nya
    ingredient_product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    wip_product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    wipc_product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    wipp_product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    waste_product_id = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    kode_jumbo_roll = db.Column(db.String(50), nullable=True)
    nama_jumbo_roll = db.Column(db.String(200), nullable=True)
    kode_main_roll = db.Column(db.String(50), nullable=True)
    nama_main_roll = db.Column(db.String(200), nullable=True)
    # Mixing
    kapasitas_mixing_kg = db.Column(db.String(20), nullable=True)
    actual_mixing_kg = db.Column(db.String(20), nullable=True)
    dosing_kg = db.Column(db.String(20), nullable=True)
    # System
    version = db.Column(db.Integer, default=0)
    notes = db.Column(db.Text, nullable=True)

    # Relationships
    category = db.relationship('ProductCategory', back_populates='products')
    specification = db.relationship('ProductSpecification', back_populates='product', uselist=False, cascade='all, delete-orphan')
    packaging = db.relationship('ProductPackaging', back_populates='product', uselist=False, cascade='all, delete-orphan')
    sales_order_items = db.relationship('SalesOrderItem', back_populates='product')
    purchase_order_items = db.relationship('PurchaseOrderItem', back_populates='product')
    inventory_items = db.relationship('Inventory', back_populates='product')
    
    # BOM Integration
    boms = db.relationship('BillOfMaterials', back_populates='product', cascade='all, delete-orphan')  # BOMs for this product
    bom_items = db.relationship('BOMItem', back_populates='product')  # This product used in other BOMs
    
    work_orders = db.relationship('WorkOrder', back_populates='product')

    def __repr__(self):
        return f'<Product {self.code} - {self.name}>'

    def to_dict(self):
        """Convert to dictionary for API responses (compatible with ProductNew format)"""
        return {
            'id': self.id,
            'kode_produk': self.code,
            'nama_produk': self.name,
            'material_type': self.material_type,
            # Satuan ikut dikirim supaya form transaksi bisa membatasi pilihannya
            # ke satuan yang memang didaftarkan untuk barang ini.
            'primary_uom': self.primary_uom,
            'secondary_uom': self.secondary_uom,
            'ppn_code': self.ppn_code,
            'gramasi': self.gramasi,
            'cd': self.cd,
            'md': self.md,
            'sheet_per_pack': self.sheet_per_pack,
            'pack_per_karton': self.pack_per_karton,
            'berat_kering': self.berat_kering,
            'ratio': self.ratio,
            'ingredient': self.ingredient,
            'ukuran_batch_vol': self.ukuran_batch_vol,
            'ukuran_batch_ctn': self.ukuran_batch_ctn,
            'spunlace': self.spunlace,
            'rayon': self.rayon,
            'polyester': self.polyester,
            'es': self.es,
            'slitting_cm': self.slitting_cm,
            'lebar_mr_net_cm': self.lebar_mr_net_cm,
            'lebar_mr_gross_cm': self.lebar_mr_gross_cm,
            'keterangan_slitting': self.keterangan_slitting,
            'no_mesin_epd': self.no_mesin_epd,
            'speed_epd_pack_menit': self.speed_epd_pack_menit,
            'meter_kain': self.meter_kain,
            'kg_kain': self.kg_kain,
            'kebutuhan_rayon_kg': self.kebutuhan_rayon_kg,
            'kebutuhan_polyester_kg': self.kebutuhan_polyester_kg,
            'kebutuhan_es_kg': self.kebutuhan_es_kg,
            'process_produksi': self.process_produksi,
            'ingredient_product_id': self.ingredient_product_id,
            'wip_product_id': self.wip_product_id,
            'wipc_product_id': self.wipc_product_id,
            'wipp_product_id': self.wipp_product_id,
            'waste_product_id': self.waste_product_id,
            'kode_jumbo_roll': self.kode_jumbo_roll,
            'nama_jumbo_roll': self.nama_jumbo_roll,
            'kode_main_roll': self.kode_main_roll,
            'nama_main_roll': self.nama_main_roll,
            'kapasitas_mixing_kg': self.kapasitas_mixing_kg,
            'actual_mixing_kg': self.actual_mixing_kg,
            'dosing_kg': self.dosing_kg,
            'is_active': self.is_active,
            'version': self.version,
            'notes': self.notes,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }

class ProductSpecification(db.Model):
    __tablename__ = 'product_specifications'

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id', ondelete='CASCADE'), unique=True, nullable=False)
    gsm = db.Column(db.Numeric(10, 2), nullable=True)  # Grams per Square Meter
    width_cm = db.Column(db.Numeric(10, 2), nullable=True)  # Width in centimeters
    length_m = db.Column(db.Numeric(10, 2), nullable=True)  # Length in meters
    thickness_mm = db.Column(db.Numeric(10, 3), nullable=True)
    color = db.Column(db.String(100), nullable=True)
    weight_per_sheet_g = db.Column(db.Numeric(10, 3), nullable=True)  # Weight per sheet in grams
    absorbency = db.Column(db.String(100), nullable=True)
    tensile_strength = db.Column(db.String(100), nullable=True)
    ph_level = db.Column(db.String(50), nullable=True)
    fragrance = db.Column(db.String(100), nullable=True)
    alcohol_content = db.Column(db.String(50), nullable=True)
    cone_weight_kg = db.Column(db.Numeric(10, 3), nullable=True)  # berat satu cone (core) - acuan saat menimbang roll
    specifications_json = db.Column(db.Text, nullable=True)  # JSON for additional specs
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    product = db.relationship('Product', back_populates='specification')

class ProductPackaging(db.Model):
    __tablename__ = 'product_packaging'

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.id', ondelete='CASCADE'), unique=True, nullable=False)
    sheets_per_pack = db.Column(db.Integer, nullable=True)
    packs_per_karton = db.Column(db.Integer, nullable=True)
    sheets_per_karton = db.Column(db.Integer, nullable=True)  # Calculated field
    pack_weight_kg = db.Column(db.Numeric(10, 3), nullable=True)
    karton_weight_kg = db.Column(db.Numeric(10, 3), nullable=True)
    pack_dimensions = db.Column(db.String(100), nullable=True)  # LxWxH in cm
    karton_dimensions = db.Column(db.String(100), nullable=True)  # LxWxH in cm
    barcode_pack = db.Column(db.String(100), nullable=True)
    barcode_karton = db.Column(db.String(100), nullable=True)
    
    # Consumption calculation fields (per karton, will be divided by packs_per_karton for per pack)
    berat_kering_per_karton = db.Column(db.Numeric(10, 3), nullable=True)  # gram - for kain consumption
    volume_per_pack = db.Column(db.Numeric(10, 3), nullable=True)  # ml - for ingredient consumption
    berat_akhir_per_karton = db.Column(db.Numeric(10, 3), nullable=True)  # gram - for packaging & stiker consumption
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    product = db.relationship('Product', back_populates='packaging')
