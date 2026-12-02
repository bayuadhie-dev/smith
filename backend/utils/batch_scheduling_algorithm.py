"""Perhitungan batch produksi — alat hitung untuk PPIC, bukan penjadwal otomatis.

Sampai 2026-12-02 modul ini berisi run_generate_replan(): satu tombol yang
menghapus seluruh batch draft lalu menyusunnya ulang sendiri untuk semua mesin.
Desain itu salah dan dicabut atas permintaan produksi: yang menentukan kapan
sebuah batch pindah ke batch baru adalah PPIC, bukan sistem.

Yang tinggal di sini adalah angka-angka yang dipakai PPIC untuk memutuskan:
ukuran batch dari resep, kapasitas mesin per shift dari kalender, dan
perbandingan keduanya. Sistem mengusulkan, PPIC yang memutuskan baris demi
baris lewat buat_batch_manual().
"""
from datetime import timedelta, datetime, time
from decimal import Decimal, ROUND_HALF_UP

from models import db
from models.production import WorkOrder, Machine
from models.batch_scheduling import ProductionRecipe, ProductionBatch
from routes.batch_scheduling import resolve_effective_calendar
from utils.timezone import get_local_today

MAKS_HARI_USULAN = 60       # jangkauan usulan ke depan; cukup untuk 2 bulan rencana
MONTH_LETTER = {m: chr(ord('A') + m - 1) for m in range(1, 13)}

# Status batch yang dianggap "sudah memesan tempat": apa pun kecuali dibatalkan.
# Beda dengan desain lama, batch draft TIDAK lagi dianggap bisa dibuang - draft
# sekarang berarti "sudah diputuskan PPIC, belum di-approve".
STATUS_MEMESAN = ('draft', 'approved', 'in_progress', 'completed')


def _batch_number(machine_number, sequence_in_shift, shift_number, d):
    return f"{machine_number}{sequence_in_shift}{shift_number} {d.day}{MONTH_LETTER[d.month]} {d.year % 100:02d}"


def _dec(v):
    return Decimal(str(v or 0))


