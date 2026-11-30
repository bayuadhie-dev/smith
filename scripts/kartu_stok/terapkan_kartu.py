#!/usr/bin/env python3
"""Memasukkan kartu stok tulis tangan gudang ke sistem.

Gudang Fengsheng memegang kartu stok manual per bahan (batu bara, rayon,
polyester): tanggal, masuk, keluar, saldo, keterangan. Barang datangnya sudah
tercatat di sistem lewat penerimaan, tapi PEMAKAIANNYA belum - jadi saldo
sistem lebih besar daripada saldo buku gudang.

Baris kartu bisa berupa pemasukan, pengeluaran, atau PEMINDAHAN antar gudang
(`ke_lokasi`) - bahan trial spunlace memang dipindah dulu dari Gudang Bahan Baku
ke Gudang Spunlace, baru dipakai di sana lewat input produksi.

Skrip ini memindahkan baris pemakaian/pemasukan itu apa adanya:
- mengurangi (atau menambah) batch yang DISEBUT di kartu, bukan batch mana pun
  yang kebetulan paling tua. Kartu menyebut nomor bal yang diambil, dan itu
  yang harus dipercaya;
- mencatat mutasinya bertanggal kejadian, bukan tanggal pemasukan data;
- menolak seluruh berkas kalau ada satu baris saja yang stoknya tidak cukup,
  supaya tidak ada kartu yang masuk setengah.

Pakai:
    python3 scripts/kartu_stok/terapkan_kartu.py scripts/kartu_stok/rayon.json
    python3 scripts/kartu_stok/terapkan_kartu.py ... --terapkan     # benar-benar menulis

Tanpa `--terapkan` skrip hanya menghitung dan menampilkan hasilnya.

SATU KARTU SEKALI JALAN. Skrip ini tidak tahu baris mana yang sudah pernah
masuk, jadi menjalankannya dua kali dengan `--terapkan` akan mencatat mutasi
yang sama dua kali. Uji cobanya dulu, baca hasilnya, baru terapkan.
"""
import argparse
import json
import pathlib
import sys
from datetime import datetime

AKAR = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(AKAR / 'backend'))


def muat(berkas):
    isi = json.loads(pathlib.Path(berkas).read_text())
    for baris in isi['baris']:
        baris['tanggal_obj'] = datetime.fromisoformat(baris['tanggal'])
    return isi


