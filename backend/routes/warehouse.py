from flask import Blueprint, request, jsonify, abort
from flask_jwt_extended import jwt_required
from utils.auth_decorators import require_permission
from models import db, WarehouseZone, WarehouseLocation, Inventory, InventoryMovement, Product
from models.product import Material
from utils.i18n import success_response, error_response, get_message
from utils.inventory_helpers import record_inventory_transaction
from sqlalchemy import or_, func
from sqlalchemy.orm import joinedload
from datetime import datetime
from utils.timezone import get_local_now, get_local_today
import redis
import os
import json

warehouse_bp = Blueprint('warehouse', __name__)


# Jenis gudang. Kolomnya sudah ada di basis data sejak awal, tapi sampai
# 2026-12-10 tidak pernah ditulis dari aplikasi - jadi SETIAP gudang yang
# dibuat orang berjenis 'storage', dan 'production' / 'quarantine' hanya bisa
# lahir lewat SQL langsung. Itu yang membuat Area Produksi tidak ada isinya dan
# penerimaan karantina harus menebak dari nama gudangnya
# (lihat routes/purchasing.py: "ATAU nama zona yang ...").
ZONE_TYPES = ('storage', 'production', 'staging', 'quarantine', 'reject', 'waste')


# Kelompok barang untuk penyaring "Kategori" di Ringkasan Stok per Gudang.
#
# Dulu ini hanya mencocokkan `Material.category` dengan kode kecil-kecil
# peninggalan Falmaco ('chemical', 'parfum', 'spunbond', ...). Masterdata
# Fengsheng datang dari Accurate dengan kategori huruf besar ('BAHAN KIMIA',
# 'BAHAN BAKU', 'BAHAN PEMBANTU'), jadi tidak ada satu pun yang cocok: memilih
# "Bahan Kimia" di Fengsheng mengembalikan 0 baris padahal stoknya ada, dan
# semua barang jatuh ke "Lainnya" (dilaporkan 2026-11-24).
#
# Urutannya: KATEGORI dulu, `material_type` hanya sebagai cadangan saat
# kategorinya bukan salah satu kode lama. Bukan OR biasa - di Falmaco
# `material_type` tidak bisa dipercaya (65 barang berkategori 'stc' bertipe
# 'packaging_materials', dan 'RAW_MATERIALS' huruf besar dipakai sebagai
# penampung umum), jadi OR biasa akan membuat barang Falmaco muncul di dua
# kelompok sekaligus.
KATEGORI_LAMA = {
    'kain': ['main_roll', 'jumbo_roll', 'spunbond', 'meltblown', 'kain', 'nonwoven'],
    'packaging': ['packaging', 'carton_box', 'inner_box', 'jerigen', 'botol'],
    'aksesoris': ['stc', 'fliptop', 'plastik'],
    'chemical': ['parfum', 'chemical'],
    'bahan_baku': [],
}
JENIS_BARANG = {
    'packaging': ['packaging_materials'],
    'chemical': ['chemical_materials'],
    'bahan_baku': ['raw_materials'],
}
_SEMUA_KATEGORI_LAMA = [c for daftar in KATEGORI_LAMA.values() for c in daftar]


def _kategori_tak_dikenal():
    """Barang yang kategorinya bukan kode lama - di sinilah material_type boleh bicara."""
    return db.or_(Material.category.is_(None),
                  func.lower(Material.category).notin_(_SEMUA_KATEGORI_LAMA))


def _syarat_kelompok(kelompok):
    """Syarat SQL untuk satu kelompok barang, atau None kalau namanya tidak dikenal."""
    if kelompok == 'lainnya':
        # Sisa: barang jadi (produk) dan material yang tidak masuk kelompok mana pun.
        semua_jenis = [t for daftar in JENIS_BARANG.values() for t in daftar]
        return db.or_(
            Inventory.product_id.isnot(None),
            db.and_(
                _kategori_tak_dikenal(),
                db.or_(Material.material_type.is_(None),
                       func.lower(Material.material_type).notin_(semua_jenis)),
            ),
        )
    if kelompok not in KATEGORI_LAMA:
        return None
    syarat = []
    if KATEGORI_LAMA[kelompok]:
        syarat.append(func.lower(Material.category).in_(KATEGORI_LAMA[kelompok]))
    if JENIS_BARANG.get(kelompok):
        syarat.append(db.and_(_kategori_tak_dikenal(),
                              func.lower(Material.material_type).in_(JENIS_BARANG[kelompok])))
    return db.or_(*syarat) if len(syarat) > 1 else syarat[0]


