import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

const sj = {
  id: 7, shipping_number: 'SHP-7', shipping_date: '2027-01-06T00:00:00', delivery_method: 'expedition', logistics_provider_id: 2,
  driver_name: 'Andi', total_weight: 0, total_volume: 0, items: [{ product_id: 5, quantity: 48, uom: 'PCK' }],
}
const get = vi.fn((url: string) => Promise.resolve({ data: url.endsWith('/orders/7') ? { shipping_order: sj } : {} }))
const post = vi.fn((_u: string, _b: any) => Promise.resolve({ data: { total_weight: 12.5, total_volume: 0.4, belum_lengkap: ['TISU B'] } }))
const put = vi.fn((_u: string, _b: any) => Promise.resolve({ data: {} }))
vi.mock('../../utils/axiosConfig', () => ({ default: { get: (u: string) => get(u), post: (u: string, b: any) => post(u, b), put: (u: string, b: any) => put(u, b) } }))
const toastError = vi.fn()
vi.mock('react-hot-toast', () => ({ default: { error: (m: string) => toastError(m), success: vi.fn() } }))
vi.mock('../../services/shippingApi', () => ({
  useGetLogisticsProvidersQuery: () => ({ data: { logistics_providers: [{ id: 2, name: 'JNE Cargo', is_active: true }, { id: 3, name: 'Tutup', is_active: false }] } }),
}))

import ShippingOrderForm from './ShippingOrderForm'

const buka = async () => {
  render(<MemoryRouter initialEntries={['/orders/7/edit']}><Routes><Route path="/orders/:id/edit" element={<ShippingOrderForm />} /><Route path="*" element={<p>detail</p>} /></Routes></MemoryRouter>)
  await screen.findByText('Ubah SHP-7')
  await waitFor(() => expect(post).toHaveBeenCalled(), { timeout: 2000 })
}
const isiAlasan = () => fireEvent.change(screen.getByLabelText('Alasan perubahan *'), { target: { value: 'Sopir diganti' } })
const simpan = () => fireEvent.submit(document.querySelector('form')!)

beforeEach(() => { put.mockClear(); post.mockClear(); toastError.mockClear() })
afterEach(cleanup)

describe('ShippingOrderForm, ubah', () => {
  it('fills weight and volume from the master and saves them without the lines', async () => {
    await buka()
    await screen.findByText(/TISU B/)
    expect(screen.queryByText('Tutup')).toBeNull()
    simpan()
    expect(toastError).toHaveBeenCalledWith('Isi alasan perubahannya')
    isiAlasan()
    simpan()
    await waitFor(() => expect(put).toHaveBeenCalled())
    const [url, isi] = put.mock.calls[0]
    expect(url).toBe('/api/shipping/orders/7')
    expect(isi).toMatchObject({ delivery_method: 'expedition', logistics_provider_id: 2, total_weight: 12.5, total_volume: 0.4, driver_name: 'Andi', alasan: 'Sopir diganti' })
    expect(isi.items).toBeUndefined()
  })

  it('needs an expedition only when one is used', async () => {
    await buka()
    isiAlasan()
    fireEvent.change(screen.getByLabelText('Ekspedisi *'), { target: { value: '' } })
    simpan()
    expect(toastError).toHaveBeenCalled()
    expect(put).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText('Cara kirim *'), { target: { value: 'own' } })
    simpan()
    await waitFor(() => expect(put.mock.calls[0][1]).toMatchObject({ delivery_method: 'own', logistics_provider_id: null }))
  })
})
