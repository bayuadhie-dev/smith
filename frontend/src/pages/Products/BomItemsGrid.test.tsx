import React, { useState } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import BomItemsGrid from './BomItemsGrid'
import { BomLine, Catalog, emptyLine, setItem } from './bomGrid'

const catalog = new Catalog([
  { type: 'material', id: 1, code: '1001', name: 'ETHANOL', uom: 'LTR', cost: 1000 },
  { type: 'product', id: 2, code: '3001', name: 'KAIN JR', uom: 'KG', cost: 3000 },
])
let current: BomLine[] = []
function Host({ start, showCost = true, submit = () => undefined }: { start: BomLine[]; showCost?: boolean; submit?: () => void }) {
  const [lines, setLines] = useState(start)
  current = lines
  return (
    <form onSubmit={(e) => { e.preventDefault(); submit() }}>
      <BomItemsGrid lines={lines} catalog={catalog} showCost={showCost} onChange={(u) => setLines((l) => u(l))} />
      <button type="submit">Simpan</button>
    </form>
  )
}
const two = () => [
  { ...setItem(emptyLine(1), catalog.find('1001')), quantity: 1 },
  { ...setItem(emptyLine(2), catalog.find('3001')), quantity: 1 },
]
const box = (name: string) => screen.getByLabelText(name) as HTMLInputElement

describe('BomItemsGrid', () => {
  it('finds a product by name, shows only its number, and Enter moves down without losing the choice', () => {
    render(<Host start={[emptyLine(1), emptyLine(2)]} />)
    box('Nomor item baris 1').focus()
    fireEvent.change(box('Nomor item baris 1'), { target: { value: 'kain' } })
    fireEvent.keyDown(box('Nomor item baris 1'), { key: 'Enter' })
    expect(current[0]).toMatchObject({ product_id: 2, material_id: null, uom: 'KG' })
    expect(box('Nomor item baris 1').value).toBe('3001')
    expect(document.activeElement).toBe(box('Nomor item baris 2'))
    expect(screen.getByText('KAIN JR')).toBeTruthy()
  })

  it('keeps an unknown code visible as an error and clears the item when the number is deleted', () => {
    render(<Host start={two()} />)
    for (const [value, code] of [['9999', '9999'], ['', '']]) {
      box('Nomor item baris 1').focus()
      fireEvent.change(box('Nomor item baris 1'), { target: { value } })
      fireEvent.blur(box('Nomor item baris 1'))
      expect(current[0]).toMatchObject({ material_id: null, item_code: code })
    }
  })

  it('Enter in a quantity goes to the next row and does not submit', () => {
    const submit = vi.fn()
    render(<Host start={two()} submit={submit} />)
    box('Qty baris 1').focus()
    expect(fireEvent.keyDown(box('Qty baris 1'), { key: 'Enter' })).toBe(false) // default prevented
    expect(document.activeElement).toBe(box('Qty baris 2'))
    expect(submit).not.toHaveBeenCalled()
  })

  it('pastes an Excel column into the rows below', () => {
    render(<Host start={two()} />)
    fireEvent.paste(box('Qty baris 1'), { clipboardData: { getData: () => '0,25\r\n0,75\r\n' } })
    expect(current.map((l) => l.quantity)).toEqual([0.25, 0.75])
  })

  it('copies a dragged block as a table', () => {
    render(<Host start={two()} />)
    fireEvent.mouseDown(box('Nomor item baris 1').closest('td')!)
    fireEvent.mouseEnter(box('Satuan baris 2').closest('td')!)
    fireEvent.mouseUp(document)
    const setData = vi.fn()
    fireEvent.copy(document, { clipboardData: { setData } })
    expect(setData).toHaveBeenCalledWith('text/plain', '1001\tETHANOL\t1\tLTR\n3001\tKAIN JR\t1\tKG')
  })

  it('computes the share as plain text and hides prices without access', () => {
    const { unmount } = render(<Host start={two()} />)
    expect(screen.getByText('25%')).toBeTruthy()
    expect(screen.getByText('Harga Satuan')).toBeTruthy()
    unmount()
    render(<Host start={[{ ...two()[0], percentage: 40 }]} showCost={false} />)
    expect(screen.getByText('40%')).toBeTruthy()
    expect(screen.queryByText('Harga Satuan')).toBeNull()
  })
})