@warehouse_bp.route('/zones', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_zones():
    """Get all warehouse zones"""
    try:
        # Kunci cache dinaikkan ke v2 saat 'zone_type' mulai dikirim (2026-12-10):
        # tanpa itu, selama 5 menit sesudah deploy layarnya masih menerima
        # jawaban lama yang tidak punya kolom itu.
        cache_key = 'warehouse_zones_all_v2'
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            cached_data = r.get(cache_key)
            if cached_data:
                return jsonify(json.loads(cached_data)), 200
        except Exception as cache_error:
            print(f"Redis cache error (using fallback): {cache_error}")

        zones = WarehouseZone.query.filter_by(is_active=True).all()
        response_data = {
            'zones': [{
                'id': z.id,
                'code': z.code,
                'name': z.name,
                'description': z.description,
                'zone_type': z.zone_type,
                'material_type': z.material_type,
                'capacity': float(z.capacity) if z.capacity else None,
                'capacity_uom': z.capacity_uom,
                'location_count': len(z.locations)
            } for z in zones]
        }
        
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            r.setex(cache_key, 300, json.dumps(response_data))
        except Exception as cache_error:
            print(f"Redis cache set error (continuing without cache): {cache_error}")

        return jsonify(response_data), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@warehouse_bp.route('/zones', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create')
def create_zone():
    """Create warehouse zone"""
    try:
        data = request.get_json()
        jenis = (data.get('zone_type') or 'storage').strip()
        if jenis not in ZONE_TYPES:
            return jsonify({'error': f'Jenis gudang "{jenis}" tidak dikenal. Pilihannya: '
                                     + ', '.join(ZONE_TYPES)}), 400
        zone = WarehouseZone(
            code=data['code'],
            name=data['name'],
            description=data.get('description'),
            zone_type=jenis,
            material_type=data['material_type'],
            capacity=data.get('capacity'),
            capacity_uom=data.get('capacity_uom')
        )
        db.session.add(zone)
        db.session.commit()
        
        # Invalidate cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            r.delete('warehouse_zones_all_v2')
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
            
        return jsonify({'message': 'Zone created', 'zone_id': zone.id}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@warehouse_bp.route('/zones/<int:zone_id>', methods=['PUT'])
@jwt_required()
@require_permission('warehouse.edit', 'warehouse.create')
def update_zone(zone_id):
    """Ubah gudang - termasuk JENISNYA.

    Tombol Ubah di layar Master Gudang sudah ada sejak lama dan memanggil
    alamat ini, tapi alamatnya belum pernah dibuat: penyuntingan gudang mana
    pun dibalas 404 tanpa pesan apa-apa di layar. Ketahuan 2026-12-10 ketika
    Area Produksi untuk rantai bahan yang baru harus dibuat dan jenis zonanya
    tidak bisa disetel dari mana pun.
    """
    try:
        zone = db.session.get(WarehouseZone, zone_id)
        if not zone:
            return jsonify({'error': 'Gudang tidak ditemukan'}), 404
        data = request.get_json() or {}

        if 'zone_type' in data:
            jenis = (data.get('zone_type') or '').strip()
            if jenis not in ZONE_TYPES:
                return jsonify({'error': f'Jenis gudang "{jenis}" tidak dikenal. Pilihannya: '
                                         + ', '.join(ZONE_TYPES)}), 400
            # Gudang yang masih berisi barang tidak boleh berubah jenis diam-diam:
            # stok bahan baku yang mendadak berada di Area Produksi akan terbaca
            # "sudah diserahkan ke produksi" padahal tidak ada yang menyerahkan.
            if jenis != zone.zone_type:
                isi = _isi_gudang(zone.id)
                if isi > 0:
                    return jsonify({'error': f'{zone.name} masih berisi {isi:g} barang. '
                                             'Kosongkan dulu (pindahkan isinya) sebelum jenis '
                                             'gudangnya diubah - kalau tidak, stoknya akan '
                                             'terbaca sebagai barang yang sudah diserahkan ke '
                                             'bagian lain.'}), 409
            zone.zone_type = jenis

        # Kode dan nama wajib tetap berisi: dikosongkan dari layar, gudangnya
        # jadi baris tanpa nama di setiap pilihan yang menyebutnya.
        for kolom in ('code', 'name'):
            if kolom in data:
                nilai = (data.get(kolom) or '').strip()
                if not nilai:
                    return jsonify({'error': f'{"Kode" if kolom == "code" else "Nama"} gudang '
                                             'tidak boleh dikosongkan'}), 400
                if kolom == 'code' and nilai != zone.code and WarehouseZone.query.filter(
                        WarehouseZone.code == nilai, WarehouseZone.id != zone.id).first():
                    return jsonify({'error': f'Kode gudang {nilai} sudah dipakai gudang lain'}), 409
                setattr(zone, kolom, nilai)
        for kolom in ('description', 'material_type', 'capacity_uom'):
            if kolom in data:
                setattr(zone, kolom, data.get(kolom))
        if 'capacity' in data:
            zone.capacity = data.get('capacity') or None
        if 'is_active' in data:
            zone.is_active = bool(data.get('is_active'))

        db.session.commit()
        try:
            redis.from_url(os.getenv('REDIS_URL', 'redis://localhost:6379/0')) \
                .delete('warehouse_zones_all_v2')
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
        return jsonify({'message': 'Gudang diperbarui', 'zone': {
            'id': zone.id, 'code': zone.code, 'name': zone.name, 'zone_type': zone.zone_type,
            'material_type': zone.material_type}}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

def _isi_gudang(zone_id):
    """Jumlah barang yang masih dipegang seluruh lokasi di satu gudang."""
    total = db.session.query(db.func.coalesce(db.func.sum(Inventory.quantity_on_hand), 0)) \
        .join(WarehouseLocation, WarehouseLocation.id == Inventory.location_id) \
        .filter(WarehouseLocation.zone_id == zone_id,
                Inventory.is_active == True).scalar() or 0  # noqa: E712
    return float(total)


@warehouse_bp.route('/zones/<int:zone_id>', methods=['DELETE'])
@jwt_required()
@require_permission('warehouse.delete', 'warehouse.create')
def deactivate_zone(zone_id):
    """Nonaktifkan gudang.

    Tombol Hapus di Master Gudang memanggil alamat ini dan sampai 2026-12-10
    alamatnya tidak ada (404 diam-diam di layar). Yang dilakukan di sini
    MENONAKTIFKAN, bukan menghapus: gudang yang pernah dipakai masih dirujuk
    kartu stok, pemindahan, dan penerimaan lama - membuangnya berarti riwayat
    itu kehilangan nama gudangnya. Bisa dihidupkan lagi lewat PUT is_active.
    """
    try:
        zone = db.session.get(WarehouseZone, zone_id)
        if not zone:
            return jsonify({'error': 'Gudang tidak ditemukan'}), 404
        isi = _isi_gudang(zone_id)
        if isi > 0:
            return jsonify({'error': f'{zone.name} masih berisi {isi:g} barang. Pindahkan dulu '
                                     'isinya - gudang nonaktif tidak muncul di pilihan mana pun, '
                                     'jadi stok di dalamnya akan nyangkut tanpa bisa '
                                     'dikeluarkan.'}), 409
        zone.is_active = False
        db.session.commit()
        try:
            redis.from_url(os.getenv('REDIS_URL', 'redis://localhost:6379/0')) \
                .delete('warehouse_zones_all_v2')
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
        return jsonify({'message': f'{zone.name} dinonaktifkan'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


def _terpakai_di_lokasi(location_id):
    """Isi lokasi menurut tabel stok (bukan kolom `occupied` yang tidak terawat)."""
    total = db.session.query(db.func.sum(Inventory.quantity_on_hand)).filter(
        Inventory.location_id == location_id, Inventory.is_active == True).scalar()  # noqa: E712
    return float(total or 0)


@warehouse_bp.route('/locations', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view', 'purchasing.view')
def get_locations():
    """Get all warehouse locations"""
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)
        zone_id = request.args.get('zone_id', type=int)
        material_type = request.args.get('material_type')  # finished_goods, raw_materials, etc.
        search = request.args.get('search', '')
        available_only = request.args.get('available_only', 'false').lower() == 'true'
        # Gudang yang sudah dinonaktifkan tidak boleh muncul di pilihan mana pun -
        # dari situlah barang nyangkut di gudang lama (stok WIP di zona WIP-01 yang
        # sudah mati). Halaman master lokasi memanggil dengan include_inactive=1
        # supaya tetap bisa mengurus yang lama.
        include_inactive = request.args.get('include_inactive', 'false').lower() in ('1', 'true', 'yes')

        cache_key = (f'warehouse_locations_page{page}_per{per_page}_zone{zone_id or "none"}'
                     f'_type{material_type or "none"}_search{search}_avail{available_only}_inact{include_inactive}')
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            cached_data = r.get(cache_key)
            if cached_data:
                return jsonify(json.loads(cached_data)), 200
        except Exception as cache_error:
            print(f"Redis cache error (using fallback): {cache_error}")
            
        query = WarehouseLocation.query.join(WarehouseZone)

        if not include_inactive:
            query = query.filter(WarehouseZone.is_active == True, WarehouseLocation.is_active == True)  # noqa: E712

        if zone_id:
            query = query.filter(WarehouseLocation.zone_id == zone_id)
        
        if material_type:
            query = query.filter(WarehouseZone.material_type == material_type)
        
        if available_only:
            query = query.filter(WarehouseLocation.is_available == True, WarehouseLocation.is_active == True)
        
        if search:
            query = query.filter(WarehouseLocation.location_code.ilike(f'%{search}%'))
        
        locations = query.paginate(page=page, per_page=per_page)

        # Pemakaian gudang dihitung dari tabel stok, bukan dari kolom `occupied`:
        # kolom itu hanya diperbarui oleh Transfer Stok, jadi penerimaan dan
        # pengiriman tidak pernah tercermin di sana.
        terpakai, jumlah_barang = {}, {}
        if locations.items:
            ids = [l.id for l in locations.items]
            # Satu query untuk seluruh halaman: jumlah kuantitas dan BANYAK JENIS
            # barang. Yang kedua dihitung dari pasangan produk/material yang
            # berbeda, bukan dari banyaknya baris stok - satu barang bisa punya
            # beberapa baris karena batch-nya beda, dan "3 batch" bukan "3 jenis".
            for loc_id, qty, n in db.session.query(
                    Inventory.location_id,
                    db.func.sum(Inventory.quantity_on_hand),
                    db.func.count(db.distinct(db.func.coalesce(
                        Inventory.product_id * -1, Inventory.material_id)))).filter(
                    Inventory.location_id.in_(ids), Inventory.is_active == True,  # noqa: E712
                    Inventory.quantity_on_hand != 0).group_by(
                    Inventory.location_id).all():
                terpakai[loc_id] = float(qty or 0)
                jumlah_barang[loc_id] = int(n or 0)
        
        response_data = {
            'locations': [{
                'id': l.id,
                'location_code': l.location_code,
                'zone_id': l.zone_id,
                'zone_name': l.zone.name,
                'zone_material_type': l.zone.material_type,
                'rack': l.rack,
                'level': l.level,
                'position': l.position,
                # kapasitas 0 = tidak dibatasi (lihat migrasi c6e8a0b2d4f5)
                'capacity': float(l.capacity),
                'capacity_uom': l.capacity_uom,
                'unlimited': float(l.capacity or 0) <= 0,
                'occupied': round(terpakai.get(l.id, 0.0), 3),
                'item_count': jumlah_barang.get(l.id, 0),
                'available': (float(l.capacity) - terpakai.get(l.id, 0.0)) if float(l.capacity or 0) > 0 else None,
                'current_utilization': (round(terpakai.get(l.id, 0.0) / float(l.capacity) * 100, 1)
                                        if float(l.capacity or 0) > 0 else None),
                'is_available': l.is_available,
                # Halaman master lokasi memajang status dari is_active. Dulu tidak
                # pernah dikirim, jadi ke-16 lokasi Fengsheng terbaca "Nonaktif"
                # padahal 11 di antaranya aktif (dilaporkan 2026-11-24).
                'is_active': l.is_active,
                'zone_is_active': l.zone.is_active,
            } for l in locations.items],
            'total': locations.total,
            'pages': locations.pages,
            'current_page': locations.page
        }
        
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            r.setex(cache_key, 300, json.dumps(response_data))
        except Exception as cache_error:
            print(f"Redis cache set error (continuing without cache): {cache_error}")
            
        return jsonify(response_data), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def _barang_belum_masuk(location, sudah_ada):
    """Barang yang SEHARUSNYA di lokasi ini tapi belum pernah masuk, dengan stok 0.

    Rincian lokasi dulu hanya memuat baris stok, jadi lokasi yang belum pernah
    diisi tampil "Tidak ada inventory di lokasi ini" - benar, tapi tidak
    menjawab "jadi isinya nanti apa saja". Kategorinya diambil dari gudangnya
    (`warehouse_zones.material_type`), bukan pilihan bebas, supaya daftarnya
    tidak mencampur kategori yang sudah dipisah antar gudang.

    Hanya dikirim kalau diminta (`?include_empty=1`).
    """
    if request.args.get('include_empty', '').lower() not in ('1', 'true', 'yes'):
        return []
    from routes.stock_transfer import _barang_sejenis

    jenis = (location.zone.material_type if location.zone else None) or 'all'
    sudah = {(i['item_type'], i['product_id'] or i['material_id']) for i in sudah_ada}
    keluar = []
    for it in _barang_sejenis(jenis):
        kind = 'product' if it.__class__.__name__ == 'Product' else 'material'
        if (kind, it.id) in sudah:
            continue
        keluar.append({
            'id': None, 'item_type': kind, 'item_name': it.name, 'item_code': it.code,
            'product_id': it.id if kind == 'product' else None,
            'material_id': it.id if kind == 'material' else None,
            'batch_number': None, 'lot_number': None,
            'quantity_on_hand': 0.0, 'quantity_reserved': 0.0, 'quantity_available': 0.0,
            'stock_status': None, 'uom': getattr(it, 'primary_uom', None),
            'belum_pernah_masuk': True,
        })
    return keluar


@warehouse_bp.route('/locations/<int:id>', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_location_detail(id):
    """Get single warehouse location with inventory items"""
    try:
        location = db.session.get(WarehouseLocation, id)
        if not location:
            return jsonify({'error': 'Location not found'}), 404
        
        # Get inventory items at this location
        inventory_items = Inventory.query.filter_by(
            location_id=id,
            is_active=True
        ).all()
        
        items = []
        for inv in inventory_items:
            item_name = ''
            item_code = ''
            item_type = ''
            if inv.product_id and inv.product:
                item_name = inv.product.name
                item_code = inv.product.code if hasattr(inv.product, 'code') else ''
                item_type = 'product'
            elif inv.material_id and inv.material:
                item_name = inv.material.name
                item_code = inv.material.code
                item_type = 'material'
            
            items.append({
                'id': inv.id,
                'item_type': item_type,
                'item_name': item_name,
                'item_code': item_code,
                'product_id': inv.product_id,
                'material_id': inv.material_id,
                'batch_number': inv.batch_number,
                'lot_number': inv.lot_number,
                'quantity_on_hand': float(inv.quantity_on_hand or 0),
                'quantity_reserved': float(inv.quantity_reserved or 0),
                'quantity_available': float(inv.quantity_available or 0),
                'stock_status': inv.stock_status,
                'expiry_date': inv.expiry_date.isoformat() if inv.expiry_date else None,
                'created_at': inv.created_at.isoformat() if inv.created_at else None
            })
        
        # Riwayat pergerakan dibaca dari inventory_transactions - tabel itulah yang
        # benar-benar diisi (record_inventory_transaction). `inventory_movements`
        # tidak pernah terisi sama sekali, jadi tab ini selalu kosong sebelumnya.
        from models.wms_advanced import InventoryTransaction
        recent_movements = InventoryTransaction.query.filter(
            or_(InventoryTransaction.to_location_id == id,
                InventoryTransaction.from_location_id == id)
        ).order_by(InventoryTransaction.transaction_date.desc(),
                   InventoryTransaction.id.desc()).limit(50).all()

        movements = []
        for mv in recent_movements:
            obj = (db.session.get(Material, mv.material_id) if mv.material_id
                   else (db.session.get(Product, mv.product_id) if mv.product_id else None))
            # Dari sudut pandang lokasi ini: masuk kalau tujuannya ke sini.
            masuk = mv.to_location_id == id
            movements.append({
                'id': mv.id,
                'movement_type': mv.transaction_type,
                'direction': 'in' if masuk else 'out',
                'item_name': getattr(obj, 'name', '') or '',
                'quantity': float(mv.quantity or 0),
                'batch_number': mv.batch_number,
                'reference_number': mv.reference_number,
                'reference_type': mv.reference_type,
                'unit_cost': float(mv.unit_cost) if mv.unit_cost else None,
                'total_cost': float(mv.total_cost) if mv.total_cost else None,
                'notes': mv.notes,
                'created_at': (mv.transaction_date or mv.created_at).isoformat() if (mv.transaction_date or mv.created_at) else None
            })
        
        return jsonify({
            'location': {
                'id': location.id,
                'location_code': location.location_code,
                'zone_id': location.zone_id,
                'zone_name': location.zone.name if location.zone else '',
                'zone_code': location.zone.code if location.zone else '',
                'zone_material_type': location.zone.material_type if location.zone else '',
                'rack': location.rack,
                'level': location.level,
                'position': location.position,
                # Sama seperti daftar lokasi: pemakaian dihitung dari tabel stok,
                # kolom `occupied` tidak pernah benar. Kapasitas 0 = tidak dibatasi.
                'capacity': float(location.capacity),
                'capacity_uom': location.capacity_uom,
                'unlimited': float(location.capacity or 0) <= 0,
                'occupied': round(_terpakai_di_lokasi(location.id), 3),
                'available': ((float(location.capacity) - _terpakai_di_lokasi(location.id))
                              if float(location.capacity or 0) > 0 else None),
                'current_utilization': (round(_terpakai_di_lokasi(location.id) / float(location.capacity) * 100, 1)
                                        if float(location.capacity or 0) > 0 else None),
                'is_active': location.is_active,
                'is_available': location.is_available,
                'created_at': location.created_at.isoformat() if location.created_at else None,
                'updated_at': location.updated_at.isoformat() if location.updated_at else None
            },
            'inventory_items': items + _barang_belum_masuk(location, items),
            'recent_movements': movements
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@warehouse_bp.route('/locations', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create')
def create_location():
    """Create warehouse location"""
    try:
        data = request.get_json()
        
        location = WarehouseLocation(
            zone_id=data['zone_id'],
            location_code=data['location_code'],
            rack=data['rack'],
            level=data['level'],
            position=data['position'],
            capacity=data.get('capacity', 0),
            capacity_uom=data.get('capacity_uom', 'KG')
        )
        db.session.add(location)
        db.session.commit()
        
        # Invalidate cache
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.from_url(redis_url)
            keys = r.keys('warehouse_locations_*')
            if keys:
                r.delete(*keys)
        except Exception as cache_error:
            print(f"Redis cache invalidation error (continuing): {cache_error}")
            
        return jsonify({'message': 'Location created', 'location_id': location.id}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@warehouse_bp.route('/inventory', methods=['GET'])
@jwt_required()
@require_permission('inventory.view')
def get_inventory():
    """Get inventory - supports both products and materials"""
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)
        product_id = request.args.get('product_id', type=int)
        material_id = request.args.get('material_id', type=int)
        location_id = request.args.get('location_id', type=int)
        zone_id = request.args.get('zone_id', type=int)
        item_type = request.args.get('item_type')  # 'product', 'material', or None for all
        stock_status = request.args.get('stock_status')  # released, quarantine, reject
        category_group = request.args.get('category_group')  # packaging, aksesoris, chemical, lainnya
        search = request.args.get('search', '')
        
        query = db.session.query(Inventory).filter(Inventory.is_active == True)

        # Baris berisi 0 tidak ditampilkan: daftar ini menjawab "apa yang ada di
        # gudang", dan sisa baris kosong (mis. batch yang sudah keluar dari
        # karantina) cuma meramaikan layar. Masih bisa dipanggil dengan
        # ?include_empty=1 kalau ada yang perlu menelusuri batch lamanya.
        # Penyaring 'out_of_stock' memang mencari yang nol, jadi dikecualikan.
        minta_kosong = (request.args.get('include_empty', '').lower() in ('1', 'true', 'yes')
                        or stock_status == 'out_of_stock')
        if not minta_kosong:
            query = query.filter(db.or_(Inventory.quantity_on_hand > 0,
                                        Inventory.quantity_reserved > 0))

        # Filter by item type
        if item_type == 'product':
            query = query.filter(Inventory.product_id.isnot(None))
        elif item_type == 'material':
            query = query.filter(Inventory.material_id.isnot(None))
        
        if product_id:
            query = query.filter(Inventory.product_id == product_id)
        
        if material_id:
            query = query.filter(Inventory.material_id == material_id)
        
        if location_id:
            query = query.filter(Inventory.location_id == location_id)
        
        if zone_id:
            query = query.join(WarehouseLocation).filter(WarehouseLocation.zone_id == zone_id)
        
        # Filter by stock status. fix_report_3.md Fase 16 (2026-10-02): this
        # param's own comment always said "released, quarantine, reject"
        # (the REAL Inventory.stock_status enum values) but the code never
        # actually checked for them - only 3 quantity-derived pseudo-values
        # ('available'/'out_of_stock'/'low_stock') were ever implemented.
        # There was no way to filter the inventory list by physical
        # quarantine/reject/released status at all - found while making
        # sure the new production-reject Inventory rows (Fase 15) are
        # actually reachable/drill-down-able from the frontend.
        if stock_status:
            if stock_status == 'available':
                query = query.filter(Inventory.quantity_on_hand > 0)
            elif stock_status == 'out_of_stock':
                query = query.filter(Inventory.quantity_on_hand <= 0)
            elif stock_status == 'low_stock':
                query = query.filter(
                    Inventory.quantity_on_hand > 0,
                    Inventory.quantity_on_hand <= Inventory.min_stock_level,
                    Inventory.min_stock_level > 0
                )
            else:
                # NOTE: 'available' is deliberately NOT included here - it's
                # already claimed above as the quantity-based pseudo-filter,
                # a pre-existing naming collision with the real literal
                # stock_status value materials use for "not quarantined/
                # rejected" (see MATERIAL_STATUSES in qc_batch_status.py).
                # Not resolved here (would need a breaking param-name
                # change for existing callers of the quantity-based filter);
                # a caller wanting literal materials-available status must
                # still go through quarantine/reject exclusion client-side.
                #
                # Anything else is taken as a literal Inventory.stock_status
                # value - covers the canonical set (released/quarantine/
                # reject for products, available/quarantine/reject for
                # materials per qc_batch_status.py's PRODUCT_STATUSES/
                # MATERIAL_STATUSES) AND older/legacy values still present
                # in production data (in_stock, in_production, rejected)
                # rather than hardcoding a list that would silently miss them.
                query = query.filter(Inventory.stock_status == stock_status)
        
        # Search by product/material code or name
        if search:
            query = query.outerjoin(Product, Inventory.product_id == Product.id)\
                         .outerjoin(Material, Inventory.material_id == Material.id)\
                         .filter(
                             db.or_(
                                 Product.code.ilike(f'%{search}%'),
                                 Product.name.ilike(f'%{search}%'),
                                 Material.code.ilike(f'%{search}%'),
                                 Material.name.ilike(f'%{search}%'),
                                 Inventory.batch_number.ilike(f'%{search}%')
                             )
                         )
        
        # Filter by category group
        if category_group:
            # Join Material if not already joined
            if not search:
                query = query.outerjoin(Material, Inventory.material_id == Material.id)

            syarat = _syarat_kelompok(category_group)
            if syarat is not None:
                query = query.filter(syarat)
        
        inventory = query.order_by(Inventory.updated_at.desc()).paginate(page=page, per_page=per_page, error_out=False)
        
        inventory_list = []
        for i in inventory.items:
            try:
                product = None
                material = None
                location = None
                
                if i.product_id:
                    product = db.session.get(Product, i.product_id)
                
                if i.material_id:
                    material = db.session.get(Material, i.material_id)
                
                if i.location_id:
                    location = db.session.get(WarehouseLocation, i.location_id)
                
                item_data = {
                    'id': i.id,
                    'item_type': 'product' if product else 'material',
                    'product_id': i.product_id,
                    'material_id': i.material_id,
                    'item_code': product.code if product else (material.code if material else 'N/A'),
                    'item_name': product.name if product else (material.name if material else 'N/A'),
                    'material_type': material.material_type if material else None,
                    'category': material.category if material else None,
                    'location_id': i.location_id,
                    'location_code': location.location_code if location else 'N/A',
                    'zone_name': location.zone.name if location and location.zone else 'N/A',
                    'quantity_on_hand': float(i.quantity_on_hand) if i.quantity_on_hand else 0,
                    'quantity_reserved': float(i.quantity_reserved) if i.quantity_reserved else 0,
                    'quantity_available': float(i.quantity_available) if i.quantity_available else 0,
                    'min_stock_level': float(i.min_stock_level) if i.min_stock_level else 0,
                    'max_stock_level': float(i.max_stock_level) if i.max_stock_level else 0,
                    'batch_number': i.batch_number or '',
                    'lot_number': i.lot_number or '',
                    'production_date': i.production_date.isoformat() if i.production_date else None,
                    'expiry_date': i.expiry_date.isoformat() if i.expiry_date else None,
                    'stock_status': i.stock_status or 'released',
                    'uom': product.primary_uom if product else (material.primary_uom if material else 'PCS'),
                    'last_stock_check': i.last_stock_check.isoformat() if i.last_stock_check else None,
                    'updated_at': i.updated_at.isoformat() if i.updated_at else None
                }
                inventory_list.append(item_data)
            except Exception as e:
                print(f"Error processing inventory item {i.id}: {str(e)}")
                continue
        
        return jsonify({
            'inventory': inventory_list,
            'total': inventory.total,
            'pages': inventory.pages,
            'current_page': inventory.page
        }), 200
            
    except Exception as e:
        print(f"Inventory error: {str(e)}")
        return jsonify({'error': str(e)}), 500

class StockLockedError(ValueError):
    """Item/location is locked by a running stock opname."""


def add_stock_core(data, user_id):
    """Put stock into one lot (manual stock-in) WITHOUT committing: creates the lot when missing, moves quantities,
    writes the stock ledger and, for manual types, the opening-stock inflow journal. Returns (inventory, movement).
    Raises ValueError (StockLockedError when an opname lock applies). Optional data keys: unit_cost, entry_date."""
    from utils.opname_lock import check_opname_lock
    # Check opname lock
    lock = check_opname_lock(
        location_id=data.get('location_id'),
        material_id=data.get('material_id'),
        product_id=data.get('product_id')
    )
    if lock['locked']:
        raise StockLockedError(lock['message'])
    
    # Validate required fields
    if not data.get('location_id'):
        raise ValueError('Location is required')
    
    if not data.get('quantity') or float(data['quantity']) <= 0:
        raise ValueError('Quantity must be greater than 0')
    
    product_id = data.get('product_id')
    material_id = data.get('material_id')
    
    if not product_id and not material_id:
        raise ValueError('Either product_id or material_id is required')
    
    quantity = float(data['quantity'])
    location_id = data['location_id']
    
    # Get or create inventory record
    if product_id:
        inventory = Inventory.query.filter_by(
            product_id=product_id,
            location_id=location_id,
            batch_number=data.get('batch_number')
        ).first()
        
        if not inventory:
            from utils.inventory_helpers import resolve_initial_stock_status
            inventory = Inventory(
                product_id=product_id,
                location_id=location_id,
                quantity_on_hand=0,
                quantity_reserved=0,
                quantity_available=0,
                batch_number=data.get('batch_number'),
                lot_number=data.get('lot_number'),
                production_date=datetime.fromisoformat(data['production_date']).date() if data.get('production_date') else None,
                expiry_date=datetime.fromisoformat(data['expiry_date']).date() if data.get('expiry_date') else None,
                stock_status=resolve_initial_stock_status(data.get('stock_status', 'released'), product=db.session.get(Product, product_id)),
                is_active=True,
                created_by=user_id
            )
            db.session.add(inventory)
            db.session.flush()
    else:
        inventory = Inventory.query.filter_by(
            material_id=material_id,
            location_id=location_id,
            batch_number=data.get('batch_number')
        ).first()
        
        if not inventory:
            from utils.inventory_helpers import resolve_initial_stock_status
            inventory = Inventory(
                material_id=material_id,
                location_id=location_id,
                quantity_on_hand=0,
                quantity_reserved=0,
                quantity_available=0,
                batch_number=data.get('batch_number'),
                lot_number=data.get('lot_number'),
                expiry_date=datetime.fromisoformat(data['expiry_date']).date() if data.get('expiry_date') else None,
                stock_status=resolve_initial_stock_status(data.get('stock_status', 'available'), material=db.session.get(Material, material_id)),  # Material default = available
                supplier_batch=data.get('supplier_batch'),
                is_active=True,
                created_by=user_id
            )
            db.session.add(inventory)
            db.session.flush()
    
    # Update quantities. float(...) wrap required: an EXISTING Inventory
    # row's quantity_on_hand/quantity_available load back from Postgres
    # as Decimal, and Decimal += float raises TypeError - only ever hit
    # for materials/products that already had stock (a brand-new row's
    # Python-side default of 0 (int) tolerates += float fine, which is
    # why this went unnoticed). Found via real production testing
    # 2026-10-02 adding raw material stock mid-batch.
    inventory.quantity_on_hand = float(inventory.quantity_on_hand or 0) + quantity
    inventory.quantity_available = float(inventory.quantity_available or 0) + quantity
    inventory.updated_at = get_local_now()
    
    # Create movement record
    from utils.finance_helpers import (manual_stock_unit_cost, post_manual_stock_inflow_journal,
                                       MANUAL_STOCK_REF_TYPES)
    _is_manual_stock = data.get('reference_type', 'manual_input') in MANUAL_STOCK_REF_TYPES
    _manual_cost = (float(data['unit_cost']) if data.get('unit_cost') not in (None, '') else (manual_stock_unit_cost(product_id, material_id) or None)) if _is_manual_stock else None
    movement = record_inventory_transaction(
        transaction_type='stock_in',
        direction='in',
        quantity=quantity,
        product_id=product_id,
        material_id=material_id,
        to_location_id=location_id,
        reference_number=data.get('reference_number'),
        reference_type=data.get('reference_type', 'manual_input'),
        reference_id=data.get('reference_id'),
        batch_number=data.get('batch_number'),
        lot_number=data.get('lot_number'),
        notes=data.get('notes'),
        unit_cost=_manual_cost,
        created_by=user_id
    )
    if _is_manual_stock:
        post_manual_stock_inflow_journal(movement, user_id, product_id=product_id, material_id=material_id,
                                         entry_date=data.get('entry_date') if hasattr(data.get('entry_date'), 'year') else None)
    
    # Update location occupied
    location = db.session.get(WarehouseLocation, location_id)
    if location:
        location.occupied = float(location.occupied or 0) + quantity
    return inventory, movement


@warehouse_bp.route('/inventory', methods=['POST'])
@warehouse_bp.route('/inventory/add', methods=['POST'])
@jwt_required()
@require_permission('inventory.create')
def add_to_inventory():
    """Add product or material to inventory"""
    try:
        from flask_jwt_extended import get_jwt_identity
        from utils.opname_lock import check_opname_lock
        data = request.get_json()
        user_id = int(get_jwt_identity())
        inventory, movement = add_stock_core(data, user_id)

        db.session.commit()

        # fix_report_3.md (2026-10-02): requeue_insufficient_items()
        # (utils/auto_reserve.py) already retries FIFO reservation for
        # MaterialIssueItem rows stuck at reservation_status='insufficient'
        # after new stock arrives - but was only wired into the GRN receipt
        # (routes/purchasing.py) and approval-workflow paths, not this
        # manual stock-in endpoint. Found via a real production test: adding
        # raw material stock here for a shortage never unstuck the
        # already-approved MaterialIssue waiting on it. Best-effort, same
        # pattern as the other 2 call sites - never blocks the stock-in
        # itself.
        try:
            from utils.auto_reserve import requeue_insufficient_items
            requeue_insufficient_items()
        except Exception:
            pass

        return success_response('Stock added successfully', {
            'inventory_id': inventory.id,
            'movement_id': movement.id,
            'new_quantity': float(inventory.quantity_on_hand)
        }), 201

    except StockLockedError as e:
        db.session.rollback()
        return error_response(str(e)), 423
    except ValueError as e:
        db.session.rollback()
        return error_response(str(e)), 400
    except Exception as e:
        db.session.rollback()
        return error_response(str(e)), 500

def _inventory_form_dict(i):
    return {
        'id': i.id, 'product_id': i.product_id, 'material_id': i.material_id, 'location_id': i.location_id,
        'quantity': float(i.quantity_on_hand or 0), 'reserved_quantity': float(i.quantity_reserved or 0),
        'available_quantity': float(i.quantity_available or 0),
        'batch_number': i.batch_number, 'lot_number': i.lot_number, 'serial_number': i.serial_number,
        'production_date': i.production_date.isoformat() if i.production_date else None,
        'expiry_date': i.expiry_date.isoformat() if i.expiry_date else None,
        'stock_status': i.stock_status,
    }


@warehouse_bp.route('/inventory/available', methods=['GET'])
@jwt_required()
@require_permission('inventory.view')
def get_available_inventory():
    """Free (on hand - reserved) stock of one product/material at one location, summed over its lots."""
    try:
        product_id = request.args.get('product_id', type=int)
        material_id = request.args.get('material_id', type=int)
        location_id = request.args.get('location_id', type=int)
        if not (product_id or material_id) or not location_id:
            return jsonify({'error': 'product_id (atau material_id) dan location_id wajib diisi'}), 400
        q = db.session.query(func.coalesce(func.sum(Inventory.quantity_available), 0)).filter(
            Inventory.is_active == True, Inventory.location_id == location_id)
        q = q.filter(Inventory.product_id == product_id) if product_id else q.filter(Inventory.material_id == material_id)
        return jsonify({'available_quantity': float(q.scalar() or 0), 'location_id': location_id}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@warehouse_bp.route('/inventory/<int:inventory_id>', methods=['GET'])
@jwt_required()
@require_permission('inventory.view')
def get_inventory_item(inventory_id):
    inv = db.session.get(Inventory, inventory_id)
    if not inv:
        return jsonify({'error': 'Data inventaris tidak ditemukan'}), 404
    return jsonify(_inventory_form_dict(inv)), 200


@warehouse_bp.route('/inventory/<int:inventory_id>', methods=['PUT'])
@jwt_required()
@require_permission('inventory.edit')
def update_inventory_item(inventory_id):
    """Edit one stock lot. A changed quantity is booked as an adjustment in the stock ledger (never silently)."""
    try:
        from flask_jwt_extended import get_jwt_identity
        from utils.opname_lock import check_opname_lock
        inv = db.session.get(Inventory, inventory_id)
        if not inv:
            return jsonify({'error': 'Data inventaris tidak ditemukan'}), 404
        data = request.get_json() or {}
        user_id = int(get_jwt_identity())
        lock = check_opname_lock(location_id=inv.location_id, material_id=inv.material_id, product_id=inv.product_id)
        if lock['locked']:
            return error_response(lock['message']), 423

        old_qty = float(inv.quantity_on_hand or 0)
        new_qty = float(data['quantity']) if data.get('quantity') not in (None, '') else old_qty
        reserved = float(data['reserved_quantity']) if data.get('reserved_quantity') not in (None, '') else float(inv.quantity_reserved or 0)
        if new_qty < 0 or reserved < 0:
            return jsonify({'error': 'Jumlah tidak boleh negatif'}), 400
        if reserved > new_qty + 0.0001:
            return jsonify({'error': 'Jumlah reserved tidak boleh melebihi jumlah on hand'}), 400

        if data.get('location_id') and int(data['location_id']) != inv.location_id:
            if not db.session.get(WarehouseLocation, int(data['location_id'])):
                return jsonify({'error': 'Lokasi tidak ditemukan'}), 400
            inv.location_id = int(data['location_id'])
        for f in ('batch_number', 'lot_number', 'serial_number'):
            if f in data:
                setattr(inv, f, (data[f] or None))
        for f in ('production_date', 'expiry_date'):
            if f in data:
                setattr(inv, f, datetime.fromisoformat(str(data[f])[:10]).date() if data[f] else None)

        inv.quantity_on_hand = new_qty
        inv.quantity_reserved = reserved
        inv.quantity_available = new_qty - reserved
        inv.updated_at = get_local_now()

        delta = round(new_qty - old_qty, 2)
        if delta != 0:
            record_inventory_transaction(
                transaction_type='adjustment', direction='in' if delta > 0 else 'out', quantity=abs(delta),
                product_id=inv.product_id, material_id=inv.material_id,
                to_location_id=inv.location_id if delta > 0 else None, from_location_id=inv.location_id if delta < 0 else None,
                batch_number=inv.batch_number, lot_number=inv.lot_number,
                reference_type='inventory_edit', reference_id=inv.id, reference_number=f'INV-EDIT-{inv.id}',
                balance_before=old_qty, balance_after=new_qty,
                notes=data.get('notes') or 'Koreksi jumlah dari form edit inventaris', created_by=user_id)
            loc = db.session.get(WarehouseLocation, inv.location_id)
            if loc:
                loc.occupied = max(0.0, float(loc.occupied or 0) + delta)
        db.session.commit()
        return jsonify({'message': 'Inventaris diperbarui', **_inventory_form_dict(inv)}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


def _transfer_dict(t):
    return {
        'id': t.id, 'transfer_number': t.transfer_number, 'product_id': t.product_id,
        'product_code': t.product.code if t.product else None, 'product_name': t.product.name if t.product else None,
        'from_location_id': t.from_location_id, 'to_location_id': t.to_location_id,
        'from_location_code': t.from_location.location_code if t.from_location else None,
        'to_location_code': t.to_location.location_code if t.to_location else None,
        'quantity': float(t.quantity), 'uom': t.uom, 'batch_number': t.batch_number, 'lot_number': t.lot_number,
        'serial_number': t.serial_number, 'status': t.status, 'priority': t.priority, 'reason': t.reason, 'notes': t.notes,
        'requested_date': t.requested_date.isoformat() if t.requested_date else None,
        'expected_date': t.expected_date.isoformat() if t.expected_date else None,
    }


def _apply_transfer_fields(t, data):
    """Validate + copy form fields; returns an error string or None."""
    for f in ('product_id', 'from_location_id', 'to_location_id'):
        if data.get(f) in (None, ''):
            return f'{f} wajib diisi'
    if int(data['from_location_id']) == int(data['to_location_id']):
        return 'Lokasi asal dan tujuan tidak boleh sama'
    if not db.session.get(Product, int(data['product_id'])):
        return 'Produk tidak ditemukan'
    for f in ('from_location_id', 'to_location_id'):
        if not db.session.get(WarehouseLocation, int(data[f])):
            return 'Lokasi tidak ditemukan'
    qty = float(data.get('quantity') or 0)
    if qty <= 0:
        return 'Jumlah harus lebih dari 0'
    free = float(db.session.query(func.coalesce(func.sum(Inventory.quantity_available), 0)).filter(
        Inventory.is_active == True, Inventory.product_id == int(data['product_id']),
        Inventory.location_id == int(data['from_location_id'])).scalar() or 0)
    if qty > free + 0.0001:
        return f'Stok tidak cukup di lokasi asal. Tersedia: {free:g}'
    t.product_id, t.from_location_id, t.to_location_id = int(data['product_id']), int(data['from_location_id']), int(data['to_location_id'])
    t.quantity = qty
    t.uom = (data.get('uom') or 'PCS')[:20]
    for f in ('batch_number', 'lot_number', 'serial_number', 'reason', 'notes'):
        if f in data:
            setattr(t, f, data[f] or None)
    if data.get('priority') in ('low', 'normal', 'high', 'urgent'):
        t.priority = data['priority']
    t.expected_date = datetime.fromisoformat(str(data['expected_date'])[:10]) if data.get('expected_date') else None
    return None


@warehouse_bp.route('/transfers', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def list_transfers():
    from models.warehouse_adjustment import InventoryTransfer
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    q = InventoryTransfer.query
    if request.args.get('status'):
        q = q.filter(InventoryTransfer.status == request.args['status'])
    res = q.order_by(InventoryTransfer.created_at.desc()).paginate(page=page, per_page=per_page, error_out=False)
    return jsonify({'transfers': [_transfer_dict(t) for t in res.items], 'total': res.total, 'pages': res.pages, 'current_page': res.page}), 200


@warehouse_bp.route('/transfers/<int:transfer_id>', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_transfer(transfer_id):
    from models.warehouse_adjustment import InventoryTransfer
    t = db.session.get(InventoryTransfer, transfer_id)
    if not t:
        return jsonify({'error': 'Transfer tidak ditemukan'}), 404
    return jsonify(_transfer_dict(t)), 200


@warehouse_bp.route('/transfers', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create')
def create_transfer():
    """Transfer REQUEST (status pending). Stock itself moves via POST /movements (type transfer), so FIFO/batch rules stay in one place."""
    try:
        from flask_jwt_extended import get_jwt_identity
        from models.warehouse_adjustment import InventoryTransfer
        from utils.helpers import generate_number
        data = request.get_json() or {}
        t = InventoryTransfer(transfer_number=generate_number('TRF', InventoryTransfer, 'transfer_number'),
                              requested_by=int(get_jwt_identity()), status='pending', quantity=0, uom='PCS',
                              product_id=0, from_location_id=0, to_location_id=0)
        err = _apply_transfer_fields(t, data)
        if err:
            return jsonify({'error': err, 'message': err}), 400
        db.session.add(t)
        db.session.commit()
        return jsonify({'message': 'Permintaan transfer dibuat', **_transfer_dict(t)}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e), 'message': str(e)}), 500


@warehouse_bp.route('/transfers/<int:transfer_id>', methods=['PUT'])
@jwt_required()
@require_permission('warehouse.create')
def update_transfer(transfer_id):
    try:
        from models.warehouse_adjustment import InventoryTransfer
        t = db.session.get(InventoryTransfer, transfer_id)
        if not t:
            return jsonify({'error': 'Transfer tidak ditemukan'}), 404
        if t.status != 'pending':
            return jsonify({'error': 'Hanya transfer berstatus pending yang bisa diubah', 'message': 'Hanya transfer berstatus pending yang bisa diubah'}), 400
        err = _apply_transfer_fields(t, request.get_json() or {})
        if err:
            return jsonify({'error': err, 'message': err}), 400
        db.session.commit()
        return jsonify({'message': 'Transfer diperbarui', **_transfer_dict(t)}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e), 'message': str(e)}), 500


@warehouse_bp.route('/movements/export', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def export_movements():
    """Excel export of the movement ledger with the same filters as the list."""
    try:
        import io
        import openpyxl
        from flask import send_file
        from models.wms_advanced import InventoryTransaction
        search = request.args.get('search', '')
        q = InventoryTransaction.query
        if search:
            q = q.outerjoin(Product, InventoryTransaction.product_id == Product.id).outerjoin(Material, InventoryTransaction.material_id == Material.id).filter(
                db.or_(InventoryTransaction.reference_number.ilike(f'%{search}%'), InventoryTransaction.transaction_number.ilike(f'%{search}%'),
                       InventoryTransaction.notes.ilike(f'%{search}%'), Product.code.ilike(f'%{search}%'), Product.name.ilike(f'%{search}%'),
                       Material.code.ilike(f'%{search}%'), Material.name.ilike(f'%{search}%')))
        if request.args.get('movement_type'):
            q = q.filter(InventoryTransaction.transaction_type == request.args['movement_type'])
        if request.args.get('status'):
            q = q.filter(InventoryTransaction.status == request.args['status'])
        if request.args.get('date_from'):
            q = q.filter(InventoryTransaction.transaction_date >= request.args['date_from'])
        if request.args.get('date_to'):
            q = q.filter(InventoryTransaction.transaction_date <= f"{request.args['date_to']} 23:59:59")
        rows = q.order_by(InventoryTransaction.transaction_date.desc()).limit(50000).all()
        # Saldo ikut diekspor - yang dipakai orang mencocokkan dengan kartu
        # stok tulis tangan justru berkas ini, bukan layarnya.
        from utils.inventory_helpers import _nama_gudang_banyak, get_running_balances
        saldo = get_running_balances([m.id for m in rows])
        nama_gudang = _nama_gudang_banyak([lok for _, lok in saldo.values()])

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'Mutasi Stok'
        ws.append(['No. Mutasi', 'Tanggal', 'Tipe', 'Arah', 'Kode Barang', 'Nama Barang', 'Jumlah',
                   'Saldo', 'Gudang Saldo', 'Lokasi Asal', 'Lokasi Tujuan',
                   'Batch', 'Tipe Referensi', 'No. Referensi', 'Status', 'Catatan'])
        for m in rows:
            item = m.product or m.material
            nilai, lok = saldo.get(m.id, (None, None))
            # Bertanda, sama seperti di layar: keluar negatif.
            jumlah = float(m.quantity or 0)
            ws.append([m.transaction_number, m.transaction_date.strftime('%Y-%m-%d %H:%M') if m.transaction_date else '', m.transaction_type,
                       m.direction, item.code if item else '', item.name if item else '',
                       -jumlah if m.direction == 'out' else jumlah,
                       nilai, nama_gudang.get(lok) or '',
                       m.from_location.location_code if m.from_location else '', m.to_location.location_code if m.to_location else '',
                       m.batch_number or '', m.reference_type or '', m.reference_number or '', m.status or '', m.notes or ''])
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(40, max(10, max(len(str(c.value or '')) for c in col[:200]) + 2))
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name='inventory_movements.xlsx',
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@warehouse_bp.route('/movements', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_movements():
    """Get inventory movements with pagination and filters.

    Reads from the unified InventoryTransaction ledger (2026-09-21 migration)
    rather than the retired InventoryMovement table, but keeps this
    endpoint's response shape exactly as before so MovementList.tsx and any
    other existing caller keep working unmodified."""
    try:
        from models.wms_advanced import InventoryTransaction

        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 20, type=int)
        search = request.args.get('search', '')
        movement_type = request.args.get('movement_type', '')
        date_from = request.args.get('date_from', '')
        date_to = request.args.get('date_to', '')

        query = InventoryTransaction.query

        if search:
            query = query.outerjoin(Product, InventoryTransaction.product_id == Product.id)\
                         .outerjoin(Material, InventoryTransaction.material_id == Material.id)\
                         .filter(
                db.or_(
                    InventoryTransaction.reference_number.ilike(f'%{search}%'),
                    InventoryTransaction.transaction_number.ilike(f'%{search}%'),
                    InventoryTransaction.notes.ilike(f'%{search}%'),
                    Product.code.ilike(f'%{search}%'),
                    Product.name.ilike(f'%{search}%'),
                    Material.code.ilike(f'%{search}%'),
                    Material.name.ilike(f'%{search}%')
                )
            )

        if movement_type:
            query = query.filter(InventoryTransaction.transaction_type == movement_type)

        if date_from:
            query = query.filter(InventoryTransaction.transaction_date >= date_from)

        if date_to:
            query = query.filter(InventoryTransaction.transaction_date <= f'{date_to} 23:59:59')

        sort_cols = {
            'movement_number': InventoryTransaction.transaction_number,
            'movement_type': InventoryTransaction.transaction_type,
            'quantity': InventoryTransaction.quantity,
            'movement_date': InventoryTransaction.transaction_date,
            'status': InventoryTransaction.status,
        }
        sort_key, _, sort_dir = (request.args.get('sort', '') or '').partition(':')
        sort_col = sort_cols.get(sort_key)
        if sort_col is not None:
            query = query.order_by(sort_col.desc() if sort_dir == 'desc' else sort_col.asc(), InventoryTransaction.id.desc())
        else:
            query = query.order_by(InventoryTransaction.created_at.desc())
        movements = query.paginate(page=page, per_page=min(per_page, 1000), error_out=False)

        # Saldo per gudang, disusun ulang saat dibaca - angka yang SAMA dengan
        # layar WMS. Tanpa kolom ini daftarnya cuma berisi selisih, dan satu
        # penyesuaian +239.970 terbaca seperti jumlah stoknya sendiri
        # (pemilik 2026-12-11: "ini kok kurang 30?").
        from utils.inventory_helpers import _nama_gudang_banyak, get_running_balances
        saldo = get_running_balances([m.id for m in movements.items])
        nama_gudang = _nama_gudang_banyak([lok for _, lok in saldo.values()])

        result = []
        for m in movements.items:
            product_code = ''
            product_name = ''
            if m.product:
                product_code = m.product.code or ''
                product_name = m.product.name or ''
            elif m.material:
                product_code = m.material.code or ''
                product_name = m.material.name or ''

            location = m.to_location or m.from_location
            location_code = location.location_code if location else ''
            location_name = location.zone.name if location and location.zone else ''
            created_by_name = m.created_by_user.full_name or m.created_by_user.username or '' if m.created_by_user else ''

            result.append({
                'id': m.id,
                'movement_number': m.transaction_number,
                'movement_type': m.transaction_type,
                'product_code': product_code,
                'product_name': product_name,
                'material_id': m.material_id,
                'product_id': m.product_id,
                'quantity': float(m.quantity),
                # Arahnya ikut dikirim: tanpa ini masuk dan keluar tampil
                # sebagai angka positif yang sama persis, dan baris penyesuaian
                # tidak bisa dibedakan dari saldo awal.
                'direction': m.direction,
                'unit_cost': float(m.unit_cost) if m.unit_cost else 0,
                'total_value': float(m.quantity) * float(m.unit_cost or 0),
                'location_code': location_code,
                'location_id': location.id if location else None,
                'location_name': location_name,
                'reference_type': m.reference_type or '',
                'reference_number': m.reference_number or '',
                'movement_date': m.transaction_date.date().isoformat() if m.transaction_date else '',
                'created_by': created_by_name,
                'notes': m.notes or '',
                'status': m.status or 'completed',
                'created_at': str(m.created_at) if m.created_at else '',
                'running_balance': saldo.get(m.id, (None, None))[0],
                'running_balance_location': nama_gudang.get(saldo.get(m.id, (None, None))[1]),
            })

        return jsonify({
            'movements': result,
            'total': movements.total,
            'pages': movements.pages,
            'current_page': movements.page
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@warehouse_bp.route('/movements/<int:movement_id>', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_movement_detail(movement_id):
    """Get single inventory movement detail.

    Reads from InventoryTransaction (2026-09-21 migration). NOTE: ids from
    the old, now-retired InventoryMovement table are a different id space -
    a pre-migration bookmark/link to /movements/<old_id> will 404 or hit an
    unrelated row here. Only transactions created after the migration are
    reachable by id through this endpoint; historical movements remain
    queryable directly against the (now-frozen) inventory_movements table."""
    try:
        from models.wms_advanced import InventoryTransaction

        m = db.session.get(InventoryTransaction, movement_id) or abort(404)

        product_code = ''
        product_name = ''
        product_uom = ''
        if m.product:
            product_code = m.product.code or ''
            product_name = m.product.name or ''
            product_uom = m.product.primary_uom or 'pcs'
        elif m.material:
            product_code = m.material.code or ''
            product_name = m.material.name or ''
            product_uom = m.material.primary_uom or 'pcs'

        def _loc_dict(loc):
            if not loc:
                return None
            return {
                'id': loc.id,
                'location_code': loc.location_code,
                'zone_name': loc.zone.name if loc.zone else ''
            }

        from_location = _loc_dict(m.from_location)
        to_location = _loc_dict(m.to_location)
        location = to_location or from_location

        created_by_name = ''
        if m.created_by_user:
            created_by_name = m.created_by_user.full_name or m.created_by_user.username or ''

        return jsonify({
            'id': m.id,
            'movement_number': m.transaction_number,
            'movement_type': m.transaction_type,
            'product_id': m.product_id,
            'material_id': m.material_id,
            'product_code': product_code,
            'product_name': product_name,
            'product_uom': product_uom,
            'quantity': float(m.quantity),
            'unit_cost': float(m.unit_cost) if m.unit_cost else 0,
            'total_cost': float(m.total_cost) if m.total_cost else float(m.quantity) * float(m.unit_cost or 0),
            'location_id': (m.to_location_id or m.from_location_id),
            'location': location,
            'from_location': from_location,
            'to_location': to_location,
            'reference_type': m.reference_type or '',
            'reference_number': m.reference_number or '',
            'reference_id': m.reference_id,
            'batch_number': m.batch_number or '',
            'lot_number': m.lot_number or '',
            'serial_number': '',
            'expiry_date': None,
            'movement_date': m.transaction_date.date().isoformat() if m.transaction_date else '',
            'notes': m.notes or '',
            'status': m.status or 'completed',
            'created_by': created_by_name,
            'created_at': str(m.created_at) if m.created_at else ''
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@warehouse_bp.route('/movements', methods=['POST'])
@jwt_required()
@require_permission('warehouse.create')
def create_movement():
    """Create inventory movement (stock_in, stock_out, transfer, adjust)"""
    try:
        from flask_jwt_extended import get_jwt_identity
        from utils.opname_lock import check_opname_lock
        data = request.get_json()
        user_id = int(get_jwt_identity())
        
        movement_type = data.get('movement_type')
        if movement_type not in ['stock_in', 'stock_out', 'transfer', 'adjust']:
            return error_response('Invalid movement type'), 400
        
        # Check opname lock — block all transactions if zone/location is under opname
        lock_location = data.get('location_id') or data.get('to_location_id') or data.get('from_location_id')
        lock = check_opname_lock(
            location_id=lock_location,
            material_id=data.get('material_id'),
            product_id=data.get('product_id')
        )
        if lock['locked']:
            return error_response(lock['message']), 423
        
        product_id = data.get('product_id')
        material_id = data.get('material_id')
        quantity = float(data.get('quantity', 0))
        
        if quantity <= 0:
            return error_response('Quantity must be greater than 0'), 400
        
        unit_cost = float(data.get('unit_cost', 0)) if data.get('unit_cost') else None
        
        # Determine direction + location(s) for the new ledger record based on movement_type
        if movement_type == 'stock_in':
            txn_direction = 'in'
            txn_to_location_id = data.get('to_location_id') or data.get('location_id')
            txn_from_location_id = None
        elif movement_type == 'stock_out':
            txn_direction = 'out'
            txn_to_location_id = None
            txn_from_location_id = data.get('from_location_id') or data.get('location_id')
        elif movement_type == 'transfer':
            txn_direction = 'out'
            txn_from_location_id = data.get('from_location_id')
            txn_to_location_id = data.get('to_location_id')
        else:  # adjust
            adjustment_type = data.get('adjustment_type', 'increase')
            txn_direction = 'in' if adjustment_type == 'increase' else 'out'
            adj_location_id = data.get('location_id')
            txn_to_location_id = adj_location_id if txn_direction == 'in' else None
            txn_from_location_id = adj_location_id if txn_direction == 'out' else None

        # Tanggal kejadian boleh diisi (kartu stok manual yang dimasukkan belakangan).
        tanggal = data.get('transaction_date')
        if tanggal:
            try:
                tanggal = datetime.fromisoformat(str(tanggal).replace('Z', '+00:00'))
            except ValueError:
                return error_response('transaction_date harus format tanggal (YYYY-MM-DD)'), 400

        # Create movement record
        #
        # Pemindahan ditulis sebagai DUA baris (keluar dari asal, masuk ke
        # tujuan), sama seperti alur Pemindahan Barang. Satu baris bertanda
        # 'out' untuk barang yang cuma pindah gudang membuat saldo berjalan di
        # laporan mutasi menyusut seolah barangnya hilang - Bu Lisa melihat
        # rayon 2.168,7 padahal stoknya 2.368,7 (2026-11-30). Baris keduanya
        # ditulis sesudah stoknya dipindah, di bawah.
        movement = record_inventory_transaction(
            transaction_date=tanggal or None,
            transaction_type='transfer_out' if movement_type == 'transfer' else ('adjustment' if movement_type == 'adjust' else movement_type),
            direction=txn_direction,
            quantity=quantity,
            product_id=product_id,
            material_id=material_id,
            from_location_id=txn_from_location_id,
            to_location_id=txn_to_location_id,
            reference_number=data.get('reference_number'),
            reference_type=data.get('reference_type'),
            reference_id=data.get('reference_id'),
            batch_number=data.get('batch_number'),
            lot_number=data.get('lot_number'),
            unit_cost=unit_cost,
            total_cost=round(quantity * unit_cost, 2) if unit_cost else None,
            notes=data.get('notes'),
            created_by=user_id
        )
        
        # Update inventory based on movement type
        if movement_type == 'stock_in':
            location_id = data.get('to_location_id') or data.get('location_id')
            batch_number = data.get('batch_number')
            lot_number = data.get('lot_number')
            
            if location_id:
                # For stock_in with batch_number, always create a NEW inventory record
                # per batch to support FIFO tracking
                if batch_number:
                    # Check if same batch already exists at this location
                    inventory = Inventory.query.filter_by(
                        product_id=product_id,
                        material_id=material_id,
                        location_id=location_id,
                        batch_number=batch_number
                    ).first()
                else:
                    inventory = Inventory.query.filter_by(
                        product_id=product_id,
                        material_id=material_id,
                        location_id=location_id
                    ).first()
                
                if inventory:
                    inventory.quantity_on_hand += quantity
                    inventory.quantity_available += quantity
                else:
                    inventory = Inventory(
                        product_id=product_id,
                        material_id=material_id,
                        location_id=location_id,
                        quantity_on_hand=quantity,
                        quantity_available=quantity,
                        batch_number=batch_number,
                        lot_number=lot_number,
                        is_active=True,
                        created_by=user_id
                    )
                    db.session.add(inventory)
                    db.session.flush()
                
                # NOTE: InventoryTransaction has no inventory_id field (product/material +
                # batch/location already identify the row); nothing to link here anymore.

        elif movement_type == 'stock_out':
            from utils.fifo_helper import fifo_deduct_stock
            
            result = fifo_deduct_stock(
                material_id=material_id,
                product_id=product_id,
                quantity_needed=quantity,
                reference_number=data.get('reference_number'),
                reference_type=data.get('reference_type'),
                reference_id=data.get('reference_id'),
                notes=data.get('notes'),
                user_id=user_id
            )
            
            if not result['success']:
                return error_response(result['error']), 400
            
            # Update the movement record with FIFO cost info
            if result['movements']:
                movement.batch_number = result['movements'][0]['batch_number']
                movement.unit_cost = result['weighted_avg_cost']
                movement.total_cost = result['total_cost']
        
        elif movement_type == 'transfer':
            from_location_id = data.get('from_location_id')
            to_location_id = data.get('to_location_id')
            
            if not from_location_id or not to_location_id:
                return error_response('Both from_location_id and to_location_id are required for transfer'), 400
            
            # Decrease from source
            # batch_number filter hanya diterapkan kalau request benar-benar
            # menyebutkan batch tertentu - sama seperti fix execute_transfer di
            # wms_advanced.py (2026-09-28): tanpa ini, lokasi yang punya >1 batch
            # material/produk yang sama bisa salah ambil batch (rusak FIFO/traceability).
            requested_batch = data.get('batch_number')
            from_query = Inventory.query.filter_by(
                product_id=product_id,
                material_id=material_id,
                location_id=from_location_id
            )
            if requested_batch:
                from_query = from_query.filter(Inventory.batch_number == requested_batch)
            from_inventory = from_query.with_for_update().first()

            if not from_inventory or float(from_inventory.quantity_available or 0) < quantity:
                return error_response('Insufficient stock at source location'), 400

            # Kolomnya Numeric (Decimal); `quantity` datang sebagai float.
            # Mengurangkan float langsung ke Decimal melempar TypeError dan
            # seluruh pemindahan gagal - ketahuan waktu menulis tes 2026-11-30.
            from_inventory.quantity_on_hand = float(from_inventory.quantity_on_hand or 0) - quantity
            from_inventory.quantity_available = float(from_inventory.quantity_available or 0) - quantity

            # Update source location occupied
            from_location = db.session.get(WarehouseLocation, from_location_id)
            if from_location:
                from_location.occupied = float(from_location.occupied or 0) - quantity

            # Increase at destination - carry forward the actual source batch
            effective_batch = requested_batch or from_inventory.batch_number
            to_inventory = Inventory.query.filter_by(
                product_id=product_id,
                material_id=material_id,
                location_id=to_location_id,
                batch_number=effective_batch
            ).with_for_update().first()

            if to_inventory:
                to_inventory.quantity_on_hand = float(to_inventory.quantity_on_hand or 0) + quantity
                to_inventory.quantity_available = float(to_inventory.quantity_available or 0) + quantity
            else:
                to_inventory = Inventory(
                    product_id=product_id,
                    material_id=material_id,
                    location_id=to_location_id,
                    quantity_on_hand=quantity,
                    quantity_available=quantity,
                    batch_number=effective_batch,
                    lot_number=from_inventory.lot_number,
                    production_date=from_inventory.production_date,
                    expiry_date=from_inventory.expiry_date,
                    stock_status=from_inventory.stock_status,
                    is_active=True,
                    created_by=user_id
                )
                db.session.add(to_inventory)
            
            # Update destination location occupied
            to_location = db.session.get(WarehouseLocation, to_location_id)
            if to_location:
                to_location.occupied = float(to_location.occupied or 0) + quantity

            # Kaki kedua: barang masuk di gudang tujuan. Dengan dua kaki, saldo
            # berjalan pemindahan berjumlah nol - barangnya memang tidak ke mana-mana.
            record_inventory_transaction(
                transaction_date=tanggal or None,
                transaction_type='transfer_in', direction='in', quantity=quantity,
                product_id=product_id, material_id=material_id,
                from_location_id=from_location_id, to_location_id=to_location_id,
                reference_number=data.get('reference_number'), reference_type=data.get('reference_type'),
                reference_id=data.get('reference_id'), batch_number=effective_batch,
                lot_number=data.get('lot_number'), unit_cost=unit_cost,
                total_cost=round(quantity * unit_cost, 2) if unit_cost else None,
                notes=data.get('notes'), created_by=user_id,
            )
        
        elif movement_type == 'adjust':
            location_id = data.get('location_id')
            adjustment_type = data.get('adjustment_type', 'increase')  # increase or decrease
            
            inventory = Inventory.query.filter_by(
                product_id=product_id,
                material_id=material_id,
                location_id=location_id
            ).first()
            
            if inventory:
                if adjustment_type == 'increase':
                    inventory.quantity_on_hand += quantity
                    inventory.quantity_available += quantity
                    # Update location occupied
                    location = db.session.get(WarehouseLocation, location_id)
                    if location:
                        location.occupied = float(location.occupied or 0) + quantity
                else:
                    # Validate sufficient stock before decrease
                    if inventory.quantity_available < quantity:
                        return error_response('Insufficient stock for adjustment'), 400
                    inventory.quantity_on_hand -= quantity
                    inventory.quantity_available -= quantity
                    # Update location occupied
                    location = db.session.get(WarehouseLocation, location_id)
                    if location:
                        location.occupied = float(location.occupied or 0) - quantity
        
        db.session.commit()
        
        return success_response('Movement recorded', {'movement_id': movement.id}), 201
    except Exception as e:
        db.session.rollback()
        return error_response(str(e)), 500

@warehouse_bp.route('/stock-summary', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_stock_summary():
    """Get stock summary by product"""
    try:
        # Simplified query using correct field names
        query = db.session.query(
            Product.id,
            Product.code,
            Product.name,
            func.sum(Inventory.quantity_on_hand).label('total_quantity'),
            func.sum(Inventory.quantity_available).label('available_quantity'),
            func.sum(Inventory.quantity_reserved).label('reserved_quantity')
        ).join(Inventory, Product.id == Inventory.product_id).group_by(Product.id, Product.code, Product.name)
        
        results = query.all()
        
        return jsonify({
            'stock_summary': [{
                'product_id': r.id,
                'product_code': r.code,
                'product_name': r.name,
                'total_quantity': float(r.total_quantity or 0),
                'available_quantity': float(r.available_quantity or 0),
                'reserved_quantity': float(r.reserved_quantity or 0)
            } for r in results]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e), 'details': 'Stock summary query failed'}), 500

# Enhanced Dashboard Endpoints
@warehouse_bp.route('/dashboard', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_warehouse_dashboard():
    try:
        from datetime import datetime, timedelta
        from sqlalchemy import func, and_
        
        # Calculate date range for trends
        end_date = get_local_now()
        start_date = end_date - timedelta(days=30)
        
        # Summary metrics
        total_locations = WarehouseLocation.query.filter_by(is_active=True).count()
        total_zones = WarehouseZone.query.filter_by(is_active=True).count()
        
        # Inventory summary - Products
        product_inventory = db.session.query(
            func.count(Inventory.id).label('total_items'),
            func.sum(Inventory.quantity_on_hand).label('total_quantity')
        ).filter(
            Inventory.product_id.isnot(None),
            Inventory.is_active == True
        ).first()
        
        # Inventory summary - Materials
        material_inventory = db.session.query(
            func.count(Inventory.id).label('total_items'),
            func.sum(Inventory.quantity_on_hand).label('total_quantity')
        ).filter(
            Inventory.material_id.isnot(None),
            Inventory.is_active == True
        ).first()
        
        # Combined inventory summary
        total_inventory_items = (product_inventory.total_items or 0) + (material_inventory.total_items or 0)
        total_inventory_quantity = (product_inventory.total_quantity or 0) + (material_inventory.total_quantity or 0)

        # Inventory valuation - the response never included this key at all,
        # so the dashboard's "Total Value" card always showed $0 via the
        # frontend's `summary.total_value || 0` fallback, regardless of how
        # much real inventory existed. Product.cost / Material.cost_per_unit
        # are the real per-unit cost fields.
        product_value = db.session.query(
            func.coalesce(func.sum(Inventory.quantity_on_hand * Product.cost), 0)
        ).join(Product, Inventory.product_id == Product.id).filter(
            Inventory.is_active == True
        ).scalar()
        material_value = db.session.query(
            func.coalesce(func.sum(Inventory.quantity_on_hand * Material.cost_per_unit), 0)
        ).join(Material, Inventory.material_id == Material.id).filter(
            Inventory.is_active == True
        ).scalar()
        total_inventory_value = float(product_value or 0) + float(material_value or 0)
        
        # Mutasi dibaca dari inventory_transactions - tabel inventory_movements
        # tidak pernah terisi (0 baris di produksi), jadi ringkasan lama selalu
        # nol dan dashboard terlihat seperti gudang yang tidak pernah bergerak.
        from models.wms_advanced import InventoryTransaction
        from sqlalchemy import case
        tujuh_hari = end_date - timedelta(days=7)
        baris_mutasi = db.session.query(
            InventoryTransaction.transaction_type,
            InventoryTransaction.direction,
            func.count(InventoryTransaction.id),
            func.coalesce(func.sum(InventoryTransaction.quantity), 0),
        ).filter(InventoryTransaction.transaction_date >= tujuh_hari).group_by(
            InventoryTransaction.transaction_type, InventoryTransaction.direction
        ).all()

        mutasi_7hari = {'receipts': 0, 'issues': 0, 'transfers': 0, 'adjustments': 0}
        total_in = total_out = 0.0
        total_movements = 0
        for jenis, arah, jumlah, qty in baris_mutasi:
            total_movements += int(jumlah or 0)
            if arah == 'in':
                total_in += float(qty or 0)
            else:
                total_out += float(qty or 0)
            j = (jenis or '').lower()
            if 'receipt' in j or j in ('stock_in', 'transfer_in', 'production_output'):
                mutasi_7hari['receipts'] += int(jumlah or 0)
            elif 'issue' in j or j in ('stock_out', 'production_consumption', 'shipping'):
                mutasi_7hari['issues'] += int(jumlah or 0)
            elif 'transfer' in j:
                mutasi_7hari['transfers'] += int(jumlah or 0)
            else:
                mutasi_7hari['adjustments'] += int(jumlah or 0)

        class MovementSummary:
            pass
        movement_summary = MovementSummary()
        movement_summary.total_movements = total_movements
        movement_summary.total_in = total_in
        movement_summary.total_out = total_out

        # Isi lokasi dibanding kapasitasnya - hanya lokasi yang memang
        # dibatasi kapasitasnya yang ikut dihitung (kapasitas 0 = tanpa batas).
        kapasitas_total = db.session.query(
            func.coalesce(func.sum(WarehouseLocation.capacity), 0)
        ).filter(WarehouseLocation.is_active == True, WarehouseLocation.capacity > 0).scalar()  # noqa: E712
        terpakai_total = db.session.query(
            func.coalesce(func.sum(Inventory.quantity_on_hand), 0)
        ).join(WarehouseLocation, Inventory.location_id == WarehouseLocation.id).filter(
            Inventory.is_active == True, WarehouseLocation.capacity > 0  # noqa: E712
        ).scalar()
        # None, bukan 0: kalau tidak ada satu pun lokasi yang dibatasi
        # kapasitasnya, "0%" itu bohong - yang benar "belum diukur".
        utilisasi_lokasi = (round(float(terpakai_total or 0) / float(kapasitas_total) * 100, 1)
                            if float(kapasitas_total or 0) > 0 else None)

        # Batch yang kedaluwarsa dalam 30 hari ke depan dan masih ada isinya.
        hampir_kedaluwarsa = db.session.query(func.count(Inventory.id)).filter(
            Inventory.is_active == True,  # noqa: E712
            Inventory.quantity_on_hand > 0,
            Inventory.expiry_date.isnot(None),
            Inventory.expiry_date <= (end_date.date() + timedelta(days=30)),
        ).scalar() or 0

        # Peringatan gudang (tabel yang sama dengan halaman Peringatan).
        try:
            from models.warehouse_enhanced import WarehouseAlert
            peringatan_aktif = WarehouseAlert.query.filter_by(status='active').count()
            peringatan_kritis = WarehouseAlert.query.filter_by(status='active', severity='critical').count()
        except Exception:
            peringatan_aktif = peringatan_kritis = 0
        
        # Stok di bawah minimum. Material ikut dihitung - sebelumnya hanya
        # produk jadi, padahal yang paling sering kehabisan justru bahan baku.
        try:
            low_stock_items = db.session.query(
                Product.id, Product.code, Product.name,
                Inventory.quantity_on_hand, Product.min_stock_level
            ).join(Inventory).filter(
                and_(Inventory.quantity_on_hand <= Product.min_stock_level,
                     Product.min_stock_level > 0)
            ).all()
            low_stock_materials = db.session.query(
                Material.id, Material.code, Material.name,
                Inventory.quantity_on_hand, Material.min_stock_level
            ).join(Inventory, Inventory.material_id == Material.id).filter(
                and_(Inventory.quantity_on_hand <= Material.min_stock_level,
                     Material.min_stock_level > 0)
            ).all()
            low_stock_items = list(low_stock_items) + list(low_stock_materials)
        except Exception:
            low_stock_items = []
        
        # Analisis ABC: jumlah barang per kelas sekaligus nilainya, supaya
        # terlihat bahwa kelas A sedikit barang tapi besar nilainya.
        abc_nilai = {'A': {'count': 0, 'value': 0.0}, 'B': {'count': 0, 'value': 0.0}, 'C': {'count': 0, 'value': 0.0}}
        try:
            for kelas, jumlah, nilai in db.session.query(
                Product.abc_category,
                func.count(func.distinct(Product.id)),
                func.coalesce(func.sum(Inventory.quantity_on_hand * Product.cost), 0),
            ).join(Inventory, Inventory.product_id == Product.id).filter(
                Product.abc_category.isnot(None), Inventory.is_active == True  # noqa: E712
            ).group_by(Product.abc_category).all():
                if kelas in abc_nilai:
                    abc_nilai[kelas] = {'count': int(jumlah or 0), 'value': float(nilai or 0)}
        except Exception:
            pass

        class ABCAnalysis:
            pass
        abc_analysis = ABCAnalysis()
        abc_analysis.category_a = abc_nilai['A']['count']
        abc_analysis.category_b = abc_nilai['B']['count']
        abc_analysis.category_c = abc_nilai['C']['count']
        
        # Mutasi terbaru - juga dari inventory_transactions, dan materialnya
        # ikut (yang paling banyak bergerak di pabrik ini justru bahan baku).
        mutasi_terbaru = []
        try:
            nama_lokasi = {l.id: l.location_code for l in WarehouseLocation.query.all()}
            for t in InventoryTransaction.query.order_by(
                InventoryTransaction.transaction_date.desc(), InventoryTransaction.id.desc()
            ).limit(10).all():
                obj = (db.session.get(Material, t.material_id) if t.material_id
                       else (db.session.get(Product, t.product_id) if t.product_id else None))
                mutasi_terbaru.append({
                    'id': t.id,
                    'type': t.transaction_type,
                    'movement_type': t.transaction_type,
                    'direction': t.direction,
                    'quantity': float(t.quantity or 0),
                    'date': t.transaction_date.isoformat() if t.transaction_date else None,
                    'movement_date': t.transaction_date.isoformat() if t.transaction_date else None,
                    'product': getattr(obj, 'name', '') or '',
                    'product_name': getattr(obj, 'name', '') or '',
                    'product_code': getattr(obj, 'code', '') or '',
                    'location': nama_lokasi.get(t.to_location_id) or nama_lokasi.get(t.from_location_id) or '-',
                    'location_code': nama_lokasi.get(t.to_location_id) or nama_lokasi.get(t.from_location_id) or '-',
                    'batch_number': t.batch_number,
                })
        except Exception:
            mutasi_terbaru = []

        # Barang bernilai tertinggi: nilai stok yang sedang dipegang
        # (jumlah x harga master), bukan banyaknya mutasi - yang ditanyakan
        # orang gudang adalah "nilai apa yang menumpuk di sini".
        barang_teratas = []
        try:
            q_produk = db.session.query(
                Product.id, Product.code, Product.name,
                func.sum(Inventory.quantity_on_hand).label('qty'),
                func.coalesce(func.sum(Inventory.quantity_on_hand * Product.cost), 0).label('nilai'),
            ).join(Inventory, Inventory.product_id == Product.id).filter(
                Inventory.is_active == True  # noqa: E712
            ).group_by(Product.id, Product.code, Product.name)
            q_material = db.session.query(
                Material.id, Material.code, Material.name,
                func.sum(Inventory.quantity_on_hand).label('qty'),
                func.coalesce(func.sum(Inventory.quantity_on_hand * Material.cost_per_unit), 0).label('nilai'),
            ).join(Inventory, Inventory.material_id == Material.id).filter(
                Inventory.is_active == True  # noqa: E712
            ).group_by(Material.id, Material.code, Material.name)
            gabungan = list(q_produk.all()) + list(q_material.all())
            # Kalau harga di master masih kosong, semua nilainya nol dan
            # urutan "paling bernilai" jadi acak - jatuh ke jumlah stok.
            ada_nilai = any(float(r.nilai or 0) > 0 for r in gabungan)
            gabungan.sort(key=lambda r: float(r.nilai or 0) if ada_nilai else float(r.qty or 0), reverse=True)
            barang_teratas = [{
                'id': r.id, 'code': r.code, 'name': r.name,
                'quantity': float(r.qty or 0),
                'value': float(r.nilai or 0),
                'total_movement': float(r.qty or 0),
            } for r in gabungan[:10]]
        except Exception:
            barang_teratas = []
        
        return jsonify({
            'summary': {
                'total_locations': total_locations,
                'total_zones': total_zones,
                'total_items': int(total_inventory_items),
                'total_products': int(product_inventory.total_items or 0),
                'total_materials': int(material_inventory.total_items or 0),
                'total_quantity': float(total_inventory_quantity),
                'total_value': total_inventory_value,
                'low_stock_count': len(low_stock_items),
                # Dibaca halaman Dashboard Gudang:
                'low_stock_items': len(low_stock_items),
                'expiring_soon': int(hampir_kedaluwarsa),
                'location_utilization': utilisasi_lokasi,
                'active_alerts': int(peringatan_aktif),
                'critical_alerts': int(peringatan_kritis),
            },
            'movements': {
                'total_movements': int(movement_summary.total_movements or 0),
                'total_in': float(movement_summary.total_in or 0),
                'total_out': float(movement_summary.total_out or 0),
                'net_movement': float((movement_summary.total_in or 0) - (movement_summary.total_out or 0)),
                **mutasi_7hari,
            },
            'abc_analysis': {
                'category_a': int(abc_analysis.category_a or 0),
                'category_b': int(abc_analysis.category_b or 0),
                'category_c': int(abc_analysis.category_c or 0),
                'A': abc_nilai['A'], 'B': abc_nilai['B'], 'C': abc_nilai['C'],
            },
            'low_stock_items': [{
                'id': item.id,
                'code': item.code,
                'name': item.name,
                'current_quantity': float(item.quantity_on_hand),
                'minimum_stock': float(item.min_stock_level)
            } for item in low_stock_items],
            'recent_movements': mutasi_terbaru,
            'top_products': barang_teratas
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@warehouse_bp.route('/alerts', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_warehouse_alerts():
    """Get warehouse alerts: low stock & out of stock for both Products AND Materials"""
    try:
        item_type = request.args.get('item_type')  # 'product', 'material', or None for all
        
        alerts = []
        
        # ── Product alerts ──
        if item_type in (None, 'product'):
            try:
                product_low = db.session.query(
                    Product.id, Product.code, Product.name, Product.primary_uom,
                    func.sum(Inventory.quantity_on_hand).label('total_on_hand'),
                    Product.min_stock_level
                ).join(Inventory, Inventory.product_id == Product.id).filter(
                    Inventory.is_active == True,
                    Product.min_stock_level > 0
                ).group_by(Product.id).having(
                    func.sum(Inventory.quantity_on_hand) <= Product.min_stock_level
                ).all()
                
                for item in product_low:
                    qty = float(item.total_on_hand or 0)
                    min_lvl = float(item.min_stock_level or 0)
                    is_out = qty <= 0
                    alerts.append({
                        'id': f"{'out' if is_out else 'low'}_product_{item.id}",
                        'type': 'out_of_stock' if is_out else 'low_stock',
                        'severity': 'high' if is_out else 'medium',
                        'item_type': 'product',
                        'item_id': item.id,
                        'item_code': item.code,
                        'item_name': item.name,
                        'uom': item.primary_uom,
                        'current_stock': qty,
                        'min_stock_level': min_lvl,
                        'shortage': round(min_lvl - qty, 2),
                        'title': f"{'Habis' if is_out else 'Stok Rendah'}: {item.code}",
                        'message': f"{item.name} {'habis' if is_out else 'di bawah minimum'} "
                                   f"(Stok: {qty} {item.primary_uom}, Min: {min_lvl} {item.primary_uom})"
                    })
            except Exception:
                pass
        
        # ── Material alerts ──
        if item_type in (None, 'material'):
            try:
                material_low = db.session.query(
                    Material.id, Material.code, Material.name, Material.primary_uom,
                    Material.material_type, Material.category,
                    func.sum(Inventory.quantity_on_hand).label('total_on_hand'),
                    Material.min_stock_level
                ).join(Inventory, Inventory.material_id == Material.id).filter(
                    Inventory.is_active == True,
                    Material.min_stock_level > 0
                ).group_by(Material.id).having(
                    func.sum(Inventory.quantity_on_hand) <= Material.min_stock_level
                ).all()
                
                for item in material_low:
                    qty = float(item.total_on_hand or 0)
                    min_lvl = float(item.min_stock_level or 0)
                    is_out = qty <= 0
                    alerts.append({
                        'id': f"{'out' if is_out else 'low'}_material_{item.id}",
                        'type': 'out_of_stock' if is_out else 'low_stock',
                        'severity': 'high' if is_out else 'medium',
                        'item_type': 'material',
                        'item_id': item.id,
                        'item_code': item.code,
                        'item_name': item.name,
                        'material_type': item.material_type,
                        'category': item.category,
                        'uom': item.primary_uom,
                        'current_stock': qty,
                        'min_stock_level': min_lvl,
                        'shortage': round(min_lvl - qty, 2),
                        'title': f"{'Habis' if is_out else 'Stok Rendah'}: {item.code}",
                        'message': f"{item.name} {'habis' if is_out else 'di bawah minimum'} "
                                   f"(Stok: {qty} {item.primary_uom}, Min: {min_lvl} {item.primary_uom})"
                    })
            except Exception:
                pass
        
        # Sort: out_of_stock first, then low_stock
        alerts.sort(key=lambda x: (0 if x['type'] == 'out_of_stock' else 1, x.get('item_code', '')))
        
        return jsonify({
            'alerts': alerts,
            'total': len(alerts),
            'summary': {
                'out_of_stock': len([a for a in alerts if a['type'] == 'out_of_stock']),
                'low_stock': len([a for a in alerts if a['type'] == 'low_stock'])
            }
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@warehouse_bp.route('/analytics/turnover', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_inventory_turnover():
    try:
        from datetime import datetime, timedelta
        
        period = int(request.args.get('period', 90))  # days
        end_date = get_local_now()
        start_date = end_date - timedelta(days=period)
        
        # Calculate inventory turnover
        turnover_data = db.session.query(
            Product.id,
            Product.code,
            Product.name,
            func.avg(Inventory.quantity_on_hand).label('avg_inventory'),
            func.sum(func.case([(InventoryMovement.movement_type == 'stock_out', InventoryMovement.quantity)], else_=0)).label('total_sold'),
            Product.unit_cost
        ).join(Inventory).join(InventoryMovement).filter(
            InventoryMovement.movement_date >= start_date
        ).group_by(Product.id, Product.code, Product.name, Product.unit_cost).all()
        
        turnover_analysis = []
        for item in turnover_data:
            avg_inventory = float(item.avg_inventory or 0)
            total_sold = float(item.total_sold or 0)
            
            if avg_inventory > 0:
                turnover_ratio = total_sold / avg_inventory
                days_of_supply = period / turnover_ratio if turnover_ratio > 0 else float('inf')
            else:
                turnover_ratio = 0
                days_of_supply = 0
            
            turnover_analysis.append({
                'product_id': item.id,
                'product_code': item.code,
                'product_name': item.name,
                'avg_inventory': avg_inventory,
                'total_sold': total_sold,
                'turnover_ratio': round(turnover_ratio, 2),
                'days_of_supply': round(days_of_supply, 1) if days_of_supply != float('inf') else 0,
                'unit_cost': float(item.unit_cost or 0)
            })
        
        # Sort by turnover ratio
        turnover_analysis.sort(key=lambda x: x['turnover_ratio'], reverse=True)
        
        return jsonify({
            'period_days': period,
            'turnover_analysis': turnover_analysis
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============ FIFO BATCH AVAILABILITY ============

@warehouse_bp.route('/fifo-batches', methods=['GET'])
@jwt_required()
@require_permission('warehouse.view')
def get_fifo_batches():
    """Get available inventory batches in FIFO order (oldest first).
    Used to show which batches will be consumed for a given quantity.
    
    Query params:
        material_id (int): Material ID
        product_id (int): Product ID  
        quantity (float, optional): If provided, shows which batches will be used
    """
    try:
        from utils.fifo_helper import fifo_check_available
        
        material_id = request.args.get('material_id', type=int)
        product_id = request.args.get('product_id', type=int)
        quantity_needed = request.args.get('quantity', type=float)
        
        result = fifo_check_available(material_id=material_id, product_id=product_id)
        
        response = {
            'total_available': result['total_available'],
            'batches': result['batches']
        }
        
        # If quantity requested, show allocation plan
        if quantity_needed and quantity_needed > 0:
            allocation = []
            remaining = quantity_needed
            sufficient = result['total_available'] >= quantity_needed
            
            for batch in result['batches']:
                if remaining <= 0:
                    break
                take = min(batch['quantity_on_hand'], remaining)
                allocation.append({
                    'batch_number': batch['batch_number'],
                    'quantity_to_take': take,
                    'unit_cost': batch['unit_cost'],
                    'total_cost': round(take * batch['unit_cost'], 2) if batch['unit_cost'] else 0
                })
                remaining -= take
            
            response['allocation_plan'] = allocation
            response['quantity_requested'] = quantity_needed
            response['sufficient_stock'] = sufficient
            response['shortage'] = max(0, remaining) if not sufficient else 0
        
        return jsonify(response), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500
