import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, expect, it, vi } from 'vitest'
import axiosInstance from '../../../utils/axiosConfig'
import BuatWo from './BuatWo'

const kirim = vi.fn()
beforeEach(() => {
  kirim.mockReset()
  vi.spyOn(axiosInstance, 'get').mockImplementation(async (url: string) => ({
    data: url.endsWith('/setelan') ? { produk: [], mesin: [{ id: 7, nama: 'Mesin 7' }, { id: 8, nama: 'Mesin 8' }], tangki: [] }
      : { id: 5, nomor: 'SPK/EPD/2701001', jenis: 'produksi', product_name: 'Wipes A', uom: 'PCK', quantity: 1000, sisa_wo: 600, machine_id: 7, mulai: '2099-01-05', wo: [], bahan: [], asal: [] },
  }) as any)
  vi.spyOn(axiosInstance, 'post').mockImplementation(async (_u: string, d: any) => {
    kirim(d)
    return { data: { spk: [{ nomor_spk: 'WO/EPD/2701001-1', karton: 60, target: 600, tanggal: '2099-01-05' }], jumlah_spk: 1, uom: 'PCK', isi_karton: 10, karton_per_batch: 60, total_karton: 60, total_fg: 600, selisih_pesanan: 0 } } as any
  })
})

it('splits what is left of the SPK and lets the machine differ per WO run', async () => {
  render(<MemoryRouter initialEntries={['/spk/5/wo']}><Routes><Route path="/spk/:id/wo" element={<BuatWo />} /></Routes></MemoryRouter>)
  await screen.findByText('WO/EPD/2701001-1')
  expect(kirim).toHaveBeenLastCalledWith(expect.objectContaining({ mode: 'simulasi', work_order_id: 5, quantity: 600, machine_id: 7, mulai: '2099-01-05' }))
  fireEvent.change(screen.getByLabelText('Mesin'), { target: { value: '8' } })
  await waitFor(() => expect(kirim).toHaveBeenLastCalledWith(expect.objectContaining({ machine_id: 8 })))
})
