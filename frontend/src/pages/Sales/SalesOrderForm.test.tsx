import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const ubah = vi.fn(() => ({ unwrap: () => Promise.resolve({}) }))
const pesanan = {
  customer_id: 59, order_date: '2026-12-22', order_number: 'SO-UJI', payment_terms: null, shipping_cost: 0, shipping_ppn_code: 'Y',
  items: [{ product_id: 129, quantity: 10, unit_price: 1000, discount_percent: 10, uom: 'ROL' }],
}
const pelanggan = { customers: [{ id: 59, code: '60032', company_name: 'CV UJI', payment_terms_days: 0 }] }

vi.mock('../../services/api', () => ({
  useCreateSalesOrderMutation: () => [vi.fn()],
  useUpdateSalesOrderMutation: () => [ubah],
  useGetSalesOrderQuery: () => ({ data: pesanan, isLoading: false }),
  useGetCustomersQuery: () => ({ data: pelanggan }),
  useLazyCalculatePricingQuery: () => [vi.fn()],
}))
vi.mock('../../utils/axiosConfig', () => ({
  default: {
    get: vi.fn((url: string) => Promise.resolve({
      data: url === '/api/products' ? { products: [{ id: 129, code: 'P', name: 'Barang', ppn_code: 'Y', is_sellable: true }] } : {},
    })),
    post: vi.fn(),
  },
}))
vi.mock('../../contexts/LanguageContext', () => ({ useLanguage: () => ({ t: (k: string) => k }) }))
vi.mock('../../workspace/drafts', () => ({ useFormDraft: () => vi.fn() }))
vi.mock('../../components/AttachmentsPanel', () => ({ PendingAttachments: () => null, uploadAttachments: vi.fn(() => Promise.resolve()) }))

import SalesOrderForm from './SalesOrderForm'

const nilai = (label: string) => (screen.getByText(label).nextElementSibling?.textContent || '').replace(/\s/g, ' ')

describe('form Sales Order', () => {
  beforeEach(() => {
    ubah.mockClear()
    render(<MemoryRouter initialEntries={['/so/10/edit']}><Routes><Route path="/so/:id/edit" element={<SalesOrderForm />} /></Routes></MemoryRouter>)
  })

  it('memisahkan DPP, PPN, dan Total', async () => {
    await waitFor(() => expect(nilai('PPN')).toBe('Rp 990'))
    expect(nilai('Subtotal')).toBe('Rp 10.000')
    expect(nilai('DPP')).toBe('Rp 9.000')
    expect(nilai('Total')).toBe('Rp 9.990')
  })

  it('TOP bisa diubah dan ikut tersimpan; 0 hari tertulis COD', async () => {
    const top = await screen.findByLabelText('Syarat Pembayaran (TOP)')
    expect(screen.getByText('Ikut data pelanggan (COD)')).toBeTruthy()
    fireEvent.change(top, { target: { value: 'net_45' } })
    fireEvent.click(screen.getByText('Save Changes'))
    await waitFor(() => expect(ubah).toHaveBeenCalledWith(expect.objectContaining({ payment_terms: 'net_45' })))
  })
})
