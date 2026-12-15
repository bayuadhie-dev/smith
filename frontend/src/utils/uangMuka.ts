/** Mata uang yang punya akun Uang Muka Penjualan sendiri (Finance, 2026-12-15). */
export const MATA_UANG = ['IDR', 'USD', 'CNY'] as const

/** Rupiah dibulatkan, valas dua desimal. Kosong (disembunyikan server) jadi tanda pisah. */
export const uang = (n: number | null | undefined, mataUang = 'IDR') => {
  if (n === null || n === undefined) return '—'
  return mataUang === 'IDR'
    ? 'Rp ' + Math.round(n).toLocaleString('id-ID')
    : `${mataUang} ` + n.toLocaleString('id-ID', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

export interface UangMuka {
  id: number
  invoice_number: string
  invoice_date: string | null
  sales_order_number: string | null
  currency: string
  amount: number
  remaining: number
  remaining_tax: number
  balance_due: number
}

/** PPN yang ikut terpotong bersama DPP uang muka yang dipakai. */
export const ppnTerpakai = (dp: UangMuka, dipakai: number) =>
  dp.remaining > 0 ? (dp.remaining_tax * Math.min(dipakai, dp.remaining)) / dp.remaining : 0
