import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import axiosInstance from '../../utils/axiosConfig'
import BatchMasuk from './BatchMasuk'

vi.mock('../../contexts/PermissionContext', () => ({ usePermissions: () => ({ hasPermission: () => true }) }))

it('saves only the lines that got a number', async () => {
  const b = { grn_id: 1, grn_number: 'BPB-1', tanggal: '2027-01-04', hari: 1, pemasok: 'S', kode: 'K', quantity: 5, uom: 'KG', gudang: 'G', expiry_date: null, batch_internal: null, oleh: null, pada: null }
  vi.spyOn(axiosInstance, 'get').mockResolvedValue({ data: { menunggu: 2, baris: [{ ...b, id: 1, nama: 'Aloe', batch_pemasok: 'SUP-1' }, { ...b, id: 2, nama: 'Kain', batch_pemasok: null }] } } as any)
  const put = vi.spyOn(axiosInstance, 'put').mockResolvedValue({ data: {} } as any)
  render(<MemoryRouter><BatchMasuk /></MemoryRouter>)
  expect(await screen.findByText('Simpan 0 nomor')).toBeDisabled()
  await screen.findByText('Kain')
  fireEvent.click(screen.getByText('Samakan dengan batch pemasok'))
  fireEvent.change(screen.getByLabelText('Batch internal Kain'), { target: { value: '  ' } })
  fireEvent.click(screen.getByText('Simpan 1 nomor'))
  await waitFor(() => expect(put).toHaveBeenCalledWith('/api/qc-batch-status/barang-masuk', { items: [{ id: 1, batch_number: 'SUP-1' }] }))
})
