import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import axiosInstance from '../../utils/axiosConfig'
import InvoiceForm from './InvoiceForm'

vi.mock('../../utils/axiosConfig', () => ({ default: { get: vi.fn(), post: vi.fn() } }))
vi.mock('../../contexts/LanguageContext', () => ({ useLanguage: () => ({ t: (k: string) => k }) }))

const faktur = {
  id: 48, invoice_type: 'sales', invoice_date: '2026-12-23', due_date: '2027-02-06', customer_id: 1, sales_order_id: 9,
  currency: 'IDR', payment_terms: 'net_45', notes: '', subtotal: 1000, tax_amount: 110, down_payments: [],
  items: [{ id: 1, line_number: 1, product_id: 129, description: 'POLYMORPH', quantity: 10, uom: 'ROL', unit_price: 100, amount: 1000, discount_percent: 0, tax_amount: 110 }],
}

const buka = () => render(
  <MemoryRouter initialEntries={['/app/sales/invoices/48/edit']}>
    <Routes>
      <Route path="/app/sales/invoices/:id/edit" element={<InvoiceForm />} />
      <Route path="/app/sales/invoices/:id" element={<p>halaman detail</p>} />
    </Routes>
  </MemoryRouter>)

describe('Ubah faktur penjualan', () => {
  beforeEach(() => {
    vi.mocked(axiosInstance.get).mockImplementation((url: string) => Promise.resolve({
      data: url.includes('/finance/invoices/') ? { invoice: faktur }
        : url.includes('/sales/orders') ? { orders: [{ id: 9, order_number: 'SO-9', customer_name: 'PT Uji', total_amount: 1000, status: 'confirmed' }] }
        : url.includes('/customers') ? { customers: [{ id: 1, code: 'C1', company_name: 'PT Uji' }] } : { products: [] },
    }) as any)
    vi.mocked(axiosInstance.post).mockReset().mockResolvedValue({ data: { invoice_id: 51 } } as any)
  })

  it('keeps the saved terms and due date, then opens the replacement', async () => {
    buka()
    await waitFor(() => expect(screen.getByDisplayValue('NET 45')).toBeTruthy())
    expect(screen.getByDisplayValue('2027-02-06')).toBeTruthy()
    await waitFor(() => expect(screen.getByDisplayValue('SO-9 - PT Uji')).toBeTruthy())
    fireEvent.click(screen.getByRole('button', { name: /Simpan faktur/ }))
    await waitFor(() => expect(screen.getByText('halaman detail')).toBeTruthy())
    expect(vi.mocked(axiosInstance.post).mock.calls[0][1]).toMatchObject({
      replace_invoice_id: 48, payment_terms: 'net_45', due_date: '2027-02-06', sales_order_id: 9, items: [{ tax_amount: 110 }],
    })
  })

  it('moves the due date only when the terms are changed', async () => {
    buka()
    const syarat = await screen.findByDisplayValue('NET 45')
    fireEvent.change(syarat, { target: { name: 'payment_terms', value: 'net_30' } })
    expect(screen.getByDisplayValue('2027-01-22')).toBeTruthy()
  })
})
