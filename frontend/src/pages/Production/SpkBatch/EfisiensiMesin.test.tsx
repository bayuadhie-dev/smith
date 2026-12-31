import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import axiosInstance from '../../../utils/axiosConfig'
import EfisiensiMesin from './EfisiensiMesin'

vi.mock('../../../contexts/PermissionContext', () => ({ usePermissions: () => ({ hasPermission: () => true }) }))

it('fills a shift that has output but no efficiency yet', async () => {
  const w = { batch_id: 5, nomor_wo: 'WO-1', produk: 'Tisu', uom: 'PCK', batch_number: null, machine_id: 7, mesin: 'MC 7' }
  vi.spyOn(axiosInstance, 'get').mockImplementation(async (u: string) => ({
    data: u.endsWith('/wo') ? { wo: [{ ...w, kapasitas: 200 }], kategori_downtime: ['Mesin'] }
      : u.endsWith('/setelan') ? { mesin: [] } : { baris: [], belum: [{ ...w, tanggal: '2027-01-04', shift: 2 }] },
  }) as any)
  const post = vi.spyOn(axiosInstance, 'post').mockResolvedValue({ data: {} } as any)
  render(<MemoryRouter><EfisiensiMesin /></MemoryRouter>)
  fireEvent.click(await screen.findByText('Isi'))
  const output = await screen.findByLabelText(/Output mesin/)
  expect(screen.getByText('Simpan')).toBeDisabled()
  fireEvent.change(output, { target: { value: '1200' } })
  expect(await screen.findByText('75%')).toBeInTheDocument()
  fireEvent.click(screen.getByText('Simpan'))
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/efisiensi-mesin', expect.objectContaining({ batch_id: 5, tanggal: '2027-01-04', shift: 2 })))
})