def _bulat2(v):
    return float(_dec(v).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def jam_untuk_qty(recipe, qty):
    """Lama produksi qty tertentu di resep ini, dalam jam."""
    rate = _dec(recipe.rate_per_hour)
    if rate <= 0:
        return 0.0
    return float(_dec(qty) / rate)


def qty_sudah_dibatch(work_order_id):
    """Qty SPK yang sudah tertutup batch (selain yang dibatalkan)."""
    total = db.session.query(db.func.coalesce(db.func.sum(ProductionBatch.planned_qty), 0)).filter(
        ProductionBatch.work_order_id == work_order_id,
        ProductionBatch.status.in_(STATUS_MEMESAN),
    ).scalar()
    return _dec(total)


def _jam_terpakai_per_shift(machine_id, tanggal_awal, tanggal_akhir):
    """Jam yang sudah dipesan batch lain per (tanggal, shift) di satu mesin."""
    batches = ProductionBatch.query.filter(
        ProductionBatch.machine_id == machine_id,
        ProductionBatch.status.in_(STATUS_MEMESAN),
        ProductionBatch.scheduled_date.isnot(None),
        ProductionBatch.scheduled_date >= tanggal_awal,
        ProductionBatch.scheduled_date <= tanggal_akhir,
    ).all()
    terpakai = {}
    urutan = {}
    for b in batches:
        kunci = (b.scheduled_date, b.shift_number)
        if b.recipe:
            terpakai[kunci] = terpakai.get(kunci, 0.0) + jam_untuk_qty(b.recipe, b.planned_qty)
        urutan[kunci] = max(urutan.get(kunci, 0), b.sequence_in_shift or 0)
    return terpakai, urutan


def slot_kerja(machine_id, mulai, maks_hari=MAKS_HARI_USULAN, shift_mulai=1):
    """Daftar (tanggal, shift, kapasitas_jam) hari kerja mesin ini, urut waktu."""
    slot = []
    tanggal = mulai
    for hari in range(maks_hari):
        kal = resolve_effective_calendar(machine_id, tanggal)
        if kal['is_working_day'] and kal['shift_count']:
            jam = float(kal['shift_duration_hours'] or 0)
            for shift in range(1, kal['shift_count'] + 1):
                if hari == 0 and shift < shift_mulai:
                    continue
                slot.append({'tanggal': tanggal, 'shift': shift, 'kapasitas_jam': jam})
        tanggal += timedelta(days=1)
    return slot


def rentang_batch(machine_id, tanggal, shift, jam, maks_hari=MAKS_HARI_USULAN):
    """Daftar (tanggal, shift) yang dilalui batch yang mulai di sini.

    Satu batch boleh berjalan melewati batas shift - resep nyata di pabrik ini
    ada yang 12,07 jam per batch sementara 1 shift 8 jam. Dipakai juga oleh
    dropdown batch di layar input produksi shift: shift kedua harus bisa
    memilih batch yang mulainya di shift pertama.
    """
    slot = slot_kerja(machine_id, tanggal, maks_hari, shift)
    if not slot:
        return [(tanggal, shift)]
    lalu = []
    butuh = jam
    for s in slot:
        lalu.append((s['tanggal'], s['shift']))
        butuh -= s['kapasitas_jam']
        if butuh <= 1e-9:
            break
    return lalu


def akhir_batch(machine_id, tanggal, shift, jam, maks_hari=MAKS_HARI_USULAN):
    """(tanggal, shift) tempat batch yang mulai di sini selesai."""
    return rentang_batch(machine_id, tanggal, shift, jam, maks_hari)[-1]


def resep_terpilih(work_order, recipe_id=None):
    """Resep yang dipakai SPK ini: yang diminta, atau bawaan produk+mesinnya."""
    if recipe_id:
        return ProductionRecipe.query.get(recipe_id)
    if not work_order.machine_id:
        return None
    return ProductionRecipe.query.filter_by(
        product_id=work_order.product_id, machine_id=work_order.machine_id, is_active=True
    ).order_by(ProductionRecipe.is_default.desc(), ProductionRecipe.id.desc()).first()


def periksa_kesiapan(work_order, recipe=None):
    """(siap, sebab) — kenapa SPK ini belum bisa dibuatkan batch.

    Sebab paling sering (kejadian nyata 2026-12-02): produknya punya resep tapi
    tidak satu pun ditandai bawaan, sehingga pembuat SPK tidak punya mesin untuk
    diisikan, dan SPK-nya tidak bisa dihitung batch-nya sama sekali.
    """
    if not work_order.machine_id:
        punya = ProductionRecipe.query.filter_by(product_id=work_order.product_id,
                                                 is_active=True).count()
        bawaan = ProductionRecipe.query.filter_by(product_id=work_order.product_id,
                                                  is_active=True, is_default=True).count()
        if punya and not bawaan:
            return False, ('Produk ini punya resep, tapi belum ada yang ditandai bawaan — '
                           'centang "Jadikan default untuk produk ini" pada salah satu resepnya, '
                           'lalu isi mesin di SPK ini.')
        if not punya:
            return False, 'Produk ini belum punya resep produksi sama sekali.'
        return False, 'SPK ini belum diisi mesinnya.'

    mesin = Machine.query.get(work_order.machine_id)
    recipe = recipe or resep_terpilih(work_order)
    if not recipe:
        nama = mesin.code if mesin else f'#{work_order.machine_id}'
        return False, f'Belum ada resep aktif untuk produk ini di mesin {nama}.'
    if _dec(recipe.batch_size) <= 0:
        return False, 'Ukuran batch di resepnya masih 0 — isi dulu di Resep & Kalender Batch.'
    if _dec(recipe.rate_per_hour) <= 0:
        return False, 'Kecepatan per jam di resepnya masih 0 — isi dulu di Resep & Kalender Batch.'
    if not mesin or not mesin.machine_number:
        nama = mesin.code if mesin else f'#{work_order.machine_id}'
        return False, f'Mesin {nama} belum punya nomor mesin — nomor batch disusun dari nomor itu.'
    return True, None


def ringkas_spk(work_order):
    """Baris daftar "SPK menunggu batch": sisa qty + siap/tidaknya beserta sebab."""
    recipe = resep_terpilih(work_order)
    siap, sebab = periksa_kesiapan(work_order, recipe)
    sudah = qty_sudah_dibatch(work_order.id)
    total = _dec(work_order.quantity)
    mesin = Machine.query.get(work_order.machine_id) if work_order.machine_id else None
    return {
        'work_order_id': work_order.id,
        'wo_number': work_order.wo_number,
        'product_id': work_order.product_id,
        'product_code': work_order.product.code if work_order.product else None,
        'product_name': work_order.product.name if work_order.product else None,
        'uom': work_order.uom,
        'status': work_order.status,
        'required_date': work_order.required_date.isoformat() if work_order.required_date else None,
        'machine_id': work_order.machine_id,
        'machine_code': mesin.code if mesin else None,
        'machine_name': mesin.name if mesin else None,
        'recipe_id': recipe.id if recipe else None,
        'batch_size': float(recipe.batch_size) if recipe else None,
        'rate_per_hour': float(recipe.rate_per_hour) if recipe else None,
        'qty_total': float(total),
        'qty_sudah_dibatch': float(sudah),
        'qty_sisa': float(total - sudah),
        'siap': siap,
        'sebab': sebab,
    }


def daftar_spk_menunggu():
    """SPK aktif yang masih punya qty belum dibuatkan batch — termasuk yang
    belum bisa, supaya layarnya menerangkan dan bukan sekadar kosong."""
    semua = WorkOrder.query.filter(
        WorkOrder.status.notin_(['cancelled', 'completed']),
    ).order_by(WorkOrder.required_date.is_(None), WorkOrder.required_date,
               WorkOrder.id.desc()).all()
    hasil = []
    for wo in semua:
        baris = ringkas_spk(wo)
        if baris['qty_sisa'] > 0:
            hasil.append(baris)
    return hasil


def hitung_usulan(work_order, recipe=None, mulai=None, shift_mulai=1, maks_hari=MAKS_HARI_USULAN):
    """Usulan pembagian batch — MENGHITUNG SAJA, tidak menulis apa pun ke basis data.

    Perbandingan yang diminta PPIC: qty sisa SPK dibagi ukuran batch resep
    (berapa batch), lalu lama 1 batch dibanding jam satu shift mesin (berapa
    batch muat per shift). Baris usulannya boleh diubah PPIC sebelum dibuat.
    """
    recipe = recipe or resep_terpilih(work_order)
    siap, sebab = periksa_kesiapan(work_order, recipe)
    if not siap:
        return {'siap': False, 'sebab': sebab, 'usulan': [], 'shift': [], 'catatan': []}

    mesin = Machine.query.get(recipe.machine_id)
    mulai = mulai or get_local_today()
    batch_size = _dec(recipe.batch_size)
    rate = _dec(recipe.rate_per_hour)
    jam_batch = float(batch_size / rate)

    total = _dec(work_order.quantity)
    sudah = qty_sudah_dibatch(work_order.id)
    sisa = total - sudah

    satuan = work_order.uom or (work_order.product.primary_uom if work_order.product else '')

    if sisa <= 0:
        return {
            'siap': True, 'sebab': None, 'usulan': [], 'shift': [],
            'work_order_id': work_order.id, 'wo_number': work_order.wo_number,
            'qty_total': float(total), 'qty_sudah_dibatch': float(sudah), 'qty_sisa': 0,
            'jumlah_batch': 0, 'jam_per_batch': _bulat2(jam_batch),
            'batch_size': float(batch_size), 'rate_per_hour': float(rate), 'uom': satuan,
            'catatan': ['Seluruh qty SPK ini sudah tertutup batch.'],
            'recipe_id': recipe.id, 'machine_id': mesin.id, 'machine_code': mesin.code,
        }

    # Berapa batch: pembagian qty sisa terhadap ukuran batch. Batch terakhir
    # boleh lebih kecil - itu sisa pembagiannya, bukan kesalahan.
    batch_penuh = int(sisa // batch_size)
    sisa_terakhir = sisa - (batch_penuh * batch_size)
    ukuran = [batch_size] * batch_penuh + ([sisa_terakhir] if sisa_terakhir > 0 else [])

    slot = slot_kerja(mesin.id, mulai, maks_hari, shift_mulai)
    akhir = slot[-1]['tanggal'] if slot else mulai
    terpakai, urutan = _jam_terpakai_per_shift(mesin.id, mulai, akhir)

    # Kapasitas sisa tiap slot, lalu batch ditaruh berurutan memakannya.
    # Satu batch BOLEH berjalan melewati batas shift: resep nyata di pabrik ini
    # ada yang 12,07 jam per batch sementara 1 shift 8 jam (Octenic di MC 7),
    # jadi aturan "tidak boleh lewat shift" akan membuatnya tidak pernah bisa
    # ditempatkan sama sekali. Yang dicatat sebagai jadwal batch adalah shift
    # tempat dia MULAI; selesainya ikut dilaporkan.
    sisa_jam = [s['kapasitas_jam'] - terpakai.get((s['tanggal'], s['shift']), 0.0) for s in slot]
    mulai_di = [0] * len(slot)              # jumlah batch baru yang mulai di slot ini
    qty_di = [0.0] * len(slot)

    usulan = []
    i = 0                                   # indeks ukuran batch berikutnya
    idx = 0                                 # slot yang sedang diisi
    while i < len(ukuran):
        while idx < len(slot) and sisa_jam[idx] <= 1e-9:
            idx += 1
        if idx >= len(slot):
            break
        awal_slot = slot[idx]
        kunci_awal = (awal_slot['tanggal'], awal_slot['shift'])
        jam_ini = jam_untuk_qty(recipe, ukuran[i])

        # Makan kapasitas maju dari slot ini sampai jamnya terpenuhi.
        butuh = jam_ini
        j = idx
        habis = False
        while butuh > 1e-9:
            if j >= len(slot):
                habis = True
                break
            ambil = min(sisa_jam[j], butuh)
            sisa_jam[j] -= ambil
            butuh -= ambil
            if butuh > 1e-9:
                j += 1
        if habis:
            break

        seq = urutan.get(kunci_awal, 0) + 1
        urutan[kunci_awal] = seq
        akhir_slot = slot[min(j, len(slot) - 1)]
        mulai_di[idx] += 1
        qty_di[idx] += float(ukuran[i])
        usulan.append({
            'urut': len(usulan) + 1,
            'planned_qty': float(ukuran[i]),
            'scheduled_date': awal_slot['tanggal'].isoformat(),
            'shift_number': awal_slot['shift'],
            'jam': _bulat2(jam_ini),
            'selesai_tanggal': akhir_slot['tanggal'].isoformat(),
            'selesai_shift': akhir_slot['shift'],
            'lewat_shift': (akhir_slot['tanggal'], akhir_slot['shift']) != kunci_awal,
            'batch_number': _batch_number(mesin.machine_number, seq, awal_slot['shift'],
                                          awal_slot['tanggal']),
            'lewat_tenggat': bool(work_order.required_date
                                  and akhir_slot['tanggal'] > work_order.required_date),
        })
        i += 1
        idx = j

    rincian_shift = []
    for n, s in enumerate(slot):
        kunci = (s['tanggal'], s['shift'])
        dipakai_lama = terpakai.get(kunci, 0.0)
        if not mulai_di[n] and not dipakai_lama and sisa_jam[n] >= s['kapasitas_jam'] - 1e-9:
            continue
        rincian_shift.append({
            'tanggal': s['tanggal'].isoformat(),
            'shift': s['shift'],
            'kapasitas_jam': _bulat2(s['kapasitas_jam']),
            'jam_terpakai_batch_lain': _bulat2(dipakai_lama),
            'batch_baru': mulai_di[n],
            'qty_baru': _bulat2(qty_di[n]),
            'jam_sisa': _bulat2(max(sisa_jam[n], 0.0)),
        })

    belum_tertampung = len(ukuran) - i

    # Kapasitas mesin per shift memakai pola shift hari pertama yang kerja -
    # itu angka yang dibaca PPIC, bukan rata-rata seluruh jangkauan.
    jam_shift = slot[0]['kapasitas_jam'] if slot else 0.0
    qty_per_shift = float(_dec(jam_shift) * rate)
    batch_per_shift = (jam_shift / jam_batch) if jam_batch > 0 else 0

    catatan = [
        f'1 batch = {float(batch_size):,.0f} {satuan}, kecepatan {float(rate):,.0f} {satuan}/jam '
        f'→ {_bulat2(jam_batch):.2f} jam per batch.',
    ]
    if jam_shift:
        if batch_per_shift >= 1:
            catatan.append(
                f'1 shift = {_bulat2(jam_shift):.0f} jam → kapasitas {qty_per_shift:,.0f} {satuan} '
                f'= {batch_per_shift:.2f} batch, jadi {int(batch_per_shift)} batch utuh per shift.'
            )
        else:
            # Kejadian nyata: Octenic di MC 7, 1 batch 12,07 jam vs shift 8 jam.
            catatan.append(
                f'1 batch ({_bulat2(jam_batch):.2f} jam) lebih panjang dari 1 shift '
                f'({_bulat2(jam_shift):.0f} jam, kapasitas {qty_per_shift:,.0f} {satuan}) — '
                f'1 batch memakai {1 / batch_per_shift:.2f} shift dan berjalan melewati '
                f'batas shift.'
            )
    # Kecepatan resep dibanding kapasitas terpasang mesin - supaya PPIC melihat
    # kalau resepnya dijadwalkan jauh di bawah kemampuan mesinnya.
    from utils.machine_capacity import efisiensi_resep
    for r in efisiensi_resep(mesin):
        if r['recipe_id'] == recipe.id and r['efisiensi'] is not None:
            catatan.append(
                f'Kecepatan resep ini {r["efisiensi"]:.2f}% dari kapasitas terpasang '
                f'{mesin.code} ({float(mesin.capacity_per_hour):,.0f} {satuan}/jam).'
            )
            break

    catatan.append(
        f'Sisa SPK {float(sisa):,.0f} {satuan} ÷ {float(batch_size):,.0f} = {len(ukuran)} batch'
        + (f' (batch terakhir {float(sisa_terakhir):,.0f} {satuan}).' if sisa_terakhir > 0 else '.')
    )
    if belum_tertampung:
        catatan.append(f'{belum_tertampung} batch belum kebagian slot dalam {maks_hari} hari ke depan — '
                       'periksa kalender mesin atau pindahkan sebagian ke mesin lain.')

    return {
        'siap': True, 'sebab': None,
        'work_order_id': work_order.id, 'wo_number': work_order.wo_number,
        'product_code': work_order.product.code if work_order.product else None,
        'product_name': work_order.product.name if work_order.product else None,
        'required_date': work_order.required_date.isoformat() if work_order.required_date else None,
        'recipe_id': recipe.id, 'machine_id': mesin.id, 'machine_code': mesin.code,
        'machine_name': mesin.name, 'machine_number': mesin.machine_number,
        'uom': satuan,
        'batch_size': float(batch_size), 'rate_per_hour': float(rate),
        'jam_per_batch': _bulat2(jam_batch),
        'jam_per_shift': _bulat2(jam_shift),
        'qty_per_shift': _bulat2(qty_per_shift),
        'batch_per_shift': _bulat2(batch_per_shift),
        'batch_utuh_per_shift': int(batch_per_shift),
        'qty_total': float(total), 'qty_sudah_dibatch': float(sudah), 'qty_sisa': float(sisa),
        'jumlah_batch': len(ukuran),
        'qty_batch_terakhir': float(sisa_terakhir) if sisa_terakhir > 0 else None,
        'belum_tertampung': belum_tertampung,
        'usulan': usulan,
        'shift': rincian_shift,
        'catatan': catatan,
    }


def buat_batch_manual(work_order, baris, user_id, recipe_id=None):
    """Buat batch dari baris yang sudah diputuskan PPIC.

    Satu-satunya jalan batch lahir. Mengembalikan (batch, peringatan) atau
    melemparkan ValueError dengan pesan yang bisa dibaca orang produksi.
    """
    recipe = resep_terpilih(work_order, recipe_id)
    siap, sebab = periksa_kesiapan(work_order, recipe)
    if not siap:
        raise ValueError(sebab)
    if not baris:
        raise ValueError('Belum ada baris batch yang dipilih.')

    mesin = Machine.query.get(recipe.machine_id)
    batch_size = _dec(recipe.batch_size)
    sisa = _dec(work_order.quantity) - qty_sudah_dibatch(work_order.id)

    bersih = []
    for n, b in enumerate(baris, start=1):
        qty = _dec(b.get('planned_qty'))
        if qty <= 0:
            raise ValueError(f'Baris {n}: quantity batch harus lebih dari 0.')
        if qty > batch_size:
            raise ValueError(f'Baris {n}: quantity {float(qty):,.0f} melebihi ukuran batch resep '
                             f'({float(batch_size):,.0f}). Pecah jadi dua batch.')
        tanggal = b.get('scheduled_date')
        if isinstance(tanggal, str):
            tanggal = datetime.strptime(tanggal, '%Y-%m-%d').date()
        if not tanggal:
            raise ValueError(f'Baris {n}: tanggal batch belum diisi.')
        shift = int(b.get('shift_number') or 0)
        if shift <= 0:
            raise ValueError(f'Baris {n}: shift batch belum diisi.')
        kal = resolve_effective_calendar(mesin.id, tanggal)
        if not kal['is_working_day'] or not kal['shift_count']:
            raise ValueError(f'Baris {n}: {tanggal:%d-%m-%Y} bukan hari kerja mesin {mesin.code}.')
        if shift > kal['shift_count']:
            raise ValueError(f'Baris {n}: mesin {mesin.code} hanya jalan {kal["shift_count"]} shift '
                             f'pada {tanggal:%d-%m-%Y}, shift {shift} tidak ada.')
        bersih.append({'qty': qty, 'tanggal': tanggal, 'shift': shift,
                       'nomor': (b.get('batch_number') or '').strip()})

    total_baru = sum(b['qty'] for b in bersih)
    if total_baru > sisa:
        raise ValueError(f'Total batch {float(total_baru):,.0f} melebihi sisa SPK '
                         f'{float(sisa):,.0f}. Kurangi dulu quantity-nya.')

    bersih.sort(key=lambda b: (b['tanggal'], b['shift']))
    awal = bersih[0]['tanggal']
    akhir = bersih[-1]['tanggal']
    jam_lama, urutan = _jam_terpakai_per_shift(mesin.id, awal, akhir)

    dibuat = []
    peringatan = []
    jam_per_shift = {}
    total_jam = 0.0
    for b in bersih:
        kunci = (b['tanggal'], b['shift'])
        seq = urutan.get(kunci, 0) + 1
        urutan[kunci] = seq
        nomor = b['nomor'] or _batch_number(mesin.machine_number, seq, b['shift'], b['tanggal'])
        if ProductionBatch.query.filter_by(batch_number=nomor).first():
            raise ValueError(f'Nomor batch "{nomor}" sudah dipakai. Muat ulang halaman lalu coba lagi.')
        jam = jam_untuk_qty(recipe, b['qty'])
        total_jam += jam
        jam_per_shift[kunci] = jam_per_shift.get(kunci, 0.0) + jam
        tgl_akhir, _ = akhir_batch(mesin.id, b['tanggal'], b['shift'], jam)
        lewat = bool(work_order.required_date and tgl_akhir > work_order.required_date)
        if lewat:
            peringatan.append(f'Batch {nomor} selesai setelah tanggal dibutuhkan SPK '
                              f'({work_order.required_date:%d-%m-%Y}).')
        batch = ProductionBatch(
            batch_number=nomor,
            work_order_id=work_order.id,
            machine_id=mesin.id,
            recipe_id=recipe.id,
            scheduled_date=b['tanggal'],
            shift_number=b['shift'],
            sequence_in_shift=seq,
            planned_qty=b['qty'],
            realized_qty=0,
            # Kalender tidak menyimpan jam mulai shift, jadi datetime di sini
            # hanya penanda tanggal mulai/selesai (midnight anchor), bukan jam
            # presisi. Tanggal selesai bisa beda kalau batch melewati shift.
            planned_start_datetime=datetime.combine(b['tanggal'], time.min),
            planned_end_datetime=datetime.combine(tgl_akhir, time.min),
            status='draft',
            is_over_capacity_warning=lewat,
            created_by=user_id,
        )
        db.session.add(batch)
        dibuat.append(batch)

    # Shift yang terisi lebih dari jam shiftnya bukan kesalahan: produksinya
    # menerus ke shift berikutnya, dan resep di pabrik ini ada yang satu
    # batch-nya saja 12,07 jam sementara shift 8 jam. Dikatakan apa adanya.
    for kunci, jam in sorted(jam_per_shift.items()):
        kal = resolve_effective_calendar(mesin.id, kunci[0])
        kapasitas = float(kal['shift_duration_hours'] or 0)
        total = jam + jam_lama.get(kunci, 0.0)
        if kapasitas and total > kapasitas + 1e-9:
            peringatan.append(
                f'{kunci[0]:%d-%m-%Y} shift {kunci[1]}: terisi {_bulat2(total):.2f} jam dari '
                f'kapasitas {_bulat2(kapasitas):.2f} jam — produksinya menerus ke shift berikutnya.'
            )

    # Kapasitas mesin yang masih bebas di rentang tanggal yang dipilih. Hanya
    # diperingatkan, tidak ditolak: PPIC kadang sengaja menumpuk lalu menambah
    # jam lembur di luar sistem.
    bebas = 0.0
    for sl in slot_kerja(mesin.id, awal, (akhir - awal).days + 1):
        bebas += max(sl['kapasitas_jam'] - jam_lama.get((sl['tanggal'], sl['shift']), 0.0), 0.0)
    if bebas and total_jam > bebas + 1e-9:
        peringatan.append(
            f'Butuh {_bulat2(total_jam):.2f} jam, kapasitas mesin {mesin.code} yang masih bebas '
            f'pada {awal:%d-%m} s/d {akhir:%d-%m} hanya {_bulat2(bebas):.2f} jam — '
            'sebagian batch akan berjalan melewati tanggal terakhir.'
        )

    db.session.flush()
    return dibuat, peringatan
