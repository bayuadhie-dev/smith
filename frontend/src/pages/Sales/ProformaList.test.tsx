import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import axiosInstance from '../../utils/axiosConfig'
import ProformaList from './ProformaList'

const hariIni = new Date().toISOString().slice(0, 10)
const baris = (id: number, isi: object) => ({
  id, number: `PRO-${id}`, date: hariIni, customer_name: `PT ${id}`, customer_po_number: `PO-${id}`, sales_order_id: id,
  order_number: `SO-${id}`, percent: 30, billed_amount: 68265000, state: 'no_invoice', invoice_numbers: [], ...isi,
})
afterEach(() => vi.restoreAllMocks())

it('menampilkan nominal, status, tautan SO, dan bisa disaring', async () => {
  vi.spyOn(axiosInstance, 'get').mockResolvedValue({ data: { proformas: [
    baris(1, {}), baris(2, { state: 'paid', percent: 0, billed_amount: undefined, invoice_numbers: ['INV-DP-2'] })] } } as any)
  render(<MemoryRouter><ProformaList /></MemoryRouter>)
  expect(await screen.findByText('Rp 68.265.000')).toBeInTheDocument()
  expect(screen.getByText('Uang muka 30%')).toBeInTheDocument()
  expect(screen.getByText('SO-1').closest('a')).toHaveAttribute('href', '/app/sales/orders/1')
  fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'paid' } })
  expect(screen.queryByText('PRO-1')).toBeNull()
  expect(screen.getByText('INV-DP-2')).toBeInTheDocument()
})

it('kosong: memberi tahu cara membuatnya', async () => {
  vi.spyOn(axiosInstance, 'get').mockResolvedValue({ data: { proformas: [] } } as any)
  render(<MemoryRouter><ProformaList /></MemoryRouter>)
  expect(await screen.findByText(/Belum ada proforma/)).toBeInTheDocument()
})
