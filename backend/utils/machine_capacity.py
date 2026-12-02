"""Kapasitas produksi per mesin dan perhitungan efisiensinya.

Kolom `machines.capacity_per_hour` dan `capacity_uom` sudah ada sejak lama, tapi
2026-12-02 ditemukan: (1) tidak satu pun bagian program membacanya, (2) isiannya
di form mesin labelnya kosong, (3) di daftar mesin yang dipajang justru kolom
`machines.efficiency` dan `availability` — dua kolom berisi angka tetap bawaan
100 yang tidak pernah dihitung dari apa pun. Di Fengsheng ketiganya kosong
(NULL) untuk 24 mesin.

Modul ini membuat kapasitas itu berarti:
- kapasitas terpasang per jam (isian) → per shift dan per hari (dari kalender)
- efisiensi RENCANA: kecepatan resep dibanding kapasitas terpasang
- efisiensi NYATA: dari catatan produksi shift, beserta ketersediaan, mutu, OEE

Aturan yang dipegang: kalau datanya belum ada, yang dikembalikan None beserta
sebabnya — bukan 0 dan bukan 100. Angka yang tidak pernah dihitung lebih buruk
daripada kolom kosong, karena kelihatan seperti hasil pengukuran.
"""
from decimal import Decimal, ROUND_HALF_UP

from models import db
from models.production import Machine, ShiftProduction
from models.batch_scheduling import ProductionRecipe

SATUAN_WAKTU = ('/jam', '/hour', ' per jam', ' per hour', '/hr')


def _dec(v):
    return Decimal(str(v or 0))


def _bulat(v, n=2):
    if v is None:
        return None
    return float(_dec(v).quantize(Decimal('1.' + '0' * n), rounding=ROUND_HALF_UP))


def satuan_kapasitas(machine):
    """Satuan barang dari capacity_uom: 'kg/hour' → 'KG', 'pieces/hour' → 'PIECES'."""
    teks = (machine.capacity_uom or '').strip()
    if not teks:
        return None
    rendah = teks.lower()
    for akhiran in SATUAN_WAKTU:
        if rendah.endswith(akhiran):
            teks = teks[:len(teks) - len(akhiran)]
            break
    return teks.strip().upper() or None


def _satuan_sama(a, b):
    if not a or not b:
        return False
    sama = {'PCS': 'PIECES', 'PC': 'PIECES', 'UNIT': 'UNITS'}
    a = sama.get(a.upper(), a.upper())
    b = sama.get(b.upper(), b.upper())
    return a == b


def kapasitas_kalender(machine_id, tanggal=None):
    """Jam shift & jumlah shift mesin ini menurut kalender yang berlaku."""
    from routes.batch_scheduling import resolve_effective_calendar
    from utils.timezone import get_local_today

    kal = resolve_effective_calendar(machine_id, tanggal or get_local_today())
    return {
        'hari_kerja': bool(kal['is_working_day']),
        'jumlah_shift': kal['shift_count'] or 0,
        'jam_per_shift': float(kal['shift_duration_hours'] or 0),
        'sumber': kal['source'],
    }


def kapasitas_mesin(machine, tanggal=None):
    """Kapasitas terpasang per jam → per shift dan per hari, lewat kalender."""
    per_jam = _dec(machine.capacity_per_hour)
    kal = kapasitas_kalender(machine.id, tanggal)
    target = _dec(machine.target_efficiency) if machine.target_efficiency else None

    per_shift = per_jam * _dec(kal['jam_per_shift'])
    per_hari = per_shift * kal['jumlah_shift']
    return {
        'kapasitas_per_jam': float(per_jam) if per_jam else None,
        'satuan': satuan_kapasitas(machine),
        'capacity_uom': machine.capacity_uom,
        'target_efisiensi': float(target) if target is not None else None,
        'jam_per_shift': kal['jam_per_shift'],
        'jumlah_shift': kal['jumlah_shift'],
        'hari_kerja': kal['hari_kerja'],
        'sumber_kalender': kal['sumber'],
        'kapasitas_per_shift': _bulat(per_shift) if per_jam else None,
        'kapasitas_per_hari': _bulat(per_hari) if per_jam else None,
        # Kapasitas yang pantas dijanjikan: terpasang x target efisiensi.
        'kapasitas_efektif_per_hari': (_bulat(per_hari * target / 100)
                                       if per_jam and target is not None else None),
    }


