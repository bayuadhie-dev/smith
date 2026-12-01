"""Unduhan Excel master barang yang siap dibaca orang.

Ekspor yang sudah ada (`/api/imports/item/export`) bentuknya mengikuti template
impor Accurate: 36 kolom, judulnya bahasa template, isinya kode akun - bagus
untuk diunggah balik, menyusahkan untuk dibaca. Permintaan 2026-11-26: "export
data master barang ke excel rapi".

Berkas ini: satu baris per barang, judul bahasa Indonesia, angka berformat
angka (bukan teks), baris judul dibekukan, dan penyaring kolom sudah menyala.
Kolom harga hanya ikut untuk yang berhak melihat angka rupiah.
"""
import io
from datetime import datetime

from flask import Blueprint, send_file
from flask_jwt_extended import get_jwt_identity, jwt_required

from models import db
from utils.akses_uang import boleh_lihat_uang, izin_pengguna
from utils.auth_decorators import require_permission
from utils.excel_rapi import lembar

master_export_bp = Blueprint('master_export', __name__)



def _stok_per_barang():
    """Total stok di semua gudang, sekali hitung - bukan per baris."""
    from models.warehouse import Inventory
    produk, bahan = {}, {}
    rows = (db.session.query(Inventory.product_id, Inventory.material_id,
                             db.func.sum(Inventory.quantity_on_hand))
            .filter(Inventory.is_active.is_(True))
            .group_by(Inventory.product_id, Inventory.material_id).all())
    for pid, mid, jumlah in rows:
        if pid:
            produk[pid] = produk.get(pid, 0) + float(jumlah or 0)
        elif mid:
            bahan[mid] = bahan.get(mid, 0) + float(jumlah or 0)
    return produk, bahan


JENIS_BARANG = {
    'raw_materials': 'Bahan baku', 'chemical_materials': 'Bahan kimia',
    'packaging_materials': 'Bahan pembantu / kemasan', 'finished_goods': 'Barang jadi',
    'wip': 'Barang dalam penyelesaian', 'premix': 'Premix', 'waste': 'Waste',
    'non_inventory': 'Non persediaan (jasa/biaya)',
}


def _kategori(obj):
    """Material menyimpan kategorinya sebagai teks; Product lewat tabel kategori.
    Tanpa ini kolom Kategori kosong untuk seluruh produk."""
    teks = getattr(obj, 'category', None)
    if isinstance(teks, str):
        return teks
    kat = getattr(obj, 'category', None) or getattr(obj, 'product_category', None)
    if kat is not None and hasattr(kat, 'name'):
        return kat.name
    return getattr(obj, 'nonwoven_category', '') or ''


def _baris(obj, kelompok_barang, stok, dengan_harga, harga):
    baris = [
        obj.code, obj.name, kelompok_barang,
        JENIS_BARANG.get(obj.material_type, (obj.material_type or '').replace('_', ' ').title()),
        _kategori(obj), getattr(obj, 'kelompok', '') or '',
        obj.primary_uom or '', obj.secondary_uom or '-',
        round(stok, 2), float(getattr(obj, 'min_stock_level', 0) or 0),
        int(getattr(obj, 'lead_time_days', 0) or 0),
        getattr(obj, 'ppn_code', '') or '-',
        'Ya' if getattr(obj, 'require_batch', False) else '-',
        'Ya' if getattr(obj, 'require_expiry', False) else '-',
        'Aktif' if obj.is_active else 'Nonaktif',
    ]
    if dengan_harga:
        baris.append(float(harga or 0))
    return baris


@master_export_bp.route('/barang-excel', methods=['GET'])
@jwt_required()
@require_permission('products.view', 'materials.view', 'warehouse.view')
def unduh_master_barang():
    from openpyxl import Workbook

    from models.product import Material, Product
    from models.user import User

    user = db.session.get(User, get_jwt_identity())
    perms = izin_pengguna(user)
    dengan_harga = boleh_lihat_uang(user, perms)

    stok_produk, stok_bahan = _stok_per_barang()

    kepala = ['Kode', 'Nama Barang', 'Golongan', 'Jenis', 'Kategori', 'Kelompok',
              'Satuan', 'Satuan ke-2', 'Stok Saat Ini', 'Stok Minimum', 'Lead Time (hari)',
              'Kode PPN', 'Wajib Batch', 'Wajib Kedaluwarsa', 'Status']
    if dengan_harga:
        kepala.append('Harga / Biaya per Satuan')
    kolom_angka = [9, 10]
    kolom_uang = [len(kepala)] if dengan_harga else []

    produk = [_baris(p, 'Produk', stok_produk.get(p.id, 0), dengan_harga, getattr(p, 'cost', 0))
              for p in Product.query.order_by(Product.code).all()]
    bahan = [_baris(m, 'Bahan', stok_bahan.get(m.id, 0), dengan_harga, getattr(m, 'cost_per_unit', 0))
             for m in Material.query.order_by(Material.code).all()]

    wb = Workbook()
    wb.remove(wb.active)
    lembar(wb, 'Semua Barang', kepala, produk + bahan, kolom_angka, kolom_uang)
    lembar(wb, 'Produk', kepala, produk, kolom_angka, kolom_uang)
    lembar(wb, 'Bahan', kepala, bahan, kolom_angka, kolom_uang)

    from openpyxl.styles import Font
    info = wb.create_sheet('Info')
    info.append(['Master Barang - PT Fengsheng Nonwoven Indonesia'])
    info['A1'].font = Font(bold=True, size=12)
    info.append([])
    info.append(['Dibuat', datetime.now().strftime('%d/%m/%Y %H:%M')])
    info.append(['Oleh', user.full_name or user.username if user else ''])
    info.append(['Jumlah produk', len(produk)])
    info.append(['Jumlah bahan', len(bahan)])
    info.append(['Stok Saat Ini', 'Jumlah di seluruh gudang pada saat berkas ini dibuat, dalam satuan dasar barang.'])
    if not dengan_harga:
        info.append(['Harga', 'Tidak disertakan - kolom harga hanya untuk pengguna yang berhak melihat angka rupiah.'])
    info.column_dimensions['A'].width = 22
    info.column_dimensions['B'].width = 80

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    nama = f"master-barang-{datetime.now():%Y%m%d}.xlsx"
    return send_file(buf, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                     as_attachment=True, download_name=nama)
