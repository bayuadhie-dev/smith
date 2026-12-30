import { describe, expect, it } from 'vitest'
import { pecahPpn } from './ppn'

describe('pecahPpn', () => {
  it('keeps the total equal to the typed price when PPN is included', () => {
    const b = pecahPpn(450 * 100900, 0, 11, 'include')
    expect(b).toEqual({ bruto: 40905405.41, diskon: 0, dpp: 40905405.41, ppn: 4499594.59 })
    expect(b.dpp + b.ppn).toBeCloseTo(45405000, 2)
  })
  it('adds PPN on top, or none at all', () => {
    expect(pecahPpn(1000000, 0, 11, 'exclude').ppn).toBeCloseTo(110000)
    expect(pecahPpn(1000000, 10, 11, 'none')).toMatchObject({ dpp: 900000, ppn: 0 })
  })
  it('balances when an included price also has a discount', () => {
    const b = pecahPpn(1110000, 10, 11, 'include')
    expect(b).toEqual({ bruto: 1000000, diskon: 100000, dpp: 900000, ppn: 99000 })
  })
})