def efisiensi_resep(machine):
    """Kecepatan tiap resep di mesin ini dibanding kapasitas terpasangnya.

    Inilah efisiensi RENCANA: seberapa jauh kecepatan yang dipakai menjadwalkan
    produk itu dari kemampuan mesinnya.
    """
    per_jam = _dec(machine.capacity_per_hour)
    satuan_mesin = satuan_kapasitas(machine)
    hasil = []
    resep = ProductionRecipe.query.filter_by(machine_id=machine.id, is_active=True).all()
    for r in resep:
        satuan_produk = (r.product.primary_uom if r.product else None)
        baris = {
            'recipe_id': r.id,
            'product_code': r.product.code if r.product else None,
            'product_name': r.product.name if r.product else None,
            'uom': satuan_produk,
            'rate_per_hour': float(r.rate_per_hour) if r.rate_per_hour else None,
            'batch_size': float(r.batch_size) if r.batch_size else None,
            'is_default': r.is_default,
            'efisiensi': None,
            'sebab': None,
        }
        if not per_jam:
            baris['sebab'] = 'Kapasitas mesin belum diisi.'
        elif not _satuan_sama(satuan_mesin, satuan_produk):
            baris['sebab'] = (f'Satuan tidak sebanding: kapasitas mesin {satuan_mesin or "-"}, '
                              f'produk {satuan_produk or "-"}.')
        else:
            baris['efisiensi'] = _bulat(_dec(r.rate_per_hour) / per_jam * 100)
        hasil.append(baris)
    return hasil


def efisiensi_nyata(machine, dari, sampai):
    """Efisiensi, ketersediaan, mutu, dan OEE dari catatan produksi shift.

    Semuanya dihitung dari kolom yang benar-benar diisi orang produksi
    (planned_runtime, actual_runtime, actual_quantity, good_quantity). Kalau
    belum ada satu baris pun, yang dikembalikan None beserta sebabnya.
    """
    baris = ShiftProduction.query.filter(
        ShiftProduction.machine_id == machine.id,
        ShiftProduction.production_date >= dari,
        ShiftProduction.production_date <= sampai,
    ).all()
    if not baris:
        return {'ada_data': False,
                'sebab': 'Belum ada catatan produksi shift untuk mesin ini pada rentang itu.',
                'jumlah_shift': 0}

    satuan_mesin = satuan_kapasitas(machine)
    per_jam = _dec(machine.capacity_per_hour)

    # Quantity hanya boleh dijumlahkan kalau satuannya sama. Baris dengan
    # satuan lain dihitung untuk waktunya, tapi tidak untuk quantity-nya.
    dipakai = [b for b in baris if _satuan_sama(satuan_mesin, b.uom)] if satuan_mesin else []
    dilewati = len(baris) - len(dipakai)

    jam_rencana = sum(_dec(b.planned_runtime) for b in baris) / 60
    jam_jalan = sum(_dec(b.actual_runtime) for b in baris) / 60
    menit_mati = sum(_dec(b.downtime_minutes) for b in baris)

    qty = sum(_dec(b.actual_quantity) for b in dipakai)
    qty_bagus = sum(_dec(b.good_quantity) for b in dipakai)
    jam_jalan_dipakai = sum(_dec(b.actual_runtime) for b in dipakai) / 60

    ketersediaan = _bulat(jam_jalan / jam_rencana * 100) if jam_rencana > 0 else None
    mutu = _bulat(qty_bagus / qty * 100) if qty > 0 else None
    # Performa = hasil nyata dibanding kapasitas terpasang selama mesin jalan.
    performa = None
    if per_jam > 0 and jam_jalan_dipakai > 0:
        performa = _bulat(qty / (per_jam * jam_jalan_dipakai) * 100)

    oee = None
    if None not in (ketersediaan, performa, mutu):
        oee = _bulat(_dec(ketersediaan) * _dec(performa) * _dec(mutu) / 10000)

    sebab = None
    if performa is None:
        sebab = ('Kapasitas mesin belum diisi.' if per_jam <= 0
                 else 'Tidak ada baris produksi dengan satuan yang sebanding.')

    return {
        'ada_data': True,
        'sebab': sebab,
        'jumlah_shift': len(baris),
        'baris_satuan_lain': dilewati,
        'jam_rencana': _bulat(jam_rencana),
        'jam_jalan': _bulat(jam_jalan),
        'jam_mati': _bulat(menit_mati / 60),
        'qty': _bulat(qty),
        'qty_bagus': _bulat(qty_bagus),
        'satuan': satuan_mesin,
        'ketersediaan': ketersediaan,
        'performa': performa,
        'mutu': mutu,
        'oee': oee,
        # Hasil nyata per jam jalan - angka yang paling gampang dibandingkan
        # dengan kapasitas terpasang di sebelahnya.
        'hasil_per_jam': _bulat(qty / jam_jalan_dipakai) if jam_jalan_dipakai > 0 else None,
    }


def ringkas_mesin(machine, dari, sampai, tanggal=None):
    k = kapasitas_mesin(machine, tanggal)
    k.update({
        'machine_id': machine.id,
        'code': machine.code,
        'name': machine.name,
        'machine_type': machine.machine_type,
        'status': machine.status,
        'machine_number': machine.machine_number,
        'resep': efisiensi_resep(machine),
        'nyata': efisiensi_nyata(machine, dari, sampai),
    })
    return k


