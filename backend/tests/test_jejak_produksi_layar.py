"""Layar Jejak Produksi: semua SO dari sisi produksi, tanpa harga.

Diminta 2026-12-02: "seharusnya jejak produksi menjadi sub menu baru aja ga sih,
isinya bisa melihat semua SO yg ada (dengan menyembunyikan Nilai Harga) yg bisa
diklik menuju modul modul yg relevan, dan detil SO yg bisa menjadi berapa
karton, sisa pack berapa setelah menjadi karton semua".

Yang dijaga: (1) TIDAK ada satu pun nilai harga di jawabannya - dihilangkan dari
datanya, bukan disembunyikan di layar; (2) pembagian karton benar beserta sisa
pack-nya; (3) isi karton diambil dari tempat yang benar dan sumbernya dilaporkan;
(4) izinnya izin produksi, bukan izin penjualan.
"""
from datetime import date, timedelta

import pytest

from models import db

HARGA = ('unit_price', 'total_price', 'total_amount', 'subtotal', 'discount_amount',
         'tax_amount', 'grand_total', 'price', 'harga', 'estimated_total')


def _tak_ada_harga(obj, jalan='akar'):
    """Telusuri seluruh jawaban - satu kunci harga saja sudah gagal."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert k not in HARGA, f'kunci harga "{k}" muncul di {jalan}'
            _tak_ada_harga(v, f'{jalan}.{k}')
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _tak_ada_harga(v, f'{jalan}[{i}]')


@pytest.fixture
def produk_karton(db_session):
    """Produk dengan isi karton dari data kemasan: 39 pack per karton."""
    from models.product import Product, ProductPackaging

    p = Product(code='FG-KRT', name='OCTENIC BWG 4S @39', material_type='finished_goods',
                primary_uom='PCK', is_active=True)
    db_session.add(p)
    db_session.commit()
    db_session.add(ProductPackaging(product_id=p.id, packs_per_karton=39))
    db_session.commit()
    return p


@pytest.fixture
def so(db_session, test_customer, produk_karton):
    from models.sales import SalesOrder, SalesOrderItem

    o = SalesOrder(order_number='SO-KRT-1', customer_id=test_customer.id,
                   order_date=date.today(), required_date=date.today() + timedelta(days=10),
                   status='confirmed', total_amount=123456789)
    db_session.add(o)
    db_session.commit()
    db_session.add(SalesOrderItem(order_id=o.id, line_number=1, product_id=produk_karton.id,
                                  quantity=200000, uom='PCK', unit_price=5000,
                                  total_price=1000000000))
    db_session.commit()
    return o


# ── Tanpa harga ──────────────────────────────────────────────────────────────

def test_daftar_tidak_memuat_satu_pun_nilai_harga(client, auth_headers, so):
    r = client.get('/api/production/jejak-so', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert any(x['order_number'] == 'SO-KRT-1' for x in d['orders'])
    _tak_ada_harga(d)
    # Dan angka harganya sendiri tidak nyelip sebagai nilai di mana pun.
    assert '1000000000' not in r.get_data(as_text=True)
    assert '123456789' not in r.get_data(as_text=True)


def test_detil_satu_so_juga_tanpa_harga(client, auth_headers, so):
    r = client.get(f'/api/production/jejak-so/{so.id}', headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    _tak_ada_harga(r.get_json())
    assert '1000000000' not in r.get_data(as_text=True)


# ── Pembagian karton ─────────────────────────────────────────────────────────

def test_karton_dan_sisa_pack_dihitung_benar(client, auth_headers, so):
    """200.000 PCK dengan isi 39 = 5.128 karton, sisa 8 pack."""
    r = client.get(f'/api/production/jejak-so/{so.id}', headers=auth_headers)
    barang = r.get_json()['barang'][0]

    assert barang['karton']['isi_karton'] == 39
    assert barang['karton']['karton_pesan'] == 5128
    assert barang['karton']['sisa_pack_pesan'] == 8.0
    assert barang['karton']['sumber_isi_karton'] == 'data kemasan produk'


def test_bom_aktif_mengalahkan_data_kemasan(db_session, produk_karton):
    """Isi karton tersebar di tiga tempat - urutannya harus tetap."""
    from models.production import BillOfMaterials
    from utils.jejak_produksi import isi_karton

    db_session.add(BillOfMaterials(bom_number='BOM-KRT', product_id=produk_karton.id,
                                   version='1', bom_level='finished_goods', is_active=True,
                                   batch_size=1, batch_uom='PCK', pack_per_carton=24))
    db_session.commit()

    isi, sumber = isi_karton(produk_karton)
    assert (isi, sumber) == (24, 'BOM aktif')


def test_tanpa_bom_dan_kemasan_isinya_dibaca_dari_nama(db_session):
    """Nama "@12X9" berarti 12 x 9 = 108 pack per karton."""
    from models.product import Product
    from utils.jejak_produksi import isi_karton

    p = Product(code='FG-NAMA', name='WETKINS BABY BLUE 10S @12X9',
                material_type='finished_goods', primary_uom='PCK', is_active=True)
    db_session.add(p)
    db_session.commit()

    isi, sumber = isi_karton(p)
    assert isi == 108
    assert 'nama produk' in sumber


def test_isi_karton_tak_diketahui_menyebut_sebabnya_bukan_nol(db_session, test_customer):
    from models.product import Product
    from models.sales import SalesOrder, SalesOrderItem
    from utils.jejak_produksi import jejak_so

    p = Product(code='FG-TANPA-ISI', name='Produk Tanpa Isi Karton',
                material_type='finished_goods', primary_uom='PCK', is_active=True)
    db_session.add(p)
    db_session.commit()
    o = SalesOrder(order_number='SO-KRT-2', customer_id=test_customer.id, order_date=date.today(),
                   status='confirmed', total_amount=0)
    db_session.add(o)
    db_session.commit()
    db_session.add(SalesOrderItem(order_id=o.id, line_number=1, product_id=p.id, quantity=100,
                                  uom='PCK', unit_price=0, total_price=0))
    db_session.commit()

    k = jejak_so(o)['barang'][0]['karton']
    assert k['isi_karton'] is None
    assert k['karton_pesan'] is None            # bukan 0
    assert 'belum diketahui' in k['sebab']


# ── Kemajuan & langkah berikut ───────────────────────────────────────────────

def test_daftar_menyebut_langkah_berikut_dan_kemajuan_batch(client, auth_headers, db_session, so,
                                                            produk_karton, test_user):
    from models.batch_scheduling import GlobalCalendar, ProductionRecipe
    from models.production import Machine, WorkOrder
    from utils.batch_scheduling_algorithm import buat_batch_manual, hitung_usulan

    mesin = Machine(code='MC-KRT', name='Mesin Karton', machine_type='spunlace', status='idle',
                    machine_number='K9', is_active=True)
    db_session.add(mesin)
    db_session.commit()
    for hari in range(7):
        g = GlobalCalendar.query.filter_by(day_of_week=hari).first()
        if g:
            g.is_working_day, g.shift_count, g.shift_duration_hours = True, 2, 8
        else:
            db_session.add(GlobalCalendar(day_of_week=hari, is_working_day=True, shift_count=2,
                                          shift_duration_hours=8))
    db_session.add(ProductionRecipe(product_id=produk_karton.id, machine_id=mesin.id,
                                    batch_size=100000, rate_per_hour=50000, is_default=True,
                                    is_active=True))
    wo = WorkOrder(wo_number='WO-KRT-1', product_id=produk_karton.id, quantity=200000,
                   uom='PCK', status='planned', machine_id=mesin.id, sales_order_id=so.id)
    db_session.add(wo)
    db.session.commit()
    buat_batch_manual(wo, hitung_usulan(wo)['usulan'], test_user.id)
    db.session.commit()

    r = client.get('/api/production/jejak-so', headers=auth_headers)
    baris = next(x for x in r.get_json()['orders'] if x['order_number'] == 'SO-KRT-1')

    assert baris['jumlah_spk'] == 1
    assert baris['batch']['total'] == 2 and baris['batch']['draft'] == 2
    assert baris['qty_dibatch'] == 200000.0
    assert baris['karton_pesan'] == 5128
    assert 'Approve' in baris['langkah_berikut']['judul']
    assert baris['langkah_berikut']['tautan'] == '/app/production/batch-planning'


def test_so_dibatalkan_tidak_menuntut_langkah(client, auth_headers, db_session, so):
    so.status = 'cancelled'
    db.session.commit()

    r = client.get('/api/production/jejak-so', headers=auth_headers)
    baris = next(x for x in r.get_json()['orders'] if x['order_number'] == 'SO-KRT-1')

    assert baris['langkah_berikut']['judul'] == 'SO dibatalkan'
    assert baris['langkah_berikut']['tautan'] is None


def test_saringan_status_bekerja(client, auth_headers, so):
    r = client.get('/api/production/jejak-so', headers=auth_headers,
                   query_string={'status': 'draft'})
    assert all(x['order_number'] != 'SO-KRT-1' for x in r.get_json()['orders'])

    r = client.get('/api/production/jejak-so', headers=auth_headers,
                   query_string={'status': 'confirmed'})
    assert any(x['order_number'] == 'SO-KRT-1' for x in r.get_json()['orders'])
