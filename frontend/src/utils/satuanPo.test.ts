import { describe, expect, it } from 'vitest'
import { cariOpsi, faktorSatuan, satuanSama } from './satuanPo'

const opsi = [{ code: 'PCS', factor: 1 }, { code: 'ROL', factor: 5000 }]

describe('satuan PO', () => {
  it('ROLL di PO memakai konversi ROL di master barang', () => {
    expect(cariOpsi(opsi, 'ROLL')?.code).toBe('ROL')
    expect(faktorSatuan(opsi, 'ROLL')).toBe(5000)
    expect(55 * faktorSatuan(opsi, 'ROL') > 60 * faktorSatuan(opsi, 'ROLL')).toBe(false)
  })
  it('satuan tanpa konversi tidak dikalikan', () => {
    expect(cariOpsi(opsi, 'KG')).toBeUndefined()
    expect(faktorSatuan(opsi, 'KG')).toBe(1)
    expect(faktorSatuan(undefined, 'ROLL')).toBe(1)
  })
  it('satuan yang berbeda tetap berbeda', () => {
    expect(satuanSama('PCS', 'PACK')).toBe(false)
    expect(satuanSama('rol', 'ROLL')).toBe(true)
  })
})