def jalankan(berkas, terapkan, username):
    from app import create_app
    from models import db
    from models.product import Material
    from models.user import User
    from models.warehouse import Inventory
    from utils.inventory_helpers import record_inventory_transaction

    kartu = muat(berkas)
    app = create_app()
    with app.app_context():
        user = User.query.filter_by(username=username).first()
        if not user:
            raise SystemExit(f'Pengguna {username} tidak ada')
        bahan = Material.query.filter_by(code=kartu['kode_barang']).first()
        if not bahan:
            raise SystemExit(f"Bahan {kartu['kode_barang']} tidak ada di master")

        print(f"Kartu {kartu['judul']}  ->  {bahan.code} {bahan.name} ({bahan.primary_uom})")
        # Baris pemasukan boleh menciptakan baris stok baru (kartu batu bara:
        # barangnya belum pernah berstok di sistem karena dulu tercatat sebagai
        # barang non-persediaan). Lokasinya disebut di berkas kartu.
        from models.warehouse import WarehouseLocation

        def _lokasi(kode):
            if not kode:
                return None
            lok = WarehouseLocation.query.filter_by(location_code=kode).first()
            if not lok:
                raise SystemExit(f'Lokasi {kode} tidak ada')
            return lok.id

        lokasi_id = _lokasi(kartu.get('lokasi'))
        # Satu batch bisa punya baris stok di lebih dari satu gudang (bahan trial
        # ada di Gudang Bahan Baku DAN Gudang Spunlace). Tanpa menyebut gudang
        # asal, skrip bisa memotong baris yang salah - jadi kartu yang mengambil
        # dari gudang tertentu wajib menyebutnya.
        asal_id = _lokasi(kartu.get('lokasi_asal'))
        jenis_referensi = kartu.get('jenis_referensi') or 'kartu_stok_manual'

        rencana, kurang = [], []
        # Saldo per batch dihitung BERJALAN sepanjang kartu, bukan dibaca ulang
        # dari basis data tiap baris. Kartu batu bara mulai dari nol: pemakaian
        # 4 November baru masuk akal setelah pemasukan 30 Oktober di baris
        # sebelumnya - kalau tiap baris diadu ke basis data, pemakaiannya
        # ditolak karena batchnya "belum ada".
        saldo, baris_stok = {}, {}
        for baris in kartu['baris']:
            batch = baris['batch']
            masuk = float(baris.get('masuk') or 0)
            keluar = float(baris.get('keluar') or 0)
            if batch not in saldo:
                q_stok = Inventory.query.filter_by(material_id=bahan.id, batch_number=batch or None)
                if asal_id:
                    q_stok = q_stok.filter_by(location_id=asal_id)
                stok = q_stok.first()
                baris_stok[batch] = stok
                saldo[batch] = float(stok.quantity_on_hand or 0) if stok else 0.0
                if not stok and not masuk:
                    kurang.append(f"{baris['tanggal']}: batch {batch or '(tanpa batch)'} tidak ada di stok sistem")
                    continue
                if not stok and not lokasi_id:
                    kurang.append(f"{baris['tanggal']}: batch {batch or '(tanpa batch)'} belum ada stoknya "
                                  f"dan kartu tidak menyebut lokasi gudang")
                    continue
            saldo[batch] += masuk - keluar
            if saldo[batch] < -1e-6:
                kurang.append(f"{baris['tanggal']}: batch {batch or '(tanpa batch)'} kurang "
                              f"{abs(saldo[batch]):,.2f} {bahan.primary_uom}")
            rencana.append((baris, baris_stok.get(batch), masuk, keluar, saldo[batch]))

        for baris, _stok, masuk, keluar, sisa in rencana:
            gerak = f"+{masuk:,.2f}" if masuk else f"-{keluar:,.2f}"
            tujuan = f" -> {baris['ke_lokasi']}" if baris.get('ke_lokasi') else ''
            print(f"  {baris['tanggal']}  {(baris['batch'] or '(tanpa batch)'):<34s} {gerak:>12s}  sisa batch {sisa:>10,.2f}"
                  f"{tujuan}   {baris.get('catatan') or ''}")

        if kurang:
            print('\nTIDAK DITERAPKAN - ada baris yang tidak cocok dengan stok sistem:')
            for k in kurang:
                print('  -', k)
            return 1

        total_keluar = sum(float(b.get('keluar') or 0) for b in kartu['baris'])
        total_masuk = sum(float(b.get('masuk') or 0) for b in kartu['baris'])
        # Kartu gudang mencatat saldo GUDANG ASALNYA. Untuk baris pemindahan,
        # barangnya tidak hilang - cuma pindah gudang - jadi membandingkan
        # kartu dengan stok SELURUH gudang akan selalu meleset sebanyak yang
        # dipindahkan. Yang dihitung di sini stok di gudang asal saja.
        lokasi_asal = {r[1].location_id for r in rencana if r[1] is not None}
        if lokasi_id:
            lokasi_asal.add(lokasi_id)
        q = db.session.query(db.func.coalesce(db.func.sum(Inventory.quantity_on_hand), 0)).filter(
            Inventory.material_id == bahan.id)
        if lokasi_asal:
            q = q.filter(Inventory.location_id.in_(lokasi_asal))
        sekarang = float(q.scalar() or 0)
        sesudah = sekarang + total_masuk - total_keluar
        dipindah = sum(float(b.get('keluar') or 0) for b in kartu['baris'] if b.get('ke_lokasi'))
        print(f"\n  stok gudang asal sekarang : {sekarang:,.2f} {bahan.primary_uom}")
        print(f"  masuk / keluar kartu      : +{total_masuk:,.2f} / -{total_keluar:,.2f}"
              + (f"  (termasuk {dipindah:,.2f} pindah gudang)" if dipindah else ''))
        print(f"  stok gudang asal sesudah  : {sesudah:,.2f} {bahan.primary_uom}")
        if 'saldo_akhir_kartu' in kartu:
            selisih = sesudah - float(kartu['saldo_akhir_kartu'])
            tanda = 'COCOK' if abs(selisih) < 0.005 else f'SELISIH {selisih:+,.2f}'
            print(f"  saldo akhir di kartu      : {float(kartu['saldo_akhir_kartu']):,.2f}  -> {tanda}")
            if abs(selisih) >= 0.005:
                print('\nTIDAK DITERAPKAN - hasilnya tidak sama dengan saldo yang ditulis gudang.')
                return 1

        if not terapkan:
            print('\n(uji coba saja - tambahkan --terapkan untuk menulis)')
            return 0

        dibuat = {}
        for baris, stok, masuk, keluar, _sisa in rencana:
            selisih = masuk - keluar
            batch = baris['batch']
            if stok is None:
                # Satu baris stok per batch, dipakai ulang untuk baris kartu
                # berikutnya - tanpa ini tiap baris membuat baris stok sendiri.
                stok = dibuat.get(batch)
            if stok is None:
                stok = Inventory(material_id=bahan.id, location_id=lokasi_id,
                                 batch_number=batch or None,
                                 quantity_on_hand=0, quantity_available=0,
                                 stock_status='available', is_active=True)
                db.session.add(stok)
                db.session.flush()
                dibuat[batch] = stok
            stok.quantity_on_hand = float(stok.quantity_on_hand or 0) + selisih
            stok.quantity_available = float(stok.quantity_available or 0) + selisih
            # Pemindahan: barangnya tidak hilang, pindah gudang. Baris stok di
            # gudang tujuan dibuat kalau belum ada, dan mutasinya mencatat dua
            # ujungnya sekaligus (dari mana, ke mana).
            tujuan = None
            if baris.get('ke_lokasi'):
                from models.warehouse import WarehouseLocation
                lok_tujuan = WarehouseLocation.query.filter_by(location_code=baris['ke_lokasi']).first()
                if not lok_tujuan:
                    raise SystemExit(f"Lokasi tujuan {baris['ke_lokasi']} tidak ada")
                tujuan = Inventory.query.filter_by(material_id=bahan.id, location_id=lok_tujuan.id,
                                                   batch_number=baris['batch'] or None).first()
                if not tujuan:
                    tujuan = Inventory(material_id=bahan.id, location_id=lok_tujuan.id,
                                       batch_number=baris['batch'] or None,
                                       quantity_on_hand=0, quantity_available=0,
                                       stock_status='available', is_active=True)
                    db.session.add(tujuan)
                    db.session.flush()
                tujuan.quantity_on_hand = float(tujuan.quantity_on_hand or 0) + keluar
                tujuan.quantity_available = float(tujuan.quantity_available or 0) + keluar

            ciri = dict(material_id=bahan.id, batch_number=baris['batch'],
                        reference_type=jenis_referensi,
                        reference_number=kartu.get('referensi') or 'KARTU-GUDANG',
                        notes=baris.get('catatan') or kartu['judul'],
                        transaction_date=baris['tanggal_obj'], created_by=user.id)
            if tujuan is not None:
                # Pemindahan ditulis DUA baris: keluar dari asal, masuk ke tujuan.
                # Satu baris 'out' saja membuat saldo berjalan di laporan mutasi
                # menyusut seolah barangnya hilang, padahal cuma pindah gudang.
                record_inventory_transaction(transaction_type='transfer_out', direction='out',
                                             quantity=keluar, from_location_id=stok.location_id,
                                             to_location_id=tujuan.location_id, **ciri)
                record_inventory_transaction(transaction_type='transfer_in', direction='in',
                                             quantity=keluar, from_location_id=stok.location_id,
                                             to_location_id=tujuan.location_id, **ciri)
            else:
                record_inventory_transaction(
                    transaction_type='stock_in' if masuk else 'stock_out',
                    direction='in' if masuk else 'out',
                    quantity=masuk or keluar,
                    to_location_id=stok.location_id if masuk else None,
                    from_location_id=None if masuk else stok.location_id,
                    **ciri)
        db.session.commit()
        print(f"\nSelesai: {len(rencana)} mutasi dicatat.")
        return 0


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('berkas')
    p.add_argument('--terapkan', action='store_true', help='tulis ke basis data')
    p.add_argument('--user', default='admin', help='pencatat mutasi (bawaan: admin)')
    a = p.parse_args()
    raise SystemExit(jalankan(a.berkas, a.terapkan, a.user))
