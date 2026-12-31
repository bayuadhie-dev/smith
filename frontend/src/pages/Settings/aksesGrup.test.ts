import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { susunBagian } from './AksesGrup'

// Server yang menentukan hak per submenu; di sini semua submenu dianggap punya ketujuhnya.
const submenu = JSON.parse(readFileSync(resolve(process.cwd(), '../backend/utils/akses_katalog.json'), 'utf8'))
  .map((s: any) => ({ ...s, hak: ['lihat', 'buat', 'ubah', 'hapus', 'setujui', 'proses', 'cetak'] }))
const katalog = { submenu, khusus: [{ hak: 'harga.lihat', nama: 'Melihat harga' }] }
const MODUL = ['Perusahaan', 'Buku Besar', 'Kas/Bank & Keuangan', 'Penjualan', 'Pembelian', 'Persediaan', 'Produk', 'Produksi', 'Kontrol Mutu', 'Pengiriman',
  'Aset Tetap', 'Perawatan', 'Kepegawaian', 'Riset (R&D)', 'Kendali Dokumen']

describe('Akses Grup', () => {
  it('menampilkan setiap hak di katalog tepat sekali', () => {
    const tampil = MODUL.flatMap((m) => susunBagian(katalog, m, '')).flatMap(([, b]) => b.flatMap((x) => Object.values(x.kolom)))
    const semua = submenu.flatMap((s: any) => s.hak.map((h: string) => `${s.kunci}|${h}`)).concat('khusus|harga.lihat')
    expect([...tampil].sort()).toEqual([...semua].sort())
  })
  it('hak cetak berdiri di bagian Akses Cetakan pada kolom Aktif', () => {
    const cetak = susunBagian(katalog, 'Penjualan', '').find(([j]) => j === 'Akses Cetakan')![1]
    expect(cetak.length).toBeGreaterThan(0)
    expect(cetak.every((b) => Object.keys(b.kolom).join() === 'aktif')).toBe(true)
  })
})
