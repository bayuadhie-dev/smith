import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import axiosInstance from '../../utils/axiosConfig'
import ProformaList from './ProformaList'

vi.mock('../../contexts/PermissionContext', () => ({ usePermissions: () => ({ hasPermission: () => true, isSuperAdmin: false }) }))

// Local date: toISOString() is UTC and falls in last month before 07.00 WIB on the 1st.
const tglLokal = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}` }
const hariIni = tglLokal()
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

it('kwitansi dibuat dari SO lalu langsung ditampilkan; SO batal tidak punya tombolnya', async () => {
  vi.spyOn(axiosInstance, 'get').mockImplementation((url: string) => Promise.resolve({ data: url.endsWith('/77/preview')
    ? { document: { html_content: '<p>isi kwitansi</p>' } }
    : { proformas: [baris(1, {}), baris(2, { state: 'order_cancelled' })] } } as any))
  const post = vi.spyOn(axiosInstance, 'post').mockResolvedValue({ data: { document_id: 77 } } as any)
  render(<MemoryRouter><ProformaList /></MemoryRouter>)
  await screen.findByText('PRO-1')
  expect(screen.getAllByText('Kwitansi')).toHaveLength(1)
  fireEvent.click(screen.getByText('Kwitansi'))
  expect(await screen.findByTitle('Pratinjau Kwitansi PRO-1')).toHaveAttribute('srcdoc', '<p>isi kwitansi</p>')
  expect(post).toHaveBeenCalledWith('/api/documents/generate-kwitansi-from-proforma/1')
})
