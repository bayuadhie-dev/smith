import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import axiosInstance from '../../../utils/axiosConfig'
import RencanaBulanan from './RencanaBulanan'

vi.mock('../../../contexts/PermissionContext', () => ({ usePermissions: () => ({ hasPermission: () => true }) }))

it('fills the month from orders and forecast, never above what is left', async () => {
  const barang = { kode: 'K', uom: 'PCK', punya_bom: true, direncanakan: 0 }
  vi.spyOn(axiosInstance, 'get').mockImplementation(async (url: string) => ({
    data: url.endsWith('/sumber') ? {
      so: [{ ...barang, sales_order_id: 7, nomor: 'SO-7', pelanggan: 'Mahakam', butuh: '2099-01-20', product_id: 1, nama: 'Wipes A', pesanan: 1000, sisa: 400, satuan_so: 'PCK' }],
      forecast: [{ ...barang, product_id: 2, nama: 'Wipes B', forecast: 500, so_bulan_ini: 100, sisa: 400 }], belum_dicentang: ['SO-9'] }
      : { bulan: '2099-01', baris: [] } }) as any)
  const post = vi.spyOn(axiosInstance, 'post').mockResolvedValue({ data: {} } as any)
  render(<MemoryRouter initialEntries={['/x?bulan=2099-01']}><RencanaBulanan /></MemoryRouter>)
  fireEvent.click(await screen.findByText('Tambah barang'))
  const dialog = within(await screen.findByRole('dialog'))
  await dialog.findByText('SO-7')
  expect(dialog.getByText(/SO-9/)).toBeInTheDocument()
  fireEvent.click(dialog.getByLabelText('Pilih Wipes A'))
  fireEvent.click(dialog.getByLabelText('Pilih Wipes B'))
  fireEvent.change(dialog.getByLabelText('Jumlah Wipes A'), { target: { value: '401' } })
  expect(dialog.getByText('Masukkan 2 barang')).toBeDisabled()
  fireEvent.change(dialog.getByLabelText('Jumlah Wipes A'), { target: { value: '300' } })
  fireEvent.click(dialog.getByText('Masukkan 2 barang'))
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/rencana-bulanan', { bulan: '2099-01', ambil: [
    { sales_order_id: 7, product_id: 1, quantity: 300 }, { sales_order_id: null, product_id: 2, quantity: 400 }] }))
})