def daftar_kapasitas(dari, sampai, tanggal=None):
    mesin = Machine.query.filter(Machine.is_active.is_(True)).order_by(Machine.code).all()
    return [ringkas_mesin(m, dari, sampai, tanggal) for m in mesin]


def simpan_kapasitas(machine, data):
    """Isian kapasitas: per jam, satuannya, dan target efisiensinya."""
    if 'capacity_per_hour' in data:
        nilai = data['capacity_per_hour']
        if nilai in (None, ''):
            machine.capacity_per_hour = None
        else:
            n = _dec(nilai)
            if n < 0:
                raise ValueError('Kapasitas per jam tidak boleh negatif.')
            machine.capacity_per_hour = n
    if 'capacity_uom' in data:
        machine.capacity_uom = (data['capacity_uom'] or '').strip() or None
    if 'target_efficiency' in data:
        nilai = data['target_efficiency']
        if nilai in (None, ''):
            machine.target_efficiency = None
        else:
            n = int(_dec(nilai))
            if not 0 < n <= 100:
                raise ValueError('Target efisiensi harus antara 1 dan 100 persen.')
            machine.target_efficiency = n
    if machine.capacity_per_hour and not machine.capacity_uom:
        raise ValueError('Satuan kapasitas wajib diisi kalau kapasitas per jamnya diisi.')
    db.session.flush()
    return machine


def efisiensi_nyata_banyak(machine_ids, dari, sampai):
    """efisiensi_nyata() untuk banyak mesin sekaligus, satu query.

    Dipakai daftar mesin, yang dulu memajang machines.efficiency dan
    availability apa adanya - dua kolom NULL yang dilaporkan API sebagai 100%.
    """
    if not machine_ids:
        return {}

    mesin = {m.id: m for m in Machine.query.filter(Machine.id.in_(machine_ids)).all()}
    baris = db.session.query(
        ShiftProduction.machine_id,
        ShiftProduction.uom,
        db.func.count(ShiftProduction.id),
        db.func.coalesce(db.func.sum(ShiftProduction.planned_runtime), 0),
        db.func.coalesce(db.func.sum(ShiftProduction.actual_runtime), 0),
        db.func.coalesce(db.func.sum(ShiftProduction.actual_quantity), 0),
        db.func.coalesce(db.func.sum(ShiftProduction.good_quantity), 0),
    ).filter(
        ShiftProduction.machine_id.in_(machine_ids),
        ShiftProduction.production_date >= dari,
        ShiftProduction.production_date <= sampai,
    ).group_by(ShiftProduction.machine_id, ShiftProduction.uom).all()

    kumpul = {}
    for mid, uom, jml, rencana, jalan, qty, bagus in baris:
        k = kumpul.setdefault(mid, {'shift': 0, 'rencana': Decimal(0), 'jalan': Decimal(0),
                                    'qty': Decimal(0), 'bagus': Decimal(0),
                                    'jalan_dipakai': Decimal(0), 'satuan_lain': 0})
        k['shift'] += jml
        k['rencana'] += _dec(rencana)
        k['jalan'] += _dec(jalan)
        if _satuan_sama(satuan_kapasitas(mesin.get(mid)) if mesin.get(mid) else None, uom):
            k['qty'] += _dec(qty)
            k['bagus'] += _dec(bagus)
            k['jalan_dipakai'] += _dec(jalan)
        else:
            k['satuan_lain'] += jml

    hasil = {}
    for mid in machine_ids:
        k = kumpul.get(mid)
        if not k:
            hasil[mid] = {'ada_data': False, 'jumlah_shift': 0,
                          'sebab': 'Belum ada catatan produksi shift untuk mesin ini pada rentang itu.'}
            continue
        m = mesin.get(mid)
        per_jam = _dec(m.capacity_per_hour) if m else Decimal(0)
        jam_rencana = k['rencana'] / 60
        jam_jalan = k['jalan'] / 60
        jam_dipakai = k['jalan_dipakai'] / 60

        ketersediaan = _bulat(jam_jalan / jam_rencana * 100) if jam_rencana > 0 else None
        mutu = _bulat(k['bagus'] / k['qty'] * 100) if k['qty'] > 0 else None
        performa = (_bulat(k['qty'] / (per_jam * jam_dipakai) * 100)
                    if per_jam > 0 and jam_dipakai > 0 else None)
        oee = (_bulat(_dec(ketersediaan) * _dec(performa) * _dec(mutu) / 10000)
               if None not in (ketersediaan, performa, mutu) else None)
        hasil[mid] = {
            'ada_data': True,
            'sebab': ('Kapasitas mesin belum diisi.' if performa is None and per_jam <= 0 else None),
            'jumlah_shift': k['shift'],
            'baris_satuan_lain': k['satuan_lain'],
            'jam_rencana': _bulat(jam_rencana),
            'jam_jalan': _bulat(jam_jalan),
            'ketersediaan': ketersediaan,
            'performa': performa,
            'mutu': mutu,
            'oee': oee,
        }
    return hasil
