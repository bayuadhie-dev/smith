"""Akun persediaan mengikuti barangnya, bukan selalu Bahan Baku.

Masukan Giwa (GMS) 2026-12-07 di laporan Nilai Persediaan: "yg diwarna merah
itu akun di erp ke akun persediaan bahan baku, seharusnya ke akun Persediaan
Bahan Pembantu" (PLASTIK CRYOPACK IDM SERBET, 2010602001).

Sebabnya bukan satu barang: `Material.akun_persediaan_id` sudah lama ada tapi
TIDAK PERNAH DIBACA - semua pemanggil `resolve_account()` cuma mengirim
product_id, jadi tiap penerimaan BAHAN jatuh ke akun bawaan global. Akibatnya
akun 100503 Persediaan Bahan Pembantu di produksi tidak punya satu pun jurnal,
dan seluruh kemasan + bahan kimia menumpuk di Persediaan Bahan Baku.
"""
from datetime import date

import pytest

from models import db


@pytest.fixture
def akun(db_session):
    from models.finance import Account, GlobalAccountDefault

    dibuat = {}
    for kode, nama in (('100501-U', 'Persediaan Bahan Baku Uji'),
                       ('100503-U', 'Persediaan Bahan Pembantu Uji')):
        a = Account.query.filter_by(account_code=kode).first()
        if not a:
            a = Account(account_code=kode, account_name=nama, account_type='asset',
                        normal_balance='debit')
            db_session.add(a)
        dibuat[kode] = a
    db_session.commit()

    g = GlobalAccountDefault.query.filter_by(transaction_key='akun_persediaan_id').first()
    if g:
        g.account_id = dibuat['100501-U'].id
    else:
        db_session.add(GlobalAccountDefault(transaction_key='akun_persediaan_id',
                                            account_id=dibuat['100501-U'].id))
    db_session.commit()
    return dibuat


def test_bahan_dengan_akun_sendiri_tidak_jatuh_ke_bawaan(db_session, akun):
    """Inti keluhannya."""
    from models.product import Material
    from utils.finance_helpers import resolve_account

    bahan = Material(code='PK-UJI', name='Plastik Uji', material_type='packaging_materials',
                     category='plastik', primary_uom='PCS', is_active=True,
                     akun_persediaan_id=akun['100503-U'].id)
    db_session.add(bahan)
    db_session.commit()

    assert resolve_account('akun_persediaan_id', material_id=bahan.id) == akun['100503-U'].id


def test_bahan_tanpa_akun_sendiri_tetap_ke_bawaan(db_session, akun):
    from models.product import Material
    from utils.finance_helpers import resolve_account

    bahan = Material(code='RM-UJI', name='Rayon Uji', material_type='raw_materials',
                     category='fiber', primary_uom='KG', is_active=True)
    db_session.add(bahan)
    db_session.commit()

    assert resolve_account('akun_persediaan_id', material_id=bahan.id) == akun['100501-U'].id


def test_produk_tetap_menang_atas_bahan_kalau_dua_duanya_dikirim(db_session, akun):
    """Satu baris transaksi hanya pernah salah satunya; kalau dua-duanya ada,
    produk yang dipakai - jangan sampai urutannya berubah diam-diam."""
    from models.product import Material, Product
    from utils.finance_helpers import resolve_account

    p = Product(code='FG-UJI-AKUN', name='Produk Uji Akun', material_type='finished_goods',
                primary_uom='PCS', is_active=True, akun_persediaan_id=akun['100501-U'].id)
    m = Material(code='PK-UJI-2', name='Plastik Uji 2', material_type='packaging_materials',
                 category='plastik', primary_uom='PCS', is_active=True,
                 akun_persediaan_id=akun['100503-U'].id)
    db_session.add_all([p, m])
    db_session.commit()

    assert resolve_account('akun_persediaan_id', product_id=p.id,
                           material_id=m.id) == akun['100501-U'].id


