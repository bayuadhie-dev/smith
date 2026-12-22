import { describe, expect, it } from 'vitest'
import { jatuhTempoDari, labelHari, syaratDariHari } from './syaratBayar'

describe('jatuh tempo dari syarat pembayaran', () => {
  it('dihitung dari tanggal invoice, melewati bulan dan tahun', () => {
    expect(jatuhTempoDari('2026-12-16', 'due_on_receipt')).toBe('2026-12-16')
    expect(jatuhTempoDari('2026-12-16', 'net_30')).toBe('2027-01-15')
    expect(jatuhTempoDari('2028-02-25', 'net_7')).toBe('2028-03-03')
  })
  it('kosong kalau syarat atau tanggalnya belum dipilih', () => {
    expect(jatuhTempoDari('2026-12-16', '')).toBe('')
    expect(jatuhTempoDari('', 'net_7')).toBe('')
  })
})

describe('TOP dari master pelanggan', () => {
  it('0 hari dibaca COD, bukan 30 hari', () => {
    expect(syaratDariHari(0)).toBe('due_on_receipt')
    expect(labelHari(0)).toBe('COD')
    expect(syaratDariHari(45)).toBe('net_45')
    expect(labelHari(45)).toBe('45 hari')
  })
  it('hari di luar daftar atau kosong tidak ditebak', () => {
    expect(syaratDariHari(14)).toBe('')
    expect(syaratDariHari(undefined)).toBe('')
    expect(labelHari(null)).toBe('Belum diisi')
  })
})
