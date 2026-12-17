/** Catatan bawaan penawaran, mengikuti surat Word Sales (2026-12-16). */

const AWALAN = 'Term of Payment: '

const termin = (syarat?: string) => {
  if (!syarat) return '30 hari'
  if (syarat === 'C.O.D') return 'C.O.D'
  const hari = syarat.match(/\d+/)
  return hari ? `${hari[0]} hari` : syarat
}

export const catatanAwal = (syarat?: string) => [
  `${AWALAN}${termin(syarat)}`,
  'Harga belum termasuk PPN 11%',
  'Harga belum termasuk:',
  'Laboratorium: sesuai klaim yang diujikan',
].join('\n')

/** Baris termin ikut syarat bayar pelanggan. Dihapus atau ditulis lain = dibiarkan. */
export const gantiTermin = (catatan: string, syarat?: string) =>
  syarat ? catatan.replace(/^Term of Payment: (\d+ hari|C\.O\.D)$/m, `${AWALAN}${termin(syarat)}`) : catatan
