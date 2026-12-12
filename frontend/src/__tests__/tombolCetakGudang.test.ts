/**
 * Tombol Cetak harus ada di KEPALA halaman, bukan di dalam blok bersyarat.
 *
 * Gudang 2026-12-12: "printnya dimana?" - tombolnya memang ada, tapi saya
 * taruh di kartu "Aksi" yang seluruhnya disembunyikan ketika status sudah
 * 'issued' atau 'cancelled'. Justru bon yang sudah selesai itu yang dicetak
 * untuk diarsipkan, jadi tombolnya lenyap tepat saat paling dibutuhkan.
 *
 * Diuji dari sumbernya, bukan dengan me-render: yang menentukan di sini
 * POSISI tombol di dalam berkas, dan itu terbaca langsung dari teksnya.
 */
import { readFileSync } from 'fs'
import { join } from 'path'
import { describe, expect, it } from 'vitest'

const baca = (p: string) => readFileSync(join(process.cwd(), 'src', p), 'utf8')

/** Potongan sumber sampai tombol Cetak muncul. */
function sebelumTombol(isi: string, jenis: string): string {
  const i = isi.indexOf(`transactionType="${jenis}"`)
  expect(i, `tombol cetak ${jenis} tidak ditemukan`).toBeGreaterThan(-1)
  return isi.slice(0, i)
}

/** Blok bersyarat yang masih terbuka pada titik itu. */
function syaratTerbuka(potongan: string): number {
  // Hitung kasar: "&& (" yang belum tertutup ")}" sesudahnya.
  const buka = (potongan.match(/&&\s*\(/g) || []).length
  const tutup = (potongan.match(/\)\}/g) || []).length
  return Math.max(0, buka - tutup)
}

describe('tombol Cetak dokumen gudang', () => {
  it('Permintaan Barang: tombol Cetak tidak bersembunyi di balik status', () => {
    const isi = baca('pages/Production/MaterialIssueDetail.tsx')
    const awal = sebelumTombol(isi, 'material_issue')
    // Kartu "Aksi" disembunyikan untuk status issued/cancelled - tombol cetak
    // tidak boleh berada di dalamnya.
    expect(awal).not.toContain("{/* Action Buttons */}")
    expect(syaratTerbuka(awal)).toBe(0)
  })

  it('Pemindahan Barang: tombol Cetak ada di kepala halaman', () => {
    const isi = baca('pages/Warehouse/StockTransferDetail.tsx')
    const awal = sebelumTombol(isi, 'stock_transfer')
    expect(awal).toContain('<PageHeader')
    // Tidak di dalam blok {t.status === 'draft' && <> ... </>}
    expect(awal).not.toContain("{t.status === 'draft' && <>")
  })
})
