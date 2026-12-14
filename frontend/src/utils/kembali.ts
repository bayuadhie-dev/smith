import type { NavigateFunction } from 'react-router-dom'

/**
 * Tombol "Kembali" yang tetap jalan walau halamannya dibuka langsung.
 *
 * `navigate(-1)` mundur di riwayat browser. Halaman yang dibuka langsung -
 * tab workspace baru, tautan dari notifikasi, hasil pencarian, muat ulang -
 * tidak punya riwayat di aplikasi, jadi tombolnya diam saja (gudang
 * 2026-12-14: "ini tombol kembali emang ga bisa ya?").
 *
 * React Router menyimpan posisi riwayatnya di `history.state.idx`: 0 berarti
 * ini halaman pertama yang dibuka di tab itu. Kalau begitu, pergi ke halaman
 * induknya saja - `/app/production/material-issues/35` ke
 * `/app/production/material-issues` - yang hampir selalu daftar dokumennya.
 */
export function kembali(navigate: NavigateFunction, cadangan?: string) {
  const idx = (window.history.state as { idx?: number } | null)?.idx ?? 0
  if (idx > 0) {
    navigate(-1)
    return
  }
  navigate(cadangan || induk(window.location.pathname), { replace: true })
}

/**
 * Jalur induk = buang segmen terakhir. Dari `/transfers/7/edit` itu detail
 * dokumennya (`/transfers/7`), dari `/transfers/new` itu daftarnya.
 */
export function induk(jalur: string): string {
  const bagian = jalur.replace(/\/+$/, '').split('/')
  bagian.pop()
  const hasil = bagian.join('/')
  return hasil && hasil !== '/app' ? hasil : '/app'
}