def test_pemakaian_bahan_dikredit_per_akun_bukan_satu_akun(db_session, akun):
    """Satu pengeluaran bahan yang mencampur bahan baku dan kemasan harus
    mengkredit dua akun berbeda, bukan menumpuk di Bahan Baku."""
    from models.finance import GlobalAccountDefault
    from models.product import Material
    from utils.finance_helpers import resolve_account

    wip = GlobalAccountDefault.query.filter_by(transaction_key='wip_persediaan').first()
    if not wip:
        from models.finance import Account
        a = Account(account_code='100502-U', account_name='BDP Uji', account_type='asset',
                    normal_balance='debit')
        db_session.add(a)
        db_session.commit()
        db_session.add(GlobalAccountDefault(transaction_key='wip_persediaan', account_id=a.id))
        db_session.commit()

    rm = Material(code='RM-UJI-3', name='Rayon 3', material_type='raw_materials',
                  category='fiber', primary_uom='KG', is_active=True)
    pk = Material(code='PK-UJI-3', name='Plastik 3', material_type='packaging_materials',
                  category='plastik', primary_uom='PCS', is_active=True,
                  akun_persediaan_id=akun['100503-U'].id)
    db_session.add_all([rm, pk])
    db_session.commit()

    # Bentuk yang sama dengan rincian di material_issue_helper.
    rincian = [{'material_id': rm.id, 'total_cost': 1000.0},
               {'material_id': pk.id, 'total_cost': 250.0}]
    per_akun = {}
    for d in rincian:
        a = resolve_account('akun_persediaan_id', material_id=d['material_id'])
        per_akun[a] = per_akun.get(a, 0.0) + d['total_cost']

    assert len(per_akun) == 2, 'kemasan dan bahan baku harus ke akun berbeda'
    assert per_akun[akun['100501-U'].id] == 1000.0
    assert per_akun[akun['100503-U'].id] == 250.0


def test_jurnal_pemakaian_bertanggal_pemakaiannya_bukan_hari_ini(db_session, akun, test_user):
    """Pemakaian yang dicatat menyusul harus menjurnal di tanggalnya sendiri.

    Ketahuan 2026-12-07 saat mencatat trial spunlace November di bulan
    Desember: jurnalnya masuk 8 Desember sementara pemakaiannya 17-21 November,
    jadi Neraca per 30 November tidak memuatnya sama sekali.
    """
    from datetime import date, datetime

    from models.finance import Account, GlobalAccountDefault
    from models.material_issue import MaterialIssue, MaterialIssueItem
    from models.product import Material
    from utils.material_issue_helper import _jurnal_pemakaian

    wip = Account.query.filter_by(account_code='100502-W').first()
    if not wip:
        wip = Account(account_code='100502-W', account_name='BDP Uji W', account_type='asset',
                      normal_balance='debit')
        db_session.add(wip)
        db_session.commit()
    if not GlobalAccountDefault.query.filter_by(transaction_key='wip_persediaan').first():
        db_session.add(GlobalAccountDefault(transaction_key='wip_persediaan', account_id=wip.id))
        db_session.commit()

    bahan = Material(code='RM-TGL', name='Rayon Tanggal', material_type='raw_materials',
                     category='fiber', primary_uom='KG', is_active=True)
    db_session.add(bahan)
    db_session.commit()

    mi = MaterialIssue(issue_number='MI-TGL-1', issue_date=datetime(2026, 11, 17),
                       requested_by=test_user.id, status='approved', trigger_source='manual')
    db_session.add(mi)
    db_session.commit()
    db_session.add(MaterialIssueItem(material_issue_id=mi.id, line_number=1,
                                     material_id=bahan.id, description=bahan.name,
                                     required_quantity=10, uom='KG'))
    db.session.commit()

    _jurnal_pemakaian(mi, [{'material_id': bahan.id, 'total_cost': 100000.0}], test_user.id)
    db.session.commit()

    from models.finance import AccountingEntry
    baris = AccountingEntry.query.filter_by(reference_type='material_issue',
                                            reference_id=mi.id).all()
    assert baris, 'jurnal pemakaian tidak terbentuk'
    assert all(b.entry_date == date(2026, 11, 17) for b in baris), (
        f'jurnal bertanggal {[b.entry_date for b in baris]}, seharusnya 2026-11-17')
