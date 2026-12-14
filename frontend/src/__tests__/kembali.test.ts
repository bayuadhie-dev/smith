/**
 * Tombol Kembali harus tetap jalan walau halamannya dibuka langsung
 * (gudang 2026-12-14: "ini tombol kembali emang ga bisa ya?").
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { induk, kembali } from '../utils/kembali'

afterEach(() => window.history.replaceState(null, ''))

describe('kembali()', () => {
  it('dibuka langsung (tanpa riwayat): pergi ke halaman induk', () => {
    window.history.replaceState({ idx: 0 }, '', '/app/production/material-issues/35')
    const nav = vi.fn()
    kembali(nav as any)
    expect(nav).toHaveBeenCalledWith('/app/production/material-issues', { replace: true })
  })

  it('ada riwayat di aplikasi: mundur seperti biasa', () => {
    window.history.replaceState({ idx: 3 }, '', '/app/finance/payments/9')
    const nav = vi.fn()
    kembali(nav as any)
    expect(nav).toHaveBeenCalledWith(-1)
  })

  it('cadangan yang disebut sendiri menang', () => {
    window.history.replaceState({ idx: 0 }, '', '/app/x/1')
    const nav = vi.fn()
    kembali(nav as any, '/app/daftar')
    expect(nav).toHaveBeenCalledWith('/app/daftar', { replace: true })
  })
})

describe('induk()', () => {
  it('membuang segmen terakhir', () => {
    expect(induk('/app/production/material-issues/35')).toBe('/app/production/material-issues')
  })
  it('halaman ubah kembali ke detail dokumennya', () => {
    expect(induk('/app/warehouse/transfers/7/edit')).toBe('/app/warehouse/transfers/7')
  })
  it('halaman baru kembali ke daftarnya', () => {
    expect(induk('/app/warehouse/transfers/new')).toBe('/app/warehouse/transfers')
  })
  it('tidak pernah keluar dari aplikasi', () => {
    expect(induk('/app/profile')).toBe('/app')
  })
})
