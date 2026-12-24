import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, expect, test, vi } from 'vitest'

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../../utils/axiosConfig', () => ({ default: { get, post, put: vi.fn() } }))
vi.mock('../../components/ui', () => ({ showError: vi.fn(), showSuccess: vi.fn() }))
import StockTransferForm from './StockTransferForm'

const baris = (id: number, code: string, name: string, batch: string) =>
  ({ material_id: null, product_id: id, item_code: code, item_name: name, uom: 'KG', quantity: 900, batch_number: batch })

beforeEach(() => {
  post.mockReset().mockResolvedValue({ data: { id: 1, transfer_number: 'KB/1' } })
  get.mockImplementation((url: string) => Promise.resolve({ data:
    url.endsWith('/sources') ? { sources: [] }
      : url.endsWith('/locations') ? { locations: [{ id: 11, location_code: 'KAIN-01', label: 'Gudang Kain', item_count: 2 }, { id: 13, location_code: 'LAM', label: 'Gudang Laminasi', item_count: 0 }] }
        : url.includes('/location-stock/') ? { lines: [baris(119, '3022001006', 'MR PEARL DOT', 'BR570'), baris(5, '3022001001', 'SPUNLACE GREEN', 'B9')] }
          : { options: [] } }))
})

test('cari barang menyaring daftar, isian di baris tersembunyi tetap tersimpan', async () => {
  render(<MemoryRouter><StockTransferForm /></MemoryRouter>)
  await screen.findAllByText(/Gudang Kain/)
  const [asal, tujuan] = screen.getAllByRole('combobox').slice(-2)
  fireEvent.change(asal, { target: { value: '11' } })
  await screen.findByDisplayValue('MR PEARL DOT')
  fireEvent.change(tujuan, { target: { value: '13' } })

  const kotak = screen.getByLabelText('Cari barang')
  fireEvent.change(kotak, { target: { value: 'dot pearl' } })
  expect(screen.queryByDisplayValue('SPUNLACE GREEN')).toBeNull()
  const isian = screen.getByDisplayValue('MR PEARL DOT').closest('tr')!.querySelectorAll('input')[1]
  fireEvent.change(isian, { target: { value: '100' } })

  fireEvent.change(kotak, { target: { value: '3022001001' } })
  expect(screen.queryByDisplayValue('MR PEARL DOT')).toBeNull()
  fireEvent.change(kotak, { target: { value: 'tidak ada' } })
  expect(screen.getByText(/Tidak ada barang yang cocok/)).toBeTruthy()

  fireEvent.click(screen.getByText('Simpan draft'))
  await waitFor(() => expect(post).toHaveBeenCalled())
  expect(post.mock.calls[0][1].lines).toMatchObject([{ product_id: 119, quantity: 100 }])
})
