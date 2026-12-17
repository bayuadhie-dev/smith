import { describe, expect, it } from 'vitest'
import { catatanAwal, gantiTermin } from './penawaran'

describe('catatan penawaran', () => {
  it('termin mengikuti pelanggan, catatan lain utuh', () => {
    const c = gantiTermin(catatanAwal() + '\nBerlaku sampai Januari', 'Net 45')
    expect(c).toContain('Term of Payment: 45 hari')
    expect(c).toContain('Berlaku sampai Januari')
    expect(gantiTermin(c, 'C.O.D')).toContain('Term of Payment: C.O.D')
  })
  it('termin yang ditulis sendiri tidak ditimpa', () => {
    expect(gantiTermin('Term of Payment: DP 50%, sisanya 30 hari', 'Net 60')).toBe('Term of Payment: DP 50%, sisanya 30 hari')
  })
})
