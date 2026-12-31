import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

// PO 26-11-OLC-012: 60 ROLL ordered, 55 ROL delivered, stock kept in PCS.
const po = (received: number) => ({
  id: 14, supplier_id: 123, supplier: { id: 123, company_name: 'PT Pemasok' },
  items: [{ id: 48, material_id: 169, material_code: '2010124001', material_name: 'PACKAGING GLOVE CLEAN', quantity: 60, uom: 'ROLL', quantity_received: received, is_non_inventory: false }],
})
let diterima = 0
const get = vi.fn((url: string) => {
  if (url.includes('/uom-options')) return Promise.resolve({ data: { base: 'PCS', options: [{ code: 'PCS', factor: 1 }, { code: 'ROL', factor: 5000 }] } })
  if (url.includes('/purchase-orders/14')) return Promise.resolve({ data: po(diterima) })
  if (url.includes('/locations')) return Promise.resolve({ data: { locations: [{ id: 8, location_code: 'GK-01', zone_name: 'Gudang Kemasan' }] } })
  return Promise.resolve({ data: {} })
})
vi.mock('../../utils/axiosConfig', () => ({ default: { get: (u: string) => get(u), post: vi.fn(), put: vi.fn() } }))

import GRNForm from './GRNForm'

const buka = async () => {
  const { container } = render(<MemoryRouter initialEntries={['/app/purchasing/grn/new?po_id=14&supplier_id=123']}><GRNForm /></MemoryRouter>)
  // The unit follows the order and cannot be changed.
  await waitFor(() => expect(screen.getByTitle('Satuan mengikuti PO').textContent).toBe('ROLL'))
  expect(screen.queryByTitle('Satuan penerimaan')).toBeNull()
  return container.querySelector('[data-col="qty"]') as HTMLInputElement
}

afterEach(() => { cleanup(); sessionStorage.clear(); localStorage.clear() })

describe('GRNForm, pesanan dalam ROLL', () => {
  it('menampilkan pesanan dalam satuan PO dan tidak menuduh 55 rol melebihi 60', async () => {
    diterima = 0
    const qty = await buka()
    expect(screen.getByText('60 ROLL')).toBeTruthy()
    fireEvent.change(qty, { target: { value: '55' } })
    await waitFor(() => expect(screen.getByText(/= 275\.000 PCS/)).toBeTruthy())
    expect(screen.queryByText(/Melebihi sisa PO/)).toBeNull()
    fireEvent.change(qty, { target: { value: '61' } })
    await waitFor(() => expect(screen.getByText('Melebihi sisa PO (60 ROLL)')).toBeTruthy())
  })

  it('kiriman susulan terisi sisa 5 rol', async () => {
    diterima = 55
    const qty = await buka()
    expect(qty.value).toBe('5')
    expect(screen.getByText(/= 25\.000 PCS/)).toBeTruthy()
  })
})
