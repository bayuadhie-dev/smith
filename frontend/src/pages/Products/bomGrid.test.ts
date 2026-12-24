import { describe, expect, it } from 'vitest'
import { batchLabel, batchPacks, premixLabel, Catalog, clipboardCells, copyCells, costOf, emptyLine, lineErrors, needsFactor, parsePastedNumber, pasteCells, setItem } from './bomGrid'

const catalog = new Catalog([
  { type: 'material', id: 1, code: '1050100013', name: 'CHEMICAL ETHANOL', uom: 'LTR', cost: 37000 },
  { type: 'product', id: 1, code: '3020303008', name: 'JR 40-76', uom: 'KG', cost: 0 },
])
const ethanol = { ...setItem(emptyLine(1), catalog.find('1050100013')), quantity: 2 }

describe('BOM costing', () => {
  it('is (qty + scrap) x conversion factor x price', () => {
    expect(costOf(ethanol, catalog)).toBe(74000)
    expect(costOf({ ...ethanol, scrap_percent: 10, conversion_factor: 1.25 }, catalog)).toBeCloseTo(101750)
  })
  it('uses the master price for a line saved without one, and keeps a stored price', () => {
    expect(costOf({ ...ethanol, unit_cost: 0 }, catalog)).toBe(74000)
    expect(costOf({ ...ethanol, unit_cost: 30000 }, catalog)).toBe(60000)
  })
  it('warns when the unit differs from the stock unit and the factor is still 1', () => {
    expect(needsFactor({ ...ethanol, uom: 'KG' }, catalog)).toBe('LTR')
    expect(needsFactor({ ...ethanol, uom: 'KG', conversion_factor: 1.27 }, catalog)).toBeNull()
    expect(needsFactor({ ...ethanol, uom: 'ltr' }, catalog)).toBeNull()
  })
})

describe('clipboard', () => {
  it.each([
    ['0,022661496', 0.022661496], ['0.022661496', 0.022661496], ['1.234,5', 1234.5], ['1,234.5', 1234.5],
    ['1.234.567', 1234567], ['4,35E-05', 0.0000435], [' 12 ', 12],
  ])('reads %s', (text, value) => expect(parsePastedNumber(text)).toEqual({ value, doubtful: false }))
  it('flags what could be a thousand and refuses text', () => {
    expect(parsePastedNumber('1.000')).toEqual({ value: 1, doubtful: true })
    expect(parsePastedNumber('0,500')?.doubtful).toBe(false)
    expect(parsePastedNumber('abc')).toBeNull()
  })
  it('pastes one Excel column down the rows and adds rows', () => {
    const r = pasteCells([emptyLine(1)], catalog, 0, 0, clipboardCells('1050100013\r\n3020303008\r\nXX\r\n'))
    expect(r.lines.map((l) => [l.line_number, l.material_id, l.product_id, l.uom])).toEqual([[1, 1, null, 'LTR'], [2, null, 1, 'KG'], [3, null, null, '']])
    expect(r.unknownCodes).toEqual(['XX'])
    expect(lineErrors(r.lines)[2]).toContain('"XX" tidak ditemukan')
  })
  it('copies the four columns and pastes them back unchanged', () => {
    const lines = [{ ...ethanol, quantity: 0.0000435, uom: 'KG' }, { ...setItem(emptyLine(2), catalog.find('3020303008')), quantity: 5e-7 }]
    const text = copyCells(lines, catalog, { row1: 0, row2: 1, col1: 0, col2: 3 })
    expect(text.split('\n')[0]).toBe('1050100013\tCHEMICAL ETHANOL\t0,0000435\tKG')
    const back = pasteCells([], catalog, 0, 0, clipboardCells(text)).lines
    expect(back.map((l) => [l.item_code, l.quantity, l.uom])).toEqual(lines.map((l) => [l.item_code, l.quantity, l.uom]))
  })
})

describe('batch size in the BOM header', () => {
  const alcoholWipes = { batch_size: 45, batch_uom: 'carton', pack_per_carton: 108, premix_batch_size: 150, premix_batch_uom: 'LTR' };
  it('shows cartons with the premix they need', () => {
    expect([batchLabel(alcoholWipes), batchPacks(alcoholWipes), premixLabel(alcoholWipes)]).toEqual(['45 Karton', 4860, '150 Liter']);
  });
  it('leaves a pack batch as it is and says when premix is missing', () => {
    const perPack = { batch_size: 1, batch_uom: 'PCK', pack_per_carton: 24, premix_batch_size: null };
    expect([batchLabel(perPack), batchPacks(perPack), premixLabel(perPack)]).toEqual(['1 PCK', 1, 'Belum diisi']);
    expect(premixLabel({ ...perPack, premix_batch_size: 87.5, premix_batch_uom: 'KG' })).toBe('87,5 KG');
  });
});
