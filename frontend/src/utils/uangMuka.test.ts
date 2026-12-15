import { describe, expect, it } from 'vitest'
import { ppnTerpakai, uang, UangMuka } from './uangMuka'

const dp = { remaining: 78300000, remaining_tax: 8613000 } as UangMuka

describe('uang muka', () => {
  it('memotong PPN sebanding DPP yang dipakai', () => {
    expect(ppnTerpakai(dp, 78300000)).toBe(8613000)
    expect(ppnTerpakai(dp, 39150000)).toBe(4306500)
    expect(ppnTerpakai({ ...dp, remaining: 0 }, 10)).toBe(0)
  })
  it('menulis Rupiah bulat dan valas dua desimal', () => {
    expect(uang(86913000)).toBe('Rp 86.913.000')
    expect(uang(300.5, 'USD')).toBe('USD 300,50')
    expect(uang(undefined)).toBe('—')
  })
})
